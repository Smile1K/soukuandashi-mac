#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""1688搜款大师 macOS / Windows 通用入口。

用法：
  python3 main.py                         启动图形界面
  python3 main.py --login-browser [url]   启动内置登录浏览器（由主程序自动拉起）
  python3 main.py --webview-consign <offer_url> <offer_id>   内置浏览器抓取 1688 代发指标（兜底）
"""
from __future__ import annotations

import os
import sys


def _ensure_stdio() -> None:
    """PyInstaller --windowed 打包后 stdout/stderr 可能为 None，这里兜底到 /dev/null。"""
    try:
        if sys.stdout is None:
            sys.stdout = open(os.devnull, 'w', encoding='utf-8', errors='ignore')
        if sys.stderr is None:
            sys.stderr = open(os.devnull, 'w', encoding='utf-8', errors='ignore')
        if sys.stdin is None:
            sys.stdin = open(os.devnull, 'r', encoding='utf-8', errors='ignore')
    except Exception:
        pass


def main() -> int:
    _ensure_stdio()
    argv = sys.argv[1:]
    if '--login-browser' in argv:
        sys.argv = [sys.argv[0]] + [arg for arg in argv if arg != '--login-browser']
        from app.login_browser import main as login_browser_main
        login_browser_main()
        return 0
    if '--webview-consign' in argv:
        index = argv.index('--webview-consign')
        rest = argv[index + 1:]
        from app.webview_consign_fetch import main as consign_main
        return consign_main(rest)
    from app.ui import main as ui_main
    ui_main()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
