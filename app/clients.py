from __future__ import annotations
import json
import base64
import gzip
import hashlib
import http.cookiejar
import os
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape
from pathlib import Path
from typing import Callable
from .config import CONFIG_DIR
from .filters import to_float
from .models import ProductRow
from .cookies import load_cookie_json, strip_logged_out_markers
Log = Callable[[str], None]

class VerificationRequired(RuntimeError):
    def __init__(self, url: 'str', message: 'str'='需要登录或滑块验证') -> 'None':
        super().__init__(message)
        self.url = url


class ChromeDevTools:
    def __init__(self, port: 'int'=9222) -> 'None':
        self.port = port

    def search_1688(self, keyword: 'str', limit: 'int') -> 'list[dict[str, str]]':
        url = self._search_url(keyword)
        page = self._open_page(url)
        ws_url = page.get('webSocketDebuggerUrl')
        if not ws_url:
            raise RuntimeError('Chrome DevTools 页面没有 webSocketDebuggerUrl。')
        ws = _CDPWebSocket(ws_url)
        try:
            ws.call('Runtime.enable')
            ws.call('Page.enable')
            ws.call('Page.navigate', {'url': url})
            time.sleep(float(os.environ.get('ALI1688_SEARCH_WAIT', '6')))
            value = ws.evaluate(_extract_search_js(limit))
        finally:
            ws.close()
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, dict)]

    def extract_source_page(self, url: 'str') -> 'dict[str, str]':
        page = self._open_url(url)
        ws_url = page.get('webSocketDebuggerUrl')
        if not ws_url:
            raise RuntimeError('Chrome DevTools 页面没有 webSocketDebuggerUrl。')
        ws = _CDPWebSocket(ws_url)
        try:
            ws.call('Runtime.enable')
            ws.call('Page.enable')
            ws.call('Page.navigate', {'url': url})
            time.sleep(float(os.environ.get('SOURCE_PAGE_WAIT', '5')))
            value = ws.evaluate(_extract_source_js())
        finally:
            ws.close()
        if isinstance(value, dict):
            return value
        return {}

    def _search_url(self, keyword: 'str') -> 'str':
        query = urllib.parse.urlencode({'keywords': keyword, 'spm': 'a26352.b28411319/2508.searchbox.0'})
        return f'https://s.1688.com/selloffer/offer_search.htm?{query}'

    def _open_page(self, url: 'str') -> 'dict':
        pages = self._json(f'http://127.0.0.1:{self.port}/json')
        if not isinstance(pages, list):
            raise RuntimeError(f'Chrome 端口 {self.port} 未返回页面列表。')
        page = next((p for p in pages if p.get('type') == 'page' if 's.1688.com' in p.get('url', '')), None)
        if page:
            return page
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/json/new?{urllib.parse.quote(url, safe='')}", method='PUT')
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.loads(response.read().decode('utf-8', errors='replace'))
        except Exception:
            page = next((p for p in pages if p.get('type') == 'page'), None)
            if page:
                return page
            raise RuntimeError(f'无法连接 Chrome DevTools 端口 {self.port}。')

    def _open_url(self, url: 'str') -> 'dict':
        pages = self._json(f'http://127.0.0.1:{self.port}/json')
        if not isinstance(pages, list):
            raise RuntimeError(f'Chrome 端口 {self.port} 未返回页面列表。')
        parsed = urllib.parse.urlparse(url)
        host = parsed.netloc.lower()
        page = next((p for p in pages if p.get('type') == 'page' if host if host in p.get('url', '').lower()), None)
        if page:
            return page
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/json/new?{urllib.parse.quote(url, safe='')}", method='PUT')
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.loads(response.read().decode('utf-8', errors='replace'))
        except Exception:
            page = next((p for p in pages if p.get('type') == 'page'), None)
            if page:
                return page
            raise RuntimeError(f'无法连接 Chrome DevTools 端口 {self.port}。')

    def _json(self, url: 'str') -> 'object':
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                return json.loads(response.read().decode('utf-8', errors='replace'))
        except Exception as exc:
            raise RuntimeError(f'无法连接 Chrome DevTools 端口 {self.port}: {exc}') from exc


