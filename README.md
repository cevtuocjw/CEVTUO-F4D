# CEVTUO F4D · ti-ver（单独分发）

本分支只存放 **ti-ver** 版本的两个安装包，供单独分发使用。
不改 main 分支，也不在分发页 https://f4d.cevtuo.com/ 与 apps 页提供下载（分发页仍是 v1.0 的 macOS App + Tuna 脚本）。

## 下载

| 平台 | 文件 | 大小 | sha256 |
|---|---|---|---|
| macOS 12+（Apple Silicon / Intel） | `CEVTUO-F4D-ti-ver.app.zip` | 197,432 B | `2d14e55af792299ef92a21f3514138585a790b83e18cc82eeff5d4f3dc97fd28` |
| Android 10+（minSdk 29，debug 签名） | `CEVTUO-F4D-ti-ver.apk` | 13,562,928 B | `f8426787ac34277dce7eaa17eef204c006815c45bb02f1aaca5e7699aaedb956` |

直链（分支 `ti-ver`）：

- macOS：https://github.com/cevtuocjw/CEVTUO-F4D/raw/ti-ver/CEVTUO-F4D-ti-ver.app.zip
- Android：https://github.com/cevtuocjw/CEVTUO-F4D/raw/ti-ver/CEVTUO-F4D-ti-ver.apk

## 内容

- **macOS**：与 `~/Applications/CEVTUO F4D.app` 当前版本一致（App 显示名仍是 CEVTUO F4D，包内版本号 1.0.0，版本代号 ti-ver）。番号直搜（javgood / av-thai → jable.vip）→ 480p 直出管道（不存原片）→ 完成后可 adb 推到 Android 手机。需要 macOS 12+ 与 Downie 4（4.13+）。解压后把 `CEVTUO F4D.app` 拖进「应用程序」。
- **Android**：包名 `com.cevtuo.f4d`，`versionName = ti-ver`（versionCode 2），界面显示名仍是 F4D。手机端自己搜索 + 转码 480p / 720p 两档，写入系统 Movies；RECENT 点开是内置播放器（0.5x / 1x / 1.5x / 2x / 3x 倍速，FULLSCREEN 一键横屏全屏）。debug 签名：`adb install -r CEVTUO-F4D-ti-ver.apk`，或传到手机点开安装（需允许安装未知来源应用）。
- 两个包都**未**发布到 f4d.cevtuo.com 分发页；`site/dist/`、main 分支与线上分发页保持原样。
