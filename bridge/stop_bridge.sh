#!/bin/bash
# 停止签名服务与本地桥接
cd "$(dirname "$0")"
for name in local_bridge sign_server; do
    if [ -f "logs/${name}.pid" ]; then
        pid="$(cat "logs/${name}.pid")"
        if kill -0 "$pid" 2>/dev/null; then
            kill "$pid" && echo "已停止 ${name} (pid ${pid})"
        fi
        rm -f "logs/${name}.pid"
    fi
done
