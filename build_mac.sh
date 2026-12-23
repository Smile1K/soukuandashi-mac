#!/bin/bash
# 一键在 macOS 上打包 1688搜款大师.app 和 .dmg
# 用法：  bash build_mac.sh
# 可选环境变量：
#   PYTHON_BIN=python3.12  指定用于构建的 Python（建议 3.10 ~ 3.12，需自带 tkinter）
#   UNIVERSAL=1            构建 universal2 通用二进制（要求 Python 为 universal2 版本，如 python.org 安装包）
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
APP_NAME="1688搜款大师"
DMG_NAME="1688搜款大师-mac"

echo "==> 检查 Python 环境 ($PYTHON_BIN)"
"$PYTHON_BIN" - <<'PY'
import sys
if sys.version_info < (3, 9):
    raise SystemExit("需要 Python 3.9 及以上，当前为 %s" % sys.version.split()[0])
try:
    import tkinter  # noqa: F401
except Exception as exc:
    raise SystemExit("当前 Python 缺少 tkinter：%r\n请安装带 tkinter 的 Python（python.org 官方安装包或 brew install python-tk）" % (exc,))
print("Python", sys.version.split()[0], "tkinter OK")
PY

if [ ! -d ".venv" ]; then
    echo "==> 创建虚拟环境 .venv"
    "$PYTHON_BIN" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip >/dev/null
echo "==> 安装依赖（pywebview / pyinstaller）"
python -m pip install -r requirements.txt

echo "==> PyInstaller 打包"
EXTRA_OPTS=""
if [ "${UNIVERSAL:-0}" = "1" ]; then
    EXTRA_OPTS="--target-arch universal2"
fi
# shellcheck disable=SC2086
pyinstaller --noconfirm --clean $EXTRA_OPTS "${APP_NAME}.spec"

APP_PATH="dist/${APP_NAME}.app"
if [ ! -d "$APP_PATH" ]; then
    echo "打包失败：未生成 $APP_PATH" >&2
    exit 1
fi

echo "==> Ad-hoc 签名（本机自用，不需要 Apple 开发者账号；避免 --deep 破坏内部 framework 签名）"
codesign --force --sign - "$APP_PATH" >/dev/null 2>&1 || echo "codesign 跳过（不影响本机运行）"

echo "==> 生成 DMG"
rm -f "dist/${DMG_NAME}.dmg"
hdiutil create -volname "${APP_NAME}" -srcfolder "$APP_PATH" -ov -format UDZO "dist/${DMG_NAME}.dmg" >/dev/null

echo ""
echo "打包完成："
echo "  应用： $(pwd)/${APP_PATH}"
echo "  安装包： $(pwd)/dist/${DMG_NAME}.dmg"
echo ""
echo "安装方法：打开 dmg，把 ${APP_NAME}.app 拖到 /Applications。"
echo "首次打开若提示“无法验证开发者/已损坏”，请执行："
echo "  xattr -dr com.apple.quarantine \"/Applications/${APP_NAME}.app\""
echo "或右键 App -> 打开 -> 仍要打开。"
echo "若仍然闪退，终端执行下面命令可看到具体报错："
echo "  \"$APP_PATH/Contents/MacOS/${APP_NAME}\""
echo "启动异常日志也会写到： ~/Library/Logs/1688搜款大师_crash.log"