class Ali1688Client:
    def __init__(self, settings: 'dict', log: 'Log | None'=None) -> 'None':
        self.settings = settings
        self.log = log or (lambda _message: None)
        self._mtop_cookie_jar = http.cookiejar.CookieJar()

    def resolve_source(self, source_url: 'str') -> 'ProductRow':
        source_url = source_url.strip()
        row = ProductRow(source_url=source_url, platform=_platform_from_url(source_url), result='已导入')
        if _looks_image_url(source_url):
            row.source_image = source_url
            row.result = '已导入主图链接'
            return row
        if '1688.com' in source_url:
            row.result = '已导入1688链接'
            return row
        if 'taobao.com' in source_url or 'tmall.com' in source_url:
            resolved = self._resolve_source_taobao_query_backend(source_url)
            if resolved.source_image:
                resolved.result = '淘宝链接代理解析完成'
                return resolved
            resolved = self._resolve_source_original_backend(source_url)
            if resolved.source_image:
                resolved.result = '淘宝链接代理解析完成'
                return resolved
            row.result = '原版代理未返回主图，需要抓1688搜款大师的淘宝链接解析接口'
            row.checked = False
            return row
        row.result = '已导入，纯接口模式需要同时提供主图链接'
        return row

    def search_by_image(self, source_url: 'str', image_url: 'str') -> 'list[ProductRow]':
        endpoint = str(self.settings.get('image_search_endpoint') or '').strip()
        if not endpoint:
            rows = self._search_by_original_backend(source_url, image_url)
            if rows:
                return rows
            self.log('原版代理接口未返回同款；当前已关闭账号 Cookie、1688 MTOP 和 Chrome 9222 兜底。')
            return []
        payload = {'source_url': source_url, 'image_url': image_url, 'pages': self.settings.get('pages', 1), 'count': self.settings.get('extract_count', 2), 'cookie': self.settings.get('cookie', ''), 'interface': self.settings.get('interface', '')}
        try:
            data = self._request_json(endpoint, payload)
        except RuntimeError as exc:
            self.log(str(exc))
            return []
        rows = data.get('items', data if isinstance(data, list) else [])
        result = []
        for item in rows:
            row = ProductRow(source_url=source_url, source_title=str(item.get('source_title', '')), source_price=str(item.get('source_price', '')), source_sales=str(item.get('source_sales', '')), source_image=image_url or str(item.get('source_image', '')), platform=str(item.get('platform', '淘宝')), offer_url=str(item.get('offer_url', item.get('url', ''))), offer_title=str(item.get('title', item.get('offer_title', ''))), offer_price=str(item.get('price', item.get('offer_price', ''))), offer_sales=str(item.get('sales', item.get('offer_sales', ''))), offer_image=str(item.get('image', item.get('offer_image', ''))), similarity=str(item.get('similarity', '不查询')), pickup_rate_24h=_first_item_text(item, ('pickup_rate_24h', '24小时揽收率', '24h揽收率', '24h揽收', 'offerDelivery24hRate')), pickup_rate_48h=_first_item_text(item, ('pickup_rate_48h', '48小时揽收率', '48h揽收率', '48h揽收', 'offerDelivery48hRate')), support_platforms=_first_item_text(item, ('support_platforms', '支持面单', '面单支持', '支持平台')), raw=dict(item))
            self._fill_price_math(row)
            result.append(row)
            continue
        return result

    def ensure_offer_main_image(self, row: 'ProductRow') -> 'ProductRow':
        if _looks_offer_image_url(row.offer_image):
            row.offer_image = _normalize_image_url(row.offer_image)
            return row
        if not row.offer_url:
            return row
        try:
            detail = self._fetch_1688_offer_original_backend(row.offer_url)
        except Exception:
            return row
        if _looks_offer_image_url(detail.offer_image):
            row.offer_image = detail.offer_image
            if not row.offer_title:
                row.offer_title = detail.offer_title
        return row

    def _search_by_chrome(self, keyword: 'str', source_url: 'str', image_url: 'str') -> 'list[ProductRow]':
        port = int(to_float(self.settings.get('chrome_debug_port'), 9222))
        limit = int(to_float(self.settings.get('extract_count'), 2))
        try:
            chrome = ChromeDevTools(port=port)
            cards = chrome.search_1688(keyword, limit=max(limit, 1))
        except RuntimeError as exc:
            self.log(str(exc))
            return []
        rows = []
        for card in cards[:limit]:
            row = ProductRow(source_url=source_url, source_image=image_url, platform='1688', offer_url=card.get('offer_url', ''), offer_title=card.get('title', ''), offer_price=card.get('price', ''), offer_sales=card.get('sales', ''), offer_image=card.get('image', ''), category=card.get('category', ''), seller_wangwang=card.get('dropship', ''), seven_day_return=card.get('return_text', ''), delivery_hours=card.get('delivery_hours', ''), raw=card)
            self._fill_price_math(row)
            rows.append(row)
        self.log(f'Chrome 1688 搜款返回 {len(rows)} 条。')
        return rows

    def _search_by_original_backend(self, source_url: 'str', image_url: 'str') -> 'list[ProductRow]':
        pages = max(1, int(to_float(self.settings.get('pages'), 1)))
        limit = max(1, int(to_float(self.settings.get('extract_count'), 2)))
        candidate_limit = max(limit * 5, 20)
        servers = ['119.45.211.12', '1.13.249.176', '118.195.190.44', '146.56.225.116', '119.45.203.161']
        bodies = []
        for page_no in range(1, pages + 1):
            body = _original_backend_body(image_url, page_no=page_no)
            if not body:
                self.log('原版后端请求生成失败：主图链接过长。')
                return []
            bodies.append(body)
        def query_server(server: 'str') -> 'tuple[str, list[ProductRow], str]':
            url = f'http://{server}:8080/Get.php'
            rows = []
            try:
                for body in bodies:
                    request = _original_backend_request(url, body)
                    raw = self._open(request, timeout=8)
                    rows.extend(self.decode_original_backend_response(raw, source_url, image_url))
                    if len(_dedupe_rows(rows)) >= candidate_limit:
                        break
            except Exception as exc:
                return server, [], str(exc)
            result = _dedupe_rows(rows)[:candidate_limit]
            if result:
                return server, result, ''
            return server, [], '未返回同款'

        last_error = ''
        max_workers = min(len(servers), 3)
        executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix='original-1688')
        futures = [executor.submit(query_server, server) for server in servers]
        try:
            for future in as_completed(futures):
                server, result, error = future.result()
                if result:
                    for pending in futures:
                        pending.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    self.log(f'原版 1688 后端搜同款返回 {len(result)} 条候选。')
                    result
                    executor.shutdown(wait=False, cancel_futures=True)
                    return
                last_error = f'{server}: {error}'
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
        if last_error:
            self.log(f'原版 1688 后端未返回同款：{last_error}')
        return []

    def _resolve_source_original_backend(self, source_url: 'str') -> 'ProductRow':
        row = ProductRow(source_url=source_url, platform=_platform_from_url(source_url), result='已导入')
        body = _original_source_body(source_url)
        servers = ['146.56.225.116', '119.45.203.161', '119.45.211.12', '118.195.190.44', '1.13.249.176']
        for server in servers:
            url = f'http://{server}:8080/Get.php'
            try:
                raw = self._open(_original_backend_request(url, body), timeout=4)
                text = _decode_original_backend_text(raw)
                html = _decrypt_original_source_text(text)
                parsed = _source_from_text(html, source_url)
                if parsed.source_image:
                    return parsed
            except Exception as exc:
                self.log(f'原版淘宝解析失败：{exc}')
                continue
            try:
                if html.strip():
                    return row
            except Exception as exc:
                self.log(f'原版淘宝解析失败：{exc}')
                continue
        return row

    def _resolve_source_taobao_query_backend(self, source_url: 'str') -> 'ProductRow':
        row = ProductRow(source_url=source_url, platform=_platform_from_url(source_url), result='已导入')
        item_id = _source_item_id(source_url)
        if not item_id:
            row.result = '未提取到淘宝商品ID'
            row.checked = False
            return row
        try:
            body = _original_taobao_query_body(item_id)
        except RuntimeError as exc:
            row.result = str(exc)
            row.checked = False
            return row
        servers = ['1.13.185.69', '1.13.186.5', '118.195.189.200', '129.211.188.19', '129.211.214.88', '43.137.17.96', '118.195.140.74', '119.45.103.111', '146.56.216.221', '118.195.162.196']
        last_error = ''
        for server in servers:
            url = f'http://{server}:8880/query.php'
            try:
                raw = self._open(_original_1688_query_request(url, body), timeout=6)
                text = _decode_original_1688_query_text(raw)
                parsed = _source_from_original_taobao_query_text(text, source_url)
                if parsed.source_image:
                    return parsed
            except Exception as exc:
                last_error = str(exc)
                continue
            try:
                last_error = parsed.result or text[:120]
            except Exception as exc:
                last_error = str(exc)
                continue
        row.result = f'原版淘宝代理解析未返回主图：{last_error}'
        row.checked = False
        return row

    def _resolve_source_mtop(self, source_url: 'str') -> 'ProductRow':
        row = ProductRow(source_url=source_url, platform=_platform_from_url(source_url), result='已导入')
        item_id = _source_item_id(source_url)
        if not item_id:
            return row
        cookie_jar = http.cookiejar.CookieJar()
        payload = {}
        try:
            for _attempt in range(2):
                payload = self._taobao_detail_request(cookie_jar, source_url, item_id)
                ret = payload.get('ret') if isinstance(payload, dict) else []
                if ret:
                    if any(('TOKEN_EMPTY' in str(item) for item in ret)):
                        continue
                break
        except RuntimeError as exc:
            self.log(str(exc))
            return row
        if payload:
            if not any(('SUCCESS' in str(item) for item in payload.get('ret', []))):
                return row
        parsed = _source_from_mtop_payload(payload, source_url)
        if parsed.source_image:
            return parsed
        return row

    def _resolve_source_html(self, source_url: 'str') -> 'ProductRow':
        try:
            html = self._request_text(source_url)
        except RuntimeError as exc:
            self.log(str(exc))
            return ProductRow(source_url=source_url, platform=_platform_from_url(source_url), result='已导入')
        return _source_from_text(html, source_url)

    def _taobao_detail_request(self, cookie_jar: 'http.cookiejar.CookieJar', source_url: 'str', item_id: 'str') -> 'dict':
        app_key = '12574478'
        api = 'mtop.taobao.pcdetail.data.adjust'
        version = '1.0'
        endpoint = f'https://h5api.m.taobao.com/h5/{api}/{version}/'
        parsed = urllib.parse.urlparse(source_url)
        domain = (parsed.scheme or 'https') + '://' + (parsed.netloc or 'item.taobao.com')
        path_name = parsed.path or '/item.htm'
        query_params = urllib.parse.urlencode({'id': item_id})
        ex_params = {'id': item_id, 'queryParams': query_params, 'domain': domain, 'path_name': path_name, 'modules': 'skuCore', 'quantity': 1, 'lastQuantity': 1, 'uniqueId': ''}
        data = json.dumps({'id': item_id, 'detail_v': '3.3.2', 'exParams': json.dumps(ex_params, ensure_ascii=False, separators=(',', ':')), 'spm': '', 'utparam': json.dumps({'aplus_abtest': ''}, separators=(',', ':')), 'xxc': 'ad_ct'}, ensure_ascii=False, separators=(',', ':'))
        t = str(int(time.time() * 1000))
        settings_cookie = _settings_cookie_header(self.settings)
        sign = hashlib.md5(f'{_mtop_token(cookie_jar, settings_cookie)}&{t}&{app_key}&{data}'.encode()).hexdigest()
        query = urllib.parse.urlencode({'jsv': '2.4.5', 'appKey': app_key, 't': t, 'sign': sign, 'api': api, 'v': version, 'ttid': '202012@taobao_h5_9.17.0', 'isSec': '0', 'ecode': '0', 'AntiFlood': 'true', 'AntiCreep': 'true', 'H5Request': 'true', 'type': 'jsonp', 'dataType': 'jsonp', 'safariGoLogin': 'true', 'mainDomain': 'taobao.com', 'subDomain': 'm', 'prefix': 'h5api', 'getJSONP': 'true', 'callback': 'mtopjsonp1', 'data': data})
        headers = {'User-Agent': _user_agent(), 'Accept': '*/*', 'Accept-Language': 'zh-CN,zh;q=0.9', 'Referer': source_url, 'Sec-Fetch-Dest': 'script', 'Sec-Fetch-Mode': 'no-cors', 'Sec-Fetch-Site': 'same-site'}
        cookie_header = _combined_cookie_header(settings_cookie, cookie_jar)
        if cookie_header:
            headers['Cookie'] = cookie_header
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))
        request = urllib.request.Request(endpoint + '?' + query, headers=headers)
        try:
            with opener.open(request, timeout=6) as response:
                text = response.read().decode('utf-8', errors='replace')
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f'淘宝详情 MTOP HTTP {exc.code}: {endpoint}') from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f'淘宝详情 MTOP 请求失败: {exc.reason}') from exc
        return _json_from_jsonp(text)

    def _search_by_mtop(self, source_url: 'str', image_url: 'str') -> 'list[ProductRow]':
        if not image_url:
            return []
        pages = max(1, int(to_float(self.settings.get('pages'), 1)))
        limit = max(1, int(to_float(self.settings.get('extract_count'), 2)))
        cookie_jar = self._mtop_cookie_jar
        rows = []
        try:
            for page_no in range(1, pages + 1):
                payload = {}
                ret = None
                for attempt in range(3):
                    payload = self._mtop_request(cookie_jar, image_url, page_no, max(20, limit * 5))
                    ret = payload.get('ret') if isinstance(payload, dict) else None
                    if ret:
                        if any(('TOKEN_EMPTY' in str(item) for item in ret)):
                            continue
                    if ret:
                        if any(('FAIL_SYS_USER_VALIDATE' in str(item) or 'RGV587' in str(item) for item in ret)):
                            try:
                                cookie_jar.clear()
                            except Exception:
                                pass
                            time.sleep(1.2 + attempt * 0.8)
                            continue
                    break
                if ret:
                    if not any(('SUCCESS' in str(item) for item in ret)):
                        message = '；'.join((str(item) for item in ret or [])) or 'unknown'
                        challenge = ''
                        if isinstance(payload.get('data'), dict):
                            challenge = str(payload['data'].get('url') or '')
                        if challenge:
                            message = f'{message}；需要有效 1688 Cookie/x5sec'
                        self.log(f'1688 MTOP 搜同款失败：{message}')
                        break
                rows.extend(self._rows_from_mtop(payload, source_url, image_url))
                if len(rows) >= limit:
                    break
        except RuntimeError as exc:
            self.log(str(exc))
            return []
        result = _dedupe_rows(rows)[:max(limit * 5, 20)]
        if result:
            self.log(f'1688 MTOP 搜同款返回 {len(result)} 条候选。')
        return result

    def _mtop_request(self, cookie_jar: 'http.cookiejar.CookieJar', image_url: 'str', page_no: 'int', page_size: 'int') -> 'dict':
        app_key = '12574478'
        api = 'mtop.alibaba.1688.distribution.buyer.selection.search'
        version = '1.0'
        endpoint = f'https://h5api.m.1688.com/h5/mtop.cbu.distribute.selection.scenesearch/{version}/'
        scene = {'imageParam': {'imageAddress': image_url}, 'filter': [], 'sortModel': '', 'sceneCode': 'fxyx', 'searchMode': 'IMAGE_SEARCH'}
        data = json.dumps({'sceneSearchParamStr': json.dumps(scene, ensure_ascii=False, separators=(',', ':')), 'pageSize': page_size, 'pageIndex': page_no}, ensure_ascii=False, separators=(',', ':'))
        t = str(int(time.time() * 1000))
        settings_cookie = _settings_cookie_header(self.settings)
        sign = hashlib.md5(f'{_mtop_token(cookie_jar, settings_cookie)}&{t}&{app_key}&{data}'.encode()).hexdigest()
        query = urllib.parse.urlencode({'jsv': '2.7.0', 'appKey': app_key, 't': t, 'sign': sign, 'api': api, 'v': version, 'type': 'jsonp', 'dataType': 'jsonp', 'callback': 'mtopjsonp1', 'ecode': '1', 'AntiFlood': 'true', 'AntiCreep': 'true', 'H5Request': 'true', 'data': data})
        headers = {'User-Agent': _user_agent(), 'Accept': '*/*', 'Accept-Language': 'zh-CN,zh;q=0.9', 'Referer': 'https://air.1688.com/', 'Origin': 'https://air.1688.com', 'Sec-Fetch-Dest': 'script', 'Sec-Fetch-Mode': 'no-cors', 'Sec-Fetch-Site': 'same-site'}
        cookie_header = _combined_cookie_header(settings_cookie, cookie_jar)
        if cookie_header:
            headers['Cookie'] = cookie_header
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))
        request = urllib.request.Request(endpoint + '?' + query, headers=headers)
        try:
            with opener.open(request, timeout=20) as response:
                text = response.read().decode('utf-8', errors='replace')
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f'1688 MTOP HTTP {exc.code}: {endpoint}') from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f'1688 MTOP 请求失败: {exc.reason}') from exc
        return _json_from_jsonp(text)

    def _rows_from_mtop(self, payload: 'dict', source_url: 'str', image_url: 'str') -> 'list[ProductRow]':
        rows = []
        for offer in _mtop_offer_dicts(payload):
            offer_id = _first_text(offer, ['offerId', 'offer_id', 'id'])
            link = _first_text(offer, ['linkUrl', 'detailUrl', 'offerUrl', 'url'])
            offer_url = _normalize_offer_url(link, offer_id)
            title = _first_text(offer, ['title', 'simpleSubject', 'subject', 'name'])
            offer_image = _first_text(offer, ['offerPic', 'offerPicUrl', 'odPicUrl', 'imageUrl', 'picUrl', 'mainPic'])
            row = ProductRow(source_url=source_url, source_image=image_url, platform='1688', offer_url=offer_url, offer_title=_clean_text(title), offer_price=_first_text(offer, ['showbPrice', 'showPrice', 'price', 'priceDisplay']), offer_sales=_first_text(offer, ['blurDfSales', 'saleInfo', 'saleInYear', 'saleQuantity', 'soldOut', 'monthSold', 'bookedCount']), offer_image=_normalize_image_url(offer_image), category=_first_text(offer, ['categoryName', 'postCategory']), seller_wangwang=_first_text(offer, ['loginId', 'companyName', 'memberId', 'sellerLoginId']), min_order=_first_text(offer, ['minOrderQuantity', 'quantityBegin', 'beginAmount']), raw=offer)
            _apply_embedded_pickup_info(row, offer)
            labels = json.dumps(offer, ensure_ascii=False)
            row.seven_day_return = '支持' if '退货' in labels or '无理由' in labels else ''
            row.seller_wangwang = row.seller_wangwang or ('支持' if '一件代发' in labels or '先采后付' in labels else '')
            if not row.offer_url:
                continue
            if not row.offer_title:
                continue
            self._fill_price_math(row)
            rows.append(row)
            continue
        return rows

    def decode_original_backend_response(self, raw: 'bytes | str', source_url: 'str'='', image_url: 'str'='') -> 'list[ProductRow]':
        text = _decode_original_backend_text(raw)
        data = _json_from_jsonp(text)
        offers = data.get('data', {}).get('offerList', {}).get('offers', [])
        if not isinstance(offers, list):
            return []
        rows = []
        for offer in offers:
            if not isinstance(offer, dict):
                continue
            row = ProductRow(source_url=source_url, source_image=image_url, platform='1688', offer_url=_offer_url_from_original(offer), offer_title=_clean_text(str(offer.get('title') or offer.get('subject') or '')), offer_price=str(offer.get('price') or offer.get('priceDisplay') or ''), offer_sales=str(offer.get('saleQuantity') or offer.get('soldOut') or offer.get('monthSold') or ''), offer_image=_image_url_from_original(offer), category=str(offer.get('postCategory') or ''), seller_wangwang=str(offer.get('loginId') or offer.get('companyName') or ''), raw=offer)
            _apply_embedded_pickup_info(row, offer)
            labels = json.dumps(offer.get('commonPositionLabels') or {}, ensure_ascii=False)
            row.seven_day_return = '支持' if '无理由' in labels or '退货' in labels else ''
            self._fill_price_math(row)
            rows.append(row)
            continue
        return rows

    def fetch_1688_offer(self, offer_url: 'str') -> 'ProductRow':
        row = self._fetch_1688_offer_original_backend(offer_url)
        if row.offer_title:
            self._enrich_offer_consign_info(row)
            return row
        html = self._request_text(offer_url)
        title = _first_match(html, ['<title>\\s*(.*?)\\s*</title>', '"subject"\\s*:\\s*"(.*?)"', '"title"\\s*:\\s*"(.*?)"'])
        title = re.sub('[-_ ]*阿里巴巴.*$', '', title).strip()
        image = _first_match(html, ['"offerImgList"\\s*:\\s*\\[\\s*"(.*?)"', '"imageUrl"\\s*:\\s*"(.*?)"', '<meta\\s+property="og:image"\\s+content="(.*?)"'])
        price = _first_match(html, ['"price"\\s*:\\s*"?(?P<v>\\d+(?:\\.\\d+)?)', '"priceRange"\\s*:\\s*\\[\\s*\\{\\s*"price"\\s*:\\s*"?(?P<v>\\d+(?:\\.\\d+)?)', '"discountPrice"\\s*:\\s*"?(?P<v>\\d+(?:\\.\\d+)?)'])
        sales = _first_match(html, ['"saleQuantity"\\s*:\\s*"?(?P<v>\\d+)', '"soldOut"\\s*:\\s*"?(?P<v>\\d+)', '"monthSold"\\s*:\\s*"?(?P<v>\\d+)'])
        category = _first_match(html, ['"categoryName"\\s*:\\s*"(.*?)"'])
        brand = _first_match(html, ['"品牌"\\s*[:,]\\s*"(.*?)"', '"brand"\\s*:\\s*"(.*?)"'])
        item_no = _first_match(html, ['"货号"\\s*[:,]\\s*"(.*?)"', '"skuCode"\\s*:\\s*"(.*?)"', '"productCode"\\s*:\\s*"(.*?)"'])
        min_order = _first_match(html, ['"beginAmount"\\s*:\\s*"?(?P<v>\\d+)'])
        freight = _first_match(html, ['"freight"\\s*:\\s*"?(?P<v>\\d+(?:\\.\\d+)?)'])
        row = ProductRow(offer_url=offer_url, offer_title=_clean(title), offer_price=price, offer_sales=sales, freight=freight or '0', brand=_clean(brand), item_no=_clean(item_no), category=_clean(category), min_order=min_order or '1', delivery_hours='48', pickup_rate_24h=_first_match(html, ['24\\s*(?:小时|h)\\s*揽收率[^0-9]*([0-9]+(?:\\.[0-9]+)?%)', '24\\s*(?:小时|h)\\s*揽收[^0-9]*([0-9]+(?:\\.[0-9]+)?%)']), pickup_rate_48h=_first_match(html, ['48\\s*(?:小时|h)\\s*揽收率[^0-9]*([0-9]+(?:\\.[0-9]+)?%)', '48\\s*(?:小时|h)\\s*揽收[^0-9]*([0-9]+(?:\\.[0-9]+)?%)']), seven_day_return='支持', seller_wangwang='支持', trust_pass='1', offer_image=_clean(image).replace('\\/', '/'))
        row.result = '解析完成' if row.offer_title else '未解析到标题，可能需要登录 Cookie'
        if not row.offer_title:
            if _looks_verification_page(html, offer_url):
                raise VerificationRequired(offer_url)
        if row.offer_title:
            self._enrich_offer_consign_info(row)
        return row

    def _fetch_1688_offer_original_backend(self, offer_url: 'str') -> 'ProductRow':
        offer_id = _source_item_id(offer_url)
        if not offer_id:
            return ProductRow(offer_url=offer_url, result='未提取到1688商品ID', checked=False)
        body = _original_1688_query_body(offer_id)
        servers = ['1.13.185.69', '1.13.186.5', '118.195.189.200', '129.211.188.19', '129.211.214.88']
        last_error = ''
        for server in servers:
            url = f'http://{server}:8880/query.php'
            try:
                raw = self._open(_original_1688_query_request(url, body), timeout=6)
                text = _decode_original_1688_query_text(raw)
                row = _row_from_original_1688_query_text(text, offer_url)
                if row.offer_title:
                    return row
            except Exception as exc:
                last_error = str(exc)
                continue
            try:
                last_error = row.result or text[:120]
            except Exception as exc:
                last_error = str(exc)
                continue
        return ProductRow(offer_url=offer_url, result=f'原版1688解析接口未返回：{last_error}', checked=False)

    def _enrich_offer_consign_info(self, row: 'ProductRow') -> 'None':
        offer_id = _source_item_id(row.offer_url)
        if not offer_id:
            row.consign_info_status = '代发指标接口缺少offerId'
            return
        payload = {}
        try:
            payload = self._offer_consign_info_request(offer_id, row.offer_url)
        except RuntimeError as exc:
            row.consign_info_status = f'代发指标接口失败：{exc}'
            self.log(f'{row.consign_info_status}，{row.offer_url}')
            return
        _apply_offer_consign_info(row, payload)

    def _offer_consign_info_request(self, offer_id: 'str', offer_url: 'str') -> 'dict':
        app_key = '12574478'
        api = 'mtop.1688.mmga.offerdetail.service'
        version = '1.0'
        endpoint = f'https://h5api.m.1688.com/h5/{api}/{version}/'
        cookie_jar = self._mtop_cookie_jar
        settings_cookie = _settings_cookie_header(self.settings)
        data = _offer_consign_info_data(offer_id)
        last_payload = {}
        last_message = ''
        for attempt in range(3):
            t = str(int(time.time() * 1000))
            cookie_header = _combined_cookie_header(settings_cookie, cookie_jar)
            sign = hashlib.md5(f'{_mtop_token(cookie_jar, cookie_header)}&{t}&{app_key}&{data}'.encode()).hexdigest()
            query = urllib.parse.urlencode({'jsv': '2.7.4', 'appKey': app_key, 't': t, 'sign': sign, '_bx-login': 'new', 'api': api, 'v': version, 'dataType': 'jsonp', 'type': 'jsonp', 'timeout': '20000', 'callback': f'mtopjsonp{7 + attempt}', 'data': data}, quote_via=urllib.parse.quote)
            headers = {'User-Agent': _user_agent(), 'Accept': '*/*', 'Accept-Language': 'zh-CN,zh;q=0.9', 'Referer': offer_url, 'Sec-Fetch-Dest': 'script', 'Sec-Fetch-Mode': 'no-cors', 'Sec-Fetch-Site': 'same-site'}
            if cookie_header:
                headers['Cookie'] = cookie_header
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))
            request = urllib.request.Request(endpoint + '?' + query, data=b'', headers=headers, method='POST')
            try:
                with opener.open(request, timeout=10) as response:
                    text = response.read().decode('utf-8', errors='replace')
            except urllib.error.HTTPError as exc:
                raise RuntimeError(f'HTTP {exc.code}') from exc
            except urllib.error.URLError as exc:
                raise RuntimeError(f'请求失败: {exc.reason}') from exc
            payload = _json_from_jsonp(text)
            last_payload = payload
            ret = payload.get('ret') if isinstance(payload, dict) else None
            last_message = '；'.join((str(item) for item in ret or []))
            if ret:
                if any(('TOKEN_EMPTY' in str(item) for item in ret)):
                    settings_cookie = _combined_cookie_header(settings_cookie, cookie_jar)
                    if settings_cookie:
                        self.settings['cookie'] = settings_cookie
                    continue
            if ret:
                if any(('TOKEN_EXOIRED' in str(item) or 'TOKEN_EXPIRED' in str(item) for item in ret)):
                    settings_cookie = _combined_cookie_header(settings_cookie, cookie_jar)
                    if settings_cookie:
                        self.settings['cookie'] = settings_cookie
                    time.sleep(0.3)
                    continue
            if ret:
                if not any(('SUCCESS' in str(item) for item in ret)):
                    pass
            return payload
        try:
            return self._offer_consign_info_request_via_webview(offer_id, offer_url)
        except RuntimeError as exc:
            if last_message:
                raise RuntimeError(f'{last_message}；内置浏览器兜底失败：{exc}') from exc
            raise

    def _offer_consign_info_request_via_webview(self, offer_id: 'str', offer_url: 'str') -> 'dict':
        python_exec = _console_python()
        if getattr(sys, 'frozen', False):
            command = [python_exec, '--webview-consign', offer_url, offer_id]
        else:
            command = [python_exec, '-m', 'app.webview_consign_fetch', offer_url, offer_id]
        kwargs = {'capture_output': True, 'text': True, 'encoding': 'utf-8', 'errors': 'replace', 'timeout': 45}
        if not getattr(sys, 'frozen', False):
            kwargs['cwd'] = str(Path(__file__).resolve().parents[1])
        if os.name == 'nt' and hasattr(subprocess, 'CREATE_NO_WINDOW'):
            kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
        try:
            completed = subprocess.run(command, **kwargs)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('内置浏览器抓取超时') from exc
        if completed.returncode != 0:
            message = (completed.stderr or completed.stdout or '').strip()
            raise RuntimeError(message or f'进程退出码 {completed.returncode}')
        output = (completed.stdout or '').strip().splitlines()
        if not output:
            raise RuntimeError('内置浏览器未返回结果')
        try:
            payload = json.loads(output[-1])
        except json.JSONDecodeError as exc:
            raise RuntimeError(output[-1][:300]) from exc
        if not isinstance(payload, dict):
            raise RuntimeError('内置浏览器返回格式错误')
        if payload.get('ok') and isinstance(payload.get('res'), dict):
            return payload['res']
        raise RuntimeError(str(payload.get('error') or payload.get('err') or payload.get('stage') or payload))

    def close(self) -> 'None':
        pass

    def _request_json(self, endpoint: 'str', payload: 'dict') -> 'dict | list':
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        request = urllib.request.Request(endpoint, data=body, headers={'Content-Type': 'application/json', 'User-Agent': _user_agent()}, method='POST')
        text = self._open(request).decode('utf-8', errors='replace')
        return json.loads(text)

    def _request_text(self, url: 'str') -> 'str':
        headers = {'User-Agent': _user_agent(), 'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'}
        cookie = _settings_cookie_header(self.settings)
        if cookie:
            headers['Cookie'] = cookie
        request = urllib.request.Request(url, headers=headers)
        data = self._open(request, timeout=6)
        text = data.decode('utf-8', errors='replace')
        if _looks_verification_page(text, url):
            raise VerificationRequired(url)
        return text

    def fetch_1688_offer_with_retry(self, offer_url: 'str', verification_retries: 'int'=2) -> 'ProductRow':
        last_exc = None
        for attempt in range(verification_retries + 1):
            try:
                return self.fetch_1688_offer(offer_url)
            except VerificationRequired as exc:
                last_exc = exc
                if attempt >= verification_retries:
                    raise
                time.sleep(0.6 + attempt * 0.6)
                continue
        if last_exc is not None:
            raise last_exc
        return ProductRow(offer_url=offer_url, result='解析失败', checked=False)

    def _open(self, request: 'urllib.request.Request', timeout: 'float'=20) -> 'bytes':
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f'HTTP {exc.code}: {request.full_url}') from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f'请求失败: {request.full_url} {exc.reason}') from exc

    @staticmethod
    def _fill_price_math(row: 'ProductRow') -> 'None':
        source_price = to_float(row.source_price)
        offer_price = to_float(row.offer_price)
        if source_price:
            if offer_price:
                row.price_diff = _format_number(source_price - offer_price)
                row.multiple = _format_number(source_price / offer_price)


