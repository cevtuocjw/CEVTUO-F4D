#!/usr/bin/python3
# -*- coding: utf-8 -*-
# @tuna.name 下载影视
# @tuna.subtitle 豆瓣/片名/链接 → 搜索在线源 → Downie 4 下载（剧集整季）
# @tuna.icon symbol:arrow.down.circle
# @tuna.mode inline
# @tuna.input arguments
# @tuna.output text
#
# Tuna 里的用法（输入在前、脚本在后）：
#   1. 按 . 进入 Text Mode，输入豆瓣链接 / 片名 / 任意链接
#   2. 按 Tab 到动作栏，选「Send to Script」
#   3. 按 Tab 到目标栏，选「下载影视」，回车
# 或者：先复制链接或片名，再对「下载影视」直接回车（脚本会读剪贴板）。
#
# 输入可以是：
#   https://movie.douban.com/subject/37291549/   豆瓣条目链接
#   https://www.nunuyy.../dianying/xxx.html      在线播放页链接（直接下这个站）
#   https://www.imdb.com/title/tt.../            其他信息页链接（取标题再查豆瓣）
#   米诺陶 2026                                   片名 + 年份
#   id:37291549                                  直接指定豆瓣条目
#
# 流程：
#   豆瓣定片名/年份/是否剧集 → 国外搜索引擎(Brave/Google/DuckDuckGo，不用百度)找候选页
#   → Python 把候选页里的 m3u8 真解析出来并逐个校验可播 → 才交给 Downie 4 下载
#   → 后台监视 Downie 的 History.db / 队列：失败自动换备选源，完成弹系统通知
#
# 命令行：
#   ./downie-movie.py 米诺陶 2026
#   ./downie-movie.py --dry-run 甜豌豆 第二季     只找源+校验，不下载（看会下什么）
#   ./downie-movie.py --status                   查看最近任务进度
#   ./downie-movie.py --doctor                   自检
#   ./downie-movie.py --set-dest ~/Movies        改下载目录（默认 ~/Downloads）

import base64
import concurrent.futures as cf
import hashlib
import html as html_lib
import json
import os
import plistlib
import re
import select
import sqlite3
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

HOME = os.path.expanduser("~")
DATA_DIR = os.path.join(HOME, ".downie-movie")
JOBS_DIR = os.path.join(DATA_DIR, "jobs")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
STATE_FILE = os.path.join(DATA_DIR, "state.json")
LOG_FILE = os.path.join(DATA_DIR, "log.txt")
REPORT_HTML = os.path.join(DATA_DIR, "report.html")

SELF = "~/Library/Scripts/downie-movie.py"
PY = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable

DOWNIE_APP = "Downie 4"
DOWNIE_PROC_PATTERN = "Downie 4.app/Contents/MacOS/Downie 4"
DOWNIE_DOMAIN = "com.charliemonroe.Downie-4"
HISTORY_DB = os.path.join(
    HOME, "Library/Containers/com.charliemonroe.Downie-4/Data/Library/Application Support",
    "com.charliemonroe.Downie-4/History.db")
QUEUE_KEYS = (
    "XUDownloadsController.Queue.com.charliemonroe.Downie.preparation",
    "XUDownloadsController.Queue.com.charliemonroe.Downie.login",
    "XUDownloadsController.Queue.com.charliemonroe.Downie.processing",
)
DEFAULT_BASE_DEST = "/Volumes/WD_BLACK/newmovie"
FALLBACK_DEST = os.path.join(HOME, "Downloads")

UA_DESKTOP = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
UA_MOBILE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

# 优先站点（历史上在这几个站用 Downie 成功率高；只是加分，最终都要过 m3u8 校验）
PREFERRED_SITES = [
    ("nnyy.in", 30), ("nunuyy", 30), ("dandanzan", 25), ("cupfox", 25),
    ("olevod.com", 24), ("ouletv", 24), ("ikanbot", 22), ("ddys", 20),
    ("91mjw", 20), ("correodellago.com", 18), ("bkk-k.com", 14), ("ivod.net", 12),
    ("9ikys.com", 8),
]
NOISE_HOSTS = (
    "bilibili.com", "youtube.com", "youtu.be", "zhihu.com", "weibo.com",
    "baike.baidu.com", "baidu.com", "wikipedia.org", "douban.com", "imdb.com",
    "themoviedb.org", "tmdb.org", "facebook.com", "reddit.com", "instagram.com",
    "tiktok.com", "twitter.com", "x.com", "google.com", "apple.com",
    "playmark.tv", "flex.movie", "whattowatch.fyi", "moviewiser.com", "every.film",
)

DEFAULT_CONFIG = {
    "engines": ["google", "brave", "duckduckgo", "bing"],
    "dest": "",                         # "" = 自动（WD_BLACK 挂了就用 ~/Downloads）
    "watch_timeout_minutes": 240,
    "resolve_workers": 5,
    "max_candidates": 10,
    "resolve_budget_seconds": 150,
    "backup_sources": 2,
    "fail_grace_seconds": 45,
    "downie_concurrency": 3,
    "search_cache_hours": 12,
    "notify": True,
}

USAGE = """下载影视 — 豆瓣/片名/链接 → 找在线源 → Downie 4 下载（电视剧整季）

Tuna 里怎么用（输入在前、脚本在后）：
  1. 按 . 进入 Text Mode，输入片名 / 豆瓣链接 / 播放页链接
  2. Tab 到动作栏选「Send to Script」
  3. Tab 到目标栏选「下载影视」，回车
  或者：先复制链接或片名，再对「下载影视」直接回车（脚本会读剪贴板）。

输入可以是：
  https://movie.douban.com/subject/37291549/   豆瓣条目
  https://.../dianying/xxx.html                在线播放页（直接下这个站）
  米诺陶 2026                                  片名 + 年份
  id:37291549                                  豆瓣条目 id

匹配到多部（比如只输入「沙丘」）时会列出候选，带上年份再跑一次。

命令行：
  %s --dry-run 甜豌豆 第二季    只找源 + 校验 m3u8，不下载
  %s --status                   看最近任务进度
  %s --jobs                     列出任务
  %s --doctor                   自检（Downie / 代理 / 搜索 / 豆瓣）
  %s --set-dest <目录>          改下载目录（默认 ~/Downloads）
  %s --dest <目录> 片名         这一次临时换个下载目录
  %s --limit 1 甜豌豆 第二季    只下前 N 集（先看一集/调试用）
  %s --clear-cooldown           清除搜索引擎冷却
  %s --force 片名               同一条源下过也强制重下（Downie 会弹重复确认）
""" % ((SELF,) * 9)


# ============================================================ 基础设施

def log(msg):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write("%s  [%s] %s\n" % (datetime.now().strftime("%m-%d %H:%M:%S"), os.getpid(), msg))
    except Exception:
        pass


def to_int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            cfg.update(data)
    except Exception:
        pass
    return cfg


def save_config(cfg):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(st):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as fh:
            json.dump(st, fh, ensure_ascii=False, indent=1)
    except Exception:
        pass


# ============================================================ 网络

_PROXIES = None


def get_proxies():
    """环境变量 → scutil 系统代理（Tuna 启动的脚本一般没有 env，但有系统代理）。"""
    global _PROXIES
    if _PROXIES is not None:
        return _PROXIES
    p = {}
    for scheme in ("http", "https"):
        v = os.environ.get(scheme.upper() + "_PROXY") or os.environ.get(scheme + "_proxy")
        if v:
            p[scheme] = v
    if not p:
        try:
            out = subprocess.run(["/usr/sbin/scutil", "--proxy"], capture_output=True, text=True,
                                 timeout=5).stdout

            def g(key):
                m = re.search(r"^\s*%s\s*:\s*(.+?)\s*$" % re.escape(key), out, re.M)
                return m.group(1) if m else None

            for scheme, pre in (("http", "HTTP"), ("https", "HTTPS")):
                if g(pre + "Enable") == "1" and g(pre + "Proxy"):
                    p[scheme] = "http://%s:%s" % (g(pre + "Proxy"), g(pre + "Port"))
        except Exception as exc:
            log("scutil 读代理失败: %s" % exc)
    _PROXIES = p
    return p


def decode_bytes(raw, charset=None):
    if not raw:
        return ""
    encs = []
    if charset:
        encs.append(charset)
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:4096], re.I)
    if m:
        encs.append(m.group(1).decode("ascii", "ignore"))
    encs += ["utf-8", "gb18030", "latin-1"]
    for enc in encs:
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


_CURL_META = "\n__DM_META__ "


def curl_fetch(url, referer=None, timeout=15, headers=None, data=None, proxy=None):
    """curl 兜底：有些站的 WAF 专门拦 Python 的 TLS 指纹（urllib 被 reset），curl 能过。"""
    cmd = ["/usr/bin/curl", "-s", "-L", "-m", str(to_int(timeout, 15) or 15), "-A", UA_DESKTOP,
           "-H", "Accept-Language: zh-CN,zh;q=0.9,en;q=0.6",
           "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "-H", "Accept-Encoding: identity",
           "-w", _CURL_META + "%{http_code} %{url_effective}", "--", url]
    if referer:
        cmd[1:1] = ["-e", referer]
    if proxy:
        cmd[1:1] = ["-x", proxy]
    for k, v in (headers or {}).items():
        cmd[1:1] = ["-H", "%s: %s" % (k, v)]
    if data is not None:
        cmd[1:1] = ["--data-binary", "@-"]
    try:
        r = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout + 8)
    except Exception as exc:
        return {"ok": False, "status": 0, "raw": b"", "text": "", "url": url, "headers": {},
                "mode": "curl", "error": str(exc)}
    out = r.stdout
    i = out.rfind(_CURL_META.encode("ascii"))
    if i < 0:
        return {"ok": False, "status": 0, "raw": out, "text": decode_bytes(out, None), "url": url,
                "headers": {}, "mode": "curl", "error": r.stderr.decode("utf-8", "replace")[:200]}
    body = out[:i]
    meta = out[i + len(_CURL_META):].decode("utf-8", "replace").strip().split(" ", 1)
    status = to_int(meta[0] if meta else 0)
    final = meta[1] if len(meta) > 1 else url
    ctype = ""
    return {"ok": 200 <= status < 300, "status": status, "raw": body,
            "text": decode_bytes(body, None), "url": final,
            "headers": {"Content-Type": ctype}, "mode": "curl" + ("-proxy" if proxy else ""),
            "error": "" if status else r.stderr.decode("utf-8", "replace")[:200]}


