#!/usr/bin/python3
# -*- coding: utf-8 -*-
"""CEVTUO F4D — local GUI backend (stdlib only).

Listens on 127.0.0.1:8147. Reuses ~/Library/Scripts/downie-movie.py by import.
Started by CEVTUO F4D.app and terminated when the app quits; GUI-created jobs are
watched by the monitor thread in this process (no detached --watch children).
All user-facing strings are English.
"""
import importlib.util
import json
import os
import plistlib
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DM_PATH = os.path.expanduser("~/Library/Scripts/downie-movie.py")
if not os.path.exists(DM_PATH) and os.path.exists(os.path.join(HERE, "downie-movie.py")):
    DM_PATH = os.path.join(HERE, "downie-movie.py")
spec = importlib.util.spec_from_file_location("downie_movie", DM_PATH)
dm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dm)

LOCK = threading.RLock()
PLAN_LOCK = threading.Lock()
MON_STOP = threading.Event()
DOWN_SINCE = {"t": None}
PORT = 8147

ENV = dict(os.environ)
ENV["LANG"] = ENV.get("LANG") or "en_US.UTF-8"


def log(msg):
    try:
        dm.log("[gui] " + msg)
    except Exception:
        pass


def _history_ok():
    """App child processes are denied Downie's History.db by TCC; fall back to filesystem."""
    try:
        if not os.path.exists(dm.HISTORY_DB):
            return False
        uri = "file:%s?mode=ro" % urllib.parse.quote(dm.HISTORY_DB, safe="/")
        con = sqlite3.connect(uri, uri=True, timeout=3)
        try:
            con.execute("SELECT 1 FROM ZXUCOMPLETEDDOWNLOAD LIMIT 1").fetchall()
        finally:
            con.close()
        return True
    except Exception as exc:
        log("History.db unreadable (%s) -> completion is judged by files on disk" % exc)
        return False


HISTORY_OK = _history_ok()
if not HISTORY_OK:
    dm.history_rows = lambda min_pk=0: []  # silence repeated "authorization denied" logs


def safe_ensure_downie():
    """Downie readiness without AppleScript: running = ready, otherwise open and wait. Never pkill."""
    try:
        if dm.downie_running():
            return True
        subprocess.run(["/usr/bin/open", "-a", dm.DOWNIE_APP], capture_output=True, timeout=15)
        for _ in range(16):
            time.sleep(1.0)
            if dm.downie_running():
                time.sleep(1.5)
                return True
    except Exception:
        pass
    return False


def dest_listing(dest):
    try:
        return os.listdir(dest)
    except Exception:
        return None


# ------------------------------------------------------------------ helpers
def _friendly_error(exc):
    msg = str(exc)
    low = msg.lower()
    if "timed out" in low or "timeout" in low:
        return "Network timed out: Douban or the search engine is slow to respond. Try again shortly."
    if ("name or service not known" in low or "nodename nor servname" in low
            or "connection reset" in low or "eof occurred" in low):
        return "The connection dropped (proxy or site restriction). Try again."
    if "authorization denied" in low:
        return "Permission denied by macOS. Allow CEVTUO F4D in System Settings > Privacy & Security."
    return "Unexpected error: %s" % (msg[:180] or exc.__class__.__name__)


def _is_direct_stream(url):
    return bool(url) and re.search(r"\.(?:m3u8|mp4|flv)(?:[?#]|$)", url, re.I) is not None


def _slug_from_url(url):
    try:
        pu = urlparse(url)
        parts = [x for x in pu.path.split("/") if x]
        for x in reversed(parts):
            if x and not re.match(r"^(videos?|watch|play|video|index|watch\.html|play\.html)$", x, re.I) and not _is_direct_stream(x):
                return re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff_-]+", "-", x)[:60]
        return (pu.hostname or "video").split(".")[0]
    except Exception:
        return "video"


