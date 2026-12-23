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
import traceback
from pathlib import Path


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


def _crash_log_path() -> Path:
    try:
        if sys.platform == 'darwin':
            return Path.home() / 'Library/Logs/1688搜款大师_crash.log'
        if sys.platform == 'win32':
            return Path(os.environ.get('LOCALAPPDATA') or Path.home()) / '1688搜款大师_crash.log'
    except Exception:
        pass
    return Path.cwd() / '1688搜款大师_crash.log'


def _report_fatal(exc_text: str) -> None:
    """--windowed 打包后异常默认静默消失，把堆栈落盘并尽量弹窗提示。"""
    log_path = _crash_log_path()
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(exc_text, encoding='utf-8', errors='replace')
    except Exception:
        pass
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            '1688搜款大师 启动失败',
            (exc_text[-1400:] + '\n\n完整日志：' + str(log_path)),
        )
        root.destroy()
    except Exception:
        pass
    try:
        print(exc_text, file=sys.stderr)
    except Exception:
        pass


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        _report_fatal(traceback.format_exc())
        raise SystemExit(1)