def parse_inputs(text: 'str') -> 'list[str]':
    urls = [match.group(0).strip().rstrip('，,。；;、)）]】?') for match in re.finditer('https?://[^\\s<>\'\\"]+', text)]
    if urls:
        return [url for url in urls if url]
    parts = re.split('[\\r\\n,，\\s]+', text)
    return [part.strip() for part in parts if part.strip()]

def row_from_legacy(raw: 'dict[str, str]') -> 'ProductRow':
    row = ProductRow(source_url=raw.get('原商品链接', ''), source_title=raw.get('原标题', ''), source_price=raw.get('原价格', ''), source_sales=raw.get('原销量', ''), source_image=raw.get('原主图链接', ''), platform=raw.get('平台', '淘宝'), offer_url=raw.get('1688链接', raw.get('商品链接', '')), offer_title=raw.get('1688标题', raw.get('标题', '')), offer_price=raw.get('1688价格', raw.get('价格', '')), offer_sales=raw.get('1688销量', raw.get('销量', '')), offer_image=raw.get('1688主图链接', raw.get('主图链接', '')), price_diff=raw.get('价格差', ''), multiple=raw.get('倍数', raw.get('价格倍数', '')), similarity=raw.get('相似度', '不查询'), freight=raw.get('运费', ''), brand=raw.get('品牌', ''), item_no=raw.get('货号', ''), category=raw.get('类目', ''), min_order=raw.get('起批量', raw.get('价格倍数', '')), delivery_hours=raw.get('发货时间', ''), pickup_rate_24h=raw.get('24小时揽收率', raw.get('24h揽收率', raw.get('24h揽收', ''))), pickup_rate_48h=raw.get('48小时揽收率', raw.get('48h揽收率', raw.get('48h揽收', ''))), support_platforms=raw.get('支持面单', raw.get('面单支持', raw.get('支持平台', ''))), seven_day_return=raw.get('7天无理由退换', raw.get('七天无理由退货', '')), seller_wangwang=raw.get('一件代发', ''), trust_pass=raw.get('诚信通', ''), result=raw.get('运行结果', ''), raw=raw)
    return row