def _en_dm_error(msg):
    """Translate the few Chinese messages that come out of downie-movie.py."""
    if not msg:
        return "Unknown error"
    m = str(msg)
    if "匹配到多部" in m:
        lines = [l for l in m.splitlines() if l.strip()]
        out = ["Multiple matches. Add a year to pick one:", ""]
        for l in lines[1:]:
            out.append("  " + l.replace("→ 输入", "-> try").replace("「", '"').replace("」", '"').strip())
        return "\n".join(out)
    reps = [
        ("没有匹配到豆瓣条目", "No matching Douban entry."),
        ("豆瓣条目", "Douban entry"),
        ("读取失败", "could not be loaded"),
    ]
    for a, b in reps:
        m = m.replace(a, b)
    return m


def _history_urls():
    try:
        return set(dm._norm_url(r[2]) for r in dm.history_rows(0))
    except Exception:
        return set()


def _reorder_sources(job):
    hist = _history_urls() if HISTORY_OK else set()
    for it in job.get("items", []):
        if hist:
            for i, s in enumerate(it["sources"]):
                if dm._norm_url(s["url"]) not in hist:
                    if i != 0:
                        it["sources"] = [s] + [x for j, x in enumerate(it["sources"]) if j != i]
                    break
        it["current"] = it["sources"][0]


# ------------------------------------------------------------------ part progress
def part_info(dest, file_title):
    """Return (written_bytes, estimated_bytes) for an in-flight Downie download.

    Downie's `.downiepart` is a DIRECTORY holding `<UUID>.mp4` (being written) and
    `<UUID>.mp4.plist` (with `estimatedSize`). Summing the directory entry itself
    gave 128 B while Downie had already written 1.1 GB — that was the mismatch.
    """
    written = 0
    estimated = 0
    try:
        for name in os.listdir(dest):
            if not name.startswith(file_title or "\0"):
                continue
            p = os.path.join(dest, name)
            if name.endswith(".downiepart"):
                if os.path.isdir(p):
                    for root, _dirs, files in os.walk(p):
                        for f in files:
                            fp = os.path.join(root, f)
                            try:
                                sz = os.path.getsize(fp)
                            except Exception:
                                continue
                            if f.endswith(".plist"):
                                try:
                                    with open(fp, "rb") as fh:
                                        d = plistlib.load(fh)
                                    if isinstance(d, dict) and d.get("estimatedSize"):
                                        estimated = max(estimated, int(d["estimatedSize"]))
                                except Exception:
                                    pass
                            elif f.lower().endswith((".mp4", ".m4v", ".ts", ".mov", ".mkv", ".webm", ".mp3", ".m4a")):
                                written += sz
                elif os.path.isfile(p):
                    written += os.path.getsize(p)
            elif name.endswith((".download", ".part")) and os.path.isfile(p):
                written += os.path.getsize(p)
    except Exception:
        pass
    return written, estimated


def sync_file_done(job):
    """Mark items done from the filesystem: no .downiepart and a finished media file exists."""
    changed = False
    now = time.time()
    dest = job.get("dest") or ""
    names = dest_listing(dest)
    if names is None:
        return False
    claimed, active_titles = _claimed(job.get("id"))
    for it in job.get("items", []):
        if it.get("status") in ("done", "failed", "pending"):
            continue
        ft = it.get("file_title", "")
        since = it.get("submitted_at") or 0
        if any(n.startswith(ft) and (n.endswith(".downiepart") or n.endswith(".download") or n.endswith(".part")) for n in names):
            continue
        best = None
        for n in names:
            if n.startswith(ft) and n.lower().endswith(dm.EXTS):
                p = os.path.join(dest, n)
                try:
                    st = os.stat(p)
                except Exception:
                    continue
                if st.st_size > 0 and st.st_mtime >= since - 20:
                    best = (st.st_size, p)
        if not best and it.get("sniff"):
            # Downie's sniffed download may land under a title of its own choosing: claim the newest unclaimed file
            cands = []
            for n in names:
                if not n.lower().endswith(dm.EXTS) or n in claimed:
                    continue
                if any(t and n.startswith(t) for t in active_titles):
                    continue
                p = os.path.join(dest, n)
                try:
                    st = os.stat(p)
                except Exception:
                    continue
                if st.st_size > 0 and st.st_mtime >= since - 20:
                    cands.append((st.st_mtime, st.st_size, p))
            if len(cands) == 1:
                cands.sort()
                best = (cands[0][1], cands[0][2])
        if best:
            it["status"] = "done"
            it["done_at"] = now
            it["slot_free_at"] = None
            it["file"] = best[1]
            it["file_size"] = best[0]
            changed = True
    return changed