def http_get(url, referer=None, timeout=15, headers=None, data=None, use_proxy=None):
    """GET/POST。use_proxy: None=自动(先代理后直连) True=只代理 False=只直连。
    urllib 失败（连接被重置等）时自动用 curl 再试一遍。
    返回 dict(ok,status,raw,text,url,headers,mode,error)"""
    hdrs = {
        "User-Agent": UA_DESKTOP,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
        "Accept-Encoding": "identity",
    }
    if referer:
        hdrs["Referer"] = referer
    if headers:
        hdrs.update(headers)
    p = get_proxies()
    if use_proxy is True:
        modes = ["proxy"] if p else ["direct"]
    elif use_proxy is False:
        modes = ["direct"]
    else:
        # 国内站/片源 CDN 直连通常更快；直连不通再走系统代理
        modes = ["direct"] + (["proxy"] if p else [])
    last_err = None
    for idx, mode in enumerate(modes):
        more = idx < len(modes) - 1
        try:
            handler = urllib.request.ProxyHandler(p if mode == "proxy" else {})
            opener = urllib.request.build_opener(handler)
            req = urllib.request.Request(url, data=data, headers=hdrs)
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                status = getattr(resp, "status", 200)
                final = resp.geturl()
                cs = resp.headers.get_content_charset()
                rh = dict(resp.headers)
            return {"ok": 200 <= status < 300, "status": status, "raw": raw,
                    "text": decode_bytes(raw, cs), "url": final, "headers": rh, "mode": mode}
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            except Exception:
                raw = b""
            if more and exc.code in (502, 503, 504):
                last_err = exc
                continue
            return {"ok": False, "status": exc.code, "raw": raw, "text": decode_bytes(raw, None),
                    "url": url, "headers": dict(exc.headers or {}), "mode": mode, "error": str(exc)}
        except Exception as exc:
            last_err = exc
            log("http_get urllib 失败(%s) %s: %s" % (mode, url[:120], exc))
            continue
    # urllib 全挂 → curl 兜底
    for mode in modes:
        c = curl_fetch(url, referer=referer, timeout=timeout, headers=headers, data=data,
                       proxy=(p.get("https") or p.get("http")) if mode == "proxy" else None)
        if c["status"] != 0 or c.get("mode", "").endswith("direct"):
            log("http_get 改用 curl(%s) %s -> %s" % (mode, url[:100], c["status"]))
            return c
        last_err = c.get("error") or last_err
    return {"ok": False, "status": 0, "raw": b"", "text": "", "url": url,
            "headers": {}, "mode": None, "error": str(last_err)}


def host_of(url):
    try:
        return urllib.parse.urlparse(url).netloc.lower()
    except Exception:
        return ""


def clean_text(s):
    return html_lib.unescape(re.sub(r"<[^>]+>", " ", s or "")).strip()


def page_blocked(raw_html, status=None):
    """页面是不是撞上了 Cloudflare 人机校验 / 明显拦截页。"""
    low = (raw_html or "")[:6000].lower()
    if not low:
        return False
    if "just a moment" in low or "cf-chl" in low or "challenge-platform" in low or "cf-browser-verification" in low:
        return True
    if status in (403, 503) and ("cloudflare" in low or "captcha" in low or "attention required" in low):
        return True
    return False


def page_title(raw_html):
    m = re.search(r"<title[^>]*>(.*?)</title>", raw_html or "", re.S | re.I)
    return clean_text(m.group(1))[:200] if m else ""


# ============================================================ 豆瓣

SUGGEST_URL = "https://movie.douban.com/j/subject_suggest"
REXXAR_SEARCH_URL = "https://m.douban.com/rexxar/api/v2/search"
REXXAR_MOVIE_URL = "https://m.douban.com/rexxar/api/v2/movie/%s"

_last_douban = [0.0]


def douban_json(url, referer, mobile=False):
    gap = 1.2 - (time.time() - _last_douban[0])
    if gap > 0:
        time.sleep(gap)
    r = http_get(url, referer=referer, timeout=15, headers={
        "Accept": "application/json, text/plain, */*",
        "User-Agent": UA_MOBILE if mobile else UA_DESKTOP,
    })
    _last_douban[0] = time.time()
    if not r["ok"]:
        log("豆瓣接口失败 %s: %s" % (url[:100], r.get("status")))
        return None
    try:
        return json.loads(r["text"])
    except ValueError:
        log("豆瓣返回不是 JSON: %s" % r["text"][:100])
        return None


def score_candidate(cand, title, year):
    s = 0
    t = cand.get("title") or ""
    o = cand.get("original") or ""
    q = (title or "").strip()
    if q:
        ql, tl, ol = q.lower(), t.lower(), o.lower()
        if t == q:
            s += 100
        elif t.startswith(q) or q.startswith(t):
            s += 55
        elif q in t:
            s += 30
        if o:
            if ol == ql:
                s += 90
            elif ql in ol:
                s += 35
    if year:
        if cand.get("year") == str(year):
            s += 80
        elif cand.get("year"):
            s -= 25
    if cand.get("type") == "movie":
        s += 10
    if cand.get("episode"):
        s -= 40
    return s


def rank_candidates(cands, title, year):
    seen = {}
    for c in cands:
        k = c.get("id")
        if not k:
            continue
        if k not in seen:
            seen[k] = c
        else:
            for f, v in c.items():
                if v and not seen[k].get(f):
                    seen[k][f] = v
    ranked = list(seen.values())
    for c in ranked:
        c["_score"] = score_candidate(c, title, year)
    ranked.sort(key=lambda c: (-c["_score"], c.get("year") or ""))
    return ranked


def search_douban(query):
    out = []
    data = douban_json(SUGGEST_URL + "?" + urllib.parse.urlencode({"q": query}),
                       "https://movie.douban.com/")
    if isinstance(data, list):
        for it in data:
            if not it.get("id"):
                continue
            out.append({"id": str(it["id"]), "title": (it.get("title") or "").strip(),
                        "original": (it.get("sub_title") or "").strip(),
                        "year": str(it.get("year") or "").strip(),
                        "type": it.get("type") or "", "episode": str(it.get("episode") or ""),
                        "source": "suggest"})
    if len(out) < 3:
        data2 = douban_json(REXXAR_SEARCH_URL + "?" + urllib.parse.urlencode(
            {"q": query, "type": "movie", "count": 12, "start": 0}),
            "https://m.douban.com/search/", mobile=True)
        if isinstance(data2, dict):
            for it in ((data2.get("subjects") or {}).get("items") or []):
                tgt = it.get("target") or {}
                if not tgt.get("id"):
                    continue
                out.append({"id": str(tgt["id"]), "title": (tgt.get("title") or "").strip(),
                            "original": "", "year": str(tgt.get("year") or "").strip(),
                            "type": it.get("target_type") or "", "episode": "",
                            "source": "rexxar"})
    return rank_candidates(out, query, None)


def fetch_douban_detail(subject_id):
    data = douban_json(REXXAR_MOVIE_URL % subject_id,
                       "https://m.douban.com/movie/subject/%s/" % subject_id, mobile=True)
    if not isinstance(data, dict) or not data.get("title"):
        return None
    rating = data.get("rating") or {}
    return {
        "douban_id": str(data.get("id") or subject_id),
        "title": data.get("title") or "",
        "original_title": data.get("original_title") or "",
        "year": str(data.get("year") or ""),
        "aka": data.get("aka") or [],
        "is_tv": bool(data.get("is_tv") or data.get("type") == "tv"),
        "episodes_count": to_int(data.get("episodes_count")),
        "episodes_info": data.get("episodes_info") or "",
        "rating": rating.get("value"),
        "intro": (data.get("intro") or "").strip(),
        "url": data.get("url") or ("https://movie.douban.com/subject/%s/" % subject_id),
    }


def resolve_title_meta(title, year=None, rank_title=None):
    """片名 → 豆瓣详情。返回 (meta, err_text)。歧义时不给 meta，给候选列表文本。"""
    rt = rank_title or title
    ranked = rank_candidates(search_douban(rt), rt, year)
    if not ranked:
        return None, "❌ 豆瓣没搜到「%s」" % rt
    top = ranked[0]
    top2 = ranked[1] if len(ranked) > 1 else None
    if year:
        exact = [c for c in ranked if c.get("year") == str(year)]
        if exact:
            top = exact[0]
            top2 = next((c for c in ranked if c is not top), None)
    if top2 and (top["_score"] - top2["_score"] < 15):
        lines = ["「%s」匹配到多部，带上年份再跑一次就能精确命中：" % rt, ""]
        for c in ranked[:6]:
            lines.append("  %s (%s) · %s    → 输入「%s %s」" % (
                c["title"], c.get("year") or "?", c.get("original") or c["title"],
                c["title"], c.get("year") or ""))
        return None, "\n".join(lines)
    meta = fetch_douban_detail(top["id"])
    if meta is None:
        return None, "❌ 豆瓣条目 %s 详情读取失败（可能被限流，等 1 分钟再试）" % top["id"]
    return meta, None


# ============================================================ 搜索引擎

class SearchBlocked(Exception):
    pass


_LAST_ENGINE_CALL = {}


def _engine_gap(engine):
    gap = 2.0 - (time.time() - _LAST_ENGINE_CALL.get(engine, 0))
    if gap > 0:
        time.sleep(min(gap, 2.0))


def _cache_path(query, engine):
    h = hashlib.md5((engine + "|" + query).encode("utf-8")).hexdigest()
    return os.path.join(CACHE_DIR, "search", h + ".json")


def cached_search(query, engine, max_age_h=12):
    p = _cache_path(query, engine)
    try:
        if os.path.exists(p) and (time.time() - os.path.getmtime(p)) < max_age_h * 3600:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return None


def save_search_cache(query, engine, res):
    try:
        p = _cache_path(query, engine)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False)
    except Exception:
        pass


def engine_brave(query):
    url = "https://search.brave.com/search?" + urllib.parse.urlencode({"q": query, "source": "web"})
    r = http_get(url, timeout=18, use_proxy=True)
    if r["status"] == 429:
        raise SearchBlocked("被限流 429")
    if not r["ok"]:
        raise SearchBlocked("HTTP %s" % r["status"])
    s = r["text"]
    out = []
    seen = set()
    for p in s.split('<div class="snippet ')[1:]:
        if 'data-type="web"' not in p[:400]:
            continue
        t = re.search(r'class="title[^"]*"[^>]*title="([^"]*)"', p) or \
            re.search(r'<div class="title[^>]*>([^<]*)</div>', p)
        cite = re.search(r"<cite[^>]*>(.*?)</cite>", p, flags=re.S)
        c = clean_text(cite.group(1) if cite else "")
        if not c.startswith("http"):
            continue
        c = re.sub(r"\s*›\s*", "/", c).replace(" ", "")
        if c in seen:
            continue
        seen.add(c)
        out.append({"title": clean_text(t.group(1) if t else ""), "url": c, "snippet": ""})
    if not out:
        raise SearchBlocked("解析不到结果")
    return out


