from __future__ import annotations
import re
from .models import ProductRow, RunOptions

def to_float(value: 'str | int | float | None', default: 'float'=0) -> 'float':
    if value is None:
        return default
    text = str(value).strip().replace(',', '').replace('，', '')
    if not text or text in {'-', '不查询'}:
        return default
    multiplier = 1.0
    if '万' in text:
        multiplier = 10000.0
    elif '千' in text:
        multiplier = 1000.0
    text = text.replace('万', '').replace('千', '').replace('+', '')
    try:
        return float(text) * multiplier
    except ValueError:
        match = re.search('\\d+(?:\\.\\d+)?', text)
        if not match:
            return default
        return float(match.group(0)) * multiplier

def to_int(value: 'str | int | float | None', default: 'int'=0) -> 'int':
    return int(to_float(value, default))

def evaluate_row(row: 'ProductRow', options: 'RunOptions', title_blacklist: 'list[str]', brand_blacklist: 'list[str]', item_blacklist: 'list[str] | None'=None) -> 'ProductRow':
    existing_result = str(row.result or '').strip()
    if existing_result and existing_result != '解析完成':
        if not str(row.offer_title or '').strip():
            row.checked = False
            return row
    reasons = []
    price = to_float(row.offer_price)
    sales = to_int(row.offer_sales)
    freight = to_float(row.freight)
    has_multiple = bool(str(row.multiple).strip()) and str(row.multiple).strip() != '不查询'
    multiple = to_float(row.multiple, 1)
    delivery_hours = to_int(row.delivery_hours, options.max_delivery_hours)
    pickup_rate_48h_text = str(row.pickup_rate_48h or '').strip()
    pickup_rate_48h = to_float(row.pickup_rate_48h, 0)
    min_order = to_int(row.min_order, 1)
    if price < options.min_price or price > options.max_price:
        reasons.append('价格不符合')
    if sales < options.min_sales or sales > options.max_sales:
        reasons.append('销量不符合')
    if freight > options.max_freight:
        reasons.append('运费不符合')
    if delivery_hours > options.max_delivery_hours:
        reasons.append('发货时间不符合')
    if pickup_rate_48h_text and options.min_pickup_rate_48h > 0 and pickup_rate_48h < options.min_pickup_rate_48h:
        reasons.append('48小时揽收率不符合')
    if has_multiple:
        if multiple < options.min_multiple or multiple > options.max_multiple:
            reasons.append('倍数不符合')
    if min_order > options.min_order:
        reasons.append('起批量不符合')
    item_blacklist = item_blacklist or []
    if options.filter_title_blacklist and _contains_any(row.offer_title, title_blacklist):
        reasons.append('标题黑名单')
    if options.filter_brand_blacklist and _contains_any(row.brand, brand_blacklist):
        reasons.append('品牌黑名单')
    if options.filter_item_blacklist and _contains_any(row.item_no, item_blacklist):
        reasons.append('货号黑名单')
    if options.filter_no_return and not _is_supported(row.seven_day_return):
        reasons.append('不支持七天无理由退换')
    if options.filter_no_dropship and not _is_supported(row.seller_wangwang):
        reasons.append('不支持一件代发')
    row.checked = not reasons
    if row.checked:
        row.result = '符合要求'
        return row
    row.result = '、'.join(reasons)
    return row

def wash_row(row: 'ProductRow', settings: 'dict') -> 'ProductRow':
    reasons = []
    freight = to_float(row.freight)
    multiple = to_float(row.multiple)
    similarity = to_int(row.similarity, 0)
    if freight > to_float(settings.get('wash_max_freight'), 5):
        reasons.append('运费不符合')
    if multiple < to_float(settings.get('wash_min_multiple'), 0):
        reasons.append('倍数过小')
    if multiple > to_float(settings.get('wash_max_multiple'), 100):
        reasons.append('倍数过大')
    if row.similarity != '不查询':
        if similarity < to_int(settings.get('wash_min_similarity'), 85):
            reasons.append('相似度过低')
        if similarity > to_int(settings.get('wash_max_similarity'), 100):
            reasons.append('相似度过高')
    row.checked = not reasons
    if row.checked:
        row.result = '符合要求'
        return row
    row.result = '、'.join(reasons)
    return row

def _contains_any(text: 'str', needles: 'list[str]') -> 'bool':
    normalized = text.lower()
    return any((needle.lower() in normalized for needle in needles if needle))

def _is_supported(value: 'str') -> 'bool':
    text = str(value or '').strip().lower()
    if not text:
        return False
    if any((token in text for token in ('不支持', '不包', '不可', '不能', 'false', '否', '×', '✕'))):
        return False
    if text in {'0', 'n', 'no', 'none', 'null'}:
        return False
    return any((token in text for token in ('支持', 'true', 'yes', 'y', '是', '有', '1', '√', '✔', '✓', '一件代发', '先采后付', '七天', '7天', '无理由', '退换', '退货')))