def _claimed(exclude_job_id):
    """Files already belonging to other job records + titles of their active items."""
    files = set()
    titles = set()
    try:
        for j in dm.list_jobs(300):
            if j.get("id") == exclude_job_id:
                continue
            for it in j.get("items", []):
                if it.get("file"):
                    files.add(os.path.basename(it["file"]))
                if it.get("status") not in ("done", "failed") and it.get("file_title"):
                    titles.add(it["file_title"])
    except Exception:
        pass
    return files, titles


# ------------------------------------------------------------------ planning (no submission)
def _job_dest(cfg, meta, is_tv, create=True):
    return dm.job_dest_dir(cfg, meta, is_tv, create=create)


def plan_job(raw):
    """Resolve input -> find sources -> verify every stream -> prepared job. Returns (job, error, extra)."""
    raw = (raw or "").strip()
    cfg = dm.load_config()
    if _is_direct_stream(raw):
        info = None
        try:
            info = dm.verify_stream(raw)
        except Exception as exc:
            log("direct stream verify failed: %s" % exc)
        if not info:
            return None, "That m3u8/mp4 address failed verification (expired, needs a Referer, or the CDN is unreachable).", {}
        title = _slug_from_url(raw)
        dest = _job_dest(cfg, {"title": title, "year": "", "is_tv": False, "original_title": title}, False, create=True)
        ft = dm.safe_name(title) + " " + (dm.quality_label(info) or "video")
        job = {"id": dm.new_job_id({"original_title": title}), "created": time.time(), "input": raw,
               "title": title, "year": "", "is_tv": False, "episodes_count": 0, "dest": dest,
               "history_base_pk": dm.history_max_pk(), "status": "prepared", "paused": False, "origin": "gui",
               "sites": [dm.host_of(raw)],
               "items": [{"key": 0, "label": "Feature", "file_title": ft, "status": "pending", "source_idx": 0,
                          "sources": [{"url": raw, "info": info, "play_page": None}], "site": dm.host_of(raw),
                          "page_url": None, "tries": 0, "current": None, "submitted_at": None,
                          "grace": dm.to_int(cfg.get("fail_grace_seconds"), 45)}]}
        _reorder_sources(job)
        dm.save_job(job)
        return job, None, {}

    parsed = dm.parse_input(raw)
    meta = None
    if parsed["kind"] == "douban":
        meta = dm.fetch_douban_detail(parsed["id"])
        if meta is None:
            return None, "Douban entry %s could not be loaded (rate limited?). Try again in a minute." % parsed["id"], {}
    elif parsed["kind"] == "title":
        meta, err = dm.resolve_title_meta(parsed["title"], parsed["year"])
        if meta is None:
            return None, _en_dm_error(err) if err else "No matching Douban entry. Add a year, e.g. 米诺陶 2026.", {}
    else:
        try:
            meta = dm.meta_from_any_url(parsed["url"], say=lambda *_: None)
        except Exception as exc:
            log("meta_from_any_url failed: %s" % exc)
        if meta is None:
            host = dm.host_of(parsed["url"])
            if "jable.tv" in host:
                return None, ("%s is behind Cloudflare's human check (Just a moment...), so the script's "
                              "zero-dependency HTTP client cannot read the page. Hand the page to Downie 4 "
                              "to sniff, or open it in your browser and paste the .m3u8 address here "
                              "(an m3u8 can be verified and downloaded directly)." % host), {"sniff_url": parsed["url"]}
            blocked = False
            try:
                rr = dm.http_get(parsed["url"], timeout=12)
                blocked = dm.page_blocked(rr.get("text") or "", rr.get("status"))
            except Exception:
                pass
            if blocked:
                return None, ("%s is behind a Cloudflare-style check, so the page could not be read. "
                              "Hand it to Downie 4 to sniff, or paste the .m3u8 address directly." % host), {"sniff_url": parsed["url"]}
            return None, ("That link is neither a recognised info page nor a playable page we can parse. "
                          "Send a title + year, a Douban link, an .m3u8 address, or hand it to Downie to sniff."), {"sniff_url": parsed["url"]}

    is_tv = bool(meta.get("is_tv"))
    plan = None
    if meta.get("_url_candidate"):
        plan = dm.build_source_plan(meta, [{"url": meta["_url_candidate"], "title": meta["title"]}], cfg, say=lambda *_: None)
    if plan is None or not dm.plan_complete(plan, is_tv):
        cands, _used = dm.discover_candidates(meta, cfg, say=lambda *_: None)
        plan = dm.build_source_plan(meta, cands, cfg, existing=plan, say=lambda *_: None)
    eps = plan.get("episodes") or {}
    have = sorted(k for k, v in eps.items() if v.get("primary"))
    if is_tv:
        if not have:
            return None, "No playable source was found for any episode. Try again later or paste the play-page link.", {}
    else:
        if not dm.plan_complete(plan, False):
            return None, "No playable source was found. Try again later or paste the play-page link.", {}
    titles = dm.build_file_titles(meta, plan, is_tv)
    try:
        dest = _job_dest(cfg, meta, is_tv, create=True)
    except Exception as exc:
        return None, "Could not create the destination folder: %s" % exc, {}
    job = {"id": dm.new_job_id(meta), "created": time.time(), "input": raw,
           "title": meta["title"], "year": meta.get("year") or "", "is_tv": is_tv,
           "episodes_count": dm.to_int(plan.get("expected")),
           "dest": dest, "history_base_pk": dm.history_max_pk(),
           "items": [], "status": "prepared", "paused": False,
           "sites": plan.get("used_sites") or [], "origin": "gui"}
    for key in sorted(eps.keys()):
        ep = eps[key]
        if not ep.get("primary"):
            continue
        srcs = [ep["primary"]] + list(ep.get("backups") or [])
        job["items"].append({
            "key": key, "label": ("Episode %02d" % key) if is_tv else "Feature",
            "file_title": titles.get(key) or dm.safe_name(meta["title"]),
            "status": "pending", "source_idx": 0,
            "sources": [{"url": s["url"], "info": s.get("info") or {}, "play_page": s.get("play_page")} for s in srcs],
            "site": ep.get("site"), "page_url": ep.get("page_url"),
            "tries": 0, "current": None, "submitted_at": None,
            "grace": dm.to_int(cfg.get("fail_grace_seconds"), 45),
        })
    _reorder_sources(job)
    dm.save_job(job)
    return job, None, {}