def _first_item_text(item: 'dict', keys: 'tuple[str, ...]') -> 'str':
    for key in keys:
        value = item.get(key)
        if value is not None:
            text = str(value).strip()
            if not text:
                continue
            return text
    return ''

def _apply_embedded_pickup_info(row: 'ProductRow', payload: 'dict') -> 'None':
    values = _offer_consign_advise_values(payload)
    if values:
        row.pickup_rate_24h = _offer_pickup_rate(values, '24') or row.pickup_rate_24h
        row.pickup_rate_48h = _offer_pickup_rate(values, '48') or row.pickup_rate_48h
        row.support_platforms = _offer_support_platforms(payload) or row.support_platforms
    text = json.dumps(payload, ensure_ascii=False)
    pickup_rate_24h, pickup_rate_48h = _extract_pickup_rates(text)
    row.pickup_rate_24h = row.pickup_rate_24h or pickup_rate_24h
    row.pickup_rate_48h = row.pickup_rate_48h or pickup_rate_48h

def _first_match(text: 'str', patterns: 'list[str]') -> 'str':
    for pattern in patterns:
        match = re.search(pattern, text, re.I | re.S)
        if not match:
            continue
        if 'v' in match.groupdict():
            return unescape(match.group('v'))
        return unescape(match.group(1))
    return ''

def _extract_pickup_rates(text: 'str', fields: 'dict[str, str] | None'=None) -> 'tuple[str, str]':
    fields = fields or {}
    pickup_rate_24h = _first_non_empty_field(fields, ('24小时揽收率', '24h揽收率', '24h揽收', '24小时揽收'))
    pickup_rate_48h = _first_non_empty_field(fields, ('48小时揽收率', '48h揽收率', '48h揽收', '48小时揽收'))
    if not pickup_rate_24h:
        pickup_rate_24h = _first_match(text, ['24\\s*(?:小时|h)\\s*揽收率[:：=\\s"]*([0-9]+(?:\\.[0-9]+)?%)', '24\\s*(?:小时|h)\\s*揽收[:：=\\s"]*([0-9]+(?:\\.[0-9]+)?%)'])
    if not pickup_rate_48h:
        pickup_rate_48h = _first_match(text, ['48\\s*(?:小时|h)\\s*揽收率[:：=\\s"]*([0-9]+(?:\\.[0-9]+)?%)', '48\\s*(?:小时|h)\\s*揽收[:：=\\s"]*([0-9]+(?:\\.[0-9]+)?%)'])
    return pickup_rate_24h, pickup_rate_48h

def _first_non_empty_field(fields: 'dict[str, str]', names: 'tuple[str, ...]') -> 'str':
    for name in names:
        value = str(fields.get(name, '')).strip()
        if not value:
            continue
        return value
    return ''

def _clean(value: 'str') -> 'str':
    value = value.encode('utf-8', errors='ignore').decode('unicode_escape', errors='ignore')
    return re.sub('\\s+', ' ', unescape(value)).strip()

