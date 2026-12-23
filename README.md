# 1688搜款大师 · macOS 版

由 Windows 本地版 `1688搜款大师.exe`（PyInstaller 打包的 Python 3.12 + tkinter 应用）反编译移植而来，
界面、筛选规则、导出格式（29 列搜同款 CSV / 18 列解析 CSV，GBK 编码）与 Windows 版保持一致。

> ⚠️ Windows 上无法交叉编译出 macOS 的 `.app/.dmg`，本目录提供的是**可直接在 Mac 上运行的完整源码 + 一键打包脚本 + GitHub Actions 自动打包配置**。
> 在 Mac 上执行 `bash build_mac.sh` 即可得到 `dist/1688搜款大师.app` 和 `dist/1688搜款大师-mac.dmg`。

---

## 一、目录结构

```
1688搜款大师-mac/
├── main.py                      # 入口（GUI / --login-browser / --webview-consign）
├── app/                         # 反编译并完成 macOS 适配的源码
│   ├── config.py                # 配置与路径（macOS 数据目录 ~/Library/Application Support/1688搜款大师）
│   ├── models.py / filters.py / exporter.py / cookies.py
│   ├── clients.py               # 1688搜同款 / 1688解析 / 淘宝链接解析 客户端
│   ├── login_browser.py         # 内置登录浏览器（Windows: WebView2；macOS: WKWebView/Cocoa）
│   ├── webview_consign_fetch.py # 内置浏览器抓取 1688 代发指标（兜底，新写）
│   └── ui.py                    # tkinter 界面（约 2000 行）
├── config/settings.json         # 出厂默认配置
├── data/*.txt                   # 标题 / 品牌 / 货号 黑名单（已带上你 Windows 版里的名单）
├── assets/app_icon.png / .icns  # 应用图标（macOS 用 icns）
├── 1688搜款大师.spec            # PyInstaller 打包配置
├── requirements.txt             # pywebview + pyinstaller
├── build_mac.sh                 # 一键打包 .app + .dmg（含 ad-hoc 签名）
├── run_source_mac.sh            # 不打包，直接用源码运行
├── bridge/                      # 【1688搜同款】在 Mac 上所需的签名桥接（见 bridge/README.md）
└── .github/workflows/build-mac.yml  # 推到 GitHub 后可自动在 macOS runner 上产出 dmg
```

---

## 二、在 Mac 上怎么跑

### 方式 A：直接跑源码（最快，适合先验证）

需要 macOS 自带 Python 3（建议 3.10~3.12；`python3 -c "import tkinter"` 不报错即可；若报错执行 `brew install python-tk`）。

```bash
cd 1688搜款大师-mac
bash run_source_mac.sh
```

脚本会自动创建 `.venv`、安装 `pywebview`（macOS 上自动带 pyobjc / WKWebView 依赖），然后启动界面。

### 方式 B：打包成 .app / .dmg（给不装 Python 的 Mac 用）

```bash
cd 1688搜款大师-mac
bash build_mac.sh
```

产物：
- `dist/1688搜款大师.app`（拖到 `/Applications` 即可）
- `dist/1688搜款大师-mac.dmg`

说明：
- 打包脚本已做 ad-hoc 签名（`codesign --sign -`），本机自用无需 Apple 开发者账号。
- 在 Apple Silicon（M 系列）上打包得到 arm64 版；在 Intel Mac 上打包得到 x86_64 版。要一个包同时支持两种芯片：用 python.org 的 universal2 Python 并 `UNIVERSAL=1 bash build_mac.sh`。
- 首次打开若提示「无法验证开发者 / 已损坏」：
  ```bash
  xattr -dr com.apple.quarantine "/Applications/1688搜款大师.app"
  ```
  或右键 App → 打开 → 仍要打开。

### 方式 C：让 GitHub Actions 帮你出 dmg

把 `1688搜款大师-mac` 目录推到一个 GitHub 仓库，进入 Actions → `Build macOS App` → Run workflow，
完成后在 Artifacts 里下载 `1688搜款大师-mac-arm64` / `1688搜款大师-mac-x86_64` 的 dmg（工作流已配置 arm64 + Intel 两个 runner）。

---

## 三、功能对照（Mac 版 vs Windows 版）

| 功能 | Mac 版状态 | 说明 |
|---|---|---|
| 界面 / 筛选 / 导出 CSV | ✅ 完全一致 | 29 列搜同款、18 列解析，GBK 编码；数据目录在 `~/Library/Application Support/1688搜款大师/` |
| 1688解析（运费/品牌/货号/代发/发货时间/类目/起批量/诚信通…） | ✅ 直接可用 | 走原版解析后端 `:8880/query.php`（纯 HTTP，实测可用） |
| 登陆账号 / 内置浏览器取 Cookie | ✅ 可用 | macOS 用 pywebview 的 Cocoa 后端（WKWebView），不再是 WebView2 |
| 滑块验证弹窗提醒 + 语音 | ✅ 可用 | macOS 用 `afplay` + `say`（替代 winsound / SAPI） |
| 打开保存目录 | ✅ 可用 | macOS 用 `open`（替代 `os.startfile`） |
| 1688搜同款（接口2） | ⚠️ 需额外搭签名桥接 | 原版 5 台 `:8080` 搜图后端已下线，Windows 上也是靠本地 Frida 签名服务（雷电9 里 1688 App）跑通的。Mac 上需要 Android 模拟器/真机 + frida-server 16.5.6 + `bridge/`，见 `bridge/README.md`。搭好后在设置里把「搜图接口」设为 `http://127.0.0.1:8790/api/search` |
| 接口1（Chrome 9222 CDP） | ✅ 理论可用 | 需要本机 Google Chrome 以 `--remote-debugging-port=9222` 启动；Mac 版路径无 Windows 依赖 |

