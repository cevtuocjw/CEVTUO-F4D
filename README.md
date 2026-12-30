# CEVTUO F4D 分发（f4d.cevtuo.com）

- 产品名：**CEVTUO F4D**（Tuna 动作名仍是「下载影视」）· v1.0 · 2026-12-30
- 线上分发页：https://f4d.cevtuo.com/ （纯黑白；方向 name-as-monument，纯黑白重定调色板；系统 Bodoni 72 / Didot + 苹方，无外链字体）
- apps 项目页：https://apps.cevtuogrnd.com/p/f4d.html （仓库 `cevtuocjw/cevtuocjw.github.io` commit `3f1eef4`，Pages built）
- 下载包：https://f4d.cevtuo.com/dist/cevtuo-f4d-1.0.zip （30,753 B；sha256 `f19eaba61e67e8e72ded2bb7778fcc8ab8eb10e419ba47940c1acae0c038f1ca`；内含 `cevtuo-f4d/downie-movie.py`、`README.md`、`VERSION`）

## 源文件与部署

| 东西 | 位置 |
|---|---|
| 站点源 | `~/Documents/cevtuo-f4d/site/`（index.html / style.css / app.js / assets / dist） |
| 打包脚本（手工） | 把 `~/Library/Scripts/downie-movie.py` + README 打进 `site/dist/cevtuo-f4d-1.0.zip` |
| 检查页生成 | `/usr/bin/python3 ~/Documents/cevtuo-f4d/build_report.py` → `~/.downie-movie/report.html`；`http.server 8133` 指向 `~/.downie-movie`（8132 被 CWC 占用） |
| 服务器站点 | `root@120.77.27.128:/opt/f4d-site/`（tar over ssh 上传，清掉 `._*` AppleDouble） |
| 443 Host 路由 | `/opt/cevtuo-site/restart-mirrors.sh` 的 `SITES=` 加了 `f4d.cevtuo.com=/opt/f4d-site`（备份 `restart-mirrors.sh.bak-20261230-f4d`） |
| 证书 | `acme.sh --home /opt/acme-home --server letsencrypt --issue --dns dns_ali -d z.cevtuo.com -d …(11 个旧 SAN) -d f4d.cevtuo.com --force`，`--install-cert -d z.cevtuo.com --ecc`；SAN 已含 f4d |
| DNS | 阿里云 A 记录 `f4d.cevtuo.com → 120.77.27.128`（`/root/dns-add-f4d.py`，RecordId 2138185007016838144） |
| apps 站点源 | `~/Documents/apps-site/`（data/projects.json 加 f4d 条目、`python3 build.py`；assets/logos/f4d.png、assets/shots/f4d-{cover,builder,cases,faq,cta}.jpg） |

## 已知坑

- `acme.sh` 默认 CA 是 ZeroSSL，会报缺 EAB → 必须带 `--server letsencrypt`。
- 服务器 `mkdir` 后 scp 多目录会报 `realpath … No such file` → 用 `tar czf - … | ssh 'tar xzf - -C …'`，再删 `._*`。
- 页面 reveal 用 IntersectionObserver，自动化截图要先设 `scrollBehavior='auto'` 滚一遍才看得到全部区块。
- 预览端口：8132 已被 CWC 占用，检查页用 **8133**。

## 图形程序（2026-12-30 16:35 追加）

- `~/Applications/CEVTUO F4D.app`（源码 `app/main.swift` + `app/build.sh`；WKWebView 外壳，内含 `Contents/Resources/gui/`：server.py、ui.html、logo.svg、downie-movie.py）
- 后端：`gui/server.py` 监听 `127.0.0.1:8147`，HTTP API：
  `GET /api/state` `GET /api/health`；`POST /api/plan {input}` `/api/job/start|pause|stop|retry|switch|open` `/api/settings`
