#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""本地桥接服务（macOS 移植版：本地签名服务 + guide-acs MTOP 通道）。

链路：
  搜款大师【1688搜同款】POST http://127.0.0.1:8790/api/search
    -> POST http://127.0.0.1:17863/sign （sign_server.py，Frida 调用模拟器/真机里
       1688 App 自身的 Mtop/InnerSignImpl/SecurityGuard 生成 x-sign/x-mini-wua/... 头）
    -> GET https://guide-acs.m.taobao.com/gw/mtop.alibaba.1688.distribution.buyer.selection.search/1.0/?data=<json>
    -> 返回 {"items": [...]} 结构

环境变量：
  SIGN_URL     签名服务地址（默认 http://127.0.0.1:17863/sign）
  MIN_INTERVAL 签名最小间隔秒（默认 0.45）
  IMAGE_MAP_XLSX 可选：旧版 5 列导入错位时，用源 xlsx 建立 商品ID/关键词 -> 主图 的映射
"""
import argparse
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
API = "mtop.alibaba.1688.distribution.buyer.selection.search"
VERSION = "1.0"
SIGN_URL = os.environ.get("SIGN_URL", "http://127.0.0.1:17863/sign")
SEARCH_BASE = "https://guide-acs.m.taobao.com"
MIN_INTERVAL = float(os.environ.get("MIN_INTERVAL", "0.45"))
_BLOCK_UNTIL = 0.0

_ctx_ssl = ssl._create_unverified_context()


def _note_block(sec=120):
    global _BLOCK_UNTIL
    _BLOCK_UNTIL = max(_BLOCK_UNTIL, time.time() + sec)
    print("[bridge] risk-control hint; pause until +%ds" % sec, flush=True)


_MAP_ID = {}
_MAP_KW = {}


def _load_image_map():
    xlsx = os.environ.get("IMAGE_MAP_XLSX", "").strip()
    if not xlsx or not os.path.exists(xlsx):
        return
    try:
        import zipfile
        import xml.etree.ElementTree as ET
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        z = zipfile.ZipFile(xlsx)
        root = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        rows = list(root.iter(ns + "row"))
        for row in rows[1:]:
            vals = []
            for c in row.iter(ns + "c"):
                v = c.find(ns + "v")
                vals.append((v.text or "") if v is not None else "")
            if len(vals) >= 7:
                link, kw, img = vals[1].strip(), vals[6].strip(), vals[5].strip()
                m = re.search(r"(\d{6,})", link)
                if m and img.startswith("http"):
                    _MAP_ID.setdefault(m.group(1), img)
                if kw and img.startswith("http"):
                    _MAP_KW.setdefault(kw, img)
        print("[bridge] image map loaded: ids=%d kws=%d" % (len(_MAP_ID), len(_MAP_KW)), flush=True)
    except Exception as e:
        print("[bridge] image map load failed:", repr(e), flush=True)


def _looks_image_url(s):
    s = (s or "").strip().lower()
    if not s.startswith("http"):
        return False
    if s.split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        return True
    return any(d in s for d in ("alicdn.com", "wxapp.tc.qq.com", "/reserved/"))


def _resolve_image(image_url, source_url):
    if _looks_image_url(image_url):
        return image_url
    m = re.search(r"(\d{6,})", source_url or "")
    if m and m.group(1) in _MAP_ID:
        return _MAP_ID[m.group(1)]
    if image_url and image_url.strip() in _MAP_KW:
        return _MAP_KW[image_url.strip()]
    return ""


_load_image_map()

_lock = threading.Lock()
_last_call = 0.0

# 结果持久化：每条成功结果落盘 results_cache.jsonl；重启后同一商品直接命中缓存（断点续跑）。
CACHE_FILE = os.environ.get("BRIDGE_CACHE", os.path.join(HERE, "results_cache.jsonl"))
_cache = {}
_cache_lock = threading.Lock()


def _cache_key(source_url, image_url):
    m = re.search(r"(\d{6,})", source_url or "")
    if m:
        return "id:" + m.group(1)
    return "img:" + (image_url or "")


def _load_cache():
    try:
        for line in open(CACHE_FILE, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            items = r.get("items") or []
            if items:
                _cache[r.get("key")] = r
        print("[bridge] cache loaded: entries=%d" % len(_cache), flush=True)
    except FileNotFoundError:
        pass
    except Exception as e:
        print("[bridge] cache load failed:", repr(e), flush=True)


def _cache_put(key, source_url, image_url, items):
    rec = {"key": key, "source_url": source_url, "image_url": image_url,
           "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "items": items}
    with _cache_lock:
        _cache[key] = rec
        try:
            with open(CACHE_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception as e:
            print("[bridge] cache write failed:", repr(e), flush=True)


_load_cache()


def build_scene(image_url, page, size, scene_code="fxyx", mode="IMAGE_SEARCH"):
    inner = {
        "imageParam": {"imageAddress": image_url},
        "pageSize": size,
        "pageIndex": page,
        "filter": [],
        "sortModel": "",
        "sceneCode": scene_code,
        "searchMode": mode,
    }
    return {"sceneSearchParamStr": json.dumps(inner, ensure_ascii=False, separators=(",", ":"))}


def _http(url, data=None, headers=None, timeout=20):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, context=_ctx_ssl, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _sign(data_json):
    body = json.dumps({"api": API, "v": VERSION, "data": data_json}, ensure_ascii=False).encode("utf-8")
    try:
        st, raw = _http(SIGN_URL, data=body, headers={"Content-Type": "application/json; charset=utf-8"}, timeout=25)
    except Exception as e:
        return None, {"code": "signer_unreachable", "message": str(e)[:160]}
    try:
        j = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return None, {"code": "bad_sign_response", "http": st, "raw": raw[:160].decode("utf-8", "replace")}
    if isinstance(j, dict) and j.get("error"):
        return None, j["error"]
    if not isinstance(j, dict) or "x-sign" not in j:
        return None, {"code": "bad_sign_response", "http": st, "keys": list(j.keys())[:20] if isinstance(j, dict) else None}
    return j, None


def search_one_page(image_url, page, size):
    """签名节流串行，guide-acs 网络请求并发（多 worker 时可并行）。"""
    global _last_call
    data_json = json.dumps(build_scene(image_url, page, size), ensure_ascii=False, separators=(",", ":"))
    with _lock:
        wait = max(MIN_INTERVAL - (time.time() - _last_call), _BLOCK_UNTIL - time.time())
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
        headers, err = _sign(data_json)
    if err:
        return None, err
    q = urllib.parse.urlencode({"data": data_json}).replace("_", "%5F")
    url = "%s/gw/%s/%s/?%s" % (SEARCH_BASE, API, VERSION, q)
    h = {str(k): str(v) for k, v in headers.items() if v is not None}
    h.setdefault("Accept", "*/*")
    try:
        st, body = _http(url, headers=h, timeout=20)
    except Exception as e:
        return None, {"code": "search_net_err", "message": str(e)[:160]}
    if st != 200:
        return None, {"code": "search_http_%d" % st, "raw": body[:200].decode("utf-8", "replace")}
    try:
        obj = json.loads(body.decode("utf-8", "replace"))
    except Exception:
        return None, {"code": "bad_search_response", "raw": body[:200].decode("utf-8", "replace")}
    ret = " ".join(obj.get("ret") or [])
    if "SUCCESS" not in ret:
        err = {"code": "guide_error", "ret": obj.get("ret"), "api": obj.get("api")}
        if obj.get("traceId"):
            err["traceId"] = obj.get("traceId")
        if "USER_VALIDATE" in ret or "RGV587" in ret or "ILLEGAL_SIGN" in ret or "FAIL_SYS_TOKEN" in ret or "SESSION" in ret:
            err["hint"] = "risk_or_session"
        return None, err
    return obj, None


def map_item(it, source_url, image_url):
    sale = it.get("saleInfo") or {}
    member = it.get("memberInfo") or {}
    oid = it.get("offerId") or ""
    return {
        "source_url": source_url,
        "source_title": "",
        "source_price": "",
        "source_sales": "",
        "source_image": image_url,
        "platform": "1688",
        "offer_url": ("https://detail.1688.com/offer/%s.html" % oid) if oid else "",
        "offer_title": it.get("title") or "",
        "offer_price": it.get("price") or "",
        "offer_sales": sale.get("dfSales") or "",
        "offer_image": it.get("offerPic") or "",
        "company_name": member.get("companyName") or "",
        "similarity": "",
        "raw": it,
    }


def do_search(payload):
    image_url = (payload.get("image_url") or "").strip()
    source_url = (payload.get("source_url") or "").strip()
    given_img = image_url
    resolved = _resolve_image(image_url, source_url)
    if not resolved:
        return [], {"code": "missing_image_url", "given": given_img[:80], "source_url": source_url[:120]}
    if resolved != given_img:
        print("[bridge] img fixed -> %s" % resolved[:120], flush=True)
    image_url = resolved
    ck = _cache_key(source_url, image_url)
    hit = _cache.get(ck)
    if hit:
        print("[bridge] cache hit key=%s items=%d" % (ck, len(hit["items"])), flush=True)
        return hit["items"], None
    try:
        size = max(1, min(20, int(float(payload.get("count") or 20))))
    except Exception:
        size = 20
    pages = 1  # 每条只取第 1 页（每页 20 条），控制请求量
    items = []
    for p in range(1, pages + 1):
        obj, err = search_one_page(image_url, p, size)
        if err:
            if err.get("hint") == "risk_or_session":
                _note_block(120)
            return items, err
        d = (obj or {}).get("data") or {}
        for it in (d.get("data") or []):
            items.append(map_item(it, source_url, image_url))
        if (d.get("bizSuccess") or "").lower() == "false":
            return items, {"code": "biz_failed", "bizMsg": d.get("bizMsg"), "errorCode": d.get("errorCode")}
    # 偶发返回 SUCCESS 但 data 为空（抖动），重试 1 次
    retry = 0
    while not items and retry < 1:
        retry += 1
        time.sleep(0.4)
        obj, err = search_one_page(image_url, 1, size)
        if err:
            continue
        d = (obj or {}).get("data") or {}
        for it in (d.get("data") or []):
            items.append(map_item(it, source_url, image_url))
    if retry:
        print("[bridge] empty->retry%d items=%d" % (retry, len(items)), flush=True)
    if items:
        _cache_put(ck, source_url, image_url, items)
    return items, None


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/health"):
            self._send(200, {"status": "ok", "service": "local_bridge", "mode": "guide-acs-signer"})
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            self._send(400, {"items": [], "error": {"code": "bad_json"}})
            return
        try:
            print("[bridge] req img=", (payload.get("image_url") or "")[:160],
                  "src=", (payload.get("source_url") or "")[:80],
                  "pages=", payload.get("pages"), "count=", payload.get("count"),
                  "iface=", payload.get("interface"), flush=True)
            items, err = do_search(payload)
        except Exception as e:
            items, err = [], {"code": "internal", "message": str(e)}
        if err:
            print("[bridge] error:", json.dumps(err, ensure_ascii=False)[:300], "items_so_far=", len(items), flush=True)
            self._send(200, {"items": items, "error": err})
        else:
            print("[bridge] ok items=", len(items), flush=True)
            self._send(200, {"items": items})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8790)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("local_bridge(guide-acs) listening on http://127.0.0.1:%d/api/search  sign=%s min_interval=%.2fs" % (args.port, SIGN_URL, MIN_INTERVAL), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
