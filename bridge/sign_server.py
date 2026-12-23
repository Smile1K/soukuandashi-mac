#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""本地签名服务（macOS 移植版）。

原理：在 Android 模拟器 / 真机的 1688 App（com.alibaba.wireless）进程中用 Frida 附加，
      调用应用自身的 Mtop / InnerSignImpl / SecurityGuard 生成 x-sign / x-mini-wua /
      x-sgext / x-umt / x-devid / x-ttid / x-utdid / x-appkey / x-t / x-sid /
      x-uid / x-features / x-pv / x-extdata 等请求头。

对外接口：
  POST http://127.0.0.1:17863/sign
  body: {"api": "...", "v": "1.0", "data": "<原始 data JSON 字符串>"}
  resp: {"x-sign": "...", "x-mini-wua": "...", ...}   或   {"error": {...}}
  GET  http://127.0.0.1:17863/health

环境变量：
  ADB             adb 可执行文件路径（默认自动查找 ANDROID_HOME/platform-tools/adb、PATH 中的 adb）
  ANDROID_SERIAL  设备序列号（如 127.0.0.1:5555；留空则用当前唯一设备）
  FRIDA_SERVER_REMOTE  设备上 frida-server 路径（默认 /data/local/tmp/fs16）
  SIGNER_PORT     监听端口（默认 17863）