- 进程序列：App 启动 → 起 server.py（从包内 Resources/gui）→ 等 `/api/health` → 加载 UI（可带 `?add=输入`）→ 退出 App 时 `p.terminate()` 杀掉后端；GUI 任务不另起脱离的 `--watch`，由后端 monitor 线程（3s）自己 sync。
- TCC 坑：App 子进程读不到 Downie 的 `History.db`（authorization denied）→ server 自动探测，不可读时 `dm.history_rows = lambda *a: []` 并 `sync_file_done()` 用下载目录里成片文件（mtime ≥ 提交时间、无 .downiepart）判完成；`ensure_downie_ready` 换成 `safe_ensure_downie()`（pgrep + open，不依赖 AppleScript、绝不 pkill）。读不到下载目录时不自动换源（避免误判）。
- 暂停 = 停止追踪与自动换源（Downie 里已开始的文件仍会下完）；停止 = 未完成项标失败（可重试）；切源 = POST switch(idx)，更新 source_idx/current 并重新 downie_submit。
- 自动换源开关：`config.json` 的 `auto_failover`（downie-movie.py sync_job 里读取，默认 True）；`auto_start` / `notify` 也在 config.json。
- Tuna → App：`downie-movie.py` 里 `_from_tuna()`（父进程 comm 含 Tuna）且无 `--` 参数时 `launch_gui(raw)` → `open -a "CEVTUO F4D" "f4d://add?input=<urlencoded>"`；`--gui <输入>` 同样走这条。App Info.plist 注册 URL scheme `f4d`，`application(_:open:)` 收到后 loadUI(input:)。
- 分发：`site/dist/CEVTUO-F4D-1.0.app.zip`（ditto 打包，已上线 f4d.cevtuo.com/dist/）；`cevtuo-f4d-1.0.zip` 已用新版 downie-movie.py 重打（sha256 9c9826b1…）。
- 测试注意：启动/退出 App 要用 `dangerouslyDisableSandbox`；`open -na` 会新建实例，通常用 `open -a` + f4d:// URL 给已打开窗口发输入。

## 第二轮（16:45）：错误处理 + 管理功能 + jable.tv

- 错误处理：后端 `/api/plan` 加并发锁（重复点返回「上一个任务还在解析中」）；异常收成 `_friendly_error()` 人话（超时/断网/权限/其他）；前端 `showError()` 常驻错误条（不再只靠 2 秒 toast），后端失联 2 次显示顶部 `netBar`；所有按钮 fetch 都有 catch；换源时若旧线路已有 `.downiepart` 会提示去 Downie 移除旧任务；`sync_file_done()` 在 History.db 不可读时按成片文件判完成；读不到下载目录时不自动换源。**端口重绑 bug**：server 直接绑定 `Server`（allow_reuse_address），修复重启时 TIME_WAIT 导致 "port in use" 而 App 空窗口的问题。
- 新功能：① 下载保存位置面板（输入框 + 保存 / 选择文件夹（osascript choose folder）/ 恢复默认，写 config.json `dest`，空=默认）；② 已结束任务默认折叠、点标题或「展开」切换；③ 删除单条记录（两段确认，不删文件）+ 清空已完成记录 + 清空全部记录（两段确认）；④ 直接粘贴 m3u8/mp4 地址（`verify_stream` 校验后建任务）；⑤ Cloudflare 站点（jable.tv 等）提示并给「交给 Downie 4 直接嗅探此页面」按钮（`POST /api/sniff`，Downie 嗅探下载，文件系统判完成）。
- `downie-movie.py`：新增 `page_blocked()`；`extract_player_urls()` 增加 hlsUrl/m3u8Url/streamUrl 等 JSON 键与 `<source src>` / `data-src`。
- jable.tv 实测：`curl`/urllib 都撞 Cloudflare 403「Just a moment…」，页面拿不到；已做嗅探兜底与 m3u8 直贴，未实跑 jable 的真实下载。
- 入口：App 内界面 http://127.0.0.1:8147/ ；报告 http://127.0.0.1:8133/report.html 。

## 第三轮（16:47）：界面/排版/功能优化

- 视觉：黑白影院编辑风——42px 黑底宋体类型块（影/剧/嗅）、Bodoni 数字进度（1/1）与进度条、统一按钮层级（实心主操作 / 浅灰次操作 / 下划线安静操作 / 二次确认条）、空状态大字 F4D、toast 下移居中。
- 排版：设置收进顶部「设置」抽屉（保存位置 + 三个行为开关带说明），顶栏只留状态药丸与「保存到 ~/Downloads」；示例 chip（米诺陶 2026 / 甜豌豆 第二季 / 黑客帝国 1999）一键填入；⌘K 聚焦输入框、Esc 取消确认/收起抽屉。
- 功能：已结束任务区「全部展开/全部收起」；完成条目显示「在 Finder 中显示」（`POST /api/job/reveal`）；下载中显示已写大小与速度（自适应 B/KB/MB/GB）；进度条按完成数；状态签名比对，空闲时不重渲染（不闪、不打断输入）；暂停中的任务归入「进行中」；嗅探任务源按钮禁用并提示；家目录路径显示为 `~`。
- 再次打包上传：`CEVTUO-F4D-1.0.app.zip`（131,823 B）。