def start_job(job_id):
    with LOCK:
        job = dm.load_job(job_id)
        if not job:
            return None, "Job not found."
        pending = [it for it in job["items"] if it["status"] == "pending"]
        if not pending:
            return job, "Nothing left to submit."
        if not safe_ensure_downie():
            return job, "Downie 4 is not responding. Check its window and try again."
        job["history_base_pk"] = dm.history_max_pk()
        now = time.time()
        names = dest_listing(job.get("dest") or "") or []
        for it in pending:
            ft = it["file_title"]
            existing = next((n for n in names if n.startswith(ft) and n.lower().endswith(dm.EXTS)
                             and os.path.getsize(os.path.join(job["dest"], n)) > 0), None)
            if existing:
                it["status"] = "done"
                it["already"] = True
                it["note"] = "Already on disk"
                it["file"] = os.path.join(job["dest"], existing)
                it["file_size"] = os.path.getsize(it["file"])
                it["done_at"] = now
                continue
            s0 = it["sources"][dm.to_int(it.get("source_idx"), 0)]
            ok = dm.downie_submit(s0["url"], job["dest"], ft)
            it["current"] = s0
            it["status"] = "submitted" if ok else "failed"
            it["submitted_at"] = now
            it["slot_free_at"] = None
            if not ok:
                it["error"] = "Could not reach Downie 4"
        still = [it for it in job["items"] if it["status"] not in ("done", "failed")]
        job["status"] = "watching" if still else "done"
        if not still:
            job["finished_at"] = now
        job["paused"] = False
        dm.save_job(job)
        return job, None


