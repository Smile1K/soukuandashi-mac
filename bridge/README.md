# 1688搜同款 · macOS 签名桥接（可选组件）

Windows 版能搜同款，是因为本机跑着一条链路：

```
搜款大师 --(POST /api/search)--> local_bridge.py:8790 --(POST /sign)--> sign_server.py:17863
   --(Frida attach)--> 雷电9 里 1688 App 的 Mtop/InnerSignImpl/SecurityGuard 生成 x-sign 等头
   --> GET https://guide-acs.m.taobao.com/gw/mtop.alibaba.1688.distribution.buyer.selection.search/1.0/
```

原版 Windows 内置的 5 台 `:8080/Get.php` 搜图后端已下线，所以 Mac 上要搜同款，同样需要在本机搭这条签名桥接。
本目录就是它的 macOS 版（`sign_server.py` / `local_bridge.py` / `signer.js` 与 Windows 上跑通的版本逻辑相同）。

---

## 前置条件

1. **Android 环境**：任选其一
   - Android Studio 模拟器（Apple Silicon Mac 选 `arm64-v8a` 系统镜像，建议 Google APIs 镜像，`adb root` 可用）；
   - 或一台已 root 的 Android 真机（USB 连接，`adb devices` 可见）。
2. **1688 App**：包名 `com.alibaba.wireless`，已安装并**登录**（版本尽量与 Windows 上用的 10.49.1.0 接近）。
3. **frida-server 16.5.6**（必须与 Python 包 `frida==16.5.6` 主版本一致）：
   - 从 https://github.com/frida/frida/releases/tag/16.5.6 下载与设备 ABI 匹配的 `frida-server-16.5.6-android-<arch>.xz`
     （模拟器/真机常见：`arm64`、`x86_64`）；
   - 解压后 push 到设备并给权限：
     ```bash
     adb push frida-server-16.5.6-android-arm64 /data/local/tmp/fs16
     adb shell chmod 755 /data/local/tmp/fs16
     ```
4. **adb**：`brew install --cask android-platform-tools`，或设置 `ANDROID_HOME` / `ADB` 环境变量指向你的 adb。

## 启动

```bash
cd bridge
ANDROID_SERIAL=emulator-5554 bash start_bridge.sh     # 单设备可省略 ANDROID_SERIAL
```

脚本会建 `.venv`、装 `frida==16.5.6`、先后启动 `sign_server.py`(17863) 与 `local_bridge.py`(8790)，并打印两个 `/health`。
日志在 `bridge/logs/`。停止：`bash stop_bridge.sh`。

自检：

```bash
curl http://127.0.0.1:17863/health     # {"attached": true, "pid": ...}
curl http://127.0.0.1:8790/health      # {"status": "ok", "service": "local_bridge"}
curl -X POST http://127.0.0.1:8790/api/search -H 'Content-Type: application/json' \
  -d '{"image_url":"https://cbu01.alicdn.com/img/ibank/xxxx.jpg","source_url":"123456789","count":5}'
```

然后在搜款大师的「设置」里把 `image_search_endpoint`（搜图接口）设为 `http://127.0.0.1:8790/api/search`，
或直接编辑 `~/Library/Application Support/1688搜款大师/config/settings.json`。

## 环境变量

| 变量 | 作用 | 默认 |
|---|---|---|
| `ADB` | adb 可执行文件路径 | 自动查找 `ANDROID_HOME/platform-tools/adb`、`PATH` |
| `ANDROID_SERIAL` | 设备序列号（多设备时指定） | 自动（单设备） |
| `FRIDA_SERVER_REMOTE` | 设备上 frida-server 路径 | `/data/local/tmp/fs16` |
| `SIGN_URL` | 签名服务地址 | `http://127.0.0.1:17863/sign` |
| `MIN_INTERVAL` | 两次签名最小间隔（秒），防风控 | `0.45` |
| `IMAGE_MAP_XLSX` | 可选：旧版 5 列清单导入错位时，用源 xlsx 建立 商品ID/关键词→主图 映射 | 空 |
| `BRIDGE_CACHE` | 结果缓存 jsonl 路径（断点续跑） | `bridge/results_cache.jsonl` |

## 排错

- `adb shell root = False` 且设备没有 `su`：请用 Google APIs（非 Play Store）模拟器镜像，或先 `adb root`。
- `attach failed: app_not_running`：确认 1688 App 已安装且能手动打开；`adb shell pm list packages | grep alibaba.wireless`。
- `signer_failed / empty headers`：1688 App 版本差异导致 `mtopsdk` 类名变化，需要按 `signer.js` 里用到的类名重新定位 hook 点。
- `guide_error ... RGV587 / USER_VALIDATE`：触发风控，脚本会自动暂停 120 秒，降低并发（workers 调小）后重试；必要时在模拟器里的 1688 App 手动过一下滑块。
- 换设备后先 `adb kill-server && adb start-server`，并重新 `bash start_bridge.sh`。