def engine_duckduckgo(query):
    data = urllib.parse.urlencode({"q": query, "kl": "cn-zh"}).encode("utf-8")
    r = http_get("https://html.duckduckgo.com/html/", timeout=18, use_proxy=True, data=data,
                 headers={"Content-Type": "application/x-www-form-urlencoded",
                          "Origin": "https://html.duckduckgo.com",
                          "Referer": "https://html.duckduckgo.com/"})
    s = r["text"]
    if not r["ok"] or ("result__a" not in s and ("anomaly" in s.lower() or "captcha" in s.lower())):
        raise SearchBlocked("HTTP %s" % r["status"])
    out = []
    seen = set()
    pats = (r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
            r'<a[^>]+href="([^"]+)"[^>]+class="result__a"[^>]*>(.*?)</a>')
    for pat in pats:
        for m in re.finditer(pat, s, re.S):
            h = html_lib.unescape(m.group(1))
            mm = re.search(r"uddg=([^&]+)", h)
            real = urllib.parse.unquote(mm.group(1)) if mm else h
            if not real.startswith("http") or real in seen:
                continue
            seen.add(real)
            out.append({"title": clean_text(m.group(2)), "url": real, "snippet": ""})
        if out:
            break
    if not out:
        raise SearchBlocked("解析不到结果")
    return out


def engine_google(query):
    url = "https://www.google.com/search?" + urllib.parse.urlencode(
        {"q": query, "hl": "zh-CN", "num": 20})
    r = http_get(url, timeout=12, use_proxy=True, headers={"Accept-Language": "zh-CN,zh;q=0.9"})
    s = r["text"]
    low = s.lower()
    if (not r["ok"]) or "enablejs" in low or "unusual traffic" in low or \
            "/sorry/" in r["url"] or "consent.google" in r["url"] or "人机验证" in s:
        raise SearchBlocked("Google 要求人机验证（当前代理出口 IP 被拦）")
    out = []
    seen = set()
    for m in re.finditer(r'href="(?:/url\?q=|/url\?url=)(https?://[^&"]+)', s):
        u = urllib.parse.unquote(m.group(1))
        if "google." in host_of(u) or u in seen:
            continue
        seen.add(u)
        out.append({"title": "", "url": u, "snippet": ""})
    if not out:
        raise SearchBlocked("解析不到结果")
    return out


def engine_bing(query):
    url = "https://www.bing.com/search?" + urllib.parse.urlencode(
        {"q": query, "setlang": "zh-Hans", "count": 20})
    r = http_get(url, timeout=15, use_proxy=True, headers={"Accept-Language": "zh-CN,zh;q=0.9"})
    if not r["ok"]:
        raise SearchBlocked("HTTP %s" % r["status"])
    s = r["text"]
    out = []
    seen = set()
    for it in re.findall(r'<li class="b_algo".*?</li>', s, re.S):
        a = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', it, re.S)
        if not a:
            continue
        u = html_lib.unescape(a.group(1))
        if not u.startswith("http") or "bing.com" in host_of(u) or u in seen:
            continue
        seen.add(u)
        out.append({"title": clean_text(a.group(2)), "url": u, "snippet": ""})
    if not out:
        raise SearchBlocked("解析不到结果")
    return out


ENGINE_FUNCS = {
    "google": engine_google,
    "brave": engine_brave,
    "duckduckgo": engine_duckduckgo,
    "ddg": engine_duckduckgo,
    "bing": engine_bing,
}


def web_search(query, cfg, want=10):
    st = load_state()
    blocked = st.get("blocked") or {}
    engines = cfg.get("engines") or DEFAULT_CONFIG["engines"]
    max_age = float(cfg.get("search_cache_hours", 12) or 12)
    all_res = []
    used = []
    for eng in engines:
        fn = ENGINE_FUNCS.get(eng)
        if not fn:
            continue
        cached = cached_search(query, eng, max_age)
        if cached:
            all_res += cached
            used.append(eng + "(缓存)")
            if len(all_res) >= want:
                break
            continue
        if blocked.get(eng, 0) > time.time():
            continue
        _engine_gap(eng)
        try:
            res = fn(query)
            _LAST_ENGINE_CALL[eng] = time.time()
            save_search_cache(query, eng, res)
            all_res += res
            used.append(eng)
            if len(res) >= want:
                break
        except SearchBlocked as exc:
            _LAST_ENGINE_CALL[eng] = time.time()
            log("搜索引擎 %s 不可用: %s" % (eng, exc))
            st.setdefault("blocked", {})[eng] = time.time() + (1800 if eng == "google" else 1200)
            save_state(st)
            continue
        except Exception as exc:
            log("搜索引擎 %s 异常: %s" % (eng, exc))
            continue
    seen = set()
    out = []
    for x in all_res:
        u = (x.get("url") or "").split("#")[0].rstrip("/")
        if not u or u in seen:
            continue
        seen.add(u)
        out.append(x)
    return out, used


# ============================================================ 候选筛选

def is_noise(url):
    h = host_of(url)
    return any(h == x or h.endswith("." + x) for x in NOISE_HOSTS)


def is_nunuyy(host):
    return ("nnyy" in host) or ("nunuyy" in host)


def score_candidate_site(item, meta):
    url = item["url"]
    if is_noise(url):
        return -1000
    host = host_of(url)
    score = 0
    for pat, bonus in PREFERRED_SITES:
        if pat in host:
            score += bonus
            break
    txt = (item.get("title") or "") + " " + (item.get("snippet") or "")
    flat = re.sub(r"\s+", "", txt).lower()
    title_flat = re.sub(r"\s+", "", meta.get("title") or "").lower()
    if title_flat and title_flat in flat:
        score += 15
    if meta.get("year") and meta["year"] in txt:
        score += 8
    if re.search(r"在线观看|全集|完整版|免费观看|在线播放", txt):
        score += 8
    if meta.get("is_tv") and re.search(r"全集|电视剧|第.{1,4}集|更新至|完结", txt):
        score += 8
    if re.search(r"/vod|voddetail|/dianying/|/dianshiju/|/detail|/play/|/item/|/video/|/b/|/c/", url):
        score += 5
    if re.search(r"预告|trailer|解说|影评|剧情简介|豆瓣|百度百科|新闻", item.get("title") or "", re.I):
        score -= 20
    return score


def nunuyy_search(title):
    q = re.sub(r"\s+", " ", title).strip()
    r = http_get("https://nnyy.in/so?" + urllib.parse.urlencode({"q": q}), timeout=12)
    if not r["ok"]:
        return []
    def n(s):
        return re.sub(r"[\s·:：\-—!！?？《》]", "", s or "").lower()

    out = []
    seen = set()
    for m in re.finditer(r'<a[^>]+href=["\'](/(?:dianying|dianshiju)/\d+\.html)["\'][^>]*>(.*?)</a>',
                         r["text"], re.S):
        u = "https://nnyy.in" + m.group(1)
        tt = clean_text(m.group(2))
        if not tt:
            continue
        # 注意先判断片名再记 seen：同一个链接的缩略图 <a> 在前、标题 <a> 在后
        if n(q) not in n(tt) and n(tt) not in n(q):
            continue
        if u in seen:
            continue
        seen.add(u)
        out.append({"title": "%s - 努努影院" % tt, "url": u, "snippet": "努努影院 在线观看",
                    "from": "nunuyy"})
        if len(out) >= 3:
            break
    return out


def discover_candidates(meta, cfg, say=print):
    is_tv = bool(meta.get("is_tv"))
    t = meta["title"]
    y = meta.get("year") or ""
    queries = []
    if is_tv:
        queries.append(("%s 全集 在线观看" % t).strip())
        queries.append(("%s 在线观看 电视剧" % t).strip())
    else:
        queries.append(("%s %s 在线观看" % (t, y)).strip())
        queries.append(("%s 在线观看" % t).strip())
    orig = (meta.get("original_title") or "").strip()
    if orig and orig.lower() != t.lower():
        queries.append("%s 在线观看" % orig)

    cands = []
    if meta.get("_url_candidate"):
        cands.append({"url": meta["_url_candidate"], "title": t, "snippet": "你给的链接", "score": 1000})
    try:
        for it in nunuyy_search(t):
            cands.append(it)
    except Exception as exc:
        log("nunuyy 搜索失败: %s" % exc)

    seen = set(x["url"] for x in cands)
    results_all = []
    used = []
    for i, q in enumerate(queries):
        try:
            res, engines = web_search(q, cfg)
        except Exception as exc:
            log("web_search 异常: %s" % exc)
            res, engines = [], []
        for e in engines:
            if e not in used:
                used.append(e)
        new = 0
        for it in res:
            u = it["url"].split("#")[0]
            if u in seen:
                continue
            seen.add(u)
            results_all.append(it)
            new += 1
        if i == 0 and new >= 5:
            break
        if len(results_all) >= 18:
            break

    for it in results_all:
        sc = score_candidate_site(it, meta)
        if sc <= -900:
            continue
        it["score"] = sc
        cands.append(it)
    for it in cands:
        if it.get("score") is None:
            it["score"] = score_candidate_site(it, meta)
    cands.sort(key=lambda x: -x["score"])
    out = []
    seen2 = set()
    for it in cands:
        u = it["url"].split("#")[0]
        if u in seen2:
            continue
        seen2.add(u)
        out.append(it)
    out = out[:max(6, to_int(cfg.get("max_candidates"), 10))]
    say("🔎 搜索引擎：%s · 候选 %d 个" % ("、".join(used) or "（没有可用引擎）", len(out)))
    log("候选: %s" % json.dumps([{"s": x["score"], "u": x["url"][:100]} for x in out], ensure_ascii=False))
    return out, used


# ============================================================ 站点解析

CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100, "千": 1000}


def cn_to_int(s):
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total, section, num = 0, 0, 0
    for ch in s:
        if ch in CN_NUM:
            num = CN_NUM[ch]
        elif ch in CN_UNITS:
            u = CN_UNITS[ch]
            if num == 0:
                num = 1
            section += num * u
            num = 0
        else:
            return None
    return total + section + num


EP_NUM_PATTERNS = (
    re.compile(r"第\s*0*(\d{1,4})\s*集"),
    re.compile(r"第\s*([零一二两三四五六七八九十百]+)\s*集"),
    re.compile(r"\bEP?\s*0*(\d{1,4})\b", re.I),
)


def extract_ep_number(text):
    if not text:
        return None
    for i, p in enumerate(EP_NUM_PATTERNS):
        m = p.search(text)
        if not m:
            continue
        g = m.group(1)
        n = cn_to_int(g) if i == 1 else to_int(g)
        if n is not None and n > 0:
            return n
    return None


PLAY_HREF_RE = re.compile(r"""<a\b[^>]*href=["']([^"']+)["'][^>]*>(.*?)</a>""", re.I | re.S)


def parse_episode_links(page_url, raw_html):
    out = []
    for m in PLAY_HREF_RE.finditer(raw_html or ""):
        href = html_lib.unescape(m.group(1)).strip()
        text = clean_text(m.group(2))
        if not href or href.startswith(("javascript:", "#", "mailto:", "tel:")):
            continue
        absu = urllib.parse.urljoin(page_url, href)
        if not absu.startswith("http"):
            continue
        low = absu.lower()
        looks_play = bool(re.search(
            r"/(?:play|vodplay|bkk-kplay|bfplay|xplay|vplay|playlist|player|_gp)/|/play[-_/]|play\.php|/vodplay", low))
        if not looks_play and not re.search(
                r"(立即播放|在线播放|播放|第\s*\d+\s*集|全集|正片|HD|BD|TC|抢先版|蓝光)", text):
            continue
        if re.search(r"(下载|网盘|磁力|迅雷|评论|收藏|报错|求片|专题)", text):
            continue
        n = extract_ep_number(text)
        out.append((n, text, absu))
    return out