## 第四轮（16:52）：全量审计 + 全英文黑白重设计 + 下载进度与 Downie 对齐

- **与 Downie 对不上的根因**：Downie 4 的 `.downiepart` 是**目录**，里面是 `<UUID>.mp4`（正在写，实测 1.1–1.3 GB）+ `<UUID>.mp4.plist`（含 `estimatedSize`，实测 1.56 GB）。旧 `part_size()` 对目录 os.path.getsize → 永远 128 B。新 `part_info()` 递归求和 + 读 plist 的 estimatedSize → `part_bytes / part_total / part_pct`，实测 85% 与 Downie 显示一致；UI 显示 `85%`、`Downloading · 85% · 1.25 GB of 1.46 GB · 速度`、两层进度条（任务条 = 各集平均进度，单集条 = 当前集）。
- **审计并修掉**：仅剩已结束任务时没有「清空全部记录」入口 → 已加；嗅探任务完成时若 Downie 用了自己的文件名 → `sync_file_done` 认领最新未占用成片文件；`pick_dest` 改为 Swift 原生 `NSOpenPanel`（WKScriptMessageHandler `pickDir` → `window.__pickDestResult`，保留 /api/pick-dest 兜底）；补回 server.py 漏掉的 `import sys`；`_claimed()` 签名清理；暂停任务归 Active；嗅探源按钮禁用；删除活动任务时弹窗提示 Downie 仍可能继续下。
- **全英文 + 重新设计**：masthead（黑底、logo、Downie 在线灯、SAVE TO、SETTINGS）；衬线大输入行 + DOWNLOAD 按钮 + Try 示例 + ⌘K；编辑排版式任务行（Bodoni 标题、右侧 Bodoni 大数字 85% / Done、2px 进度线、文字型动作 PAUSE/STOP/OPEN FOLDER/DELETE RECORD）；Archive 折叠行 + Expand all / Collapse all / Clear finished；来源 chip（白底黑框 / 选中黑底白字 / MAIN·BACKUP n）；Settings 右侧抽屉（Destination + 三个方形开关 + 原生文件夹选择）；确认用居中 modal；toast；旧记录中文标签/错误在展示层映射英文（正片→Feature、第N集→Episode N、已手动停止→Stopped by user 等）。后端所有 /api 提示与错误均为英文。
- 打包：`CEVTUO-F4D-1.0.app.zip`（135,180 B，sha256 87c128be…）已上传 f4d.cevtuo.com/dist/；脚本 zip 未变。

## 第五轮（17:00）：圆角 App 图标 + 去 Try + 演示视频 + apps 页去「豆瓣」

- **App 图标**：`site/assets/icon-1024.png`（PIL 超采样绘制：黑色圆角方块 + 白色 F4D 场记板标，参照用户给的 M 图标样式）→ AppIcon.icns（`app/build.sh` LOGO 改为 icon-1024.png）、site favicon.png、apps-site `assets/logos/f4d.png`（512）。分发页 favicon 同步。
- **App UI**：删除 Try 示例区与 ⌘K 行（连同 CSS/JS）；输入框 placeholder 改为 `Paste a link or .m3u8 — or type a title and year`，空状态文案去掉 Douban → App 界面不出现 Douban。
- **演示视频**：`site/assets/demo.mp4`（1120×760 H.264 18.6 s 237 KB）+ `demo-poster.jpg`。录制脚本 `/tmp/record_demo.mjs`（CDP 逐帧截图 ~8.3fps + ffmpeg）。真实流程：打开 Settings → 关闭 → 输入本地节流 HLS 地址 `http://127.0.0.1:8199/cevtuo-demo/master.m3u8` → Download → Preparing → Downloading → Done → Archive Details + Reveal in Finder；录制用 `/tmp/f4d-hls/serve.py`（680KB/s 节流）与 ffmpeg 生成的 28s testsrc2 HLS；录完删除 demo 记录/文件并恢复设置（dest 空、auto_start/notify true）。
- **分发页**：index.html 新增 `#demo` 区块（autoplay muted loop controls + poster + 降级链接）、style.css `.demo*`、footer 加「演示视频」；app.zip 重打（175,136 B，含新图标）已上传；实测线上 video readyState 4 / 1120×760 / 18.6 s 播放中。
- **apps.cevtuogrnd.com**：f4d 条目全字段去除「豆瓣 / Douban」（cn/tagline/features/body/note），主下载按钮改 `CEVTUO-F4D-1.0.app.zip`，extra/topLinks 加演示视频与脚本 zip；新 logo + 4 张英文界面实拍（f4d-cover/builder/cases/demo.jpg）；build.py 重建后经 GitHub API 推送 commit `d13d49a`，Pages built；线上核对 p/f4d.html 与首页卡片均无 豆瓣/Douban，logo 与本地一致（23,192 B）。