"""
import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
FSRV_PORT = 27042
PKG = "com.alibaba.wireless"
LAUNCH_ACT = "com.alibaba.wireless/.launch.LauncherActivity"
SIGNER_JS = os.path.join(HERE, "signer.js")
FRIDA_SERVER_REMOTE = os.environ.get("FRIDA_SERVER_REMOTE", "/data/local/tmp/fs16")


def _find_adb():
    env = os.environ.get("ADB")
    if env and os.path.exists(env):
        return env
    for root in (os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT")):
        if root:
            cand = os.path.join(root, "platform-tools", "adb")
            if os.path.exists(cand):
                return cand
    return shutil.which("adb") or "adb"


ADB = _find_adb()
SERIAL = os.environ.get("ANDROID_SERIAL") or os.environ.get("LD9_SERIAL") or ""

try:
    import frida
except Exception as e:  # pragma: no cover
    print("[signer] import frida failed:", repr(e), flush=True)
    raise

_lock = threading.Lock()
_state = {"session": None, "script": None, "pid": None, "last_ok": 0.0, "sign_calls": 0, "sign_errors": 0}
_root_cache = {"checked": False, "is_root": False}


def log(*a):
    print(time.strftime("%H:%M:%S"), "[signer]", *a, flush=True)


def adb(*args, timeout=25):
    cmd = [ADB] + (["-s", SERIAL] if SERIAL else []) + list(args)
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        return p.stdout.decode("utf-8", "replace").strip()
    except Exception as e:
        return "ERR:" + repr(e)


def _is_root():
    if not _root_cache["checked"]:
        out = adb("shell", "id -u")
        _root_cache["is_root"] = out.strip() == "0"
        _root_cache["checked"] = True
        log("adb shell root =", _root_cache["is_root"])
    return _root_cache["is_root"]


def sh(cmd, timeout=25):
    """在设备上执行 shell 命令（已是 root 则直接执行，否则尝试 su -c）。"""
    if _is_root():
        return adb("shell", cmd, timeout=timeout)
    return adb("shell", "su -c " + json.dumps(cmd), timeout=timeout)


def ensure_infra():
    """确保设备里 frida-server 在跑、端口转发存在。"""
    out = sh("pidof fs16")
    if not out or out.startswith("ERR") or not out.strip().isdigit():
        log("starting frida-server in device ...")
        sh("nohup %s -l 127.0.0.1:%d >/data/local/tmp/fs16.log 2>&1 &" % (FRIDA_SERVER_REMOTE, FSRV_PORT))
        time.sleep(1.5)
    try:
        adb("forward", "tcp:%d" % FSRV_PORT, "tcp:%d" % FSRV_PORT)
    except Exception:
        pass


def app_pid():
    out = sh("pidof " + PKG)
    out = (out or "").strip()
    if out and out.split()[0].isdigit():
        return int(out.split()[0])
    return 0


def ensure_app():
    pid = app_pid()
    if pid:
        return pid
    log("1688 app not running, launching ...")
    sh("am start -n " + LAUNCH_ACT)
    for _ in range(30):
        time.sleep(1.0)
        pid = app_pid()
        if pid:
            time.sleep(3.0)  # let Mtop/SecurityGuard finish init
            return pid
    return 0


def close_session():
    try:
        if _state["session"] is not None:
            _state["session"].detach()
    except Exception:
        pass
    _state["session"] = None
    _state["script"] = None


def ensure_session():
    """返回可用的 RPC script；调用方需持有 _lock。"""
    sc = _state["script"]
    if sc is not None:
        try:
            if _state["pid"] and app_pid() == _state["pid"] and sc.exports_sync.ping() == "pong":
                return sc
        except Exception as e:
            log("existing session dead:", repr(e))
        close_session()

    ensure_infra()
    dev = frida.get_device_manager().add_remote_device("127.0.0.1:%d" % FSRV_PORT)
    last_err = None
    for attempt in range(3):
        pid = ensure_app()
        if not pid:
            last_err = "app_not_running"
            time.sleep(2)
            continue
        try:
            sess = dev.attach(pid)
            script = sess.create_script(open(SIGNER_JS, encoding="utf-8").read())
            script.on("message", lambda m, d: None)
            script.load()
            if script.exports_sync.ping() != "pong":
                raise RuntimeError("ping failed")
            _state["session"] = sess
            _state["script"] = script
            _state["pid"] = pid
            log("attached to %s pid=%d" % (PKG, pid))
            return script
        except Exception as e:
            last_err = repr(e)
            log("attach attempt %d failed: %s" % (attempt + 1, last_err))
            close_session()
            time.sleep(2)
    raise RuntimeError("attach failed: %s" % last_err)


def do_sign(payload):
    api = (payload.get("api") or "").strip()
    version = (payload.get("v") or payload.get("version") or "1.0").strip()
    data = payload.get("data")
    if isinstance(data, (dict, list)):
        data = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    data = data or ""
    if data and not data.lstrip().startswith("{"):
        # 兼容旧签名协议的 base64 入参
        try:
            dec = base64.b64decode(data).decode("utf-8")
            if dec.lstrip().startswith("{"):
                data = dec
        except Exception:
            pass
    if not api or not data:
        return None, {"code": "bad_sign_request"}
    with _lock:
        last_err = None
        for attempt in range(2):
            try:
                sc = ensure_session()
                raw = sc.exports_sync.sign(api, version, data)
                res = json.loads(raw)
                if res.get("error"):
                    raise RuntimeError("rpc error: %s" % res.get("error"))
                headers = res.get("headers")
                if not headers or "x-sign" not in headers:
                    raise RuntimeError("empty headers (keys=%s)" % (list((headers or {}).keys()),))
                _state["last_ok"] = time.time()
                _state["sign_calls"] += 1
                return headers, None
            except Exception as e:
                last_err = repr(e)
                log("sign attempt %d failed: %s" % (attempt + 1, last_err))
                close_session()
                time.sleep(1.0)
        _state["sign_errors"] += 1
        return None, {"code": "signer_failed", "message": str(last_err)[:300]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/health"):
            ok = False
            if _state["script"] is not None:
                try:
                    ok = _state["script"].exports_sync.ping() == "pong"
                except Exception:
                    ok = False
            self._send(200, {"status": "ok", "service": "local_signer", "attached": ok,
                             "pid": _state["pid"], "calls": _state["sign_calls"], "errors": _state["sign_errors"]})
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self):
        if not self.path.startswith("/sign"):
            self._send(404, {"error": "not_found"})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(n).decode("utf-8", "replace"))
        except Exception:
            self._send(400, {"error": {"code": "bad_json"}})
            return
        try:
            headers, err = do_sign(payload)
        except Exception as e:
            headers, err = None, {"code": "internal", "message": repr(e)}
        if err:
            log("sign error:", json.dumps(err, ensure_ascii=False)[:300])
            self._send(200, {"error": err})
        else:
            self._send(200, headers)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("SIGNER_PORT", "17863")))
    args = ap.parse_args()
    log("adb =", ADB, "serial =", SERIAL or "(auto)", "frida =", frida.__version__)
    log("local signer listening on http://127.0.0.1:%d/sign" % args.port)
    # 预热：提前附加到 1688 进程
    try:
        with _lock:
            ensure_session()
        log("warmup ok, pid=%s" % _state["pid"])
    except Exception as e:
        log("warmup failed (will retry on demand):", repr(e))
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    srv.serve_forever()


if __name__ == "__main__":
    main()
