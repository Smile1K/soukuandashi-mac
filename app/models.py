from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime

@dataclass
class ProductRow:
    source_url: 'str' = ''
    source_title: 'str' = ''
    source_price: 'str' = ''
    source_sales: 'str' = ''
    source_image: 'str' = ''
    platform: 'str' = '淘宝'
    offer_url: 'str' = ''
    offer_title: 'str' = ''
    offer_price: 'str' = ''
    offer_sales: 'str' = ''
    offer_image: 'str' = ''
    price_diff: 'str' = ''
    multiple: 'str' = ''
    similarity: 'str' = '不查询'
    freight: 'str' = ''
    brand: 'str' = ''
    item_no: 'str' = ''
    category: 'str' = ''
    min_order: 'str' = ''
    delivery_hours: 'str' = ''
    pickup_rate_24h: 'str' = ''
    pickup_rate_48h: 'str' = ''
    support_platforms: 'str' = ''
    seven_day_return: 'str' = ''
    seller_wangwang: 'str' = ''
    trust_pass: 'str' = ''
    consign_info_status: 'str' = ''
    result: 'str' = ''
    parse_freight: 'str' = ''
    parse_brand: 'str' = ''
    parse_item_no: 'str' = ''
    parse_seller_wangwang: 'str' = ''
    parse_delivery_hours: 'str' = ''
    parse_pickup_rate_24h: 'str' = ''
    parse_pickup_rate_48h: 'str' = ''
    parse_support_platforms: 'str' = ''
    parse_seven_day_return: 'str' = ''
    parse_category: 'str' = ''
    parse_min_order: 'str' = ''
    parse_trust_pass: 'str' = ''
    parse_result: 'str' = ''
    checked: 'bool' = True
    raw: 'dict' = field(default_factory=dict)
    def image_search_export(self) -> 'list[str]':
        return [self.source_url, self.source_title, self.source_price, self.source_sales, self.source_image, self.platform, self.offer_url, self.offer_title, self.offer_price, self.offer_sales, self.offer_image, self.price_diff, self.multiple, self.pickup_rate_48h, self.similarity, self.result, self.parse_freight, self.parse_brand, self.parse_item_no, self.parse_seller_wangwang, self.parse_delivery_hours, self.parse_pickup_rate_24h, self.parse_pickup_rate_48h, self.parse_support_platforms, self.parse_seven_day_return, self.parse_category, self.parse_min_order, self.parse_trust_pass, self.parse_result]

    def freight_export(self) -> 'list[str]':
        return [self.offer_url, self.offer_title, self.offer_price, self.offer_sales, self.freight, self.brand, self.item_no, self.seller_wangwang, self.delivery_hours, self.pickup_rate_24h, self.pickup_rate_48h, self.support_platforms, self.seven_day_return, self.category, self.min_order, self.offer_image, self.trust_pass, self.result]


@dataclass
class RunOptions:
    pages: 'int' = 1
    extract_count: 'int' = 2
    min_multiple: 'float' = 1.2
    max_multiple: 'float' = 30.0
    min_order: 'int' = 1
    max_freight: 'float' = 6.0
    max_delivery_hours: 'int' = 48
    min_pickup_rate_48h: 'float' = 0
    min_sales: 'int' = 3
    max_sales: 'int' = 9999999
    min_price: 'float' = 3.0
    max_price: 'float' = 9999999.0
    delay_seconds: 'float' = 0
    workers: 'int' = 1
    min_similarity: 'int' = 85
    max_similarity: 'int' = 100
    filter_duplicate_links: 'bool' = True
    filter_title_blacklist: 'bool' = False
    filter_brand_blacklist: 'bool' = False
    filter_item_blacklist: 'bool' = False
    filter_no_return: 'bool' = False
    filter_no_dropship: 'bool' = False

def timestamp_name(prefix: 'str', suffix: 'str'='.csv') -> 'str':
    now = datetime.now()
    return f'{prefix}{now.year}年{now.month}月{now.day}日{now.hour}时{now.minute}分{now.second}秒{suffix}'

