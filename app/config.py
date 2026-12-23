from __future__ import annotations
import configparser
import json
import os
import sys
from pathlib import Path
from typing import Any
APP_NAME = '1688搜款大师'
if getattr(sys, 'frozen', False):
    # PyInstaller: bundled resources live in sys._MEIPASS
    # (Windows onefile: temp _MEIxxxxx / onedir: _internal; macOS .app: Contents/Frameworks)
    ROOT = Path(getattr(sys, '_MEIPASS', Path(sys.executable).resolve().parent))
else:
    ROOT = Path(__file__).resolve().parents[1]
BUNDLED_CONFIG_DIR = ROOT / 'config'
BUNDLED_DATA_DIR = ROOT / 'data'
if getattr(sys, 'frozen', False):
    if sys.platform == 'darwin':
        # macOS: ~/Library/Application Support/1688搜款大师
        USER_ROOT = Path.home() / 'Library' / 'Application Support' / APP_NAME
    else:
        _user_base = os.environ.get('APPDATA') or str(Path.home() / 'AppData' / 'Roaming')
        USER_ROOT = Path(_user_base) / APP_NAME
else:
    USER_ROOT = ROOT
CONFIG_DIR = USER_ROOT / 'config'
DATA_DIR = USER_ROOT / 'data'
EXPORT_DIR = USER_ROOT / 'exports'
SETTINGS_FILE = CONFIG_DIR / 'settings.json'
TITLE_BLACKLIST_FILE = DATA_DIR / 'title_blacklist.txt'
BRAND_BLACKLIST_FILE = DATA_DIR / 'brand_blacklist.txt'
ITEM_BLACKLIST_FILE = DATA_DIR / 'item_blacklist.txt'
DEFAULT_SETTINGS: 'dict[str, Any]' = {'account': '', 'remember_password': True, 'window_geometry': '1330x722', 'export_dir': '', 'interface': '接口2（1688信息全部为一件代发数据）', 'filter_interface': '接口1（需要手动过滑块，电脑上必须安装有【谷歌浏览器】）', 'image_search_endpoint': '', 'offer_detail_endpoint': '', 'cookie': '', 'province': '北京        110000', 'city': '北京        110100', 'pages': 1, 'extract_count': 2, 'image_pickup_rate_filter': False, 'image_min_pickup_rate_48h': 0, 'image_auto_parse': True, 'min_multiple': 1.2, 'max_multiple': 30, 'min_order': 1, 'max_freight': 6, 'max_delivery_hours': 48, 'min_pickup_rate_48h': 0, 'min_sales': 3, 'max_sales': 9999999, 'min_price': 4, 'max_price': 9999999, 'delay_seconds': 0, 'workers': 1, 'filter_duplicate_links': True, 'filter_title_blacklist': False, 'filter_brand_blacklist': False, 'filter_item_blacklist': False, 'filter_no_return': True, 'filter_no_dropship': True, 'auto_category_save': True, 'voice_prompt': True, 'x5sec': '', 'wash_max_freight': 5, 'wash_min_similarity': 85, 'wash_max_similarity': 100, 'wash_min_multiple': 0, 'wash_max_multiple': 100}
DEFAULT_TITLE_BLACKLIST = ['天堂', '小米米家', '米家', '3M', '乐高', '富光', '妙洁', '双立人', 'Simida', '绿林', '德力西', '太力', '碘化钾', '灯泡', '小米Max', '亏本', '肯德基', '老鼠药', '换购', '淘宝客', '淘客', '品牌', '赠品']
DEFAULT_BRAND_BLACKLIST = ['霍尼韦尔', '真彩', '茶花', '晨光', 'Simida', '小米Max', '肯德基', '唯品会', '淘宝客', '淘客', '品牌', '赠品']

def ensure_files() -> 'None':
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not SETTINGS_FILE.exists():
        bundled_settings = _read_bundled_settings()
        save_settings(bundled_settings or DEFAULT_SETTINGS)
    if not TITLE_BLACKLIST_FILE.exists():
        _copy_or_write(BUNDLED_DATA_DIR / 'title_blacklist.txt', TITLE_BLACKLIST_FILE, '\n'.join(DEFAULT_TITLE_BLACKLIST))
    if not BRAND_BLACKLIST_FILE.exists():
        _copy_or_write(BUNDLED_DATA_DIR / 'brand_blacklist.txt', BRAND_BLACKLIST_FILE, '\n'.join(DEFAULT_BRAND_BLACKLIST))
    if not ITEM_BLACKLIST_FILE.exists():
        _copy_or_write(BUNDLED_DATA_DIR / 'item_blacklist.txt', ITEM_BLACKLIST_FILE, '')

