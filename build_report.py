#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 ~/.downie-movie/report.html：本机检查页（下载实测 / 状态 / 自检 / 分发链接）。
用法：/usr/bin/python3 ~/Documents/cevtuo-f4d/build_report.py
"""
import datetime
import glob
import html
import json
import os
import subprocess
import time

HOME = os.path.expanduser("~")
DATA = os.path.join(HOME, ".downie-movie")
SCRIPT = os.path.join(HOME, "Library/Scripts/downie-movie.py")
ZIP = os.path.join(HOME, "Documents/cevtuo-f4d/site/dist/cevtuo-f4d-1.0.zip")
OUT = os.path.join(DATA, "report.html")
TEST_DIR = "/tmp/downie-test"


def e(s):
    return html.escape(str(s), quote=True)


def run(args):
    try:
        r = subprocess.run([SCRIPT] + args, capture_output=True, text=True, timeout=90)
        return (r.stdout + r.stderr).strip()
    except Exception as ex:  # noqa
        return "运行失败：%s" % ex


def read_jobs():
    jobs = []
    for f in sorted(glob.glob(os.path.join(DATA, "jobs", "*.json")), reverse=True):
        try:
            jobs.append(json.load(open(f, encoding="utf-8")))
        except Exception:
            pass
    return jobs


def fmt_ts(ts):
    if not ts:
        return "—"
    return datetime.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M:%S")


def main():
    jobs = read_jobs()
    status = run(["--status"])
    doctor = run(["--doctor"])
    log_lines = []
    lf = os.path.join(DATA, "log.txt")
    if os.path.exists(lf):
        log_lines = open(lf, encoding="utf-8", errors="replace").read().splitlines()[-22:]

    # Tuna
    try:
        tuna_pid = subprocess.run(["pgrep", "-f", "/Applications/Tuna.app/Contents/MacOS/Tuna"],
                                  capture_output=True, text=True).stdout.strip().splitlines()
        tuna_line = "运行中（pid %s）" % " / ".join(tuna_pid) if tuna_pid else "未运行"
    except Exception:
        tuna_line = "未知"

    files_html = ""
    if os.path.isdir(TEST_DIR):
        for name in sorted(os.listdir(TEST_DIR)):
            fp = os.path.join(TEST_DIR, name)
            if os.path.isfile(fp):
                sz = os.path.getsize(fp)
                mt = datetime.datetime.fromtimestamp(os.path.getmtime(fp)).strftime("%Y-%m-%d %H:%M:%S")
                files_html += "<tr><td><code>%s</code></td><td class=\"num\">%s</td><td>%s</td></tr>" % (
                    e(fp), f"{sz:,}", e(mt))
    if not files_html:
        files_html = "<tr><td colspan=\"3\">/tmp/downie-test 里没有文件</td></tr>"

    job_html = ""
    for j in jobs:
        for it in j.get("items", []):
            src_rows = ""
            for i, s in enumerate(it.get("sources", [])):
                info = s.get("info") or {}
                tag = "主源" if i == 0 else "备源"
                if i == it.get("source_idx", 0) and it.get("status") == "done":
                    tag = "已使用"
                src_rows += "<tr><td>%s</td><td><code>%s</code></td><td>%s</td><td class=\"num\">%s</td><td class=\"num\">%s</td></tr>" % (
                    e(tag), e(s.get("url", "")), e(info.get("resolution", "")),
                    f"{info.get('segments', 0):,}", f"{info.get('bandwidth', 0):,}")
            job_html += """
      <article class="card">
        <h3>%s (%s) · %s · job %s</h3>
        <dl>
          <div><dt>输入</dt><dd><code>%s</code></dd></div>
          <div><dt>状态</dt><dd><b>%s</b>（%s）</dd></div>
          <div><dt>提交 / 完成</dt><dd>%s → %s（约 %.1f 分钟）</dd></div>
          <div><dt>保存目录</dt><dd><code>%s</code></dd></div>
          <div><dt>落盘文件</dt><dd><code>%s</code></dd></div>
          <div><dt>大小</dt><dd>%s 字节（%.1f MB）</dd></div>
        </dl>
        <table><thead><tr><th>线路</th><th>m3u8</th><th>分辨率</th><th>分片</th><th>码率 bps</th></tr></thead><tbody>%s</tbody></table>
      </article>""" % (
                e(j.get("title", "")), e(j.get("year", "")),
                "电视剧" if j.get("is_tv") else "电影",
                e(j.get("id", "")), e(j.get("input", "")),
                e(it.get("status", "")), e(j.get("status", "")),
                fmt_ts(it.get("submitted_at")), fmt_ts(it.get("done_at")),
                ((it.get("done_at") or 0) - (it.get("submitted_at") or 0)) / 60.0 if it.get("done_at") else 0,
                e(j.get("dest", "")), e(it.get("file", "")),
                f"{it.get('file_size', 0):,}", (it.get("file_size", 0) or 0) / 1048576.0,
                src_rows)
    if not job_html:
        job_html = "<p>还没有任务记录。</p>"

    zip_info = ""
    if os.path.exists(ZIP):
        import hashlib
        h = hashlib.sha256(open(ZIP, "rb").read()).hexdigest()
        zip_info = "cevtuo-f4d-1.0.zip · %s 字节 · sha256 <code>%s</code>" % (f"{os.path.getsize(ZIP):,}", h)

    now = time.strftime("%Y-%m-%d %H:%M:%S")
    doc = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CEVTUO F4D · 本机检查页</title>
<style>
:root{--b:#050505;--w:#fff;--m:#8f8f8f;--ml:#595959;--mist:#efefef}
*{box-sizing:border-box}body{margin:0;background:var(--w);color:var(--b);font:17px/1.6 "Helvetica Neue",Helvetica,Arial,"PingFang SC",sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:36px 24px 80px}
.hero{background:var(--b);color:var(--w);padding:36px 28px;margin-bottom:36px}
.hero h1{font-family:"Bodoni 72","Didot",Georgia,serif;font-size:clamp(64px,14vw,160px);line-height:.8;margin:0 0 4px;letter-spacing:-.03em}
.hero p{margin:12px 0 0;color:#c4c4c4;font-size:16px}
h2{font-size:28px;margin:56px 0 16px}
h3{font-size:20px;margin:0 0 14px}
a{color:inherit}
.links a{display:block;font-size:22px;font-weight:700;padding:10px 0}
.links a:hover{opacity:.6}
code,pre{font-family:"SFMono-Regular",Menlo,Consolas,monospace}
pre{background:var(--b);color:var(--w);padding:18px 20px;font-size:13px;line-height:1.7;overflow:auto;white-space:pre-wrap;word-break:break-word}
pre.light{background:var(--mist);color:var(--b)}
.card{background:var(--mist);padding:22px 24px;margin:16px 0}
dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:6px 24px;margin:0 0 16px}
dl div{display:flex;gap:10px}dt{color:var(--ml);flex:none}dd{margin:0;word-break:break-all}
table{width:100%%;border-collapse:collapse;font-size:14px;background:var(--w)}
th,td{text-align:left;padding:9px 10px;vertical-align:top;word-break:break-all}
th{background:var(--b);color:var(--w);font-weight:600}
td.num{text-align:right;white-space:nowrap}
.todo{background:var(--b);color:var(--w);padding:22px 24px}
.todo li{margin:6px 0;color:#d0d0d0}
.meta{color:var(--ml);font-size:14px}
</style></head><body><div class="wrap">
<header class="hero">
  <h1>F4D</h1>
  <p>CEVTUO F4D · 本机检查页 · 生成于 %s</p>
</header>

<section class="links">
  <h2>可点开的入口</h2>
  <a href="https://f4d.cevtuo.com/" target="_blank" rel="noopener">→ 分发页 https://f4d.cevtuo.com/</a>
  <a href="https://apps.cevtuogrnd.com/p/f4d.html" target="_blank" rel="noopener">→ apps 项目页 https://apps.cevtuogrnd.com/p/f4d.html</a>
  <a href="https://f4d.cevtuo.com/dist/cevtuo-f4d-1.0.zip">→ 下载 cevtuo-f4d-1.0.zip</a>
  <p class="meta">%s</p>
</section>

<section>
  <h2>本轮该检查什么</h2>
  <div class="todo"><ul>
    <li>分发页 f4d.cevtuo.com 是否正常打开：首屏大字 F4D、黑白分段、现场演示（改片名 / 切电视剧 / 点「沙丘」看歧义提示）。</li>
    <li>下载按钮是否拿到 zip（约 30 KB），解压后 <code>cevtuo-f4d/downie-movie.py</code> 可执行。</li>
    <li>apps 项目页 p/f4d.html 卡片与截图、首页 INDEX 是否出现 CEVTUO F4D。</li>
    <li>在 Tuna 里输入「下载影视」看是否出现（Tuna 进程：%s）。</li>
    <li>《米诺陶》测试文件仍在 /tmp/downie-test（见下）；确认无误后再决定是否删除。</li>
  </ul></div>
</section>

<section>
  <h2>Downie 测试产物</h2>
  <table><thead><tr><th>文件</th><th>字节</th><th>修改时间</th></tr></thead><tbody>%s</tbody></table>
</section>

<section>
  <h2>任务记录（--jobs 数据源）</h2>
  %s
</section>

<section>
  <h2>此刻 --status</h2>
  <pre>%s</pre>
</section>

<section>
  <h2>此刻 --doctor</h2>
  <pre class="light">%s</pre>
</section>

<section>
  <h2>日志尾部（~/.downie-movie/log.txt）</h2>
  <pre>%s</pre>
</section>
</div></body></html>""" % (
        e(now), e(zip_info), e(tuna_line), files_html, job_html,
        e(status), e(doctor), e("\n".join(log_lines)))
    os.makedirs(DATA, exist_ok=True)
    open(OUT, "w", encoding="utf-8").write(doc)
    print("written", OUT, len(doc))


if __name__ == "__main__":
    main()
