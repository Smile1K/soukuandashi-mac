#!/bin/bash
# 一键启动 macOS 上的签名服务(17863) + 本地桥接(8790)
# 前置：Android 模拟器 / 真机已启动，1688 App 已安装并登录，设备上已放好 frida-server 16.5.6（/data/local/tmp/fs16）
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if [ ! -d ".venv" ]; then
    "$PYTHON_BIN" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt

mkdir -p logs
if [ -f logs/sign_server.pid ] && kill -0 "$(cat logs/sign_server.pid)" 2>/dev/null; then
    echo "sign_server 已在运行 (pid $(cat logs/sign_server.pid))"
else
    nohup python -u sign_server.py --port 17863 > logs/sign_server.log 2>&1 &
    echo $! > logs/sign_server.pid
    echo "sign_server 已启动 pid $(cat logs/sign_server.pid) -> logs/sign_server.log"
fi
if [ -f logs/local_bridge.pid ] && kill -0 "$(cat logs/local_bridge.pid)" 2>/dev/null; then
    echo "local_bridge 已在运行 (pid $(cat logs/local_bridge.pid))"
else
    nohup python -u local_bridge.py --port 8790 > logs/local_bridge.log 2>&1 &
    echo $! > logs/local_bridge.pid
    echo "local_bridge 已启动 pid $(cat logs/local_bridge.pid) -> logs/local_bridge.log"
fi
sleep 2
echo "--- 健康检查 ---"
curl -s --max-time 3 http://127.0.0.1:17863/health || echo "sign_server 暂未就绪（看 logs/sign_server.log）"
echo ""
curl -s --max-time 3 http://127.0.0.1:8790/health || echo "local_bridge 暂未就绪（看 logs/local_bridge.log）"
echo ""
echo "提示：在搜款大师【设置】里把 image_search_endpoint 设为 http://127.0.0.1:8790/api/search（或直接编辑 ~/Library/Application Support/1688搜款大师/config/settings.json）"