> 如果暂时不搭搜同款签名桥接：也可以把「搜图接口」指向任何你自己实现的 HTTP 服务，只要 `POST` 接收
> `{source_url, image_url, pages, count, cookie, interface}` 并返回 `{"items": [{offer_url, title, price, sales, image, ...}]}` 即可（`app/clients.py` 的 `search_by_image`）。

---

## 四、数据目录（macOS）

打包运行（.app）时：

```
~/Library/Application Support/1688搜款大师/
├── config/settings.json      # 设置（含 cookie、x5sec、image_search_endpoint 等）
├── config/login_browser_cookie.txt / cookies.json
├── data/title_blacklist.txt / brand_blacklist.txt / item_blacklist.txt
└── exports/                  # 默认导出目录（可在界面里改）
```

源码运行时数据目录就是项目根目录（`config/`、`data/`、`exports/`）。

常用设置（`settings.json`，也可在界面「设置」里改）：
- `image_search_endpoint`: 留空 = 走原版 RC4 后端（已下线）；搜同款请填 `http://127.0.0.1:8790/api/search`
- `export_dir`: 导出目录（留空 = 上面的 `exports/`）
- `pages / extract_count / min_multiple / max_multiple / min_sales / min_price / workers ...` 与 Windows 版同名同义

---

## 五、相对 Windows 原版做了哪些移植改动

| 文件 | 改动 |
|---|---|
| `app/config.py` | 打包运行时资源目录改用 `sys._MEIPASS`（macOS .app 的 `Contents/Frameworks`）；用户数据目录 macOS 改为 `~/Library/Application Support/1688搜款大师` |
| `app/login_browser.py` | `webview.start` 按平台选择 `gui`：Windows `edgechromium` / macOS `cocoa`；`import webview` 延迟到 `main()` 内，未安装 pywebview 时主程序仍可启动 |
| `app/ui.py` | 字体按平台选择（macOS `PingFang SC` / `Songti SC`）；`_open_dir` 用 `open`；语音用 `say`、提示音用 `afplay`；`_close_existing_login_browsers` 在 macOS 用 `ps` 查找并结束旧登录浏览器进程（Windows 仍用 PowerShell）；`_set_windows_app_id` / `_windowless_python` 仅 Windows 生效；修复反编译瑕疵 `None(self.base)` → `self._draw(self.base)`；消除 Python 3.12 才支持的嵌套引号 f-string（兼容 3.9+） |
| `app/clients.py` | 修复反编译把 `fetch_1688_offer_with_retry` 的 `try` 体还原成 `pass` 的问题；`--webview-consign` 兜底子进程命令兼容冻结(.app)与源码两种运行方式；消除 3.12 专属 f-string |
| `app/webview_consign_fetch.py` | 新增：反编译包里缺失的模块，用内置 WebView 打开 1688 详情页后页面内 `fetch` 调 `mtop.1688.mmga.offerdetail.service` 抓代发指标（仅在直连 MTOP 拿不到 `_m_h5_tk` 时兜底） |
| `main.py` | 新增统一入口，处理 `--login-browser` / `--webview-consign` 子进程模式；冻结窗口模式下把 `None` 的标准流兜底到 `/dev/null` |
| `bridge/` | 新增：Windows 上的 `sign_server.py` + `local_bridge.py` + `signer.js` 的 macOS 适配版（自动找 adb / `ANDROID_SERIAL`、无 root 时自动直连 shell、去掉 Windows 专属 xlsx 路径） |

---

## 六、已知限制 / 未在真机验证的部分

- 本包在 Windows 上完成反编译、移植与语法/逻辑校验（Tk 界面启动、筛选、导出、1688解析后端均已在本机实测通过），**但 macOS 上的 WKWebView 登录、`say` 语音、`.app` 打包产物未能在 Windows 上实机验证**；首次在 Mac 上运行时如遇问题，把终端报错贴出来即可定位。
- `pywebview` 在 macOS 上使用 WKWebView：`get_cookies()` 拿到的 Cookie 会写入 `config/login_browser_cookie.txt` 与 `cookies.json`，与 Windows 版逻辑一致；若 1688 登录页对 WKWebView 有额外风控，可改用「接口1 + Chrome 9222」或手动粘贴 Cookie。
- 搜同款签名桥接需要设备上的 1688 App 版本与 Windows 上使用的 10.49.1.0 相近（类 `mtopsdk.mtop.intf.Mtop` 等存在即可），详见 `bridge/README.md`。