def _clean_text(value: 'str') -> 'str':
    return re.sub('\\s+', ' ', unescape(value)).strip()

def _format_number(value: 'float') -> 'str':
    return f'{value:.2f}'.rstrip('0').rstrip('.')

def _user_agent() -> 'str':
    return 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'

def _looks_image_url(value: 'str') -> 'bool':
    lower = value.lower()
    return lower.endswith(('.jpg', '.jpeg', '.png', '.webp', '.gif')) or 'alicdn.com' in lower

def _looks_source_product_url(value: 'str') -> 'bool':
    lower = value.lower()
    return any((domain in lower for domain in ('taobao.com', 'tmall.com', '1688.com', 'yangkeduo.com', 'jd.com')))

def _platform_from_url(value: 'str') -> 'str':
    lower = value.lower()
    if 'tmall.com' in lower:
        return '天猫'
    if 'taobao.com' in lower:
        return '淘宝'
    if '1688.com' in lower:
        return '1688'
    if 'jd.com' in lower:
        return '京东'
    if 'yangkeduo.com' in lower:
        return '拼多多'
    return '淘宝'

def _source_item_id(source_url: 'str') -> 'str':
    parsed = urllib.parse.urlparse(source_url)
    query = urllib.parse.parse_qs(parsed.query)
    for key in ('id', 'itemId', 'itemid'):
        if query.get(key):
            return query[key][0]
    match = re.search('(?:id|itemId|itemid)=(\\d+)', source_url)
    if match:
        return match.group(1)
    match = re.search('/(\\d+)\\.htm', parsed.path)
    if match:
        return match.group(1)
    return ''

def _source_from_mtop_payload(payload: 'dict', source_url: 'str') -> 'ProductRow':
    data = payload.get('data') if isinstance(payload, dict) else {}
    if isinstance(data, dict):
        http_data = data.get('httpData')
        if isinstance(http_data, str):
            try:
                parsed = json.loads(http_data)
                if isinstance(parsed, dict):
                    data = parsed
            except json.JSONDecodeError:
                pass
    title = _first_deep_path(data, [['normalItemResponse', 'item', 'title'], ['item', 'title']])
    price = _first_deep_path(data, [['normalItemResponse', 'itemPrice', 'promotionPrice', 'priceText'], ['normalItemResponse', 'itemPrice', 'originalPrice', 'priceText'], ['skuCore', 'sku2info', '0', 'subPrice', 'priceText'], ['skuCore', 'sku2info', '0', 'price', 'priceText'], ['skuCore', 'sku2info', '0', 'price', 'priceMoney']])
    sales = _first_deep_path(data, [['normalItemResponse', 'itemTrade', 'soldQuantityTotal'], ['itemTrade', 'soldQuantityTotal']])
    image = _first_deep_path(data, [['normalItemResponse', 'item', 'images', '0'], ['item', 'images', '0']])
    if not image:
        image = _first_deep_key(data, {'image', 'picUrl', 'mainPic', 'imageUrl'})
    return ProductRow(source_url=source_url, source_title=_clean_source_value(title), source_price=_clean_source_price(price), source_sales=_clean_source_value(sales), source_image=_normalize_image_url(_clean_source_value(image)), platform=_platform_from_url(source_url), result='已导入')

def _source_from_text(text: 'str', source_url: 'str') -> 'ProductRow':
    title = _first_match(text, ['"normalItemResponse"\\s*:\\s*\\{.*?"item"\\s*:\\s*\\{.*?"title"\\s*:\\s*"(.*?)"', '"title"\\s*:\\s*"(.*?)"', '<meta\\s+property=["\\\']og:title["\\\']\\s+content=["\\\'](.*?)["\\\']', '<title>\\s*(.*?)\\s*</title>'])
    price = _first_match(text, ['"promotionPrice"\\s*:\\s*\\{.*?"priceText"\\s*:\\s*"(.*?)"', '"originalPrice"\\s*:\\s*\\{.*?"priceText"\\s*:\\s*"(.*?)"', '"priceMoney"\\s*:\\s*"?(\\d+(?:\\.\\d+)?)', '[¥￥]\\s*(\\d+(?:\\.\\d+)?)'])
    sales = _first_match(text, ['"soldQuantityTotal"\\s*:\\s*"?([^",}]+)', '"soldCount"\\s*:\\s*"?([^",}]+)', '(\\d+(?:\\.\\d+)?\\s*万?\\+?\\s*人付款)'])
    image = _first_match(text, ['"images"\\s*:\\s*\\[\\s*"(.*?)"', '"picUrl"\\s*:\\s*"(.*?)"', '"imageUrl"\\s*:\\s*"(.*?)"', '<meta\\s+property=["\\\']og:image["\\\']\\s+content=["\\\'](.*?)["\\\']', '(https?:\\\\?/\\\\?/[^"\\\']+(?:alicdn|tbcdn)[^"\\\']+\\.(?:jpg|jpeg|png|webp)[^"\\\']*)'])
    title = _clean_source_title(title)
    price = _clean_source_price(price)
    sales = _clean_source_sales(sales)
    image = _normalize_image_url(_clean_source_value(image))
    if _looks_source_block_page(text, title):
        title = price = sales = image = ''
    return ProductRow(source_url=source_url, source_title=title, source_price=price, source_sales=sales, source_image=image, platform=_platform_from_url(source_url), result='已导入')

def _first_deep_path(root: 'object', paths: 'list[list[str]]') -> 'str':
    for path in paths:
        value = root
        for part in path:
            if isinstance(value, dict):
                value = value.get(part)
            elif isinstance(value, list) and part.isdigit():
                index = int(part)
                value = value[index] if index < len(value) else None
            else:
                value = None
            if value is None:
                break
        if value not in (None, ''):
            return str(value)
    return ''

def _first_deep_key(root: 'object', keys: 'set[str]') -> 'str':
    if isinstance(root, dict):
        for key, value in root.items():
            if key not in keys:
                continue
            if value in (None, ''):
                continue
            if isinstance(value, list):
                if value:
                    return str(value[0])
                return ''
            return str(value)
        for value in root.values():
            found = _first_deep_key(value, keys)
            if not found:
                continue
            return found
        return ''
    if isinstance(root, list):
        for item in root:
            found = _first_deep_key(item, keys)
            if not found:
                continue
            return found
    return ''

def _clean_source_value(value: 'str') -> 'str':
    value = str(value or '').strip().replace('\\/', '/')
    if '\\u' in value or '\\x' in value:
        value = value.encode('utf-8', errors='ignore').decode('unicode_escape', errors='ignore')
    return re.sub('\\s+', ' ', unescape(value)).strip()

def _clean_source_title(value: 'str') -> 'str':
    value = _clean_source_value(value)
    return re.sub('[-_ ]*(淘宝网|天猫|Taobao.*)$', '', value, flags=re.I).strip()

def _clean_source_price(value: 'str') -> 'str':
    value = _clean_source_value(value)
    match = re.search('\\d+(?:\\.\\d+)?', value.replace(',', ''))
    if match:
        return match.group(0)
    return value

def _clean_source_sales(value: 'str') -> 'str':
    value = _clean_source_value(value)
    return value.replace('人付款', '').strip()

def _looks_source_block_page(text: 'str', title: 'str') -> 'bool':
    low_title = title.lower()
    if 'taobao malaysia' in low_title or '淘宝首页' in title or '淘宝网 - 淘' in title:
        return True
    if ('login' in text.lower() or '验证码' in text or '滑块' in text) and not re.search('"normalItemResponse"|soldQuantityTotal|promotionPrice', text):
        return True
    return False

def _looks_verification_page(text: 'str', url: 'str'='') -> 'bool':
    lower_url = str(url or '').lower()
    lower_text = str(text or '').lower()
    has_normal_item = bool(re.search('"normalItemResponse"|soldQuantityTotal|promotionPrice|商品标题=|window\\\\.__initData', text))
    strong_markers = ['拖动滑块', '请完成验证', 'slide to verify', 'drag the slider', 'nc_1_n1z', 'baxia-dialog', 'aliyunCaptcha', 'captcha-wrapper', 'verify-bar', 'sec-login', '安全验证', '验证码']
    if any((marker.lower() in lower_text for marker in strong_markers)):
        return not has_normal_item
    if any((token in lower_url for token in ('punish', 'captcha', '/member/signin', 'login.1688.com', 'login.alibaba.com', 'login.taobao.com'))):
        return not has_normal_item and any((marker.lower() in lower_text for marker in ('登录', 'sign in', '验证码', '滑块', '验证')))
    return False

def _decode_original_backend_text(raw: 'bytes | str') -> 'str':
    data = raw.encode('ascii') if isinstance(raw, str) else raw
    decoded = gzip.decompress(base64.b64decode(data.strip()))
    return decoded.decode('gb18030', errors='replace')

def _json_from_jsonp(text: 'str') -> 'dict':
    text = text.strip()
    match = re.search('^[^(]*\\((.*)\\)\\s*;?\\s*$', text, re.S)
    payload = match.group(1) if match else text
    value = json.loads(payload)
    if isinstance(value, dict):
        return value
    return {}

def _offer_url_from_original(offer: 'dict') -> 'str':
    offer_id = str(offer.get('id') or offer.get('offerId') or '')
    if offer_id:
        return f'https://detail.1688.com/offer/{offer_id}.html'
    return str(offer.get('detailUrl') or offer.get('offerUrl') or '')

def _image_url_from_original(offer: 'dict') -> 'str':
    candidates = []
    def add(key: 'str', value: 'object', base_score: 'int'=0) -> 'None':
        text = str(value or '').strip()
        if not text:
            return
        score = base_score + _image_key_score(key) + _image_value_score(text)
        candidates.append((score, key, text))

    preferred_keys = ('mainPic', 'mainPicUrl', 'mainImage', 'mainImageUrl', 'offerPic', 'offerPicUrl', 'offerImage', 'offerImageUrl', 'imageUrl', 'imgUrl', 'picUrl', 'picURL', 'coverImage', 'coverImageUrl', 'whiteBackgroundImage')
    for index, key in enumerate(preferred_keys):
        add(key, offer.get(key), 100 - index)
    props = str(offer.get('extendProperties') or '')
    for key in ('offer_image', 'main_pic', 'main_image', 'offer_pic', 'white_background_images'):
        match = re.search(f'{re.escape(key)}:([^\\x1d,;]+)', props)
        if match:
            add(key, match.group(1), 90)
    _collect_image_candidates(offer, candidates)
    for _score, _key, value in sorted(candidates, key=(lambda item: item[0]), reverse=True):
        normalized = _normalize_image_url(value)
        if not _looks_offer_image_url(normalized):
            continue
        return normalized
    return ''