## 第六轮（17:05）：分发页同时分发 macOS App 与 Tuna 脚本、去掉滚动文件名带

- 移除分发页的 marquee 滚动文件名带（顺带删除 style.css 里 marquee 规则与 movile reduced-motion 引用）。
- 新增 `#download`「两种装法，都在这里」区块：左白卡 macOS App（CEVTUO F4D.app · 175 KB · sha256 18ae2315…，特性列表 + 下载按钮），右深色卡 Tuna 脚本（downie-movie.py · 31 KB · sha256 24ef66d4…，--dry-run/--status/--jobs/--doctor/--set-dest/--limit/--force/--gui 列表 + 下载按钮）；顶部导航左链改「两种装法」#download；首屏底部两个下载入口（主按钮 macOS App、文字链 Tuna 脚本）；安装区拆成 ① App ② 脚本 两段；CTA 大按钮改链 app zip 并更新说明；footer 加「两种装法」；meta description/fact/footer 文案都写明 macOS App + Tuna 脚本。
- 演示视频区块文案注明是 macOS App 录屏（脚本模式同流程在 Tuna / 终端运行）；视频仍为 assets/demo.mp4（18.6s）。
- 顺带修 reveal 稳健性：移动端禁用 data-reveal 隐藏（CSS），JS 加 5 秒兜底全部 is-in，inspect 0 FAIL（2 WARN：size-count / no-real-pictures）。
- index.html 引用加 ?v=20261230e 破缓存；已上传 /opt/f4d-site（index.html / style.css / app.js），线上实测 marquee 不存在、两种装法渲染正常、6 个 download 链接含 app zip 与 script zip。

## 第七轮（17:12）：分发页去具体影片信息 + 删实测台账 + 去「两种装法」话术

- 分发页全部真实影片信息换成「示例 / 占位」：页内与 app.js 不再出现 米诺陶 / 甜豌豆 / 黑客帝国 / 苦涩的圣诞节 / 沙丘、豆瓣 id（37291549/37141950）、1,372,020,893、tt0133093、真实片源域名（modujx17/bfikuncdn/lzv41）与 20264637。builder 默认改 `示例电影 2026`，示例 chip 改为 示例电影 2026 / 示例剧集 第二季 / 示例影片 1999 / 常见片名；showcase 三种形态改为 示例电影 / 示例剧集 / tt0000000；features/how/CLI 示例全部占位化（cdn-1.example / example-player.test / 12345678 / 示例剧集）。
- 删除「实测台账」整节（HTML + style.css .ledger* + app.js 逐项点亮逻辑）。
- 「两种装法」话术移除：顶栏左链改「下载」（point #download）；区块 h2 改「下载 Cevtuo F4D」；正文改「安装。」；CTA 说明改「（见上方「下载 Cevtuo F4D」）」；footer 链接改「下载」；CSS 注释改「下载（macOS App + Tuna 脚本）」。
- 重录演示视频：先把 ~/.downie-movie/jobs/*.json 挪到备份（隐藏我们自己的两部影片），录制 `/tmp/f4d-hls/sample-clip/master.m3u8` 节流测试流（标题 sample-clip），录完删 demo 记录/文件并还原真实 job JSON；新 demo.mp4 19.6 s / 170,219 B，poster 取 18.2 s 展开详情帧（只显示 sample-clip · Done · Reveal in Finder）。
- 已上传 /opt/f4d-site（index.html / style.css / app.js?v=20261230f / assets/demo.mp4 / demo-poster.jpg）；线上核对坏词命中 0、builder 示例与 tab 切换正常、视频 readyState 4 / 19.6 s、无 console 报错；lint 0/0，inspect 0 FAIL 3 WARN（size-count / no-real-pictures / ragged-edges）。