def episodes_from_page(page_url, raw_html):
    links = parse_episode_links(page_url, raw_html)
    numbered = [x for x in links if x[0] is not None]
    if numbered:
        eps = {}
        for n, label, u in numbered:
            eps.setdefault(n, {"num": n, "label": "第%02d集" % n, "play_urls": []})
            if u not in eps[n]["play_urls"]:
                eps[n]["play_urls"].append(u)
        arr = [eps[k] for k in sorted(eps)]
        return {"is_multi": len(arr) > 1, "episodes": arr}
    if links:
        urls = []
        for _, _, u in links:
            if u not in urls:
                urls.append(u)
        return {"is_multi": False,
                "episodes": [{"num": None, "label": "正片", "play_urls": urls}]}
    return None


def resolve_nunuyy(page_url, raw_html):
    u = urllib.parse.urlparse(page_url)
    host = "%s://%s" % (u.scheme, u.netloc)
    path = u.path
    vid = None
    m = re.search(r"/(?:[a-z]+)/(\d+)\.html", path)
    if m:
        vid = m.group(1)
    if not vid:
        m = re.search(r"replace\(['\"]\{0\}['\"],\s*['\"](\d+)['\"]\)", raw_html)
        if m:
            vid = m.group(1)
    if not vid:
        m = re.search(r"/(?:play|vodplay)/(\d+)[-_]", path)
        if m:
            vid = m.group(1)
    if not vid:
        return None
    items = re.findall(r'ep_slug="([^"]+)"[^>]*>\s*(?:<a[^>]*>)?\s*([^<]*)', raw_html)
    eps = []
    for slug, label in items:
        label = html_lib.unescape(label).strip()
        n = extract_ep_number(label)
        eps.append({"num": n, "label": label or slug,
                    "play_urls": ["%s/_gp/%s/%s" % (host, vid, slug)]})
    if not eps:
        return None
    numbered = [e for e in eps if e["num"] is not None]
    if len(numbered) >= 2:   # 至少两集编号才当作剧集；单片页里偶尔也有个「第01集」的线路
        numbered.sort(key=lambda e: e["num"])
        ded = []
        for e in numbered:
            if ded and ded[-1]["num"] == e["num"]:
                continue
            ded.append(e)
        return {"is_multi": True, "episodes": ded}
    order = {"4K": 0, "蓝光": 1, "BD": 1, "正片": 2, "HD中字": 3, "HD": 3, "HD高清": 4,
             "TC": 6, "其他": 8}
    eps.sort(key=lambda e: order.get(e["label"], 5))
    return {"is_multi": False,
            "episodes": [{"num": None, "label": eps[0]["label"] or "正片",
                          "play_urls": [e["play_urls"][0] for e in eps]}]}


