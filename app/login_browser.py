from __future__ import annotations
import json
import sys
import time
import urllib.parse
from pathlib import Path
from .config import (CONFIG_DIR, load_settings, save_settings)
from .cookies import (extract_x5sec_cookie, load_cookie_json, merge_cookie_headers, merge_cookie_preserving_login, save_cookie_json)
COOKIE_FILE = CONFIG_DIR / 'login_browser_cookie.txt'
COOKIES_JSON_FILE = CONFIG_DIR / 'cookies.json'
STATE_FILE = CONFIG_DIR / 'login_browser_state.json'
PROFILE_DIR = CONFIG_DIR / 'webview_profile'
DEFAULT_LOGIN_URL = 'https://login.1688.com/member/signin.htm'
DEBUG_FILE = CONFIG_DIR / 'login_browser_debug.log'

def _debug(message: 'str') -> 'None':
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = time.strftime('%Y-%m-%d %H:%M:%S')
        with DEBUG_FILE.open('a', encoding='utf-8', errors='ignore') as handle:
            handle.write(f'[{timestamp}] {message}\n')
    except Exception:
        return

def _valid_web_url(value: 'str') -> 'str':
    text = str(value or '').strip()
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme in {'http', 'https'} and parsed.netloc:
        return text
    return ''

def _read_saved_cookie() -> 'str':
    saved = []
    try:
        if COOKIE_FILE.exists():
            saved.append(COOKIE_FILE.read_text(encoding='utf-8', errors='ignore').strip())
    except OSError:
        pass
    saved.append(load_cookie_json(COOKIES_JSON_FILE))
    settings = load_settings()
    saved.append(str(settings.get('cookie') or '').strip())
    saved.append(str(settings.get('x5sec') or '').strip())
    return merge_cookie_headers(*saved)

def _cookies_to_header(raw: 'object') -> 'str':
    parts = []
    if isinstance(raw, dict):
        iterator = raw.values() if all((isinstance(item, dict) for item in raw.values())) else raw.items()
    elif isinstance(raw, list):
        iterator = raw
    else:
        iterator = []
    for item in iterator:
        if isinstance(item, tuple) and len(item) == 2:
            name, value = item
        elif isinstance(item, dict):
            name = item.get('name') or item.get('Name')
            value = item.get('value') or item.get('Value')
        else:
            name = getattr(item, 'name', '')
            value = getattr(item, 'value', '')
        if not name:
            continue
        if value:
            parts.append(f'{name}={value}')
    return '; '.join(parts)

def _looks_login_or_verify_url(url: 'str') -> 'bool':
    text = str(url or '').lower()
    return any((token in text for token in ('login', 'punish', 'sec.taobao', 'passport', 'verify', 'captcha')))

def _looks_verification_text(text: 'str') -> 'bool':
    sample = str(text or '').lower()
    markers = ['captcha', 'nc_', 'slider', 'drag the slider', 'slide to verify', '请完成验证', '拖动滑块', '安全验证', '验证码']
    return any((marker in sample for marker in markers))

def _looks_cookie_dump(text: 'str') -> 'bool':
    sample = str(text or '').strip().lower()
    if len(sample) < 80:
        return False
    markers = ('cna=', 'tfstk=', '_m_h5_tk=', 'x5sec=', 'tracknick=', 'cookie')
    return sum((1 for marker in markers if marker in sample)) >= 2

