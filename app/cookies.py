from __future__ import annotations
from pathlib import Path
import json
from typing import Iterable
SAFE_VERIFICATION_KEYS = {'cna', 'isg', '_cc_', 'tfstk', 'x5sec', 'xlly_s', '3PcFlag', '_m_h5_tk', '_m_h5_tk_enc', '_uab_collina', 'mtop_partitioned_detect', '_user_vitals_session_data_'}

def strip_logged_out_markers(header: 'str') -> 'str':
    pairs = parse_cookie_header(header)
    pairs.pop('__cn_logon__', None)
    pairs.pop('unloginTime', None)
    if pairs.get('existShop', '').strip().lower() == 'false':
        pairs.pop('existShop', None)
    if 'existshop=false' in pairs.get('uc1', '').lower():
        pairs.pop('uc1', None)
    return cookie_header_from_pairs(pairs)

def parse_cookie_header(header: 'str') -> 'dict[str, str]':
    pairs = {}
    for part in str(header or '').split(';'):
        if '=' not in part:
            continue
        name, value = part.split('=', 1)
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        if value:
            pairs[name] = value
    return pairs

def cookie_header_from_pairs(pairs: 'dict[str, str]') -> 'str':
    return '; '.join((f'{name}={value}' for name, value in pairs.items() if name if value))

def save_cookie_json(path: 'str | Path', header: 'str') -> 'None':
    pairs = parse_cookie_header(strip_logged_out_markers(header))
    Path(path).write_text(json.dumps(pairs, ensure_ascii=False, indent=2), encoding='utf-8')

def load_cookie_json(path: 'str | Path') -> 'str':
    file_path = Path(path)
    if not file_path.exists():
        return ''
    try:
        data = json.loads(file_path.read_text(encoding='utf-8'))
    except Exception:
        return ''
    if not isinstance(data, dict):
        return ''
    pairs = {str(key): str(value) for key, value in data.items() if str(key).strip() if str(value).strip()}
    return cookie_header_from_pairs(pairs)

def merge_cookie_headers(*headers: 'str') -> 'str':
    merged = {}
    for header in headers:
        merged.update(parse_cookie_header(header))
    return cookie_header_from_pairs(merged)

def extract_x5sec_cookie(header: 'str') -> 'str':
    value = parse_cookie_header(header).get('x5sec', '').strip()
    if value:
        return f'x5sec={value}'
    return ''

def looks_logged_out_cookie(header: 'str') -> 'bool':
    pairs = parse_cookie_header(header)
    cn_logon = pairs.get('__cn_logon__', '').strip().lower()
    if cn_logon == 'false':
        return True
    if pairs.get('unloginTime'):
        return True
    uc1 = pairs.get('uc1', '').lower()
    if 'existshop=false' in uc1:
        return True
    if pairs.get('existShop', '').strip().lower() == 'false':
        return True
    return False

def merge_cookie_preserving_login(existing_cookie: 'str', incoming_cookie: 'str') -> 'str':
    base = parse_cookie_header(strip_logged_out_markers(existing_cookie))
    incoming = parse_cookie_header(incoming_cookie)
    if not incoming:
        return cookie_header_from_pairs(base)
    if not base:
        if looks_logged_out_cookie(incoming_cookie):
            filtered = {key: value for key, value in incoming.items() if key in SAFE_VERIFICATION_KEYS}
            return cookie_header_from_pairs(filtered)
        return strip_logged_out_markers(cookie_header_from_pairs(incoming))
    if looks_logged_out_cookie(incoming_cookie):
        for key in SAFE_VERIFICATION_KEYS:
            value = incoming.get(key, '').strip()
            if value:
                base[key] = value
        return strip_logged_out_markers(cookie_header_from_pairs(base))
    base.update(incoming)
    return strip_logged_out_markers(cookie_header_from_pairs(base))

def first_non_empty(headers: 'Iterable[str]') -> 'str':
    for header in headers:
        if str(header or '').strip():
            return str(header).strip()
    return ''