def _normalize_image_url(value: 'str') -> 'str':
    value = unescape(value.strip().replace('\\/', '/'))
    if not value:
        return ''
    parts = value.split()
    if not parts:
        return ''
    value = parts[0].strip('"\'')
    if not value:
        return ''
    value = re.sub('([?&])(spm|scene|from|referer|x-oss-process)=[^&]+&?', '\\1', value)
    value = re.sub('[?&]$', '', value)
    if value.startswith('//'):
        value = 'https:' + value
    if value.startswith('http://') or value.startswith('https://'):
        return _normalize_1688_image_variant(value)
    if value.startswith('img/') or value.startswith('1688offer/'):
        return _normalize_1688_image_variant('https://cbu01.alicdn.com/' + value)
    return value

def _normalize_1688_image_variant(value: 'str') -> 'str':
    value = value.replace('http://', 'https://', 1)
    value = re.sub('(\\.(?:jpg|jpeg|png))_\\.webp$', '\\1', value, flags=re.I)
    value = re.sub('(\\.(?:jpg|jpeg|png))_\\d+x\\d+(?:q\\d+)?\\.(?:jpg|jpeg|png|webp)$', '\\1', value, flags=re.I)
    value = re.sub('(\\.(?:jpg|jpeg|png))_\\d+x\\d+q\\d+\\.jpg$', '\\1', value, flags=re.I)
    return value

def _collect_image_candidates(value: 'object', candidates: 'list[tuple[int, str, str]]', parent_key: 'str'='', depth: 'int'=0) -> 'None':
    if depth > 4:
        return
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            if isinstance(child, str) and _image_key_score(key_text) > 0:
                candidates.append((_image_key_score(key_text) + _image_value_score(child), key_text, child))
            else:
                _collect_image_candidates(child, candidates, key_text, depth + 1)
        return
    if isinstance(value, list):
        for child in value[:20]:
            _collect_image_candidates(child, candidates, parent_key, depth + 1)
        return
    if isinstance(value, str):
        if _looks_offer_image_url(_normalize_image_url(value)):
            candidates.append((_image_key_score(parent_key) + _image_value_score(value), parent_key, value))

def _image_key_score(key: 'str') -> 'int':
    key = key.lower()
    score = 0
    if any((token in key for token in ('main', '主图'))):
        score += 90
    if any((token in key for token in ('offerpic', 'offerimage', 'offer_image', '商品图'))):
        score += 80
    if any((token in key for token in ('image', 'img', 'pic', 'photo', 'cover'))):
        score += 50
    if 'white' in key or 'background' in key or '白底' in key:
        score -= 30
    if any((token in key for token in ('logo', 'icon', 'avatar', 'head', 'shop', 'seller', 'brand'))):
        score -= 100
    return score

def _image_value_score(value: 'str') -> 'int':
    text = value.lower()
    score = 0
    if 'cbu01.alicdn.com/img/ibank' in text:
        score += 70
    elif 'alicdn.com' in text:
        score += 40
    if re.search('o1cn|tb\\d|imgextra|ibank', text):
        score += 20
    if re.search('_\\d+x\\d+|\\.webp|search|sum|thumb', text):
        score -= 8
    if any((token in text for token in ('logo', 'icon', 'avatar', 'loading', 'blank', 'transparent', 'noimage', 'no_img'))):
        score -= 100
    return score

def _looks_offer_image_url(value: 'str') -> 'bool':
    text = str(value or '').strip().lower()
    if not text:
        return False
    if any((token in text for token in ('logo', 'icon', 'avatar', 'loading', 'blank', 'transparent', 'noimage', 'no_img'))):
        return False
    if 'alicdn.com' not in text and 'cbu01' not in text and not text.startswith(('img/', '1688offer/')):
        return False
    return bool(re.search('\\.(jpg|jpeg|png|webp)(?:$|[?#])', text))

_ORIGINAL_BACKEND_KEY = b'8bdc50c6455da72f3eb926e44cb8622d'
_SOURCE_BACKEND_KEY = b'ab20380090b7345e0'

def _original_backend_request(url: 'str', body: 'str') -> 'urllib.request.Request':
    return urllib.request.Request(url, data=body.encode('ascii'), headers={'Connection': 'Keep-Alive', 'Content-Type': 'application/x-www-form-urlencoded; Charset=UTF-8', 'Accept': '*/*', 'Accept-Language': 'zh-cn', 'Referer': url, 'User-Agent': 'Mozilla/4.0 (compatible; MSIE 9.0; Windows NT 6.1)'}, method='POST')

_ORIGINAL_1688_QUERY_STREAM = bytes.fromhex('4c07bc8a4168f31d2b11bba3f3b8bbadbe22a73a89478469774d0bdbcba59b1b58aa8f007a034b')
_ORIGINAL_TAOBAO_QUERY_ITEMID_STREAM = bytes.fromhex('4c07bc8a4168f31d2b11bba3f3b8bbadbe22a73a')
_ORIGINAL_TAOBAO_QUERY_SUFFIX = bytes.fromhex('af33fd1912707fb9bad0fa7132c9e27e543a717956627131d29a')

def _original_1688_query_body(offer_id: 'str') -> 'str':
    plain = f'itemid={offer_id}&type=1688&cache=1&'.encode('ascii')
    if len(plain) > len(_ORIGINAL_1688_QUERY_STREAM):
        raise RuntimeError('1688商品ID过长，无法生成原版解析请求')
    return bytes((value ^ _ORIGINAL_1688_QUERY_STREAM[index] for index, value in enumerate(plain))).hex().upper()

def _original_taobao_query_body(item_id: 'str') -> 'str':
    plain = f'itemid={item_id}'.encode('ascii')
    if len(plain) != len(_ORIGINAL_TAOBAO_QUERY_ITEMID_STREAM):
        raise RuntimeError('当前原版淘宝代理接口仅支持13位淘宝商品ID')
    prefix = bytes((value ^ _ORIGINAL_TAOBAO_QUERY_ITEMID_STREAM[index] for index, value in enumerate(plain)))
    return (prefix + _ORIGINAL_TAOBAO_QUERY_SUFFIX).hex().upper()

def _original_1688_query_request(url: 'str', body: 'str') -> 'urllib.request.Request':
    return urllib.request.Request(url, data=body.encode('ascii'), headers={'Connection': 'Keep-Alive', 'Content-Type': 'application/x-www-form-urlencoded; Charset=UTF-8', 'Accept': '*/*', 'Accept-Language': 'zh-cn', 'Referer': url, 'User-Agent': 'Mozilla/4.0 (compatible; MSIE 9.0; Windows NT 6.1)'}, method='POST')

def _decode_original_1688_query_text(raw: 'bytes') -> 'str':
    data = raw
    if data.startswith(b'\x1f\x8b'):
        data = gzip.decompress(data)
    return data.decode('gb18030', errors='replace')

def _row_from_original_1688_query_text(text: 'str', offer_url: 'str') -> 'ProductRow':
    payload = text.split('|', 1)[1] if '|' in text else text
    fields = {}
    for part in payload.split('&'):
        if '=' not in part:
            continue
        key, value = part.split('=', 1)
        fields[key.strip()] = value.strip()
    pickup_rate_24h, pickup_rate_48h = _extract_pickup_rates(text, fields)
    row = ProductRow(offer_url=offer_url, offer_title=fields.get('商品标题', ''), offer_price=fields.get('价格', ''), offer_sales=fields.get('销量', ''), freight=fields.get('运费', ''), brand=fields.get('品牌', ''), item_no=fields.get('货号', ''), seller_wangwang=fields.get('代发', ''), delivery_hours=fields.get('发货时间', ''), pickup_rate_24h=pickup_rate_24h, pickup_rate_48h=pickup_rate_48h, seven_day_return=fields.get('七天无理由退换', ''), category=fields.get('类目名', ''), min_order=fields.get('起批量', ''), offer_image=_normalize_image_url(fields.get('主图', '')), trust_pass=fields.get('诚信通', ''), raw={'backend_text': text, **fields})
    if row.offer_title:
        row.result = '解析完成'
        return row
    if '未查询到' in text:
        row.result = '原版1688解析接口未查询到对应数据'
        row.checked = False
        return row
    row.result = text.strip()[:120] or '原版1688解析接口未返回'
    row.checked = False
    return row

def _source_from_original_taobao_query_text(text: 'str', source_url: 'str') -> 'ProductRow':
    payload = text.split('|', 1)[1] if '|' in text else text
    fields = {}
    for part in payload.split('&'):
        if '=' not in part:
            continue
        key, value = part.split('=', 1)
        fields[key.strip()] = value.strip()
    row = ProductRow(source_url=source_url, source_title=fields.get('商品标题', ''), source_price=fields.get('价格', ''), source_sales=fields.get('销量', ''), source_image=_normalize_image_url(fields.get('主图链接', '')), platform=_platform_from_url(source_url), raw={'backend_text': text, **fields})
    if row.source_image:
        row.result = '淘宝链接代理解析完成'
        return row
    if '未查询到' in text:
        row.result = '原版淘宝代理接口未查询到对应数据'
        row.checked = False
        return row
    row.result = text.strip()[:120] or '原版淘宝代理接口未返回'
    row.checked = False
    return row

def _original_backend_body(image_url: 'str', page_no: 'int'=1) -> 'str':
    plain = f'from=1688-soutu1&leixing=caiji&cache=1&gzip=1&cdx=&bianma=utf8&pNum={page_no}&imag={image_url}&cookie='.encode('utf-8')
    return _rc4(_ORIGINAL_BACKEND_KEY, plain).hex().upper()

def _original_source_body(source_url: 'str', cookie: 'str'='') -> 'str':
    plain = f'from=qq-xq&leixing=caiji&cache=1&gzip=1&cdx=false&bianma=utf8&api=pc-get&v=2.0&data={source_url}&cookie={cookie}'.encode('utf-8')
    return _rc4(_ORIGINAL_BACKEND_KEY, plain).hex().upper()

