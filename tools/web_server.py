#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""web_server.py — Localhost static server + WinUSB bridge for the offline Web Activator.

Why this exists:
  On Windows 10/11, DC-S9 Service Mode (04DA:2370) auto-binds stock `@winusb.inf`
  without `DeviceInterfaceGUIDs` in registry. Python WinUSB (`mlservice.py`) opens it
  out-of-the-box with zero Zadig setup, while Chrome WebUSB shows "No compatible devices".
  Serving `web/index.html` through this tiny 127.0.0.1-only stdlib server gives the Web UI
  direct access to the exact same zero-Zadig WinUSB bridge for Step 1 (RAM 9340=1),
  while Step 2 runs natively over browser WebSerial (`COMx`).

Strictly bound to 127.0.0.1 (never exposed to LAN). Pure Python 3 stdlib, zero pip deps.
"""
import argparse
import functools
import http.server
import json
import os
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TOOLS_DIR)
WEB_DIR = os.path.join(REPO_ROOT, "web")
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import mlconsole  # noqa: E402
import mlservice  # noqa: E402
import mlwindrv   # noqa: E402


def _do_usb_probe() -> dict:
    with mlservice.open_single_s9() as dev:
        st = mlservice.read_probe_state(dev)
    a3_ascii = "".join(chr(b) if 32 <= b <= 126 else "." for b in st["a3"])
    return {
        "ok": True,
        "modelId": st["model_id"],
        "wLive": st["w_live"],
        "w10": st["w_10"],
        "w11": st["w_11"],
        "a3Ascii": a3_ascii,
        "p02Hex": st["model_id"],
        "p73Hex": st["p73"].hex(" "),
        "speed": st["info"]["speed_name"],
    }


def _do_usb_selector(value: int) -> dict:
    if value not in (0, 1):
        raise ValueError("selector value must be 0 or 1")
    with mlservice.open_single_s9() as dev:
        st = mlservice.read_probe_state(dev)
        if st["model_id"] != "DSCD641":
            raise RuntimeError(f"机型识别不匹配: {st['model_id']!r} != 'DSCD641'")
        if st["w_10"] != 0 or st["w_11"] != 0:
            raise RuntimeError(
                f"EEPROM 保存区 9340 非原厂零值 (0x{st['w_10']:04X}/0x{st['w_11']:04X})，已中止"
            )
        if value == 1 and st["w_live"] == 1:
            return {"ok": True, "already": True, "wLive": 1, "message": "RAM 9340 已经是 0x0001，请保持开机拔插 USB 线。"}
        if value == 1 and st["w_live"] != 0:
            raise RuntimeError(f"RAM 9340 为异常值 0x{st['w_live']:04X}，已中止")

        ack = dev.exchange(mlservice.pkt_selector(value), 0x01)
        if ack != b"\x00" * 10:
            raise RuntimeError(f"非零 ACK: {ack.hex(' ')}")

        after_live = dev.read_cbw(mlservice.pkt_config(0x10, True))
        expected = bytearray(st["cfg_live"])
        expected[0x680] = value & 0xFF
        expected[0x681] = 0x00
        if after_live != bytes(expected):
            raise RuntimeError("RAM 写后逐字节比对失败！")

        after_10 = dev.read_cbw(mlservice.pkt_config(0x10, False))
        after_11 = dev.read_cbw(mlservice.pkt_config(0x11, False))
        if after_10 != st["cfg_10"] or after_11 != st["cfg_11"]:
            raise RuntimeError("EEPROM 保存区发生意外变化！")

    return {
        "ok": True,
        "already": False,
        "wLive": value,
        "message": f"校验通过！仅修改 RAM 偏移 0x680 (9340={value})；EEPROM 0x10/0x11 零改动！",
    }


class ActivatorHandler(http.server.SimpleHTTPRequestHandler):
    def _send_json(self, obj: dict, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/diag":
            try:
                diag = mlwindrv.diagnose()
                ports = [{"port": p, "desc": d} for p, d in mlconsole.list_ports()]
                self._send_json({"ok": True, "bridge": True, "diag": diag, "comPorts": ports})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 500)
            return
        super().do_GET()

    def do_POST(self):
        if self.path == "/api/usb/probe":
            try:
                self._send_json(_do_usb_probe())
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 400)
            return
        if self.path == "/api/usb/selector":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(n) if n > 0 else b"{}"
                body = json.loads(raw.decode("utf-8"))
                val = int(body.get("value", -1))
                self._send_json(_do_usb_selector(val))
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 400)
            return
        self._send_json({"ok": False, "error": "Unknown API endpoint"}, 404)

    def log_message(self, fmt, *args):
        sys.stdout.write("[web_server] " + (fmt % args) + "\n")
        sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser(description="LUMIX DC-S9 Web Activator Localhost WinUSB Bridge")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--self-check", action="store_true", help="Verify server imports & diagnostics offline")
    args = ap.parse_args()

    if args.self_check:
        diag = mlwindrv.diagnose()
        ports = mlconsole.list_ports()
        print(f"WEB_SERVER SELF-CHECK PASS: web_dir={WEB_DIR}, diag={diag['verdict']}, com_ports={len(ports)}")
        return 0

    handler = functools.partial(ActivatorHandler, directory=WEB_DIR)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"Serving {WEB_DIR} + Local WinUSB Bridge at http://127.0.0.1:{args.port}/")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
