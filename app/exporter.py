from __future__ import annotations
import csv
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape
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

def export_freight_xlsx(path: 'Path', rows: 'list[ProductRow]') -> 'None':
    _write_xlsx(path, FREIGHT_HEADERS, [row.freight_export() for row in rows])

def export_image_search_xlsx(path: 'Path', rows: 'list[ProductRow]') -> 'None':
    _write_xlsx(path, IMAGE_SEARCH_HEADERS, [row.image_search_export() for row in rows])

def _col_letters(index: 'int') -> 'str':
    result = ''
    while index > 0:
        index, rem = divmod(index - 1, 26)
        result = chr(65 + rem) + result
    return result

def _write_xlsx(path: 'Path', headers: 'list[str]', rows: 'list[list[str]]') -> 'None':
    """纯标准库生成 Excel .xlsx（UTF-8，Excel / WPS 直接打开，不依赖 openpyxl）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    all_rows = [headers] + rows
    col_count = len(headers)
    sheet_parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                   '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for r_idx, values in enumerate(all_rows, start=1):
        sheet_parts.append('<row r="%d">' % r_idx)
        for c_idx in range(col_count):
            raw = str(values[c_idx]) if c_idx < len(values) and values[c_idx] is not None else ''
            if not raw:
                continue
            cell_ref = '%s%d' % (_col_letters(c_idx + 1), r_idx)
            sheet_parts.append('<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (cell_ref, _xml_escape(raw)))
        sheet_parts.append('</row>')
    sheet_parts.append('</sheetData></worksheet>')
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                     '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                     '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>')
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
               '</Relationships>')
    tmp = path.with_name(path.name + '.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', content_types)
        z.writestr('_rels/.rels', rels)
        z.writestr('xl/workbook.xml', workbook)
        z.writestr('xl/_rels/workbook.xml.rels', wb_rels)
        z.writestr('xl/worksheets/sheet1.xml', ''.join(sheet_parts))
    tmp.replace(path)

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