def _decrypt_original_source_text(text: 'str') -> 'str':
    if not re.fullmatch('[0-9A-Fa-f]+', text.strip()):
        return text
    data = bytes.fromhex(text.strip())
    return _rc4(_SOURCE_BACKEND_KEY, data).decode('utf-8', errors='replace')

def _rc4(key: 'bytes', data: 'bytes') -> 'bytes':
    state = list(range(256))
    j = 0
    for i in range(256):
        j = j + state[i] + key[i % len(key)] & 255
        state[i], state[j] = state[j], state[i]
    output = bytearray()
    i = j = 0
    for value in data:
        i = i + 1 & 255
        j = j + state[i] & 255
        state[i], state[j] = state[j], state[i]
        output.append(value ^ state[state[i] + state[j] & 255])
    return bytes(output)

def _settings_cookie_header(settings: 'dict') -> 'str':
    cookie = str(settings.get('cookie') or '').strip()
    x5sec = str(settings.get('x5sec') or '').strip()
    if x5sec and '=' not in x5sec:
        x5sec = f'x5sec={x5sec}'
    disk_cookie = _disk_cookie_header()
    return strip_logged_out_markers(_merge_cookie_headers(cookie, x5sec, disk_cookie))

def _disk_cookie_header() -> 'str':
    cookies_json = load_cookie_json(CONFIG_DIR / 'cookies.json')
    cookie_txt = _read_text_if_exists(CONFIG_DIR / 'login_browser_cookie.txt')
    return _merge_cookie_headers(cookies_json, cookie_txt)

def _read_text_if_exists(path: 'Path') -> 'str':
    try:
        if path.exists():
            return path.read_text(encoding='utf-8', errors='ignore').strip()
    except OSError:
        pass
    return ''

def _console_python() -> 'str':
    executable = Path(sys.executable)
    if executable.name.lower() == 'pythonw.exe':
        candidate = executable.with_name('python.exe')
        if candidate.exists():
            return str(candidate)
    return str(executable)

def _combined_cookie_header(settings_cookie: 'str', cookie_jar: 'http.cookiejar.CookieJar') -> 'str':
    jar_cookie = '; '.join((f'{cookie.name}={cookie.value}' for cookie in cookie_jar if cookie.name if cookie.value))
    return _merge_cookie_headers(settings_cookie, jar_cookie)

def _merge_cookie_headers(*headers: 'str') -> 'str':
    pairs = {}
    for header in headers:
        for part in str(header or '').split(';'):
            if '=' not in part:
                continue
            name, value = part.split('=', 1)
            pairs[name.strip()] = value.strip()
    return '; '.join((f'{name}={value}' for name, value in pairs.items() if name if value))

def _mtop_token(cookie_jar: 'http.cookiejar.CookieJar', cookie_header: 'str'='') -> 'str':
    match = re.search('(?:^|;\\s*)_m_h5_tk=([^;]+)', cookie_header)
    if match:
        return match.group(1).split('_', 1)[0]
    for cookie in cookie_jar:
        if cookie.name == '_m_h5_tk':
            return cookie.value.split('_', 1)[0]
    return ''

def _offer_consign_info_data(offer_id: 'str') -> 'str':
    mmga_request = {'serviceName': 'offerPCConsignInfoService', 'offerId': int(offer_id), 'isDistribution': True, 'buyerOnlineCrowds': ['buyer_crowd_ede01477'], 'offerModelSign': {'isBuyerProtection': True, 'isWeChatSupply': True, 'isConsignMarketOffer': True, 'isCrossBorderOffer': True, 'isSupportMix': True, 'isOnePsale': True, 'isSupplyStockOffer': True, 'hasFreightTemplate': True, 'isQualityProtectOffer': True, 'isSsbxsfh': True, 'isGovCouponOfferInOD': False, 'hasSearchPicture': True, 'hasWhitePicInOffer': True, 'hasOrder': True, 'isTbDistributionOffer': True, 'isToKuaiShou': True, 'isAegisTrade': True, 'isSupplyProcessOffer': True, 'isHtqqItem': True, 'isKJFreeShipping': True, 'isToTikTok': True, 'isBestOffer': True, 'isQuickBackSceneOffer': True, 'isSkuTradeSupported': True, 'isSearchOffer': True, 'isCBDistribution': True, 'isOpenOffer': True, 'isCndOffer': True, 'isAlipaySupported': True, 'isGpfOffer': True, 'isDistributionPriceUpgrade': True, 'isSupportStock': True, 'isSupportVideo': True, 'isPopularOffer': True, 'hasSendGoodsAddress': True}}
    return json.dumps({'mmgaRequest': mmga_request}, ensure_ascii=False, separators=(',', ':'))

def _apply_offer_consign_info(row: 'ProductRow', payload: 'dict') -> 'None':
    values = _offer_consign_advise_values(payload)
    if not values:
        row.consign_info_status = '代发指标接口返回空数据'
        return
    row.pickup_rate_24h = _offer_pickup_rate(values, '24') or row.pickup_rate_24h
    row.pickup_rate_48h = _offer_pickup_rate(values, '48') or row.pickup_rate_48h
    row.support_platforms = _offer_support_platforms(payload) or row.support_platforms
    row.consign_info_status = '' if row.pickup_rate_24h or row.pickup_rate_48h else '代发指标接口已返回，但未包含揽收率'
    if row.raw is None or not isinstance(row.raw, dict):
        row.raw = {}
    row.raw['offerPCConsignInfoService'] = payload

def _offer_consign_advise_values(payload: 'dict') -> 'dict[str, str]':
    values = {}
    for item in _offer_consign_advise_list(payload):
        key = str(item.get('key') or '').strip()
        name = str(item.get('name') or '').strip()
        value = str(item.get('value') or '').strip()
        if key and value:
            values[key] = value
        if not name:
            continue
        if value:
            values[name] = value
    return values

def _offer_pickup_rate(values: 'dict[str, str]', hours: 'str') -> 'str':
    exact_names = f'offerDelivery{hours}hRate', f'{hours}h揽收率', f'{hours}h揽收', f'{hours}小时揽收率', f'{hours}小时揽收'
    for name in exact_names:
        value = str(values.get(name) or '').strip()
        if not value:
            continue
        return value
    for name, value in values.items():
        text = str(name or '')
        value = str(value or '').strip()
        if not value:
            continue
        if hours not in text:
            continue
        if '揽收' not in text and 'Delivery' not in text:
            if 'delivery' not in text:
                continue
        return value
    return ''

def _offer_consign_advise_list(payload: 'dict') -> 'list[dict]':
    for item in _walk_dicts(payload):
        advise_list = item.get('adviseList')
        if isinstance(advise_list, list):
            return [entry for entry in advise_list if isinstance(entry, dict)]
    return []

def _offer_support_platforms(payload: 'dict') -> 'str':
    names = []
    for item in _walk_dicts(payload):
        support_list = item.get('supportList')
        if isinstance(support_list, list):
            for support in support_list:
                if not isinstance(support, dict):
                    continue
                name = str(support.get('name') or '').strip()
                if name:
                    if '?' in name or '�' in name:
                        continue
                    if not name:
                        continue
                    if name in names:
                        continue
                    names.append(name)
    return '、'.join(names)

def _walk_dicts(value: 'object'):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_dicts(child)
        return
    if isinstance(value, list):
        for child in value:
            yield from _walk_dicts(child)

def _mtop_offer_dicts(payload: 'dict') -> 'list[dict]':
    data = payload.get('data') if isinstance(payload, dict) else {}
    if isinstance(data, dict) and isinstance(data.get('data'), list):
        return [item for item in data['data'] if isinstance(item, dict)]
    inner = data.get('data') if isinstance(data, dict) else {}
    offer = inner.get('OFFER') if isinstance(inner, dict) else {}
    items = offer.get('items') if isinstance(offer, dict) else []
    candidates = []
    if isinstance(items, list):
        for item in items:
            merged = _merge_mtop_item(item)
            if _first_text(merged, ['offerId', 'offer_id', 'id']):
                candidates.append(merged)
    if candidates:
        return candidates
    found = []
    _collect_offer_dicts(payload, found)
    return found

def _merge_mtop_item(item: 'object') -> 'dict':
    if not isinstance(item, dict):
        return {}
    merged = {'_raw_item': item}
    track = item.get('trackInfo')
    if isinstance(track, dict) and isinstance(track.get('jumpArgs'), dict):
        merged.update(track['jumpArgs'])
    data = item.get('data')
    if isinstance(data, dict):
        merged.update(data)
    for key, value in item.items():
        if key not in {'data', 'trackInfo'}:
            merged.setdefault(key, value)
    return merged

def _collect_offer_dicts(value: 'object', found: 'list[dict]') -> 'None':
    if isinstance(value, dict):
        if _first_text(value, ['offerId', 'offer_id', 'id']) and _first_text(value, ['title', 'simpleSubject', 'subject', 'name']):
            found.append(value)
            return
        for child in value.values():
            _collect_offer_dicts(child, found)
        return
    if isinstance(value, list):
        for child in value:
            _collect_offer_dicts(child, found)

def _first_text(container: 'object', keys: 'list[str]') -> 'str':
    if not isinstance(container, dict):
        return ''
    for key in keys:
        value = _find_key(container, key)
        text = _scalar_text(value)
        if not text:
            continue
        return text
    return ''

def _find_key(value: 'object', target: 'str') -> 'object':
    if isinstance(value, dict):
        if target in value:
            return value[target]
        for child in value.values():
            found = _find_key(child, target)
            if found in (None, '', [], {}):
                continue
            return found
        return
    if isinstance(value, list):
        for child in value:
            found = _find_key(child, target)
            if found in (None, '', [], {}):
                continue
            return found

def _scalar_text(value: 'object') -> 'str':
    if value is None:
        return ''
    if isinstance(value, (int, float)):
        return _format_number(float(value))
    if isinstance(value, str):
        return _clean_text(value.replace('\\/', '/'))
    if isinstance(value, dict):
        for key in ('text', 'value', 'price', 'amount', 'title', 'name'):
            text = _scalar_text(value.get(key))
            if not text:
                continue
            return text
        for child in value.values():
            text = _scalar_text(child)
            if not text:
                continue
            return text
    if isinstance(value, list):
        for child in value:
            text = _scalar_text(child)
            if not text:
                continue
            return text
    return ''