def _poll_cookie(window: 'webview.Window', verification_mode: 'bool'=False, target_url: 'str'=DEFAULT_LOGIN_URL) -> 'None':
    target_url = _valid_web_url(target_url) or DEFAULT_LOGIN_URL
    try:
        time.sleep(0.5)
        _debug(f'load_url target={target_url!r} verification={verification_mode}')
        window.load_url(target_url)
    except Exception as exc:
        _debug(f'load_url failed: {exc}')
    initial_cookie = _read_saved_cookie()
    last_cookie = ''
    last_href = ''
    last_verify = False
    last_passed = False
    verify_seen = False
    blank_or_dump_count = 0
    while True:
        time.sleep(8)
        try:
            href = str(window.get_current_url() or '')
            webview_cookie = _cookies_to_header(window.get_cookies())
        except Exception:
            _debug('poll failed while evaluating browser state')
        if (not href or href == 'about:blank') and target_url:
            blank_or_dump_count += 1
            if blank_or_dump_count in {1, 3, 6}:
                try:
                    _debug(f'browser blank/cookie dump detected; reload target={target_url!r} href={href!r}')
                    window.load_url(target_url)
                except Exception as exc:
                    _debug(f'reload target failed: {exc}')
            continue
        blank_or_dump_count = 0
        current_cookie = merge_cookie_headers(webview_cookie)
        cookie = merge_cookie_preserving_login(initial_cookie, merge_cookie_headers(last_cookie, current_cookie))
        verify_now = _looks_login_or_verify_url(href)
        verify_seen = verify_seen or verify_now
        cookie_changed = bool(current_cookie) and current_cookie != last_cookie
        verification_passed = verification_mode and verify_seen and not verify_now and bool(cookie)
        if cookie != last_cookie or href != last_href or verify_now != last_verify or verification_passed != last_passed:
            last_cookie = cookie
            last_href = href
            last_verify = verify_now
            last_passed = verification_passed
            if cookie:
                COOKIE_FILE.write_text(cookie, encoding='utf-8')
                save_cookie_json(COOKIES_JSON_FILE, cookie)
            STATE_FILE.write_text(json.dumps({'url': href, 'cookie': cookie, 'has_x5sec': 'x5sec=' in cookie, 'verification_mode': verification_mode, 'verify_seen': verify_seen, 'verification_page': verify_now, 'verification_passed': verification_passed, 'cookie_changed': cookie_changed}, ensure_ascii=False), encoding='utf-8')
            if cookie:
                settings = load_settings()
                x5sec_cookie = extract_x5sec_cookie(cookie)
                if x5sec_cookie:
                    settings['x5sec'] = x5sec_cookie
                settings['cookie'] = cookie
                save_settings(settings)
            print(json.dumps({'url': href, 'cookie_len': len(cookie), 'has_x5sec': 'x5sec=' in cookie, 'verification_page': verify_now, 'verification_passed': verification_passed}, ensure_ascii=False), flush=True)
            if verification_passed:
                time.sleep(0.8)
                try:
                    window.destroy()
                except Exception:
                    pass
                return

def main() -> 'None':
    import webview
    args = [arg for arg in sys.argv[1:] if arg != '--login-browser']
    verification_mode = False
    if '--verification' in args:
        verification_mode = True
        args = [arg for arg in args if arg != '--verification']
    raw_url = args[0] if args else DEFAULT_LOGIN_URL
    url = _valid_web_url(raw_url) or DEFAULT_LOGIN_URL
    if raw_url != url:
        _debug(f'invalid startup url ignored: {raw_url[:160]!r}')
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    title = 'Verification' if verification_mode else 'Login Browser'
    _debug(f'create_window title={title!r} url={url!r} args={args!r}')
    window = webview.create_window(title, url='about:blank', width=1250, height=720, resizable=True)
    # Windows 使用 EdgeChromium(WebView2)；macOS 使用 Cocoa(WKWebView)；Linux 使用 GTK/QT
    if sys.platform == 'win32':
        gui = 'edgechromium'
        start_kwargs = {'gui': gui, 'debug': True, 'private_mode': False, 'storage_path': str(PROFILE_DIR)}
    elif sys.platform == 'darwin':
        start_kwargs = {'gui': 'cocoa', 'debug': True}
    else:
        start_kwargs = {'debug': True, 'private_mode': False, 'storage_path': str(PROFILE_DIR)}
    webview.start(_poll_cookie, (window, verification_mode, url), **start_kwargs)

if __name__ == '__main__':
    main()
