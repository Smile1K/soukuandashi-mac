#!/bin/bash
# 双击本文件，在 Mac 本机直接打包出 1688搜款大师-mac-arm64.dmg
# 全程本地构建，不上传 GitHub、不需要 Apple 开发者账号
set -euo pipefail
cd "$(dirname "$0")"

echo "=========================================="
echo " 1688搜款大师 Mac 版 · 本地一键打包"
echo "=========================================="

# 选择带 tkinter 的 Python（优先 3.12 -> 3.11 -> 3.10 -> 系统 python3）
PY=""
for candidate in python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c "import sys, tkinter" >/dev/null 2>&1; then
            PY="$candidate"
            break
        fi
    fi
done
if [ -z "$PY" ]; then
    echo "未找到带 tkinter 的 Python。请先安装 python.org 官方 Python 3.12："
    echo "  https://www.python.org/downloads/macos/"
    echo "或执行： brew install python-tk@3.12"
    read -r -p "按回车退出..." _
    exit 1
fi
echo "使用 Python: $PY ($($PY -c 'import sys,platform; print(platform.machine(), sys.version.split()[0])'))"

# 使用国内镜像加速依赖安装
export PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
export PYTHON_BIN="$PY"

bash build_mac.sh

# 统一成易传输的 ASCII 文件名，并复制到工程根目录
if [ -f "dist/1688搜款大师-mac.dmg" ]; then
    cp -f "dist/1688搜款大师-mac.dmg" "dist/1688搜款大师-mac-arm64.dmg"
    cp -f "dist/1688搜款大师-mac.dmg" "1688搜款大师-mac-arm64.dmg"
fi

echo ""
echo "打包完成！dmg 位置："
echo "  $(pwd)/1688搜款大师-mac-arm64.dmg"
echo ""
echo "如需重新打包，直接再次双击本文件即可。"
read -r -p "按回车关闭窗口..." _