def extract_json_object(s, start):
    i = s.find("{", start)
    if i < 0 or i - start > 40:
        return None
    depth, in_str, esc = 0, False, False
    for j in range(i, min(len(s), i + 40000)):
        ch = s[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(s[i:j + 1])
                except Exception:
                    return None
    return None


M3U8_RE = re.compile(r"https?://[^\s\"'<>\\]+?\.(?:m3u8|mp4|flv)(?:\?[^\s\"'<>\\]*)?", re.I)


def extract_player_urls(raw_html, page_url, depth=0):
    """从播放页 HTML 提取候选媒体地址（m3u8/mp4），按可信度排序。"""
    s = (raw_html or "").replace("\\/", "/")
    out = []

    def add(u):
        if not u:
            return
        u = u.strip().strip("\"'")
        if u.startswith("//"):
            u = "https:" + u
        if not u.startswith("http"):
            return
        if u not in out:
            out.append(u)

    m = re.search(r"player_aaaa\s*=\s*", s)
    if m:
        obj = extract_json_object(s, m.end())
        if isinstance(obj, dict):
            enc = str(obj.get("encrypt", "0"))
            u = obj.get("url") or ""
            try:
                if enc == "1":
                    u = urllib.parse.unquote(u)
                elif enc == "2":
                    u = urllib.parse.unquote(base64.b64decode(u).decode("utf-8", "ignore"))
            except Exception:
                pass
            if not u.startswith("http") and re.match(r"^(?:%68|%48)", u):
                u = urllib.parse.unquote(u)
            if u.startswith("http"):
                add(u)
    pats = (
        r'var\s+now\s*=\s*["\'](https?://[^"\']+)["\']',
        r'var\s+(?:main|url|video|src)\s*=\s*["\'](https?://[^"\']+\.(?:m3u8|mp4)[^"\']*)["\']',
        r'["\']url["\']\s*:\s*["\'](https?://[^"\']+\.(?:m3u8|mp4)[^"\']*)["\']',
        r'["\'](?:m3u8|hls|hlsUrl|hls_url|m3u8_url|m3u8Url|hls4|play_url|playUrl|video_url|videoUrl|stream_url|streamUrl)["\']\s*:\s*["\'](https?://[^"\']+)["\']',
    )
    for pat in pats:
        for mm in re.finditer(pat, s, re.I):
            add(mm.group(1))
    for mm in M3U8_RE.finditer(s):
        add(mm.group(0))
    for mm in re.finditer(r'(?:<source[^>]+src|data-(?:src|url|video|m3u8))\s*=\s*["\']([^"\']+)["\']', s, re.I):
        u = mm.group(1).strip()
        if ".m3u8" in u.lower() or re.search(r"\.(?:m3u8|mp4|flv)(?:[?#]|$)", u, re.I):
            add(u)
    if not out and depth < 1:
        for mm in list(re.finditer(r'<iframe[^>]+src=["\']([^"\']+)["\']', s, re.I))[:2]:
            src = urllib.parse.urljoin(page_url, html_lib.unescape(mm.group(1)))
            if not src.startswith("http"):
                continue
            rr = http_get(src, referer=page_url, timeout=10)
            if rr["ok"]:
                for u in extract_player_urls(rr["text"], rr["url"], depth + 1):
                    add(u)
    m3 = [u for u in out if ".m3u8" in u.lower()]
    other = [u for u in out if ".m3u8" not in u.lower()]
    return m3 + other


def nunuyy_gp_candidates(gp_url, referer):
    r = http_get(gp_url, referer=referer, timeout=12, headers={
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "application/json, text/javascript, */*; q=0.01",
    })
    if not r["ok"]:
        return []
    try:
        data = json.loads(r["text"])
    except ValueError:
        return []
    out = []
    for v in (data.get("video_plays") or []):
        u = (v.get("play_data") or "").strip()
        if u.startswith("http") and u not in out:
            out.append(u)
    return out


def stream_candidates(play_url, referer=None):
    if "/_gp/" in play_url:
        return nunuyy_gp_candidates(play_url, referer or play_url)
    r = http_get(play_url, referer=referer, timeout=12)
    if not r["ok"]:
        return []
    return extract_player_urls(r["text"], r["url"])


def parse_variants(txt, base):
    lines = [l.strip() for l in (txt or "").splitlines()]
    out = []
    for i, l in enumerate(lines):
        if l.startswith("#EXT-X-STREAM-INF"):
            bw = 0
            res = ""
            m = re.search(r"BANDWIDTH=(\d+)", l)
            if m:
                bw = int(m.group(1))
            m = re.search(r"RESOLUTION=(\d+)x(\d+)", l)
            if m:
                res = "%sx%s" % m.groups()
            nxt = None
            for x in lines[i + 1:]:
                if x and not x.startswith("#"):
                    nxt = x
                    break
            if nxt:
                out.append((bw, res, urllib.parse.urljoin(base, nxt)))
    out.sort(reverse=True)
    return out


def verify_stream(url, referer=None):
    """真去拉 m3u8（主清单→子清单→第一个 ts），确认能播才返回信息。"""
    r = http_get(url, referer=referer, timeout=10,
                 headers={"Accept": "*/*", "Range": "bytes=0-4095"})
    if r["status"] not in (200, 206):
        return None
    txt = r["text"]
    base = r["url"]
    if "#EXTM3U" not in txt[:2048]:
        ctype = (r["headers"].get("Content-Type") or "").lower()
        if (r["raw"][4:12].find(b"ftyp") >= 0) or ctype.startswith("video/"):
            return {"url": url, "kind": "mp4", "resolution": "", "bandwidth": 0, "segments": 0}
        return None
    res = ""
    bw = 0
    if "#EXT-X-STREAM-INF" in txt:
        media = None
        vurl = None
        for bw_, res_, vurl_ in parse_variants(txt, base):
            r2 = http_get(vurl_, referer=referer, timeout=10,
                          headers={"Accept": "*/*", "Range": "bytes=0-8191"})
            if r2["status"] not in (200, 206):
                continue
            t2 = r2["text"]
            if "#EXT-X-STREAM-INF" in t2:
                vv = parse_variants(t2, r2["url"])
                if vv:
                    vurl_ = vv[0][2]
                    r2 = http_get(vurl_, referer=referer, timeout=10,
                                  headers={"Accept": "*/*", "Range": "bytes=0-8191"})
                    t2 = r2["text"]
            if "#EXTM3U" in t2[:2048] and "#EXTINF" in t2:
                media = t2
                vurl = r2["url"]
                res = res_
                bw = bw_
                break
        if media is None:
            return None
    else:
        media = txt
        vurl = base
    seg = None
    for line in media.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            seg = line
            break
    if not seg:
        return None
    seg_url = urllib.parse.urljoin(vurl, seg)
    r3 = http_get(seg_url, referer=referer, timeout=10,
                  headers={"Accept": "*/*", "Range": "bytes=0-1023"})
    if r3["status"] not in (200, 206) or not r3["raw"]:
        return None
    return {"url": url, "kind": "hls", "resolution": res, "bandwidth": bw,
            "segments": media.count("#EXTINF")}


def quality_height(info):
    m = re.match(r"(\d+)x(\d+)", (info or {}).get("resolution") or "")
    return int(m.group(2)) if m else 0


def quality_label(info):
    h = quality_height(info)
    if not h:
        return ""
    for tag, th in (("2160p", 2000), ("1080p", 1000), ("720p", 700), ("480p", 460), ("360p", 320)):
        if h >= th - 1:
            return tag
    return "%dp" % h


def resolve_episode(play_urls, referer, want_backups=1, max_check=7):
    """一个『集』的全部候选播放入口 → 校验过的源列表（按清晰度降序，第一个当主源）。"""
    tried = set()
    verified = []
    for pu in (play_urls or [])[:3]:
        try:
            cands = stream_candidates(pu, referer)
        except Exception as exc:
            log("stream_candidates 异常 %s: %s" % (pu[:100], exc))
            continue
        for m3u in cands[:max_check]:
            if m3u in tried:
                continue
            tried.add(m3u)
            try:
                info = verify_stream(m3u, referer=referer)
            except Exception as exc:
                log("verify 异常 %s: %s" % (m3u[:100], exc))
                info = None
            log("verify %s -> %s" % (m3u[:100], ("OK " + (info.get("resolution") or "?")) if info else "fail"))
            if info:
                verified.append({"url": m3u, "info": info, "play_page": pu})
                if len(verified) >= want_backups + 1:
                    break
        if len(verified) >= want_backups + 1:
            break
    verified.sort(key=lambda x: -quality_height(x["info"]))
    return verified


def plan_candidate(cand, meta):
    """抓候选页 → 解析出集列表（不校验流）。"""
    url = cand["url"]
    r = http_get(url, timeout=14)
    if not r["ok"]:
        log("候选抓取失败 %s -> %s" % (url[:100], r.get("status")))
        return None
    final_url = r["url"]
    raw = r["text"]
    low = raw[:6000].lower()
    if "just a moment" in low or "cf-chl" in low or "attention required" in low or len(raw) < 800:
        log("候选被拦截/页面太短: %s" % final_url[:100])
        return None
    host = host_of(final_url)
    res = None
    if is_nunuyy(host):
        try:
            res = resolve_nunuyy(final_url, raw)
        except Exception as exc:
            log("resolve_nunuyy 异常: %s" % exc)
    if res is None:
        try:
            res = episodes_from_page(final_url, raw)
        except Exception as exc:
            log("episodes_from_page 异常: %s" % exc)
    if res is None:
        cands = extract_player_urls(raw, final_url)
        if cands:
            t = page_title(raw)
            n = extract_ep_number(t)
            res = {"is_multi": False,
                   "episodes": [{"num": n, "label": ("第%02d集" % n) if n else "正片",
                                 "play_urls": [final_url]}]}
    if not res or not res.get("episodes"):
        return None
    return {"site": host, "page_url": final_url, "page_title": page_title(raw),
            "is_multi": bool(res.get("is_multi")), "episodes": res["episodes"]}


def plan_complete(plan, is_tv):
    if not is_tv:
        return bool((plan.get("episodes") or {}).get(0, {}).get("primary"))
    exp = plan.get("expected") or 0
    if exp <= 0:
        return False
    eps = plan.get("episodes") or {}
    return all((eps.get(k) or {}).get("primary") for k in range(1, exp + 1))


def build_source_plan(meta, candidates, cfg, existing=None, say=print):
    is_tv = bool(meta.get("is_tv"))
    expected = to_int(meta.get("episodes_count")) if is_tv else 0
    budget = float(cfg.get("resolve_budget_seconds", 150) or 150)
    workers = max(1, to_int(cfg.get("resolve_workers"), 5) or 5)
    backups = max(0, to_int(cfg.get("backup_sources"), 2))
    t0 = time.time()
    if existing is None:
        existing = {"is_tv": is_tv, "expected": expected, "episodes": {}, "used_sites": [], "tried": []}
    plan = existing
    plan["is_tv"] = is_tv
    plan["expected"] = max(to_int(plan.get("expected")), expected)
    tried = set(plan.get("tried") or [])
    for cand in candidates:
        if plan_complete(plan, is_tv):
            break
        if time.time() - t0 > budget:
            say("⏱ 找源时间到（%.0f 秒），用目前校验通过的源" % budget)
            break
        url = cand["url"]
        if url in tried:
            continue
        tried.add(url)
        try:
            pc = plan_candidate(cand, meta)
        except Exception as exc:
            log("plan_candidate 异常 %s: %s" % (url, exc))
            pc = None
        if not pc:
            continue
        todo = []
        for ep in pc["episodes"]:
            if is_tv:
                key = ep.get("num")
                if not key:
                    continue
            else:
                key = 0
            cur = plan["episodes"].get(key)
            if cur and cur.get("primary"):
                continue
            todo.append((key, ep))
        if not todo:
            continue
        say("  ↳ %s：%d 集可尝试" % (pc["site"], len(todo)))

        def work(item):
            key, ep = item
            return key, ep, resolve_episode(ep["play_urls"], pc["page_url"], backups)

        try:
            with cf.ThreadPoolExecutor(max_workers=workers) as pool:
                futs = [pool.submit(work, it) for it in todo]
                for f in cf.as_completed(futs):
                    try:
                        key, ep, verified = f.result()
                    except Exception as exc:
                        log("resolve 异常: %s" % exc)
                        continue
                    if not verified:
                        continue
                    cur = plan["episodes"].setdefault(key, {
                        "num": key if is_tv else None, "label": ep.get("label"),
                        "primary": None, "backups": []})
                    if cur.get("primary"):
                        continue
                    cur["primary"] = verified[0]
                    cur["backups"] = verified[1:]
                    cur["label"] = ep.get("label") or cur.get("label")
                    cur["site"] = pc["site"]
                    cur["page_url"] = pc["page_url"]
                    cur["cand_url"] = url
        except Exception as exc:
            log("并行解析出错: %s" % exc)
        if pc["site"] not in plan["used_sites"]:
            plan["used_sites"].append(pc["site"])
        if is_tv and not plan.get("expected") and plan["episodes"]:
            plan["expected"] = max(plan["episodes"].keys())
    plan["tried"] = sorted(tried)
    return plan


# ============================================================ 输入 → 元数据

def parse_input(text):
    t = (text or "").strip()
    urls = re.findall(r"https?://[^\s<>\"']+", t)
    if urls:
        u = urls[0].rstrip(".,;)。，")
        m = re.search(r"douban\.com/(?:movie/)?subject/(\d+)", u)
        if m:
            return {"kind": "douban", "id": m.group(1), "raw": t}
        return {"kind": "url", "url": u, "raw": t}
    m = re.match(r"^(?:id:|douban:|豆瓣[:：]?)\s*(\d{5,9})\b", t)
    if m:
        return {"kind": "douban", "id": m.group(1), "raw": t}
    if re.match(r"^\d{6,9}$", t):
        return {"kind": "douban", "id": t, "raw": t}
    year = None
    m = re.search(r"(?:^|[\s(（])((?:19|20)\d{2})(?:\s*[)）]|\s*$)", t)
    if m and len(t) > 4:
        year = m.group(1)
        title = (t[:m.start()] + " " + t[m.end():]).strip(" ()（）")
        if not title.strip():
            title, year = t, None
    else:
        title = t
    title = re.sub(r"\s+", " ", title).strip()
    return {"kind": "title", "title": title, "year": year, "raw": t}


def clean_title_text(t):
    t = (t or "").strip()
    m = re.search(r"《([^》]{1,40})》", t)
    if m:
        base = m.group(1).strip()
    else:
        base = re.split(r"\s*[-–—_|]\s*|\s*_\s*|\s*\|\s*", t)[0].strip()
    base = re.sub(r"[（(]\s*(?:19|20)\d{2}\s*[)）]", "", base).strip()
    base = re.sub(r"(全集|在线观看|高清完整版|完整版|免费观看|免费在线观看|在线播放|高清|电影|电视剧)+$", "", base).strip()
    return base or t


def title_year_from_page(title_text, raw_html):
    year = None
    m = re.search(r"(?:19|20)\d{2}", title_text or "")
    if m:
        year = m.group(0)
    if not year and raw_html:
        m = re.search(r'"(?:datePublished|dateCreated|uploadDate)"\s*:\s*"((?:19|20)\d{2})', raw_html)
        if m:
            year = m.group(1)
    return (title_text or "").strip(), year


def is_streaming_url(url):
    h = host_of(url)
    if any(pat in h for pat, _ in PREFERRED_SITES):
        return True
    return bool(re.search(
        r"/(?:vod|voddetail|vodplay|play|dianying|dianshiju|video|v|detail|details?|item|episode|watch|kan|b|c)/",
        url))


def meta_from_any_url(url, say=print):
    # TMDB 页面默认给的是港台繁体译名，加 language=zh-CN 才给简中片名
    fetch_url = url
    if "themoviedb.org/" in url and "language=" not in url:
        fetch_url = url + ("&" if "?" in url else "?") + "language=zh-CN"
    r = http_get(fetch_url, timeout=15)
    raw = r["text"] if r["ok"] else ""
    t0 = page_title(raw)
    title, year = title_year_from_page(t0, raw)
    # IMDb 网页会拦爬虫（202 验证页）→ 用 IMDb 自己的联想 JSON 接口拿片名/年份
    im = re.search(r"imdb\.com/title/(tt\d+)", url)
    if im and not title:
        try:
            r2 = http_get("https://v3.sg.media-imdb.com/suggestion/x/%s.json" % im.group(1),
                          timeout=10, use_proxy=True)
            if r2["ok"]:
                d = (json.loads(r2["text"]) or {}).get("d") or []
                if d:
                    title = d[0].get("l") or ""
                    year = str(d[0].get("y") or "") or year
        except Exception as exc:
            log("IMDb 联想接口失败: %s" % exc)
    streaming_like = is_streaming_url(url) or bool(raw and (
        "player_aaaa" in raw or "m3u8" in raw or re.search(r"ep_slug=|第\s*\d+\s*集", raw[:60000])))
    base_title = clean_title_text(title) if title else ""
    meta = None
    if base_title:
        try:
            m1, _ = resolve_title_meta(base_title, year)
            if m1 is None and year:
                m1, _ = resolve_title_meta(base_title, None)
            meta = m1
        except Exception as exc:
            log("URL 标题查豆瓣失败: %s" % exc)
    if meta is None:
        if not streaming_like or not base_title:
            return None
        meta = {
            "title": base_title, "original_title": "", "year": year or "",
            "is_tv": bool(re.search(r"第\s*\d+\s*集|全集|电视剧|更新至", raw[:60000])),
            "episodes_count": 0, "douban_id": None, "url": url,
        }
    if streaming_like:
        meta["_url_candidate"] = url
    return meta


def season_of(title):
    m = re.search(r"第\s*([0-9一二两三四五六七八九十]+)\s*季", title or "")
    if m:
        g = m.group(1)
        if g.isdigit():
            return int(g)
        return cn_to_int(g) or 1
    m = re.search(r"Season\s*(\d+)", title or "", re.I)
    if m:
        return int(m.group(1))
    return 1


def safe_name(s, maxlen=110):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", s or "")
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:maxlen].strip()


def build_file_titles(meta, plan, is_tv):
    title = meta["title"]
    year = meta.get("year") or ""
    if is_tv:
        season = season_of(title + " " + (meta.get("original_title") or ""))
        base = re.sub(r"\s*第\s*[0-9一二两三四五六七八九十]+\s*季\s*", " ", title)
        base = re.sub(r"\s*Season\s*\d+\s*", " ", base, flags=re.I).strip() or title
        titles = {}
        for key in plan["episodes"]:
            if key == 0:
                continue
            titles[key] = safe_name("%s S%02dE%02d" % (base, season, key))
        return titles
    ep = (plan["episodes"] or {}).get(0) or {}
    q = quality_label((ep.get("primary") or {}).get("info"))
    t = "%s (%s)" % (title, year) if year else title
    if q:
        t += " " + q
    return {0: safe_name(t)}


