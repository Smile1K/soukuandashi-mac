"""通过内置 WebView 打开 1688 商品详情页并调用 mtop.1688.mmga.offerdetail.service 抓取代发指标。

仅当 clients.py 的直连 MTOP 请求拿不到 _m_h5_tk 令牌时作为兜底使用：
WebView 会加载真实商品页（带登录态 Cookie），再用页面内的 fetch(credentials='include')
调用 MTOP 接口，拿到 JSONP 后解析为 dict 输出。

用法（源码运行）：python -m app.webview_consign_fetch <offer_url> <offer_id>
输出：stdout 最后一行 JSON：{"ok": true, "res": {...}} 或 {"ok": false, "error": "..."}
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import urllib.parse

APP_KEY = '12574478'
API = 'mtop.1688.mmga.offerdetail.service'
VERSION = '1.0'
ENDPOINT = f'https://h5api.m.1688.com/h5/{API}/{VERSION}/'


def _cookies_to_header(raw: 'object') -> str:
    parts = []
    if isinstance(raw, dict):
        iterator = raw.values() if all(isinstance(item, dict) for item in raw.values()) else raw.items()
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
        if name and value:
            parts.append(f'{name}={value}')
    return '; '.join(parts)


def _build_request(offer_id: str, token: str) -> str:
    from .clients import _offer_consign_info_data

    data = _offer_consign_info_data(offer_id)
    t = str(int(time.time() * 1000))
    sign = hashlib.md5(f'{token}&{t}&{APP_KEY}&{data}'.encode()).hexdigest()
    query = urllib.parse.urlencode(
        {
            'jsv': '2.7.4',
            'appKey': APP_KEY,
            't': t,
            'sign': sign,
            '_bx-login': 'new',
            'api': API,
            'v': VERSION,
            'dataType': 'jsonp',
            'type': 'jsonp',
            'timeout': '20000',
            'callback': 'mtopjsonp9',
            'data': data,
        },
        quote_via=urllib.parse.quote,
    )
    return ENDPOINT + '?' + query


def _parse_jsonp(text: str) -> dict:
    text = (text or '').strip()
    match = re.search(r'^[^(]*\((.*)\)\s*;?\s*$', text, re.S)
    payload = match.group(1) if match else text
    value = json.loads(payload)
    if isinstance(value, dict):
        return value
    raise ValueError('MTOP 返回的不是 JSON 对象')


def _emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def _worker(window, offer_url: str, offer_id: str, state: dict) -> None:
    try:
        try:
            window.load_url(offer_url)
        except Exception:
            pass
        # 等待页面就绪
        deadline = time.time() + 20
        ready = False
        while time.time() < deadline:
            time.sleep(1.0)
            try:
                href = str(window.get_current_url() or '')
                ready_state = str(window.evaluate_js('document.readyState') or '')
            except Exception:
                continue
            if any(token in href.lower() for token in ('login.1688.com', 'login.taobao.com', 'punish', 'captcha')):
                state['result'] = {'ok': False, 'error': f'页面跳转到登录/验证页，请先在【登陆账号】里完成登录：{href[:120]}'}
                return
            if ready_state in ('interactive', 'complete'):
                ready = True
                break
        if not ready:
            state['result'] = {'ok': False, 'error': '详情页加载超时'}
            return
        time.sleep(1.5)
        cookie_header = ''
        for _ in range(5):
            try:
                cookie_header = _cookies_to_header(window.get_cookies())
            except Exception:
                cookie_header = ''
            if '_m_h5_tk=' in cookie_header:
                break
            time.sleep(1.0)
        match = re.search(r'(?:^|;\s*)_m_h5_tk=([^;]+)', cookie_header)
        if not match:
            state['result'] = {'ok': False, 'error': '未获取到 _m_h5_tk 令牌（Cookie 未登录或页面未完成初始化）'}
            return
        token = match.group(1).split('_', 1)[0]
        request_url = _build_request(offer_id, token)
        script = (
            '(function(){window.__consignResult=null;'
            'fetch(' + json.dumps(request_url) + ',{method:"POST",credentials:"include",'
            'headers:{"Accept":"*/*","Referer":' + json.dumps(offer_url) + '},body:""})'
            '.then(function(r){return r.text();})'
            '.then(function(t){window.__consignResult=t;})'
            '.catch(function(e){window.__consignResult="ERR:"+e;});'
            'return "started";})()'
        )
        try:
            window.evaluate_js(script)
        except Exception as exc:
            state['result'] = {'ok': False, 'error': f'页面内 fetch 启动失败：{exc}'}
            return
        deadline = time.time() + 25
        raw_text = None
        while time.time() < deadline:
            time.sleep(0.5)
            try:
                value = window.evaluate_js('window.__consignResult')
            except Exception:
                continue
            if isinstance(value, str) and value:
                raw_text = value
                break
        if not raw_text:
            state['result'] = {'ok': False, 'error': '等待 MTOP 返回超时'}
            return
        if raw_text.startswith('ERR:'):
            state['result'] = {'ok': False, 'error': f'页面内 fetch 失败：{raw_text[4:200]}'}
            return
        try:
            payload = _parse_jsonp(raw_text)
        except Exception as exc:
            state['result'] = {'ok': False, 'error': f'MTOP 返回解析失败：{exc}；原始内容：{raw_text[:200]}'}
            return
        ret = payload.get('ret') or []
        if not any('SUCCESS' in str(item) for item in ret):
            state['result'] = {'ok': False, 'error': '；'.join(str(item) for item in ret) or 'MTOP 未返回 SUCCESS', 'res': payload}
            return
        state['result'] = {'ok': True, 'res': payload}
    except Exception as exc:  # pragma: no cover
        state['result'] = {'ok': False, 'error': repr(exc)}
    finally:
        try:
            window.destroy()
        except Exception:
            pass


def run(offer_url: str, offer_id: str) -> dict:
    import webview

    window = webview.create_window('1688 详情抓取（自动关闭）', url='about:blank', width=1100, height=760, hidden=True)
    state: dict = {}
    if sys.platform == 'win32':
        start_kwargs = {'gui': 'edgechromium', 'private_mode': False}
    elif sys.platform == 'darwin':
        start_kwargs = {'gui': 'cocoa'}
    else:
        start_kwargs = {'private_mode': False}
    webview.start(_worker, (window, offer_url, offer_id, state), **start_kwargs)
    return state.get('result') or {'ok': False, 'error': '内置浏览器未返回结果'}


def main(argv: 'list[str] | None' = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2:
        _emit({'ok': False, 'error': 'usage: webview_consign_fetch <offer_url> <offer_id>'})
        return 2
    offer_url, offer_id = args[0], args[1]
    try:
        result = run(offer_url, offer_id)
    except Exception as exc:
        result = {'ok': False, 'error': repr(exc)}
    _emit(result)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