def switch_source(job_id, key, idx):
    with LOCK:
        job = dm.load_job(job_id)
        if not job:
            return None, "Job not found."
        it = next((x for x in job["items"] if dm.to_int(x.get("key")) == dm.to_int(key)), None)
        if not it:
            return job, "Item not found."
        srcs = it.get("sources") or []
        if idx < 0 or idx >= len(srcs):
            return job, "Source index out of range."
        if it.get("status") == "done":
            return job, "This item is already downloaded."
        if it.get("sniff"):
            return job, "Sniffed jobs cannot switch sources."
        if not safe_ensure_downie():
            return job, "Downie 4 is not responding."
        had_part = dm.has_part(job["dest"], it["file_title"])
        s = srcs[idx]
        it["source_idx"] = idx
        it["current"] = s
        it["status"] = "submitted"
        it["submitted_at"] = time.time()
        it["slot_free_at"] = None
        it["tries"] = dm.to_int(it.get("tries"), 0) + 1
        it["grace"] = min(120, dm.to_int(it.get("grace"), 45) + 15)
        it.pop("error", None)
        job["paused"] = False
        if job.get("status") in ("failed", "prepared", "stopped", "done", "partial"):
            job["status"] = "watching"
        dm.save_job(job)
        ok = dm.downie_submit(s["url"], job["dest"], it["file_title"])
        dm.log("GUI manual switch [%s] -> #%d %s" % (it["file_title"], idx, s["url"][:100]))
        if not ok:
            return job, "Switch recorded, but calling Downie failed."
        if had_part:
            return job, ("Switched to source #%d and resubmitted. The old source is already writing a "
                         ".downiepart, so remove the old task in Downie to avoid downloading twice." % (idx + 1))
        return job, "Switched to source #%d and resubmitted to Downie 4." % (idx + 1)


def pause_job(job_id, paused):
    with LOCK:
        job = dm.load_job(job_id)
        if not job:
            return None, "Job not found."
        job["paused"] = bool(paused)
        dm.save_job(job)
        return job, None


def stop_job(job_id):
    with LOCK:
        job = dm.load_job(job_id)
        if not job:
            return None, "Job not found."
        for it in job["items"]:
            if it["status"] != "done":
                it["status"] = "failed"
                it["error"] = "Stopped by user"
        job["status"] = "stopped"
        job["paused"] = True
        job["finished_at"] = time.time()
        dm.save_job(job)
        return job, None


def retry_job(job_id):
    with LOCK:
        job = dm.load_job(job_id)
        if not job:
            return None, "Job not found."
        n = 0
        for it in job["items"]:
            if it["status"] == "failed":
                it["status"] = "pending"
                it.pop("error", None)
                it["slot_free_at"] = None
                n += 1
        if n:
            job["status"] = "prepared"
            job["paused"] = False
            dm.save_job(job)
            return job, None
        return job, "Nothing to retry."


