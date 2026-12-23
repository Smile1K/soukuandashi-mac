from __future__ import annotations
import csv
from pathlib import Path
from .models import ProductRow
IMAGE_SEARCH_HEADERS = ['原商品链接', '原标题', '原价格', '原销量', '原主图链接', '平台', '1688链接', '1688标题', '1688价格', '1688销量', '1688主图链接', '价格差', '倍数', '48小时揽收率', '相似度', '运行结果', '解析运费', '解析品牌', '解析货号', '解析一件代发', '解析发货时间', '解析24小时揽收率', '解析48小时揽收率', '解析支持面单', '解析7天无理由退换', '解析类目', '解析起批量', '解析诚信通', '解析运行结果']
FREIGHT_HEADERS = ['商品链接', '标题', '代发价', '销量', '运费', '品牌', '货号', '一件代发', '发货时间', '24小时揽收率', '48小时揽收率', '支持面单', '7天无理由退换', '类目', '起批量', '主图链接', '诚信通', '运行结果']

def export_image_search(path: 'Path', rows: 'list[ProductRow]') -> 'None':
    _write_csv(path, IMAGE_SEARCH_HEADERS, [row.image_search_export() for row in rows])

def append_image_search(path: 'Path', rows: 'list[ProductRow]') -> 'None':
    _append_csv(path, IMAGE_SEARCH_HEADERS, [row.image_search_export() for row in rows])

def export_freight(path: 'Path', rows: 'list[ProductRow]') -> 'None':
    _write_csv(path, FREIGHT_HEADERS, [row.freight_export() for row in rows])

def append_freight(path: 'Path', rows: 'list[ProductRow]') -> 'None':
    _append_csv(path, FREIGHT_HEADERS, [row.freight_export() for row in rows])

def _write_csv(path: 'Path', headers: 'list[str]', rows: 'list[list[str]]') -> 'None':
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='gbk', errors='replace') as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)

def _append_csv(path: 'Path', headers: 'list[str]', rows: 'list[list[str]]') -> 'None':
    path.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not path.exists() or path.stat().st_size == 0
    with path.open('a', newline='', encoding='gbk', errors='replace') as handle:
        writer = csv.writer(handle)
        if needs_header:
            writer.writerow(headers)
        writer.writerows(rows)

def read_legacy_csv(path: 'str | Path') -> 'tuple[list[str], list[dict[str, str]]]':
    source = Path(path)
    for encoding in ('gbk', 'utf-8-sig', 'utf-8'):
        try:
            with source.open('r', newline='', encoding=encoding) as handle:
                reader = csv.DictReader(handle)
        except UnicodeDecodeError:
            continue
        return reader.fieldnames or [], list(reader)
    with source.open('r', newline='', encoding='gbk', errors='replace') as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames or [], list(reader)

# WARNING: Decompyle incomplete