def choose_base_dest(cfg):
    if cfg.get("dest"):
        d = os.path.expanduser(cfg["dest"])
    else:
        d = DEFAULT_BASE_DEST
        if not (os.path.isdir(d) and os.access(d, os.W_OK)):
            d = FALLBACK_DEST
    return d


def job_dest_dir(cfg, meta, is_tv, create=True):
    base = choose_base_dest(cfg)
    if is_tv:
        sub = safe_name("%s (%s)" % (meta["title"], meta["year"]) if meta.get("year") else meta["title"])
        d = os.path.join(base, sub)
    else:
        d = base
    if create:
        os.makedirs(d, exist_ok=True)
    return d


# ============================================================ Downie 4 控制

def downie_running():
    try:
        r = subprocess.run(["/usr/bin/pgrep", "-f", DOWNIE_PROC_PATTERN],
                           capture_output=True, text=True, timeout=5)
        return r.returncode == 0 and bool(r.stdout.strip())
    except Exception:
        return False


def downie_version_responsive(timeout=4.0):
    try:
        r = subprocess.run(["/usr/bin/osascript", "-e", 'tell application "Downie 4" to get version'],
                           capture_output=True, text=True, timeout=timeout)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return None


def downie_installed_version():
    try:
        r = subprocess.run(["/usr/bin/defaults", "read", "/Applications/Downie 4.app/Contents/Info.plist",
                            "CFBundleShortVersionString"], capture_output=True, text=True, timeout=5)
        return r.stdout.strip()
    except Exception:
        return ""


def clear_downie_queue():
    for k in QUEUE_KEYS:
        try:
            subprocess.run(["/usr/bin/defaults", "delete", DOWNIE_DOMAIN, k],
                           capture_output=True, timeout=8)
        except Exception:
            pass


def ensure_downie_ready(say=print):
    """保证 Downie 4 在运行且响应。卡死（残留队列导致启动死锁）时清队列重启。"""
    if downie_running():
        if downie_version_responsive(4):
            return True
        say("⚠️ Downie 4 正在运行但无响应，重启它（会清掉卡住的队列）…")
    else:
        subprocess.run(["/usr/bin/open", "-a", DOWNIE_APP], capture_output=True, timeout=15)
        for _ in range(14):
            time.sleep(1.0)
            if downie_running() and downie_version_responsive(3):
                time.sleep(1.5)
                return True
        say("⚠️ Downie 4 启动卡住，清掉残留队列后重试…")
    try:
        subprocess.run(["/usr/bin/pkill", "-9", "-f", DOWNIE_PROC_PATTERN], capture_output=True, timeout=5)
    except Exception:
        pass
    time.sleep(1.0)
    clear_downie_queue()
    subprocess.run(["/usr/bin/open", "-a", DOWNIE_APP], capture_output=True, timeout=15)
    for _ in range(16):
        time.sleep(1.0)
        if downie_running() and downie_version_responsive(3):
            time.sleep(1.5)
            return True
    return False


def history_rows(min_pk=0):
    if not os.path.exists(HISTORY_DB):
        return []
    try:
        uri = "file:%s?mode=ro" % urllib.parse.quote(HISTORY_DB, safe="/")
        con = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            rows = con.execute(
                "SELECT Z_PK, ZTITLE, ZORIGINALWEBSITEURLSTRING, ZDATE FROM ZXUCOMPLETEDDOWNLOAD "
                "WHERE Z_PK > ? ORDER BY Z_PK", (min_pk,)).fetchall()
        finally:
            con.close()
        return rows
    except Exception as exc:
        log("读 History.db 失败: %s" % exc)
        return []


def history_max_pk():
    rows = history_rows(0)
    return max([r[0] for r in rows] or [0])


def queue_urls():
    """Downie 当前排队/下载中的原始 URL 集合（只读那三个 Queue 键，失败的 XUSavedDownloads 不算）。"""
    try:
        r = subprocess.run(["/usr/bin/defaults", "export", DOWNIE_DOMAIN, "-"],
                           capture_output=True, timeout=8)
        data = plistlib.loads(r.stdout)
    except Exception as exc:
        log("读 Downie 队列失败: %s" % exc)
        return set()
    urls = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("XUURL", "XUDownloaderURL") and isinstance(v, str):
                    urls.add(v)
                else:
                    walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    for k in QUEUE_KEYS:
        walk(data.get(k))
    return urls


def downie_submit(media_url, dest, file_title):
    q = lambda s: urllib.parse.quote(s, safe="")
    link = "downie://XUOpenURL?url=%s&destination=%s&postprocessing=mp4&title=%s" % (
        q(media_url), q(dest), q(file_title))
    r = subprocess.run(["/usr/bin/open", "-a", DOWNIE_APP, link],
                       capture_output=True, text=True, timeout=20)
    log("submit [%s] %s (rc=%s %s)" % (file_title, media_url[:100], r.returncode, r.stderr.strip()[:120]))
    return r.returncode == 0


# ============================================================ 任务 & 监视

def new_job_id(meta):
    slug = re.sub(r"[^a-z0-9]+", "-", (meta.get("original_title") or "").lower()).strip("-")[:24]
    if not slug:
        slug = "job"
    return "%s-%s" % (datetime.now().strftime("%Y%m%d-%H%M%S"), slug)


def job_path(job_id):
    return os.path.join(JOBS_DIR, job_id + ".json")


def save_job(job):
    os.makedirs(JOBS_DIR, exist_ok=True)
    tmp = job_path(job["id"]) + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(job, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, job_path(job["id"]))


def load_job(job_id):
    try:
        with open(job_path(job_id), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def list_jobs(limit=10):
    try:
        files = sorted((f for f in os.listdir(JOBS_DIR) if f.endswith(".json")), reverse=True)
    except Exception:
        return []
    out = []
    for f in files[:limit]:
        try:
            with open(os.path.join(JOBS_DIR, f), encoding="utf-8") as fh:
                out.append(json.load(fh))
        except Exception:
            pass
    return out


def latest_job():
    js = list_jobs(1)
    return js[0] if js else None


EXTS = (".mp4", ".mkv", ".mov", ".m4v", ".ts", ".flv", ".webm", ".mp3", ".m4a")


def find_output_file(dest, file_title, since=None):
    try:
        names = os.listdir(dest)
    except Exception:
        return None
    cands = []
    for f in names:
        if not f.startswith(file_title):
            continue
        if not f.lower().endswith(EXTS):
            continue
        p = os.path.join(dest, f)
        try:
            st = os.stat(p)
        except Exception:
            continue
        if st.st_size <= 0:
            continue
        if since and st.st_mtime < since - 600:
            continue
        cands.append((st.st_size, p))
    if not cands:
        # 没有 since 限制时，退而求其次
        if since:
            return None
        for f in names:
            if f.startswith(file_title) and f.lower().endswith(EXTS):
                p = os.path.join(dest, f)
                if os.path.isfile(p):
                    return p
        return None
    cands.sort(reverse=True)
    return cands[0][1]


def has_part(dest, file_title):
    try:
        for f in os.listdir(dest):
            if f.startswith(file_title) and (f.endswith(".downiepart") or f.endswith(".download")
                                             or f.endswith(".part") or f.endswith(".mp4.download")):
                return True
    except Exception:
        pass
    return False


def _norm_url(u):
    return (u or "").rstrip("/")


def _job_concurrency():
    try:
        v = to_int(load_config().get("downie_concurrency"), 3)
        return max(1, v or 3)
    except Exception:
        return 3


def downie_active_parts():
    """Downie 当前真正在写的 .downiepart 路径集合（看 lsof 写句柄，含其它任务的下载）；失败返回 None。"""
    try:
        pids = subprocess.run(["/usr/bin/pgrep", "-f", DOWNIE_PROC_PATTERN],
                              capture_output=True, text=True, timeout=5).stdout.split()
    except Exception:
        return None
    if not pids:
        return set()
    try:
        r = subprocess.run(["/usr/sbin/lsof", "-nP", "-p", pids[0]],
                           capture_output=True, text=True, timeout=8)
    except Exception:
        return None
    out = set()
    for line in r.stdout.splitlines():
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        if "downiepart" in parts[8] and re.search(r"\d+[wu]$", parts[3]):
            m = re.search(r"(/\S.*?\.downiepart)", parts[8])
            out.add(m.group(1) if m else parts[8])
    return out


def count_active_parts(job):
    n = 0
    for it in job.get("items", []):
        if it["status"] in ("done", "failed", "pending"):
            continue
        if has_part(job["dest"], it["file_title"]):
            n += 1
    return n


def sync_job(job, concurrency=None):
    """读 Downie 的实际状态更新 job（完成/下载中/排队/失败换源）。返回是否有变化。

    Downie 默认同时最多下 3 个，多出来的在它内部排队、没有可观察的状态，
    所以用目的目录里的 .downiepart 判断谁在真正下载：
      有 .downiepart              → 下载中
      没 part 且槽位已满(>=K)      → 还在 Downie 内部排队
      没 part 且槽位有空、过了宽限 → 失败（Downie 拒绝/出错）→ 换下一个备选源
    """
    now = time.time()
    changed = False
    rows = history_rows(to_int(job.get("history_base_pk")))
    queued = queue_urls()
    running = downie_running()
    K = max(1, to_int(concurrency, 0) or _job_concurrency())
    ap = downie_active_parts()
    active_parts = len(ap) if ap is not None else count_active_parts(job)
    for it in job.get("items", []):
        if it["status"] in ("done", "failed", "pending"):
            continue
        cur = it.get("current")
        if cur:
            for pk, ztitle, zurl, zdate in rows:
                if ztitle == it["file_title"] and (
                        _norm_url(zurl) == _norm_url(cur["url"])
                        or any(_norm_url(zurl) == _norm_url(s["url"]) for s in it.get("sources", []))):
                    it["status"] = "done"
                    it["done_at"] = now
                    it["slot_free_at"] = None
                    f = find_output_file(job["dest"], it["file_title"], since=it.get("submitted_at"))
                    it["file"] = f
                    it["file_size"] = os.path.getsize(f) if f and os.path.exists(f) else 0
                    it["done_url"] = zurl
                    it["done_pk"] = pk
                    changed = True
                    break
            if it["status"] == "done":
                continue
        if it["status"] == "pending":
            continue
        part = has_part(job["dest"], it["file_title"])
        if part:
            it["slot_free_at"] = None
            if it["status"] != "downloading":
                it["status"] = "downloading"
                changed = True
            continue
        url = cur["url"] if cur else None
        in_queue = bool(url and url in queued)
        if not running:
            continue
        if in_queue:
            it["slot_free_at"] = None
            if it["status"] != "submitted":
                it["status"] = "submitted"
                changed = True
            continue
        if active_parts >= K:
            # 槽位被别的集占着 → 这一集还在 Downie 内部排队
            it["slot_free_at"] = None
            if it["status"] != "queued":
                it["status"] = "queued"
                changed = True
            continue
        if it["status"] == "queued":
            it["status"] = "submitted"
            changed = True
        # 槽位有空：给一个宽限期，到期还没有 part / 历史 → 判定这次尝试失败
        if not it.get("slot_free_at"):
            it["slot_free_at"] = now
            continue
        grace = to_int(it.get("grace"), 45)
        if now - it["slot_free_at"] < grace:
            continue
        # 图形界面里的「自动换源」开关（config.json auto_failover，默认开）；关了就不自动换，留给用户点按钮
        if not load_config().get("auto_failover", True):
            continue
        idx = to_int(it.get("source_idx"), 0) + 1
        it["slot_free_at"] = None
        if idx < len(it.get("sources", [])):
            it["source_idx"] = idx
            nxt = it["sources"][idx]
            ok = downie_submit(nxt["url"], job["dest"], it["file_title"])
            it["current"] = nxt
            it["status"] = "submitted" if ok else "queued"
            it["submitted_at"] = now
            it["tries"] = to_int(it.get("tries"), 0) + 1
            it["grace"] = min(120, grace + 15)
            log("换源 [%s] -> %s" % (it["file_title"], nxt["url"][:100]))
            changed = True
        else:
            it["status"] = "failed"
            it["error"] = "所有候选源都被 Downie 拒绝或下载失败"
            changed = True
    return changed


def resubmit_pending(job):
    queued = queue_urls()
    for it in job.get("items", []):
        if it["status"] in ("done", "failed", "pending"):
            continue
        cur = it.get("current")
        if not cur:
            continue
        if _norm_url(cur["url"]) in set(_norm_url(x) for x in queued):
            continue
        downie_submit(cur["url"], job["dest"], it["file_title"])
        it["submitted_at"] = time.time()
        it["status"] = "submitted"


def applescript_str(s):
    return '"%s"' % str(s).replace("\\", "\\\\").replace('"', '\\"')


def notify(message, title="下载影视"):
    script = "display notification %s with title %s" % (applescript_str(message), applescript_str(title))
    try:
        subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, timeout=10)
    except Exception as exc:
        log("通知失败: %s" % exc)