def sniff_job(raw, title=None):
    """Hand a page URL straight to Downie 4 (fallback for Cloudflare-protected sites)."""
    with LOCK:
        raw = (raw or "").strip()
        if not raw.startswith("http"):
            return None, "An http(s) page link is required."
        cfg = dm.load_config()
        if not safe_ensure_downie():
            return None, "Downie 4 is not responding. Check its window and try again."
        slug = (title or "").strip() or _slug_from_url(raw)
        dest = dm.choose_base_dest(cfg)
        try:
            os.makedirs(dest, exist_ok=True)
        except Exception as exc:
            return None, "Destination folder is not writable: %s" % exc
        ft = dm.safe_name(slug) or "video"
        host = dm.host_of(raw)
        job = {"id": dm.new_job_id({"original_title": ft}), "created": time.time(), "input": raw,
               "title": slug, "year": "", "is_tv": False, "episodes_count": 0, "dest": dest,
               "history_base_pk": 0, "status": "watching", "paused": False, "origin": "gui",
               "sites": [host], "sniff": True,
               "items": [{"key": 0, "label": "Feature", "file_title": ft, "status": "submitted",
                          "source_idx": 0, "sources": [{"url": raw, "info": {"kind": "sniff", "resolution": "Sniff"}, "play_page": raw}],
                          "site": host, "page_url": raw, "tries": 0,
                          "current": {"url": raw, "info": {"kind": "sniff", "resolution": "Sniff"}, "play_page": raw},
                          "submitted_at": time.time(), "grace": 180, "sniff": True}]}
        dm.save_job(job)
        ok = dm.downie_submit(raw, dest, ft)
        if not ok:
            job["items"][0]["status"] = "failed"
            job["items"][0]["error"] = "Could not reach Downie 4"
            job["status"] = "failed"
            dm.save_job(job)
            return job, "Could not reach Downie 4."
        dm.log("GUI hand to Downie sniff: %s -> %s" % (raw[:100], ft))
        return job, None


def delete_job(job_id, kill_watcher=True):
    """Remove a job record (never deletes downloaded files). Stops a CLI --watch process for it if present."""
    with LOCK:
        job = dm.load_job(job_id)
        if not job:
            return False, "Record not found."
        if kill_watcher:
            try:
                subprocess.run(["/usr/bin/pkill", "-f", "[-]-watch " + job_id], capture_output=True, timeout=5)
            except Exception:
                pass
        try:
            os.remove(dm.job_path(job_id))
        except Exception as exc:
            return False, "Delete failed: %s" % exc
        dm.log("GUI deleted record %s" % job_id)
        return True, None


def clear_jobs(which="finished"):
    n = 0
    for j in dm.list_jobs(300):
        st = j.get("status")
        if which == "finished" and st not in ("done", "partial", "failed", "stopped", "timeout"):
            continue
        ok, _ = delete_job(j.get("id"))
        if ok:
            n += 1
    return n, None


def pick_dest():
    """Fallback folder chooser via AppleScript (the app normally uses a native NSOpenPanel bridge)."""
    script = ('set p to choose folder with prompt "Choose where Cevtuo F4D saves downloads"\n'
              'return POSIX path of p')
    try:
        r = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            return None
        path = (r.stdout or "").strip().rstrip("/")
        return path or None
    except Exception as exc:
        log("pick_dest failed: %s" % exc)
        return None


def reveal_file(job_id, key):
    job = dm.load_job(job_id) if job_id else None
    if not job:
        return False, "Job not found."
    it = next((x for x in job.get("items", []) if dm.to_int(x.get("key")) == dm.to_int(key)), None)
    if not it:
        return False, "Item not found."
    f = it.get("file") or ""
    if not f or not os.path.exists(f):
        cand = dm.find_output_file(job.get("dest") or "", it.get("file_title") or "")
        if cand:
            f = cand
        else:
            return False, "The downloaded file is no longer on disk."
    try:
        subprocess.Popen(["/usr/bin/open", "-R", f])
        return True, None
    except Exception as exc:
        return False, "Could not open Finder: %s" % exc


def open_dir(job_id):
    job = dm.load_job(job_id) if job_id else None
    d = (job or {}).get("dest") or dm.choose_base_dest(dm.load_config())
    if os.path.isdir(d):
        subprocess.Popen(["/usr/bin/open", d])
        return True
    return False