def _read_bundled_settings() -> 'dict[str, Any] | None':
    bundled = BUNDLED_CONFIG_DIR / 'settings.json'
    if bundled == SETTINGS_FILE or not bundled.exists():
        return
    try:
        loaded = json.loads(bundled.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(loaded, dict):
        return
    merged = DEFAULT_SETTINGS.copy()
    merged.update(loaded)
    return merged

def _copy_or_write(source: 'Path', target: 'Path', fallback: 'str') -> 'None':
    if source.exists() and source != target:
        try:
            target.write_text(source.read_text(encoding='utf-8', errors='ignore'), encoding='utf-8')
            return
        except OSError:
            pass
    target.write_text(fallback, encoding='utf-8')

def load_settings() -> 'dict[str, Any]':
    ensure_files()
    try:
        loaded = json.loads(SETTINGS_FILE.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        loaded = {}
    merged = DEFAULT_SETTINGS.copy()
    merged.update(loaded)
    return merged

def save_settings(settings: 'dict[str, Any]') -> 'None':
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding='utf-8')

def load_lines(path: 'Path') -> 'list[str]':
    ensure_files()
    text = path.read_text(encoding='utf-8', errors='ignore')
    return [line.strip() for line in text.splitlines() if line.strip()]

def save_lines(path: 'Path', lines: 'list[str]') -> 'None':
    path.write_text('\n'.join((line.strip() for line in lines if line.strip())), encoding='utf-8')

def import_legacy_setsoft(path: 'str | Path') -> 'dict[str, Any]':
    parser = configparser.ConfigParser()
    parser.optionxform = str
    parser.read(path, encoding='utf-8')
    settings = load_settings()
    edits = parser['编辑框'] if parser.has_section('编辑框') else {}
    combos = parser['组合框'] if parser.has_section('组合框') else {}
    mapping = {'编辑框_搜图提取数量': 'extract_count', '编辑框_搜图页': 'pages', '编辑框_搜图倍数大': 'max_multiple', '编辑框_搜图倍数小': 'min_multiple', '编辑框_起批量': 'min_order', '编辑框_过滤运费': 'max_freight', '编辑框_过滤发货时间': 'max_delivery_hours', '编辑框_过滤销量小': 'min_sales', '编辑框_过滤销量大': 'max_sales', '编辑框_过滤价格大': 'max_price', '编辑框_过滤价格小': 'min_price', '编辑框_过滤延迟': 'delay_seconds', '编辑框_过滤线程': 'workers', '编辑框_cookie暂放': 'cookie', '编辑框_1688数据反洗运费': 'wash_max_freight', '编辑框_1688数据反洗相似度小': 'wash_min_similarity', '编辑框_1688数据反洗相似度大': 'wash_max_similarity', '编辑框_1688数据反洗倍数小': 'wash_min_multiple', '编辑框_1688数据反洗倍数大': 'wash_max_multiple'}
    for old_key, new_key in mapping.items():
        if old_key in edits:
            settings[new_key] = _coerce_number(edits[old_key])
    if '组合框1' in combos:
        settings['interface'] = _combo_selected(combos['组合框1'])
    if '组合框_过滤接口选择' in combos:
        settings['filter_interface'] = _combo_selected(combos['组合框_过滤接口选择'])
    if '组合框_过滤省' in combos:
        settings['province'] = _combo_selected(combos['组合框_过滤省'])
    if '组合框_过滤市' in combos:
        settings['city'] = _combo_selected(combos['组合框_过滤市'])
    return settings

def _coerce_number(value: 'str') -> 'int | float | str':
    try:
        number = float(value)
    except ValueError:
        return value
    if number.is_integer():
        return int(number)
    return number

def _combo_selected(raw: 'str') -> 'str':
    parts = raw.split('<||>')
    tail = parts[-1].split('<|>')
    if tail:
        return tail[-1]
    return raw