def _normalize_offer_url(link: 'str', offer_id: 'str') -> 'str':
    link = link.strip().replace('\\/', '/')
    if offer_id:
        return f'https://detail.1688.com/offer/{offer_id}.html'
    if link.startswith('//'):
        return 'https:' + link
    if link.startswith('http://') or link.startswith('https://'):
        return link
    if link.startswith('/'):
        return 'https://detail.1688.com' + link
    return link

def _dedupe_rows(rows: 'list[ProductRow]') -> 'list[ProductRow]':
    seen = set()
    result = []
    for row in rows:
        key = row.offer_url or row.offer_title
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(row)
    return result

class _CDPWebSocket:
    def __init__(self, ws_url: 'str') -> 'None':
        parsed = urllib.parse.urlparse(ws_url)
        self.host = parsed.hostname or '127.0.0.1'
        self.port = parsed.port or 80
        self.path = parsed.path
        if parsed.query:
            self.path += '?' + parsed.query
        self.sock = socket.create_connection((self.host, self.port), timeout=10)
        self.next_id = 1
        self._handshake()

    def _handshake(self) -> 'None':
        key = base64.b64encode(os.urandom(16)).decode('ascii')
        request = f'GET {self.path} HTTP/1.1\r\nHost: {self.host}:{self.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n'
        self.sock.sendall(request.encode('ascii'))
        response = self.sock.recv(4096)
        if b' 101 ' not in response.split(b'\r\n', 1)[0]:
            raise RuntimeError('Chrome DevTools WebSocket 握手失败。')

    def call(self, method: 'str', params: 'dict | None'=None) -> 'dict':
        msg_id = self.next_id
        self.next_id += 1
        self._send_json({'id': msg_id, 'method': method, 'params': params or {}})
        deadline = time.time() + 30
        while time.time() < deadline:
            message = self._recv_json()
            if message.get('id') == msg_id:
                if 'error' in message:
                    raise RuntimeError(f"CDP {method} 失败: {message['error']}")
                return message
        raise RuntimeError(f'CDP {method} 超时。')

    def evaluate(self, expression: 'str') -> 'object':
        message = self.call('Runtime.evaluate', {'expression': expression, 'returnByValue': True, 'awaitPromise': True})
        result = message.get('result', {}).get('result', {})
        if 'value' in result:
            return result['value']

    def close(self) -> 'None':
        try:
            self.sock.close()
            return
        except OSError:
            return

    def _send_json(self, payload: 'dict') -> 'None':
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        mask = os.urandom(4)
        header = bytearray([129])
        length = len(data)
        if length < 126:
            header.append(128 | length)
        elif length < 65536:
            header.extend([254])
            header.extend(struct.pack('!H', length))
        else:
            header.extend([255])
            header.extend(struct.pack('!Q', length))
        masked = bytes((byte ^ mask[index % 4] for index, byte in enumerate(data)))
        self.sock.sendall(bytes(header) + mask + masked)

    def _recv_json(self) -> 'dict':
        chunks = []
        while True:
            first, second = self._recv_exact(2)
            opcode = first & 15
            length = second & 127
            if length == 126:
                length = struct.unpack('!H', self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack('!Q', self._recv_exact(8))[0]
            masked = bool(second & 128)
            mask = self._recv_exact(4) if masked else b''
            data = self._recv_exact(length)
            if masked:
                data = bytes((byte ^ mask[index % 4] for index, byte in enumerate(data)))
            if opcode == 8:
                raise RuntimeError('Chrome DevTools WebSocket 已关闭。')
            if opcode in (1, 2, 0):
                chunks.append(data)
            if first & 128:
                text = b''.join(chunks).decode('utf-8', errors='replace')
                return json.loads(text)

    def _recv_exact(self, size: 'int') -> 'bytes':
        data = bytearray()
        while len(data) < size:
            chunk = self.sock.recv(size - len(data))
            if not chunk:
                raise RuntimeError('Chrome DevTools WebSocket 连接断开。')
            data.extend(chunk)
        return bytes(data)


def _extract_search_js(limit: 'int') -> 'str':
    script = '\n(() => {\n  const limit = __LIMIT__;\n  const textOf = (node) => (node && (node.innerText || node.textContent) || \'\').trim();\n  const clean = (value) => (value || \'\').replace(/\\s+/g, \' \').trim();\n  const parsePrice = (text) => {\n    const match = text.match(/[¥￥]\\s*([0-9]+(?:\\s*\\.\\s*[0-9]+)?)/);\n    return match ? match[1].replace(/\\s+/g, \'\') : \'\';\n  };\n  const parseSales = (text) => {\n    const match = text.match(/(?:年销量|销量|成交|已售)[:：\\s]*([0-9.万+件（）笔-]+)/);\n    if (match) return clean(match[1]);\n    const any = text.match(/([0-9.]+\\s*万?\\s*\\+?\\s*(?:件|笔))/);\n    return any ? clean(any[1]) : \'\';\n  };\n  const parseCategory = (text) => {\n    const match = text.match(/类目[:：]\\s*([^\\n]+)/);\n    return match ? clean(match[1]) : \'\';\n  };\n  const parseDelivery = (text) => {\n    const match = text.match(/(\\d+)h揽收|48h揽收|3天达|后天达/);\n    if (!match) return \'\';\n    if (match[0].includes(\'48h\')) return \'48\';\n    if (match[0].includes(\'3天\')) return \'72\';\n    if (match[0].includes(\'后天\')) return \'48\';\n    return match[1] || \'\';\n  };\n  const isBadTitleLine = (value) => {\n    if (!value) return true;\n    if (/^https?:\\/\\//i.test(value)) return true;\n    if (/^[¥￥]?\\s*\\.?\\d/.test(value)) return true;\n    if (/^[\\s｜|·.。,:：;；\\-]+$/.test(value)) return true;\n    return [\n      \'退货包运费\', \'先采后付\', \'后天达\', \'采购助手\', \'趋势\',\n      \'元宝可抵\', \'商机组货\', \'全网\', \'回头率\', \'类目:\', \'年销量:\',\n      \'月代销:\', \'48h揽收:\', \'支持面单:\', \'上架日期:\', \'评论数:\', \'开店:\'\n    ].some((token) => value.includes(token));\n  };\n  const titleFromCard = (card, link, text) => {\n    const titleNode = card.querySelector(\'[title], [class*=title], [class*=subject], [class*=name]\');\n    const title = titleNode ? clean(titleNode.getAttribute(\'title\') || textOf(titleNode)) : \'\';\n    if (!isBadTitleLine(title)) return title;\n    const lines = text.split(\'\\n\').map(clean).filter(Boolean);\n    const priceIndex = lines.findIndex((line) => /^[¥￥]$/.test(line) || /^[¥￥]\\s*\\d/.test(line));\n    const beforePrice = priceIndex >= 0 ? lines.slice(0, priceIndex) : lines.slice(0, 5);\n    const candidate = beforePrice.find((line) => !isBadTitleLine(line));\n    if (candidate) return candidate;\n    const fallback = clean(link.getAttribute(\'title\') || link.getAttribute(\'aria-label\') || \'\');\n    return isBadTitleLine(fallback) ? \'\' : fallback;\n  };\n  const links = [...document.querySelectorAll(\'a.search-offer-wrapper, a[href*="detail.1688.com"], a[href*="detail.m.1688.com"]\')];\n  const seen = new Set();\n  return links.map((a) => {\n    const href = a.href;\n    const offerId = (href.match(/offer\\/(\\d+)\\.html/) || href.match(/[?&]offerId=(\\d+)/) || [])[1] || \'\';\n    if (!offerId || seen.has(offerId)) return null;\n    seen.add(offerId);\n    const card = a.closest(\'[class*=offer], [class*=card], [class*=item], li, div\') || a;\n    const text = textOf(card) || textOf(a);\n    const img = card.querySelector(\'img\');\n    return {\n      offer_id: offerId,\n      offer_url: `https://detail.1688.com/offer/${offerId}.html`,\n      title: titleFromCard(card, a, text),\n      price: parsePrice(text),\n      sales: parseSales(text),\n      category: parseCategory(text),\n      image: img ? (img.currentSrc || img.src || img.getAttribute(\'data-src\') || \'\') : \'\',\n      dropship: text.includes(\'先采后付\') || text.includes(\'一件代发\') ? \'支持\' : \'\',\n      return_text: text.includes(\'退货包运费\') || text.includes(\'无理由\') ? \'支持\' : \'\',\n      delivery_hours: parseDelivery(text),\n      raw_text: text.slice(0, 1200)\n    };\n  }).filter((item) => item && item.title).slice(0, limit);\n})()\n'
    return script.replace('__LIMIT__', str(int(limit)))

def _extract_source_js() -> 'str':
    return '\n(() => {\n  const clean = (value) => (value || \'\').replace(/\\s+/g, \' \').trim();\n  const meta = (name) => {\n    const selectors = [\n      `meta[property="${name}"]`,\n      `meta[name="${name}"]`,\n      `meta[itemprop="${name}"]`\n    ];\n    for (const selector of selectors) {\n      const node = document.querySelector(selector);\n      const value = node && node.getAttribute(\'content\');\n      if (value) return clean(value);\n    }\n    return \'\';\n  };\n  const imageFromDom = () => {\n    const imgs = [...document.images]\n      .map((img) => img.currentSrc || img.src || img.getAttribute(\'data-src\') || \'\')\n      .filter(Boolean)\n      .map((src) => src.startsWith(\'//\') ? location.protocol + src : src)\n      .filter((src) => /alicdn|tbcdn|alicdn|360buyimg|jd\\.com/i.test(src));\n    imgs.sort((a, b) => b.length - a.length);\n    return imgs[0] || \'\';\n  };\n  const priceText = () => {\n    const text = document.body ? document.body.innerText : \'\';\n    const match = text.match(/[¥￥]\\s*([0-9]+(?:\\.[0-9]+)?)/);\n    return match ? match[1] : \'\';\n  };\n  const image = meta(\'og:image\') || meta(\'twitter:image\') || meta(\'image\') || imageFromDom();\n  const title = meta(\'og:title\') || meta(\'twitter:title\') || document.title || \'\';\n  return {\n    title: clean(title).replace(/[-_ ]*(淘宝网|天猫|1688).*$/, \'\'),\n    price: priceText(),\n    image\n  };\n})()\n'

# WARNING: Decompyle incomplete