# ------------------------------------------------------------------ monitor thread
def monitor_tick():
    for job in dm.list_jobs(60):
        if job.get("paused") or job.get("status") not in ("watching", "submitted"):
            continue
        if dest_listing(job.get("dest") or "") is None:
            continue  # no permission to read the folder: do not misjudge downloading items as failed
        changed = sync_file_done(job)
        try:
            changed = dm.sync_job(job) or changed
        except Exception as exc:
            log("sync_job error: %s" % exc)
        changed = sync_file_done(job) or changed
        pending = [it for it in job["items"] if it["status"] not in ("done", "failed", "pending")]
        if not pending:
            done = [it for it in job["items"] if it["status"] == "done"]
            failed = [it for it in job["items"] if it["status"] == "failed"]
            job["status"] = "done" if not failed else ("partial" if done else "failed")
            job["finished_at"] = time.time()
            dm.save_job(job)
            try:
                dm.notify(dm.summarize_job_line(job))
            except Exception:
                pass
            continue
        if changed:
            dm.save_job(job)
        if dm.downie_running():
            DOWN_SINCE["t"] = None
        else:
            if DOWN_SINCE["t"] is None:
                DOWN_SINCE["t"] = time.time()
            elif time.time() - DOWN_SINCE["t"] > 25:
                log("Downie not running -> relaunch and resubmit")
                if safe_ensure_downie():
                    dm.resubmit_pending(job)
                    dm.save_job(job)
                DOWN_SINCE["t"] = None


def monitor_loop():
    while not MON_STOP.wait(3.0):
        try:
            monitor_tick()
        except Exception:
            log("monitor error:\n" + traceback.format_exc())


# ------------------------------------------------------------------ state / settings
def _decorate(job):
    jj = dict(job)
    dest = job.get("dest") or ""
    for it in jj.get("items", []):
        written, est = part_info(dest, it.get("file_title", ""))
        it["part_bytes"] = written
        it["part_total"] = est
        if it.get("status") == "downloading" and est > 0:
            it["part_pct"] = max(0, min(99, int(round(written * 100.0 / est))))
        else:
            it["part_pct"] = None
    return jj


def state_snapshot():
    cfg = dm.load_config()
    jobs = dm.list_jobs(60)
    ACTIVE = ("prepared", "watching", "submitted")
    jobs.sort(key=lambda j: (0 if (j.get("status") in ACTIVE) else 1, -(j.get("created") or 0)))
    out = [_decorate(j) for j in jobs]
    warnings = []
    if not HISTORY_OK:
        warnings.append("Downie's History.db is blocked by macOS for this app; completion is tracked from the files on disk.")
    for j in out:
        if j.get("status") in ("watching", "submitted") and dest_listing(j.get("dest") or "") is None:
            warnings.append("Cannot read the destination folder %s. Allow CEVTUO F4D to access Downloads in System Settings > Privacy & Security > Files and Folders." % j.get("dest"))
            break
    try:
        running = dm.downie_running()
        ver = dm.downie_installed_version()
    except Exception:
        running, ver = False, None
    return {
        "warnings": warnings,
        "jobs": out,
        "settings": {
            "auto_failover": bool(cfg.get("auto_failover", True)),
            "auto_start": bool(cfg.get("auto_start", True)),
            "notify": bool(cfg.get("notify", True)),
            "dest": cfg.get("dest") or "",
            "default_dest": dm.choose_base_dest(cfg),
        },
        "downie": {"running": running, "version": ver},
        "server": {"pid": os.getpid(), "port": PORT},
        "home": os.path.expanduser("~"),
        "now": time.time(),
    }


def update_settings(body):
    with LOCK:
        cfg = dm.load_config()
        for k in ("auto_failover", "auto_start", "notify"):
            if k in body:
                cfg[k] = bool(body[k])
        if "dest" in body:
            d = (body.get("dest") or "").strip()
            if not d:
                cfg.pop("dest", None)
            else:
                d = os.path.abspath(os.path.expanduser(d))
                try:
                    os.makedirs(d, exist_ok=True)
                except Exception as exc:
                    return None, "Could not create that folder: %s" % exc
                if not os.path.isdir(d) or not os.access(d, os.W_OK):
                    return None, "That folder is not writable: %s" % d
                cfg["dest"] = d
        dm.save_config(cfg)
        return cfg, None


