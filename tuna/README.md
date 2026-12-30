# 下载影视 — Tuna 脚本

`downie-movie.py` — 在 Tuna 里给一个豆瓣链接、播放页链接或片名，自动找在线片源、
**先校验 m3u8 真能播**，再交给 Downie 4 下载；电视剧会把整季每一集都下下来。

## 在 Tuna 里怎么用

Tuna 的命令模型是 `subject → action → target`，**输入放第一栏，脚本放第三栏**。

### 方式一（最省事）：复制 + 直接回车

1. 复制豆瓣链接 / 播放页链接 / 片名（如 `米诺陶 2026`、`甜豌豆 第二季`）
2. Tuna 里输入 `下载影视`，直接回车 —— 脚本会读剪贴板

### 方式二：Text Mode + Send to Script

1. 打开 Tuna，**按 `.` 进入 Text Mode**，输入豆瓣链接 / 片名
2. **按 Tab 到动作栏，选 `Send to Script`**
3. **按 Tab 到目标栏，选 `下载影视`**，回车

> ⚠️ 新加了脚本要**重启 Tuna** 才会出现（Tuna 只在启动时扫 `~/Library/Scripts`）。

### 输入可以是

- `https://movie.douban.com/subject/37291549/` — 豆瓣条目链接（最准）
- `id:37291549` — 直接指定豆瓣条目
- `https://nnyy.in/dianying/20264637.html` — 在线播放页链接（直接下这个站，豆瓣只用来补片名/年份）
- `https://www.imdb.com/title/tt.../` 或 `https://www.themoviedb.org/movie/...` — 只取片名去查豆瓣
- `米诺陶 2026`、`甜豌豆 第二季` — 片名（可带年份消歧）。只输入 `沙丘` 这种会匹配到多部的，
  会列出候选让你带年份重跑（不弹窗，和「记录电影」一个规矩）

## 跑起来之后会发生什么

1. **豆瓣**：片名 → 年份 / 是否剧集 / 集数（电影还是电视剧由豆瓣 `is_tv` 决定）
2. **找源**：直接搜努努影院（`/so?q=`，历史上下载成功率最高的站），同时用
   **DuckDuckGo / Brave / Google**（不用百度）搜「片名 在线观看」，把结果打分排序
3. **解析 + 校验**：Python 把候选页里的播放地址真解出来（努努 `/_gp/` 接口、
   `player_aaaa` JSON、`var now=` 等常见苹果 CMS 写法、iframe、页面字面量 m3u8），
   然后**逐个真拉一遍**：主清单 → 子清单 → 第一个 ts，都 200 才算数；
   同一集会留 1~2 个校验通过的备源
4. **交给 Downie 4**：`downie://XUOpenURL?url=<m3u8>&destination=<目录>&postprocessing=mp4&title=<文件名>`
   - 给的是 Downie 直接支持 m3u8 地址（`HLSDirectDownloader`），不走页面嗅探，最稳
   - 保存目录：`/Volumes/WD_BLACK/newmovie` 挂载且可写就用它，否则 `~/Downloads`
   - 电影直接放保存目录；**电视剧建子目录** `~/Downloads/<剧名> (<年份>)/`，
     文件名 `剧名 S02E01.mp4`（季号从「第二季 / Season 2」里取）
   - 同一条 m3u8 地址 Downie 下载过的话会弹「确定要重新下载吗」模态框把队列卡住 →
     提交前会避开历史里的 URL；本地已有同名文件就直接跳过（`--force` 可强制）
5. **后台监视**（独立进程，Tuna 退出也不影响）：
   - 完成以 Downie 的 `History.db` 新增记录为准（标题 + URL 对上）
   - Downie 默认同时下 3 个，多的在它内部排队；用 `.downiepart` 判断谁在真下
   - 某集在有空槽位的情况下过了宽限期（45s）还没开始/没完成 → 判定这次源失败，
     **自动换下一个校验过的备源**重提交
   - 全部完成 / 失败时弹**系统通知**
   - Downie 被杀掉：25 秒后自动拉起并把没完成的重新提交
6. **反馈**：Tuna 里立刻输出片名、片源、保存目录、将生成的文件名；
   之后随时在 Tuna 里输入 `下载影视 --status`（或终端 `~/Library/Scripts/downie-movie.py --status`）看逐集进度

## 命令行

```sh
~/Library/Scripts/downie-movie.py --dry-run 甜豌豆 第二季   # 只找源+校验，看会下什么（不下载）
~/Library/Scripts/downie-movie.py --dry-run 米诺陶 2026
~/Library/Scripts/downie-movie.py --status                   # 最近任务逐集进度
~/Library/Scripts/downie-movie.py --jobs                     # 最近 10 个任务
~/Library/Scripts/downie-movie.py --doctor                   # 自检：Downie/目录/代理/豆瓣/搜索引擎
~/Library/Scripts/downie-movie.py --set-dest ~/Movies        # 改下载目录（持久）
~/Library/Scripts/downie-movie.py --dest /tmp/x 米诺陶 2026  # 只这一次换目录
~/Library/Scripts/downie-movie.py --limit 1 甜豌豆 第二季     # 只下前 1 集
~/Library/Scripts/downie-movie.py --clear-cooldown           # 清搜索引擎冷却记录
```

## 数据 / 日志

- 配置：`~/.downie-movie/config.json`（可改 `engines`、`dest`、`backup_sources` 等）
- 任务：`~/.downie-movie/jobs/<jobid>.json`（逐集状态、主备源、文件路径）
- 日志：`~/.downie-movie/log.txt`（每次 verify/submit/换源/完成都有记录）
- 搜索缓存：`~/.downie-movie/cache/search/`（同查询 12 小时内不重复打搜索引擎）
- 报告页：`~/.downie-movie/report.html`

## 已知的坑（已处理）

- **Google 常被代理出口 IP 拦**（人机验证页）→ 引擎按 顺序尝试，被拦就冷却 30 分钟跳到下一个；
  本机现在 **DuckDuckGo 稳定可用**，Brave 偶尔 429（冷却 20 分钟）。都是国外引擎，没用百度。
- **努努影院会 reset Python urllib 的直连 TLS**（curl 没事）→ http_get 失败自动用 curl 兜底。
- **Downie 4 队列持久化 + 启动时死锁**：如果上次退出时有卡在 preparation 的项，
  下次启动会卡死（主线程 `dispatch_once_wait`）。脚本启动 Downie 前会先确认能响应
  AppleScript，卡死就清掉那三个 Queue 键再重启。
- **Downie 重复下载会弹模态框**：见上面第 4 步的规避。
- **Downie 并发上限 3**：watcher 用 lsof 看真正在写的 `.downiepart` 数判断排队，不会把排队的集误判成失败。
- **豆瓣频控**：请求间隔 ≥1.2s，少量调用没问题；遇到返回空等 1 分钟再跑。
- 依赖：系统 `/usr/bin/python3`（3.9，系统证书链）+ `curl`（兜底）；不需要 pip 装东西。