def summarize_job_line(job):
    items = job.get("items", [])
    done = sum(1 for i in items if i["status"] == "done")
    failed = sum(1 for i in items if i["status"] == "failed")
    total = len(items)
    name = job.get("title") or "任务"
    if job.get("is_tv"):
        if failed:
            return "%s：%d/%d 集完成，%d 集失败" % (name, done, total, failed)
        return "%s：全部 %d 集下载完成" % (name, done)
    if failed:
        return "%s：下载失败" % name
    return "%s：下载完成" % name


def watch_job(job_id):
    cfg = load_config()
    timeout_s = max(60, to_int(cfg.get("watch_timeout_minutes"), 240) * 60)
    started = time.time()
    job = load_job(job_id)
    if not job:
        return 1
    job["status"] = "watching"
    save_job(job)
    down_since = None
    while True:
        job = load_job(job_id) or job
        try:
            changed = sync_job(job)
        except Exception as exc:
            log("sync_job 异常: %s" % exc)
            changed = False
        if changed:
            save_job(job)
        pending = [it for it in job.get("items", []) if it["status"] not in ("done", "failed")]
        if not pending:
            break
        if downie_running():
            down_since = None
        else:
            if down_since is None:
                down_since = time.time()
            elif time.time() - down_since > 25:
                log("Downie 不在运行 → 重新拉起并重提交未完成项")
                if ensure_downie_ready(say=lambda *_: None):
                    resubmit_pending(job)
                    save_job(job)
                down_since = None
        if time.time() - started > timeout_s:
            for it in pending:
                it["status"] = "failed"
                it["error"] = "监视超时（%d 分钟）" % (timeout_s // 60)
            job["status"] = "timeout"
            save_job(job)
            break
        time.sleep(4)
    done = [it for it in job.get("items", []) if it["status"] == "done"]
    failed = [it for it in job.get("items", []) if it["status"] == "failed"]
    job["status"] = "done" if not failed else ("partial" if done else "failed")
    job["finished_at"] = time.time()
    save_job(job)
    line = summarize_job_line(job)
    log("watch 结束: %s" % line)
    if cfg.get("notify", True):
        notify(line)
    return 0


STATUS_ICON = {"pending": "·", "queued": "⏳", "submitted": "…", "downloading": "⬇️", "done": "✅", "failed": "❌"}
STATUS_CN = {"pending": "等待中", "queued": "排队中（Downie 同时最多 3 个）", "submitted": "已提交给 Downie，解析中", "downloading": "下载中"}


def format_status(job, sync=True):
    if sync:
        try:
            if sync_job(job):
                save_job(job)
        except Exception as exc:
            log("status sync 失败: %s" % exc)
    items = job.get("items", [])
    done = sum(1 for i in items if i["status"] == "done")
    kind = "电视剧" if job.get("is_tv") else "电影"
    head = "%s《%s》%s · %s · 保存到 %s" % (
        "📺" if job.get("is_tv") else "🎬", job.get("title"),
        (" (%s)" % job["year"]) if job.get("year") else "", kind, job.get("dest"))
    lines = [head]
    for it in items:
        icon = STATUS_ICON.get(it["status"], "?")
        label = it.get("label") or ("正片" if not job.get("is_tv") else "")
        if it["status"] == "done":
            f = it.get("file") or ""
            sz = it.get("file_size") or 0
            name = os.path.basename(f) if f else (it["file_title"] + ".mp4")
            note = ("  · " + it["note"]) if it.get("note") else ""
            lines.append("  %s %s  %s%s%s" % (icon, label, name,
                                              ("  (%.0f MB)" % (sz / 1048576.0)) if sz else "", note))
        elif it["status"] == "failed":
            lines.append("  %s %s  失败：%s" % (icon, label, it.get("error") or "所有源都不可用"))
        else:
            lines.append("  %s %s  %s" % (icon, label, STATUS_CN.get(it["status"], it["status"])))
    state = {"done": "全部完成", "partial": "部分完成", "failed": "失败", "watching": "下载中",
             "submitted": "已提交", "prepared": "已准备", "timeout": "超时"}.get(job.get("status"), job.get("status"))
    lines.append("状态：%s（%d/%d）" % (state, done, len(items)))
    return "\n".join(lines)


# ============================================================ 主流程

def cmd_download(raw, flags, cfg):
    say = print
    parsed = parse_input(raw)
    meta = None
    if parsed["kind"] == "douban":
        meta = fetch_douban_detail(parsed["id"])
        if meta is None:
            say("❌ 豆瓣条目 %s 读取失败（可能被限流，等 1 分钟再试）" % parsed["id"])
            return 1
    elif parsed["kind"] == "title":
        meta, err = resolve_title_meta(parsed["title"], parsed["year"])
        if meta is None:
            say(err or "❌ 没有匹配到豆瓣条目")
            return 1
    else:
        meta = meta_from_any_url(parsed["url"], say=say)
        if meta is None:
            say("❌ 这个链接识别不了标题，也没法直接当播放页用。\n可以改输入片名+年份（如：米诺陶 2026）或豆瓣链接。")
            return 1
    is_tv = bool(meta.get("is_tv"))
    say("🎬 下载影视 — %s" % (("《%s》" % meta["title"]) + ((" (%s)" % meta["year"]) if meta.get("year") else "")))
    say("   %s%s" % ("📺 电视剧" + (" · %d 集" % meta["episodes_count"] if meta.get("episodes_count") else "") if is_tv else "🎞 电影",
                   (" · 豆瓣 %s" % meta["douban_id"]) if meta.get("douban_id") else ""))

    plan = None
    if meta.get("_url_candidate"):
        say("🔗 先试你给的链接…")
        plan = build_source_plan(meta, [{"url": meta["_url_candidate"], "title": meta["title"]}], cfg, say=say)
    if plan is None or not plan_complete(plan, is_tv):
        say("🔎 搜索在线片源（不用百度）…")
        cands, _used = discover_candidates(meta, cfg, say=say)
        plan = build_source_plan(meta, cands, cfg, existing=plan, say=say)

    eps = plan.get("episodes") or {}
    have = sorted(k for k, v in eps.items() if v.get("primary"))
    if is_tv:
        exp = to_int(plan.get("expected")) or (max(have) if have else 0)
        if not have:
            say("❌ 没找到任何校验可播的在线源。可以稍后再试，或直接把播放页链接发我。")
            return 1
        say("🎯 片源：%s · %d/%d 集已校验可播" % ("、".join(plan.get("used_sites") or ["?"]), len(have), exp))
        if exp and len(have) < exp:
            miss = [k for k in range(1, exp + 1) if k not in have]
            say("⚠️ 还缺第 %s 集（片源可能尚未更新）" % "、".join(str(m) for m in miss))
    else:
        if not plan_complete(plan, False):
            say("❌ 没找到校验可播的在线源。可以稍后再试，或直接把播放页链接发我。")
            return 1
        p0 = eps[0]["primary"]
        ql = quality_label(p0.get("info"))
        say("🎯 片源：%s · 已校验通过%s" % (eps[0].get("site") or "?", (" · " + ql) if ql else ""))

    titles = build_file_titles(meta, plan, is_tv)
    try:
        dest = job_dest_dir(cfg, meta, is_tv, create=("--dry-run" not in flags))
    except Exception as exc:
        say("❌ 创建下载目录失败：%s" % exc)
        return 1
    job = {
        "id": new_job_id(meta), "created": time.time(), "input": raw,
        "title": meta["title"], "year": meta.get("year") or "", "is_tv": is_tv,
        "episodes_count": to_int(plan.get("expected")),
        "dest": dest, "history_base_pk": history_max_pk(),
        "items": [], "status": "prepared",
        "sites": plan.get("used_sites") or [],
    }
    for key in sorted(eps.keys()):
        ep = eps[key]
        if not ep.get("primary"):
            continue
        srcs = [ep["primary"]] + list(ep.get("backups") or [])
        job["items"].append({
            "key": key,
            "label": ("第%02d集" % key) if is_tv else "正片",
            "file_title": titles.get(key) or safe_name(meta["title"]),
            "status": "pending", "source_idx": 0,
            "sources": [{"url": s["url"], "info": s.get("info") or {}, "play_page": s.get("play_page")}
                        for s in srcs],
            "site": ep.get("site"), "page_url": ep.get("page_url"),
            "tries": 0, "current": None, "submitted_at": None,
            "grace": to_int(cfg.get("fail_grace_seconds"), 45),
        })
    if not job["items"]:
        say("❌ 没有可提交的内容")
        return 1
    lim = to_int(cfg.get("_limit"), 0)
    if lim > 0 and len(job["items"]) > lim:
        job["items"] = job["items"][:lim]
        say("ℹ️ --limit %d：只处理前 %d 个" % (lim, lim))

    if "--dry-run" in flags:
        say("\n🧪 dry-run（只校验，不提交 Downie）：")
        say("   保存目录：%s" % dest)
        for it in job["items"]:
            s0 = it["sources"][0]
            ql = quality_label(s0["info"])
            say("   %s → %s  [%s%s]" % (it["label"], it["file_title"], it["site"] or "?",
                                        (" · " + ql) if ql else ""))
            say("       主源：%s" % s0["url"])
            for b in it["sources"][1:]:
                say("       备源：%s" % b["url"])
        return 0

    # Downie 对「已下载过的同一 URL」会弹模态框问是否重新下载（会卡住整个队列）
    # → 提交前规避：优先用没下过的源；本地已有文件就直接跳过
    if "--force" not in flags:
        hist_urls = set(_norm_url(r[2]) for r in history_rows(0))
        used_urls = set()
        for it in job["items"]:
            srcs = it.get("sources") or []
            pick = None
            for i, s in enumerate(srcs):
                u = _norm_url(s["url"])
                if u not in hist_urls and u not in used_urls:
                    pick = i
                    break
            if pick is None:
                existing = find_output_file(dest, it["file_title"])
                if existing:
                    it["status"] = "done"
                    it["already"] = True
                    it["note"] = "本地已有，跳过"
                    it["file"] = existing
                    it["file_size"] = os.path.getsize(existing)
                    it["done_at"] = time.time()
                    say("ℹ️ %s 已存在，跳过" % it["file_title"])
                    continue
                # 文件不在了但 URL 在历史里：给 URL 加个无害的 query 重新校验
                for i, s in enumerate(srcs):
                    u = s["url"] + ("&" if "?" in s["url"] else "?") + "dm_rerun=%d" % int(time.time())
                    info = None
                    try:
                        info = verify_stream(u, referer=it.get("page_url"))
                    except Exception:
                        info = None
                    if info:
                        srcs[i] = dict(s, url=u, info=info)
                        pick = i
                        break
                if pick is None:
                    it["status"] = "failed"
                    it["error"] = "已在 Downie 历史里但本地没有文件；重下会弹重复提示，已跳过（--force 可强制）"
                    say("⚠️ %s：%s" % (it["file_title"], it["error"]))
                    continue
            if pick > 0:
                it["sources"] = [srcs[pick]] + [s for i, s in enumerate(srcs) if i != pick]
            used_urls.add(_norm_url(it["sources"][0]["url"]))
            it["current"] = it["sources"][0]

    pending_items = [it for it in job["items"] if it["status"] not in ("done", "failed")]
    if pending_items:
        say("🚀 提交给 Downie 4…")
        if not ensure_downie_ready(say=say):
            say("❌ Downie 4 没有响应，无法提交下载。可在 Downie 里看一眼，或重跑。")
            return 1
    job["history_base_pk"] = history_max_pk()
    now = time.time()
    for it in pending_items:
        s0 = it["sources"][0]
        ok = downie_submit(s0["url"], dest, it["file_title"])
        it["current"] = s0
        it["status"] = "submitted" if ok else "failed"
        it["submitted_at"] = now
        if not ok:
            it["error"] = "无法调用 Downie 4"
    if not pending_items:
        job["status"] = "done"
        job["finished_at"] = time.time()
        save_job(job)
        say("✅ 全部 %d 个文件本地已有，无需下载：%s" % (len(job["items"]), dest))
        return 0
    job["status"] = "watching"
    save_job(job)
    try:
        subprocess.Popen([PY, os.path.abspath(__file__), "--watch", job["id"]],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    except Exception as exc:
        log("启动后台监视失败: %s" % exc)
        say("⚠️ 后台监视没启动（%s），请用「下载影视 --status」手动看进度" % exc)

    say("✅ 已提交 Downie 4：%d 个文件 → %s" % (len(pending_items), dest))
    for it in pending_items:
        say("   · %s → %s.mp4%s" % (it["label"], it["file_title"],
                                  ("   [" + it["site"] + "]") if it.get("site") else ""))
    say("⏳ 后台监视中：失败会自动换备选源，全部完成会弹系统通知；看进度用「下载影视 --status」")
    return 0


def cmd_status(job_id, cfg):
    job = load_job(job_id) if job_id else latest_job()
    if not job:
        print("还没有任务记录。先跑一次「下载影视 <片名或链接>」。")
        return 0
    print(format_status(job, sync=True))
    return 0


def cmd_doctor(cfg):
    print("🩺 下载影视 · 自检")
    print("")

    def mark(ok, text):
        print("  %s %s" % ("✅" if ok else "❌", text))

    print("【Downie 4】")
    v = downie_installed_version()
    mark(bool(v), "已安装 Downie 4%s" % ((" " + v) if v else ""))
    running = downie_running()
    resp = downie_version_responsive(3) if running else None
    mark(resp is not None, "进程运行中" if running else "进程未运行（下载时会自动拉起）")
    if running:
        mark(resp is not None, "能响应 AppleScript" + ("（版本 %s）" % resp if resp else "（卡住了，需要重启）"))
    rows = history_rows(0)
    mark(bool(rows), "History.db 可读（%d 条完成记录）" % len(rows))
    print("")

    print("【下载目录】")
    base = choose_base_dest(cfg)
    mark(os.path.isdir(base) and os.access(base, os.W_OK), "保存到：%s" % base)
    try:
        st = os.statvfs(base)
        free_gb = st.f_bavail * st.f_frsize / 1024.0 ** 3
        mark(free_gb > 5, "可用空间 %.0f GB" % free_gb)
    except Exception as exc:
        mark(False, "读空间失败：%s" % exc)
    if not cfg.get("dest") and base == FALLBACK_DEST and not os.path.isdir(DEFAULT_BASE_DEST):
        print("     （%s 当前没挂载，所以用 ~/Downloads；挂了会自动用盘）" % DEFAULT_BASE_DEST)
    print("")

    print("【网络】")
    px = get_proxies()
    mark(bool(px), "系统代理：%s" % (px.get("https") or px.get("http") or "无（直连）"))
    d = http_get(SUGGEST_URL + "?" + urllib.parse.urlencode({"q": "测试"}), referer="https://movie.douban.com/",
                 timeout=10)
    mark(d["ok"], "豆瓣接口%s" % ("" if d["ok"] else " 连不上（%s）" % d.get("status")))
    st = load_state()
    blocked = st.get("blocked") or {}
    now = time.time()
    for eng in cfg.get("engines") or DEFAULT_CONFIG["engines"]:
        if eng not in ENGINE_FUNCS:
            continue
        left = int(blocked.get(eng, 0) - now)
        if left > 0:
            print("  ⏸ %-10s 冷却中（还剩 %d 分钟）" % (eng, (left + 59) // 60))
        else:
            print("  · %-10s 空闲（下一轮检索会用）" % eng)
    mark(any(blocked.get(e, 0) <= now for e in (cfg.get("engines") or DEFAULT_CONFIG["engines"]) if e in ENGINE_FUNCS),
         "至少有一个搜索引擎可用")
    print("")
    print("数据目录：%s" % DATA_DIR)
    print("日志：%s" % LOG_FILE)
    return 0


def clipboard_text():
    try:
        r = subprocess.run(["/usr/bin/pbpaste"], capture_output=True, timeout=5)
        text = r.stdout.decode("utf-8", "replace").strip()
    except Exception as exc:
        log("读剪贴板失败: %s" % exc)
        return None
    if not text or len(text) > 300 or "\n" in text:
        return None
    return text


def _from_tuna():
    """父进程是 Tuna 启动器 → Tuna 里发来的输入直接交给图形程序。"""
    try:
        comm = subprocess.run(["ps", "-o", "comm=", "-p", str(os.getppid())], capture_output=True, text=True, timeout=3).stdout.strip()
        return "tuna" in comm.lower()
    except Exception:
        return False


GUI_APP_CANDIDATES = ["/Applications/CEVTUO F4D.app", os.path.expanduser("~/Applications/CEVTUO F4D.app")]


def launch_gui(raw):
    """打开 CEVTUO F4D.app 并把输入带过去（App 内部再把输入交给后端解析）。"""
    app = next((p for p in GUI_APP_CANDIDATES if os.path.isdir(p)), None)
    if not app:
        return False
    try:
        url = "f4d://add?input=" + urllib.parse.quote(raw, safe="")
        r = subprocess.run(["/usr/bin/open", "-a", app, url], capture_output=True, text=True, timeout=15)
        log("launch_gui rc=%s app=%s raw=%s" % (r.returncode, app, raw[:80]))
        return r.returncode == 0
    except Exception as exc:
        log("launch_gui 失败: %s" % exc)
        return False


def main(argv):
    log("---- 启动 ---- argv=%r" % (argv,))
    cfg = load_config()
    if argv and argv[0] == "--watch":
        if len(argv) < 2:
            return 1
        return watch_job(argv[1])
    if argv and argv[0] in ("--doctor", "-d"):
        return cmd_doctor(cfg)
    if argv and argv[0] == "--status":
        jid = next((a for a in argv[1:] if not a.startswith("--")), None)
        return cmd_status(jid, cfg)
    if argv and argv[0] == "--jobs":
        for j in list_jobs(10):
            print(format_status(j, sync=False))
            print("")
        return 0
    if argv and argv[0] == "--set-dest":
        args = [a for a in argv[1:] if not a.startswith("--")]
        if not args:
            print("用法：%s --set-dest <目录>" % SELF)
            return 0
        cfg["dest"] = os.path.abspath(os.path.expanduser(args[0]))
        os.makedirs(cfg["dest"], exist_ok=True)
        save_config(cfg)
        print("✅ 下载目录已设为：%s" % cfg["dest"])
        return 0
    if argv and argv[0] == "--clear-cooldown":
        st = load_state()
        st["blocked"] = {}
        save_state(st)
        print("已清除搜索引擎冷却状态")
        return 0
    if argv and argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    if argv and argv[0] == "--version":
        print("downie-movie 1.0")
        return 0

    argv = list(argv)
    if "--dest" in argv:
        i = argv.index("--dest")
        if i + 1 < len(argv):
            cfg["dest"] = os.path.abspath(os.path.expanduser(argv[i + 1]))
            del argv[i:i + 2]
    if "--limit" in argv:
        i = argv.index("--limit")
        if i + 1 < len(argv):
            cfg["_limit"] = to_int(argv[i + 1], 0)
            del argv[i:i + 2]
    flags = set(a for a in argv if a.startswith("--"))
    args = [a for a in argv if not a.startswith("--")]
    raw = " ".join(args).strip()
    if not raw and not sys.stdin.isatty():
        try:
            ready, _, _ = select.select([sys.stdin], [], [], 0.4)
            if ready:
                raw = (sys.stdin.read() or "").strip()
        except Exception as exc:
            log("读 stdin 失败: %s" % exc)
    if not raw:
        raw = clipboard_text() or ""
        if raw:
            print("（没有带输入，使用剪贴板内容：%s）\n" % raw)
    if not raw:
        print(USAGE)
        return 0
    if "--gui" in flags and launch_gui(raw):
        print("✅ 已交给 CEVTUO F4D 处理：%s" % raw)
        return 0
    if not flags and _from_tuna() and launch_gui(raw):
        print("✅ 已交给 CEVTUO F4D 处理：%s（窗口里可暂停 / 停止 / 一键切源）" % raw)
        return 0
    return cmd_download(raw, flags, cfg)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:
        err = traceback.format_exc()
        log("未捕获异常:\n" + err)
        sys.stderr.write(err)
        sys.exit(1)