# ------------------------------------------------------------------ HTTP
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json; charset=utf-8"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p == "/api/state":
            return self._json(state_snapshot())
        if p == "/api/health":
            return self._json({"ok": True, "pid": os.getpid()})
        if p.startswith("/static/"):
            name = os.path.basename(p[len("/static/"):])
            fp = os.path.join(HERE, name)
            if os.path.isfile(fp):
                ext = os.path.splitext(name)[1].lower()
                return self._send(200, open(fp, "rb").read(), MIME.get(ext, "application/octet-stream"))
        if p in ("/", "/index.html"):
            return self._send(200, open(os.path.join(HERE, "ui.html"), "rb").read(), MIME[".html"])
        return self._json({"error": "not found"}, 404)

    def do_POST(self):
        u = urlparse(self.path)
        p = u.path
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except Exception:
            body = {}
        try:
            if p == "/api/plan":
                raw = (body.get("input") or "").strip()
                if not raw:
                    return self._json({"error": "Empty input."}, 400)
                if not PLAN_LOCK.acquire(blocking=False):
                    return self._json({"error": "Another job is still being resolved. Please wait for it to finish."}, 200)
                try:
                    try:
                        job, err, extra = plan_job(raw)
                    except Exception as exc:
                        log("plan error:\n" + traceback.format_exc())
                        return self._json({"error": _friendly_error(exc)}, 200)
                finally:
                    PLAN_LOCK.release()
                if err:
                    out = {"error": err}
                    out.update(extra or {})
                    return self._json(out, 200)
                cfg = dm.load_config()
                if cfg.get("auto_start", True):
                    job, serr = start_job(job["id"])
                    return self._json({"job": job, "notice": serr})
                return self._json({"job": job})
            if p == "/api/sniff":
                job, err = sniff_job(body.get("url") or body.get("input"), body.get("title"))
                if job is None:
                    return self._json({"error": err, "notice": err})
                return self._json({"job": job, "notice": err})
            if p == "/api/job/start":
                job, err = start_job(body.get("id"))
                return self._json({"job": job, "notice": err})
            if p == "/api/job/switch":
                job, err = switch_source(body.get("id"), body.get("key", 0), int(body.get("idx", 0)))
                return self._json({"job": job, "notice": err})
            if p == "/api/job/pause":
                job, err = pause_job(body.get("id"), body.get("paused", True))
                return self._json({"job": job, "notice": err})
            if p == "/api/job/stop":
                job, err = stop_job(body.get("id"))
                return self._json({"job": job, "notice": err})
            if p == "/api/job/retry":
                job, err = retry_job(body.get("id"))
                return self._json({"job": job, "notice": err})
            if p == "/api/job/delete":
                ok, err = delete_job(body.get("id"))
                return self._json({"ok": ok, "notice": err})
            if p == "/api/jobs/clear":
                n, err = clear_jobs(body.get("which") or "finished")
                return self._json({"removed": n, "notice": err})
            if p == "/api/pick-dest":
                return self._json({"path": pick_dest()})
            if p == "/api/job/open":
                return self._json({"ok": open_dir(body.get("id"))})
            if p == "/api/job/reveal":
                ok, err = reveal_file(body.get("id"), body.get("key", 0))
                return self._json({"ok": ok, "notice": err})
            if p == "/api/settings":
                cfg, err = update_settings(body)
                if cfg is None:
                    return self._json({"error": err}, 200)
                return self._json({"settings": cfg, "error": err})
        except Exception:
            log("API error %s:\n%s" % (p, traceback.format_exc()))
            return self._json({"error": "Internal server error (see ~/.downie-movie/log.txt)."}, 500)
        return self._json({"error": "not found"}, 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    global PORT
    args = sys.argv[1:]
    if "--port" in args:
        PORT = int(args[args.index("--port") + 1])
    srv = None
    for _ in range(12):
        try:
            srv = Server(("127.0.0.1", PORT), Handler)
            break
        except OSError:
            time.sleep(0.5)
    if srv is None:
        print("port in use", PORT)
        return 0
    threading.Thread(target=monitor_loop, daemon=True).start()
    log("gui server started 127.0.0.1:%d" % PORT)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        MON_STOP.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
