#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""build_web.py — Generate & verify the standalone offline WebUSB + WebSerial ProRes activator (web/index.html).

Embeds the exact ARM64 dispatcher qwords and firmware constants directly from mlprores.py
so web/index.html is guaranteed 100% byte-for-byte synchronized with the Python CLI tools.

Usage:
  python tools/build_web.py              # Write web/index.html
  python tools/build_web.py --check      # Verify web/index.html matches mlprores.py byte-for-byte
"""
import argparse
import hashlib
import json
import os
import struct
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TOOLS_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import mlprores as mp  # noqa: E402

WEB_OUT = os.path.join(REPO_ROOT, "web", "index.html")


def export_payload_config() -> dict:
    """Build the exact binary constants & qword payload dict synced from mlprores.py."""
    disp = mp.build_dispatcher(code_va=mp.CODE_VA, ctl_va=mp.CTL_VA)
    assert len(disp) % 8 == 0
    qwords = [f"{q:016x}" for q in struct.unpack(f"<{len(disp) // 8}Q", disp)]
    hook_q = mp.build_hook_qword(code_va=mp.CODE_VA)
    return {
        "targetModel": "DC-S9",
        "targetVersion": "0210",
        "usbVid": 0x04DA,
        "usbPid": 0x2370,
        "codeVa": f"0x{mp.CODE_VA:x}",
        "ctlVa": f"0x{mp.CTL_VA:x}",
        "ctlMagic": mp.CTL_MAGIC,
        "hookAddr": f"0x{mp.HOOK_ADDR:x}",
        "hookOrigQword": f"{mp.ORIG_QWORD:016x}",
        "hookPatchQword": f"{hook_q:016x}",
        "prores4kAddr": f"0x{mp.PRORES4K_QADDR:x}",
        "prores4kOrigQword": f"{mp.PRORES4K_ORIG_QWORD:016x}",
        "prores4kPatchQword": f"{mp.PRORES4K_NOP_QWORD:016x}",
        "defaultResMask": mp.DEFAULT_RES_MASK,
        "fhdOnlyResMask": mp.FHD_ONLY_RES_MASK,
        "dispatcherBytes": len(disp),
        "dispatcherSha256": hashlib.sha256(disp).hexdigest(),
        "dispatcherQwords": qwords,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>LUMIX DC-S9 (FW 0210) ProRes 422 / 422 HQ 离线网页激活器</title>
<style>
  :root {
    --bg: #0e1014;
    --panel: #161a21;
    --panel-2: #1c222b;
    --border: #2a3240;
    --text: #e8edf5;
    --muted: #93a0b4;
    --accent: #e53935;
    --accent-soft: rgba(229, 57, 53, 0.14);
    --ok: #2ecc71;
    --ok-soft: rgba(46, 204, 113, 0.14);
    --warn: #f39c12;
    --warn-soft: rgba(243, 156, 18, 0.15);
    --blue: #4ea1ff;
    --blue-soft: rgba(78, 161, 255, 0.14);
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", "PingFang SC", sans-serif;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: var(--sans);
    line-height: 1.55;
    padding: 20px 16px 48px;
  }
  .wrap { max-width: 980px; margin: 0 auto; }
  header {
    background: linear-gradient(135deg, #1a1f28 0%, #12151c 100%);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 22px 24px;
    margin-bottom: 18px;
  }
  .title-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }
  h1 { margin: 0; font-size: 21px; letter-spacing: 0.2px; }
  .badges { display: flex; flex-wrap: wrap; gap: 8px; }
  .badge {
    font-size: 12px;
    padding: 3px 10px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--muted);
  }
  .badge.ok { color: var(--ok); border-color: rgba(46,204,113,0.4); background: var(--ok-soft); }
  .badge.red { color: #ff7b78; border-color: rgba(229,57,53,0.45); background: var(--accent-soft); }
  .sub { margin: 8px 0 0; color: var(--muted); font-size: 13.5px; }
  .alert {
    border-radius: 10px;
    padding: 12px 15px;
    margin-bottom: 16px;
    font-size: 13.5px;
    border: 1px solid var(--border);
  }
  .alert.warn { background: var(--warn-soft); border-color: rgba(243,156,18,0.45); color: #ffd791; }
  .alert.info { background: var(--blue-soft); border-color: rgba(78,161,255,0.4); color: #cfe4ff; }
  .alert.ok { background: var(--ok-soft); border-color: rgba(46,204,113,0.4); color: #b9f6d2; }
  .grid { display: grid; grid-template-columns: 1fr; gap: 16px; }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px 20px;
  }
  .card h2 {
    margin: 0 0 8px;
    font-size: 16px;
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .step-num {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 24px;
    height: 24px;
    border-radius: 50%;
    background: var(--accent);
    color: #fff;
    font-size: 13px;
    font-weight: 700;
    flex-shrink: 0;
  }
  .hint { color: var(--muted); font-size: 13px; margin: 0 0 12px; }
  .btn-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
  button {
    appearance: none;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text);
    padding: 9px 15px;
    border-radius: 8px;
    font-size: 13.5px;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.15s, border-color 0.15s, opacity 0.15s;
  }
  button:hover:not(:disabled) { border-color: #4d5c75; background: #242c38; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  button.primary { background: var(--accent); border-color: #f0534f; color: #fff; }
  button.primary:hover:not(:disabled) { background: #f04541; }
  button.blue { background: #2167c9; border-color: #3a82e6; color: #fff; }
  button.blue:hover:not(:disabled) { background: #2977e3; }
  button.danger { background: rgba(229,57,53,0.16); border-color: rgba(229,57,53,0.5); color: #ff9c9a; }
  button.danger:hover:not(:disabled) { background: rgba(229,57,53,0.28); }
  .policy-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 10px;
    margin: 12px 0 14px;
  }
  .policy-item {
    border: 1px solid var(--border);
    background: var(--panel-2);
    border-radius: 10px;
    padding: 11px 13px;
    cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
  }
  .policy-item:hover { border-color: #4d5c75; }
  .policy-item.selected {
    border-color: var(--accent);
    background: var(--accent-soft);
  }
  .policy-item input { margin-right: 6px; accent-color: var(--accent); }
  .policy-title { font-weight: 700; font-size: 13.5px; }
  .policy-desc { font-size: 12px; color: var(--muted); margin-top: 4px; }
  .tag-rec {
    display: inline-block;
    font-size: 11px;
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--ok-soft);
    color: var(--ok);
    border: 1px solid rgba(46,204,113,0.4);
    margin-left: 6px;
  }
  .map-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
    margin-top: 10px;
    background: #12151b;
    border-radius: 8px;
    overflow: hidden;
  }
  .map-table th, .map-table td {
    border: 1px solid var(--border);
    padding: 8px 10px;
    text-align: left;
  }
  .map-table th { background: #1a202a; color: var(--muted); font-weight: 600; }
  .kv-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 8px;
    margin-top: 12px;
  }
  .kv {
    background: #12151b;
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 11px;
    font-size: 12.5px;
  }
  .kv .k { color: var(--muted); font-size: 11.5px; }
  .kv .v { font-family: var(--mono); margin-top: 2px; word-break: break-all; }
  .progress-wrap {
    margin-top: 12px;
    background: #101318;
    border: 1px solid var(--border);
    border-radius: 999px;
    height: 10px;
    overflow: hidden;
    display: none;
  }
  .progress-bar {
    height: 100%;
    width: 0%;
    background: linear-gradient(90deg, #e53935, #ff8a65);
    transition: width 0.12s;
  }
  .log-box {
    background: #0a0c10;
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px;
    font-family: var(--mono);
    font-size: 12px;
    color: #c8d3e3;
    height: 230px;
    overflow-y: auto;
    white-space: pre-wrap;
    word-break: break-word;
  }
  .log-ok { color: #6ee7a8; }
  .log-err { color: #ff8a80; }
  .log-warn { color: #ffd180; }
  .inline-opt { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; color: var(--muted); margin-right: 14px; }
  .footer-meta {
    margin-top: 16px;
    font-size: 12px;
    color: var(--muted);
    font-family: var(--mono);
    display: flex;
    flex-wrap: wrap;
    gap: 14px;
  }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="title-row">
      <h1>LUMIX DC-S9 (FW 0210) ProRes 422 / 422 HQ 离线激活器</h1>
      <div class="badges">
        <span class="badge ok">100% 纯 RAM · 零闪存写入</span>
        <span class="badge red">仅限 DC-S9 / FW 0210</span>
        <span class="badge">单文件完全离线</span>
      </div>
    </div>
    <p class="sub">
      适用于 100% 纯原厂未激活的 DC-S9 机身：通过浏览器原生 WebUSB 开启临时 RAM 串口，再通过 WebSerial 注入智能派发器 + 4K Bank-7 补丁。拔掉 USB 后即可在相机原生菜单中自由选择录制「原厂 MOV」或「Apple ProRes 422 / 422 HQ」，关机自动完全恢复原厂。
    </p>
  </header>

  <div id="envBanner"></div>

  <div class="grid">
    <!-- STEP 1: WebUSB Service Mode -->
    <section class="card">
      <h2><span class="step-num">1</span>纯原厂裸机：开启临时 RAM 调试串口（WebUSB）</h2>
      <p class="hint">
        若你的相机<strong>已经</strong>能看到虚拟串口（COMx / usbmodem），可跳过此步直接进入第 2 步。<br />
        <strong>进服务模式：</strong>关机 → 按住机身背面 <code>回放键 + AF-ON + 方向下</code> → 拨动开机 → 松手 → 用 USB-C 数据线连接电脑。
      </p>
      <div class="btn-row">
        <button id="btnUsbProbe" class="blue">连接并只读校验 (04DA:2370)</button>
        <button id="btnUsbDiag">诊断：列出全部 USB 设备</button>
        <button id="btnUsbEnable" class="primary" disabled>写入 RAM 9340=1 开启串口（零闪存写入）</button>
        <button id="btnUsbDisable" disabled>还原 RAM 9340=0</button>
      </div>
      <div id="drvHelp" class="alert warn" style="display:none;"></div>
      <div class="kv-grid" id="usbStatusGrid" style="display:none;">
        <div class="kv"><div class="k">机型识别 (CMD 0x02)</div><div class="v" id="kvModel">-</div></div>
        <div class="kv"><div class="k">RAM 实时 9340</div><div class="v" id="kvLive9340">-</div></div>
        <div class="kv"><div class="k">EEPROM 0x10 / 0x11</div><div class="v" id="kvEeprom9340">-</div></div>
        <div class="kv"><div class="k">固件块 (CBW 0xA3)</div><div class="v" id="kvFwA3">-</div></div>
      </div>
      <div id="replugTip" class="alert ok" style="display:none; margin-top:12px; margin-bottom:0;">
        <strong>串口已开启且校验通过！</strong>请保持相机<strong>不要关机</strong>，拔掉再重新插上 USB-C 线，然后进入下方第 2 步点击「连接相机串口」。
      </div>
    </section>

    <!-- STEP 2: WebSerial Console & Mode Policy -->
    <section class="card">
      <h2><span class="step-num">2</span>选择相机菜单分流策略并注入 ProRes（WebSerial）</h2>
      <p class="hint">
        选择你希望拔掉 USB 线后相机原生菜单的行为（推荐 <strong>菜单分流模式</strong>，可随时在相机里切换录原厂 MOV 或 ProRes；配合机顶 <code>C1 / C2</code> 转盘可实现 0.5 秒一键切换）。
      </p>

      <div class="btn-row" style="margin-bottom: 12px;">
        <button id="btnSerialConnect" class="blue">连接相机串口 (115200 8N1)</button>
        <button id="btnSerialDisconnect" disabled>断开串口</button>
        <span id="serialBadge" class="badge">未连接</span>
      </div>

      <div class="policy-grid" id="policyGrid"></div>

      <div style="margin: 8px 0 12px;">
        <label class="inline-opt">
          <input type="checkbox" id="chkEnable4k" checked />
          解锁 FHD + UHD 4K + C4K（包含 Preset4 <code>0x11F0ED7FC</code> Bank-7 4K 单指令补丁）
        </label>
      </div>

      <div class="btn-row">
        <button id="btnInstall" class="primary" disabled>一键安装并校验 ProRes（纯 RAM）</button>
        <button id="btnSwitchMode" disabled>仅切换当前策略（热切换）</button>
        <button id="btnStatus" disabled>读取实时状态与遥测</button>
        <button id="btnUninstall" class="danger" disabled>双向无损卸载（还原原厂）</button>
      </div>

      <div class="progress-wrap" id="progWrap"><div class="progress-bar" id="progBar"></div></div>

      <table class="map-table" id="menuPreviewTable">
        <thead>
          <tr><th>相机原生录制质量菜单</th><th>实际录制输出编码（拔掉 USB 后直接生效）</th></tr>
        </thead>
        <tbody id="menuPreviewBody"></tbody>
      </table>

      <div class="kv-grid" id="liveTelemetryGrid" style="display:none;">
        <div class="kv"><div class="k">Hook @ 0x11C774A20</div><div class="v" id="kvHook">-</div></div>
        <div class="kv"><div class="k">4K Bank-7 @ 0x11F0ED7F8</div><div class="v" id="kv4k">-</div></div>
        <div class="kv"><div class="k">当前生效策略 (CTL+0x04)</div><div class="v" id="kvLevel">-</div></div>
        <div class="kv"><div class="k">最近一次录制映射 / 命中</div><div class="v" id="kvHits">-</div></div>
      </div>
    </section>

    <!-- STEP 3: Console Log -->
    <section class="card">
      <div class="title-row" style="margin-bottom: 8px;">
        <h2 style="margin:0;"><span class="step-num">3</span>实时协议日志与回读校验</h2>
        <button id="btnClearLog" style="padding: 5px 10px; font-size: 12px;">清空日志</button>
      </div>
      <div class="log-box" id="logBox"></div>
      <div class="footer-meta" id="footerMeta"></div>
    </section>
  </div>
</div>

<script>
// ==== AUTO-SYNCED PAYLOAD CONSTANTS FROM tools/mlprores.py (DO NOT HAND-EDIT) ====
const S9_CFG = __S9_CFG_JSON__;

const POLICIES = [
  {
    level: 3, code: "split-422", rec: true,
    title: "菜单分流 · ProRes 422",
    desc: "MOV 422/10-L 录 ProRes 422；MOV 420/10-L 与 MP4 保持原厂。",
    rows: [
      ["MOV 422/10-L（FHD / UHD 4K / C4K）", "Apple ProRes 422（10-bit 4:2:2，对应分辨率与帧率 1:1 匹配）"],
      ["MOV 420/10-L（FHD / UHD 4K / C4K）", "100% 原厂 HEVC MOV（不拦截）"],
      ["MP4 / MP4 Lite / 代理 / VFR 120p", "100% 原厂编码（不拦截）"],
    ]
  },
  {
    level: 4, code: "split-hq", rec: true,
    title: "菜单分流 · ProRes 422 HQ",
    desc: "MOV 422/10-L 录 ProRes 422 HQ；MOV 420/10-L 与 MP4 保持原厂。",
    rows: [
      ["MOV 422/10-L（FHD / UHD 4K / C4K）", "Apple ProRes 422 HQ（高码率 4K/C4K 约 811 Mbps，需 V90 卡）"],
      ["MOV 420/10-L（FHD / UHD 4K / C4K）", "100% 原厂 HEVC MOV（不拦截）"],
      ["MP4 / MP4 Lite / 代理 / VFR 120p", "100% 原厂编码（不拦截）"],
    ]
  },
  {
    level: 5, code: "split-dual", rec: false,
    title: "双轨分流 · 422 + HQ 同机共存",
    desc: "MOV 420/10-L -> ProRes 422；MOV 422/10-L -> ProRes 422 HQ；MP4 -> 原厂。",
    rows: [
      ["MOV 420/10-L（FHD / UHD 4K / C4K）", "Apple ProRes 422"],
      ["MOV 422/10-L（FHD / UHD 4K / C4K）", "Apple ProRes 422 HQ"],
      ["MP4 / MP4 Lite", "100% 原厂 MP4（不拦截）"],
    ]
  },
  {
    level: 1, code: "422", rec: false,
    title: "全局 · ProRes 422",
    desc: "所有 MOV 10-bit 档位均录 ProRes 422；MP4 保持原厂。",
    rows: [
      ["所有 MOV 10-bit（422/10-L 与 420/10-L）", "Apple ProRes 422"],
      ["MP4 / MP4 Lite", "100% 原厂 MP4（不拦截）"],
    ]
  },
  {
    level: 2, code: "hq", rec: false,
    title: "全局 · ProRes 422 HQ",
    desc: "所有 MOV 10-bit 档位均录 ProRes 422 HQ；MP4 保持原厂。",
    rows: [
      ["所有 MOV 10-bit（422/10-L 与 420/10-L）", "Apple ProRes 422 HQ"],
      ["MP4 / MP4 Lite", "100% 原厂 MP4（不拦截）"],
    ]
  },
  {
    level: 0, code: "off", rec: false,
    title: "暂停拦截 · 原厂透传 (OFF)",
    desc: "保持 RAM 派发器就绪，但所有模式 100% 透传原厂编码。",
    rows: [
      ["所有 MOV / MP4 档位", "100% 原厂编码透传"],
    ]
  },
];

const LEVEL_LABELS = Object.fromEntries(POLICIES.map(p => [p.level, `${p.level} (${p.title})`]));

// ---- DOM & Logging ----
const $ = id => document.getElementById(id);
const logBox = $("logBox");
function log(msg, cls = "") {
  const ts = new Date().toTimeString().slice(0, 8);
  const span = document.createElement("span");
  if (cls) span.className = cls;
  span.textContent = `[${ts}] ${msg}\n`;
  logBox.appendChild(span);
  logBox.scrollTop = logBox.scrollHeight;
}
function setProgress(pct, show = true) {
  $("progWrap").style.display = show ? "block" : "none";
  $("progBar").style.width = `${Math.max(0, Math.min(100, pct))}%`;
}
function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
function hexBytes(u8) { return Array.from(u8).map(b => b.toString(16).padStart(2, "0")).join(" "); }
function u16le(u8, off) { return u8[off] | (u8[off + 1] << 8); }
function u32le(u8, off) { return (u8[off] | (u8[off + 1] << 8) | (u8[off + 2] << 16) | (u8[off + 3] << 24)) >>> 0; }
function toHex64(bi) { return bi.toString(16).padStart(16, "0"); }
function u8Equal(a, b) {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
}

// ---- Policy Selector UI ----
let selectedLevel = 3;
function renderPolicies() {
  const grid = $("policyGrid");
  grid.innerHTML = "";
  for (const p of POLICIES) {
    const div = document.createElement("label");
    div.className = "policy-item" + (p.level === selectedLevel ? " selected" : "");
    div.innerHTML = `
      <div class="policy-title">
        <input type="radio" name="policy" value="${p.level}" ${p.level === selectedLevel ? "checked" : ""} />
        ${p.title}${p.rec ? '<span class="tag-rec">推荐</span>' : ''}
      </div>
      <div class="policy-desc">${p.desc}</div>
    `;
    div.addEventListener("click", () => {
      selectedLevel = p.level;
      renderPolicies();
      renderMenuPreview();
    });
    grid.appendChild(div);
  }
}
function renderMenuPreview() {
  const p = POLICIES.find(x => x.level === selectedLevel) || POLICIES[0];
  const tbody = $("menuPreviewBody");
  tbody.innerHTML = p.rows.map(([k, v]) => `<tr><td><code>${k}</code></td><td>${v}</td></tr>`).join("");
}

// ---- Platform / Environment Check ----
const PLATFORM = (() => {
  const ua = navigator.userAgent || "";
  const uad = navigator.userAgentData || null;
  const plat = (uad && uad.platform) || navigator.platform || "";
  const isAndroid = /Android/i.test(ua);
  const isIOS = /iPhone|iPad|iPod/i.test(ua) || (/Mac/i.test(plat) && "ontouchend" in document && !isAndroid);
  const isWindows = /Windows/i.test(ua) || /Win/i.test(plat);
  const isMac = /Macintosh|Mac OS X/i.test(ua) || /^Mac/i.test(plat);
  const isLinux = /Linux/i.test(ua) && !isAndroid;
  return { isAndroid, isIOS, isWindows, isMac, isLinux, ua };
})();

// Windows is the only platform where WebUSB requires a WinUSB-compatible driver.
// On Android & iOS the blocker is different, and WebSerial simply does not exist there.
const NEEDS_WINUSB = PLATFORM.isWindows;
const SERIAL_CAPABLE = !PLATFORM.isAndroid && !PLATFORM.isIOS;

let localBridgeAvailable = false;

function driverHelpHtml() {
  return `
    <strong>为什么 Windows 上「批处理能读，但网页端第 1 步显示无兼容设备」？常见有两个原因：</strong><br /><br />
    <strong>原因 A（最常见）：Windows 自带 <code>winusb.inf</code> 缺少 <code>DeviceInterfaceGUIDs</code></strong><br />
    Windows 10/11 会自动用内置 <code>winusb.inf</code> 驱动 <code>04DA:2370</code>，因此 Python 批处理可直接读取；
    但 Chrome/Edge WebUSB 额外要求注册表存在 <code>DeviceInterfaceGUIDs</code>，缺它就会显示「无兼容设备」。<br />
    • <strong>免装驱动解法（推荐）：</strong>直接双击项目根目录的 <code>启动网页激活器.bat</code>，本页面会自动启用<strong>本机 WinUSB 桥接</strong>（与批处理 100% 同通道，无需 Zadig），或直接使用 <code>一键启动_ProRes解锁向导.bat</code>。<br />
    • <strong>若坚持用在线网页第 1 步：</strong>下载 <a href="https://zadig.akeo.ie/" target="_blank" rel="noopener">Zadig</a> → <code>Options → List All Devices</code> → 选中 <code>04DA:2370</code> → 右侧选 <code>WinUSB</code> → 点 <code>Replace Driver</code>（写入接口 GUID）→ <strong>拔插一次 USB 线</strong>再重试。<br /><br />
    <strong>原因 B：相机已经处于串口模式（<code>04DA:FFFE</code> / <code>USB 串行设备 COMx</code>）</strong><br />
    如果你刚用批处理或工具开启过 RAM <code>9340=1</code>，相机此时已变成虚拟串口（不再是 <code>04DA:2370</code>），第 1 步 WebUSB 自然为空——请直接跳过第 1 步，点击下方<strong>第 2 步「连接相机串口」</strong>即可！
  `;
}

async function detectLocalBridge() {
  if (location.hostname !== "localhost" && location.hostname !== "127.0.0.1") return false;
  try {
    const r = await fetch("/api/diag", { cache: "no-store" });
    if (!r.ok) return false;
    const j = await r.json();
    if (!j || !j.bridge) return false;
    localBridgeAvailable = true;
    $("btnUsbProbe").disabled = false;
    $("btnUsbDiag").disabled = false;
    $("btnUsbProbe").textContent = "连接并只读校验 (本机 WinUSB 桥接 · 免 Zadig)";
    $("btnUsbDiag").textContent = "诊断本机 USB 驱动与 COM 端口";
    const banner = $("envBanner");
    const ports = (j.comPorts || []).map(p => p.port).join(", ");
    const extra = j.diag && j.diag.serial_ready
      ? `<br /><br /><strong>检测到相机已在串口模式（${ports || "COMx"}）：</strong>请直接跳过第 1 步，点击下方<strong>第 2 步「连接相机串口」</strong>！`
      : "";
    banner.innerHTML = `<div class="alert ok">
      <strong>本机 WinUSB 桥接已就绪（localhost）</strong>：第 1 步直接调用本机 WinUSB（与批处理同通道，<strong>无需 Zadig、不会出现「无兼容设备」</strong>）；第 2 步走浏览器 WebSerial。全部操作 100% 本地离线。${extra}
    </div>`;
    log(`[本地桥接] 已连接 localhost WinUSB 桥接服务 (diag=${j.diag ? j.diag.verdict : "?"}, COM=${ports || "无"})`, "log-ok");
    return true;
  } catch (_) {
    return false;
  }
}

function checkEnvironment() {
  const hasUsb = "usb" in navigator;
  const hasSerial = "serial" in navigator;
  const secure = window.isSecureContext;
  const banner = $("envBanner");
  if (!secure) {
    banner.innerHTML = `<div class="alert warn">
      <strong>当前页面处于非安全上下文（例如直接双击 file:// 打开）</strong>：Chrome/Edge 会禁用 WebUSB 与 WebSerial。<br />
      请直接运行项目根目录的 <code>启动网页激活器.bat</code>（自动通过 <code>http://localhost:8765</code> 打开并启用免 Zadig 本机桥接），或访问在线版 <a href="https://wlxz-v.github.io/lumix-s9-prores422/" target="_blank" rel="noopener">GitHub Pages</a>。
    </div>`;
  } else if (!hasUsb && !hasSerial) {
    banner.innerHTML = `<div class="alert warn">
      当前浏览器不支持 WebUSB / WebSerial。请使用桌面端 <strong>Chrome 或 Edge（89+）</strong>。
    </div>`;
  } else if (PLATFORM.isAndroid || PLATFORM.isIOS) {
    banner.innerHTML = `<div class="alert warn">
      <strong>手机 / 平板无法完成全部流程。</strong><br />
      安卓 Chrome <strong>没有 WebSerial</strong>（<code>navigator.serial</code> 不存在），iOS 两个 API 都没有。<br />
      <strong>第 2 步注入 ProRes 必须走串口</strong>，请改用桌面电脑：Windows 双击 <code>启动网页激活器.bat</code> 或 <code>一键启动_ProRes解锁向导.bat</code>；macOS 直接开本页即可。
    </div>`;
    $("btnUsbProbe").disabled = true;
    $("btnSerialConnect").disabled = true;
    $("btnUsbDiag").disabled = true;
    return;
  } else if (hasUsb && !hasSerial) {
    banner.innerHTML = `<div class="alert info">
      检测到 <strong>WebUSB</strong> 但没有 <strong>WebSerial</strong>：可完成第 1 步，第 2 步请换桌面 Chrome/Edge。
    </div>`;
  } else if (hasUsb && hasSerial) {
    banner.innerHTML = `<div class="alert ok">
      浏览器环境就绪：<strong>WebUSB + WebSerial</strong> 均可用（安全上下文）。全部操作 100% 本地离线执行，不上传任何数据。`;
    if (NEEDS_WINUSB) {
      banner.innerHTML += `<br /><br />
        <strong>Windows 提示：</strong>若在线版第 1 步提示「无兼容设备」，通常是 Windows 自带 <code>winusb.inf</code> 缺少接口 GUID（或相机已处于 COM 串口模式）——
        <button id="btnShowDrvHelp" style="padding:2px 8px;font-size:12px;">查看原因与免 Zadig 方案</button>
        ，或直接运行本地 <code>启动网页激活器.bat</code>。`;
    }
    banner.innerHTML += "</div>";
  }
  if (!hasUsb || !secure) $("btnUsbProbe").disabled = true;
  if (!hasSerial || !secure || !SERIAL_CAPABLE) $("btnSerialConnect").disabled = true;
  if (!hasUsb || !secure) $("btnUsbDiag").disabled = true;

  const showHelp = $("btnShowDrvHelp");
  if (showHelp) showHelp.addEventListener("click", () => {
    const box = $("drvHelp");
    box.innerHTML = driverHelpHtml();
    box.style.display = "block";
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  $("footerMeta").innerHTML = `
    <span>CODE_VA=${S9_CFG.codeVa} (${S9_CFG.dispatcherBytes}B)</span>
    <span>CTL_VA=${S9_CFG.ctlVa}</span>
    <span>HOOK=${S9_CFG.hookAddr}</span>
    <span>4K_BANK7=${S9_CFG.prores4kAddr}</span>
    <span>DISP_SHA256=${S9_CFG.dispatcherSha256.slice(0, 16)}…</span>
  `;
}

// =========================================================================
// PART 1: WebUSB Service Mode Transport (Byte-exact match to tools/mlservice.py)
// =========================================================================
let usbDev = null;
let usbProbeState = null;

function pktShort(cmd) {
  const buf = new Uint8Array(16);
  buf[0] = 0x08; buf[1] = 0x00; buf[2] = 0xFF; buf[3] = cmd & 0xFF;
  let s = 0; for (let i = 1; i < 14; i++) s += buf[i];
  buf[14] = s & 0xFF; buf[15] = 0x00;
  return buf;
}
function decodeShort(resp, expectedCmd) {
  if (resp.length !== 16) throw new Error(`short reply len=${resp.length} (expected 16): ${hexBytes(resp)}`);
  if (resp[0] !== 0x08 || resp[1] !== 0x00 || resp[2] !== 0xFF || resp[3] !== (expectedCmd & 0xFF)) {
    throw new Error(`short reply header mismatch: ${hexBytes(resp)}`);
  }
  if (resp[15] !== 0x00) throw new Error(`short reply tail != 0x00: ${hexBytes(resp)}`);
  let s = 0; for (let i = 1; i < 14; i++) s += resp[i];
  if (resp[14] !== (s & 0xFF)) throw new Error(`short reply checksum mismatch: ${hexBytes(resp)}`);
  return resp.slice(4, 14);
}
function pktSelector(val) {
  if (val !== 0 && val !== 1) throw new Error("selector value must be 0 or 1");
  const buf = pktShort(0x34);
  buf[4] = 0x40; buf[5] = 0x93;
  buf[6] = val & 0xFF; buf[7] = 0x00;
  buf[8] = 0x10;
  let s = 0; for (let i = 1; i < 14; i++) s += buf[i];
  buf[14] = s & 0xFF;
  return buf;
}
function pktCbw(length) {
  const buf = new Uint8Array(31);
  buf.set([0x55, 0x53, 0x42, 0x43, 0x00, 0x01, 0x02, 0x03], 0);
  buf[8] = length & 0xFF; buf[9] = (length >> 8) & 0xFF;
  buf[10] = (length >> 16) & 0xFF; buf[11] = (length >>> 24) & 0xFF;
  buf[12] = 0x80; buf[14] = 0x0C; buf[15] = 0xE5;
  return buf;
}
function pktConfig(bank, live) {
  const buf = pktCbw(0x2000);
  buf[17] = 0x3E; buf[18] = bank & 0xFF;
  buf[19] = 0x00; buf[20] = 0x90;
  buf[21] = 0x00; buf[22] = 0x20;
  buf[23] = live ? 0x02 : 0x00;
  return buf;
}
function pktFwBlock() {
  const buf = pktCbw(0x18);
  buf[17] = 0xA3;
  return buf;
}
function validateCsw(csw, expectedLen) {
  if (csw.length !== 13) throw new Error(`CSW len=${csw.length} (expected 13): ${hexBytes(csw)}`);
  const sig = [0x55, 0x53, 0x42, 0x53, 0x00, 0x01, 0x02, 0x03];
  for (let i = 0; i < 8; i++) if (csw[i] !== sig[i]) throw new Error(`CSW signature mismatch: ${hexBytes(csw)}`);
  if (csw[12] !== 0x00) throw new Error(`CSW status=0x${csw[12].toString(16)} (non-zero)`);
  const residue = u32le(csw, 8);
  if (residue !== 0 && residue !== expectedLen) throw new Error(`CSW residue=${residue} unexpected`);
}

async function usbControl(dev, wIndex) {
  const res = await dev.controlTransferOut({
    requestType: "vendor",
    recipient: "device",
    request: 0x00,
    value: 0x0000,
    index: wIndex,
  });
  if (res.status !== "ok") throw new Error(`controlTransferOut(wIndex=${wIndex}) status=${res.status}`);
}
async function usbBulkOut(dev, data) {
  const res = await dev.transferOut(1, data);
  if (res.status !== "ok" || res.bytesWritten !== data.length) {
    throw new Error(`bulkOut failed: status=${res.status}, written=${res.bytesWritten}/${data.length}`);
  }
}
async function usbBulkIn(dev, maxLen) {
  const res = await dev.transferIn(1, maxLen);
  if (res.status !== "ok") throw new Error(`bulkIn failed: status=${res.status}`);
  return new Uint8Array(res.data.buffer, res.data.byteOffset, res.data.byteLength);
}
async function usbExchange(dev, pkt, expectedCmd) {
  await usbControl(dev, 0);
  await usbBulkOut(dev, pkt);
  await sleep(100);
  await usbControl(dev, 1);
  let resp = await usbBulkIn(dev, 0x400);
  if (resp.length === 1 && resp[0] === 0x08) {
    await usbControl(dev, 1);
    resp = await usbBulkIn(dev, 0x400);
  }
  return decodeShort(resp, expectedCmd);
}
async function usbReadCbw(dev, cbw) {
  const expectedLen = u32le(cbw, 8);
  await usbBulkOut(dev, cbw);
  await sleep(100);
  const out = new Uint8Array(expectedLen);
  let got = 0;
  while (got < expectedLen) {
    const chunk = await usbBulkIn(dev, Math.max(expectedLen - got, 0x400));
    if (chunk.length === 0) break;
    if (got + chunk.length > expectedLen) throw new Error(`CBW overflow: ${got + chunk.length} > ${expectedLen}`);
    out.set(chunk, got);
    got += chunk.length;
  }
  if (got !== expectedLen) throw new Error(`CBW data len=${got} != expected ${expectedLen}`);
  let csw = await usbBulkIn(dev, 0x400);
  if (csw.length === 0) csw = await usbBulkIn(dev, 0x400);
  validateCsw(csw, expectedLen);
  return out;
}

async function usbProbeFlow() {
  if (localBridgeAvailable) {
    try {
      log("[本机 WinUSB 桥接] 正在只读校验 04DA:2370...");
      const r = await fetch("/api/usb/probe", { method: "POST" });
      const j = await r.json();
      if (!r.ok || !j.ok) throw new Error(j.error || `HTTP ${r.status}`);
      log(`[本机 WinUSB] 识别成功：model_id=${j.modelId}, speed=${j.speed}, live_RAM 9340=0x${j.wLive.toString(16).padStart(4,"0")}, EEPROM=0x${j.w10.toString(16).padStart(4,"0")}/0x${j.w11.toString(16).padStart(4,"0")}`, "log-ok");
      usbProbeState = { bridge: true, modelId: j.modelId, wLive: j.wLive, w10: j.w10, w11: j.w11 };
      $("drvHelp").style.display = "none";
      $("usbStatusGrid").style.display = "grid";
      $("kvModel").textContent = j.modelId;
      $("kvLive9340").textContent = `0x${j.wLive.toString(16).padStart(4, "0")}`;
      $("kvEeprom9340").textContent = `0x${j.w10.toString(16).padStart(4, "0")} / 0x${j.w11.toString(16).padStart(4, "0")}`;
      $("kvFwA3").textContent = j.a3Ascii;
      $("btnUsbEnable").disabled = false;
      $("btnUsbDisable").disabled = false;
      if (j.wLive === 1) $("replugTip").style.display = "block";
    } catch (e) {
      log(`[本机 WinUSB 错误] ${e.message || e}`, "log-err");
      await usbDiagFlow();
    }
    return;
  }
  try {
    if (!usbDev || !usbDev.opened) {
      usbDev = await navigator.usb.requestDevice({
        filters: [{ vendorId: S9_CFG.usbVid, productId: S9_CFG.usbPid }],
      });
      await usbDev.open();
      if (!usbDev.configuration) await usbDev.selectConfiguration(1);
      let ifaceNum = 0;
      for (const iface of usbDev.configuration.interfaces) {
        const alt = iface.alternate;
        if (alt.interfaceClass === 0xFF && alt.interfaceSubclass === 0xA0 && alt.interfaceProtocol === 0xB0) {
          ifaceNum = iface.interfaceNumber;
          break;
        }
      }
      await usbDev.claimInterface(ifaceNum);
      log(`[WebUSB] 已打开 04DA:2370 (interface #${ifaceNum})`, "log-ok");
    }

    const p02 = await usbExchange(usbDev, pktShort(0x02), 0x03);
    const modelId = new TextDecoder("ascii").decode(p02.slice(0, 7));
    log(`[WebUSB] CMD 0x02 -> model_id=${JSON.stringify(modelId)} (${hexBytes(p02)})`);

    const p73 = await usbExchange(usbDev, pktShort(0x73), 0x74);
    log(`[WebUSB] CMD 0x73 -> ${hexBytes(p73)}`);

    const a3 = await usbReadCbw(usbDev, pktFwBlock());
    const a3Ascii = new TextDecoder("ascii").decode(a3).replace(/[^\x20-\x7e]/g, ".");
    log(`[WebUSB] CBW 0xA3 -> ${a3Ascii}`);

    const cfgLive = await usbReadCbw(usbDev, pktConfig(0x10, true));
    const cfg10 = await usbReadCbw(usbDev, pktConfig(0x10, false));
    const cfg11 = await usbReadCbw(usbDev, pktConfig(0x11, false));

    const wLive = u16le(cfgLive, 0x680);
    const w10 = u16le(cfg10, 0x680);
    const w11 = u16le(cfg11, 0x680);
    log(`[WebUSB] Word 9340: live_RAM=0x${wLive.toString(16).padStart(4,"0")}, saved_0x10=0x${w10.toString(16).padStart(4,"0")}, saved_0x11=0x${w11.toString(16).padStart(4,"0")}`, "log-ok");

    usbProbeState = { modelId, cfgLive, cfg10, cfg11, wLive, w10, w11 };
    $("usbStatusGrid").style.display = "grid";
    $("kvModel").textContent = modelId;
    $("kvLive9340").textContent = `0x${wLive.toString(16).padStart(4, "0")}`;
    $("kvEeprom9340").textContent = `0x${w10.toString(16).padStart(4, "0")} / 0x${w11.toString(16).padStart(4, "0")}`;
    $("kvFwA3").textContent = a3Ascii;

    $("btnUsbEnable").disabled = false;
    $("btnUsbDisable").disabled = false;
    if (wLive === 1) $("replugTip").style.display = "block";
  } catch (e) {
    reportUsbFailure(e);
  }
}

// Translate a raw WebUSB failure into the actual operator action required.
function reportUsbFailure(e) {
  const name = (e && e.name) || "";
  const msg = (e && e.message) || String(e);
  log(`[WebUSB 错误] ${name ? name + ": " : ""}${msg}`, "log-err");
  let html = "";
  if (name === "NotFoundError") {
    if (PLATFORM.isWindows) {
      html = driverHelpHtml();
    } else if (PLATFORM.isAndroid || PLATFORM.isIOS) {
      html = `<strong>手机上无法完成此步。</strong>请改用桌面电脑（Windows 双击 <code>启动网页激活器.bat</code> 或 macOS Chrome）。`;
    } else {
      html = `<strong>未选择设备或设备未出现。</strong>请确认相机已进入服务模式（关机 → 按住
        <code>回放 + AF-ON + 方向下</code> → 拨电源开机 → 松手），或若已开启串口请直接跳到第 2 步。`;
    }
  } else if (name === "SecurityError" || /Access denied|Unable to claim/i.test(msg)) {
    html = `<strong>设备被别的驱动 / 程序占用了。</strong><br />
      请先关闭 LUMIX Tether、相机助手、OBS 等程序；如仍在 Windows 浏览器报此错：<br /><br />` + driverHelpHtml();
  } else if (name === "NetworkError" || /disconnected|transfer/i.test(msg)) {
    html = `<strong>USB 传输中断。</strong>多半是线材 / 接触问题：换 USB 3 数据线、换主板后置 USB 口，并确认相机未断电。`;
  } else {
    html = `<strong>未预期的错误：</strong><code>${msg}</code><br />
      可点击「诊断」查看本机设备与驱动状态。`;
  }
  const box = $("drvHelp");
  box.innerHTML = html;
  box.style.display = "block";
}

// Diagnostic: use local mlwindrv bridge when available, else open unfiltered WebUSB chooser.
async function usbDiagFlow() {
  if (localBridgeAvailable) {
    try {
      const r = await fetch("/api/diag", { cache: "no-store" });
      const j = await r.json();
      const d = j.diag || {};
      const ports = (j.comPorts || []).map(p => `${p.port} (${p.desc})`).join(" / ") || "无";
      const box = $("drvHelp");
      const actions = (d.actions || []).map((a, i) => `${i + 1}. ${a}`).join("<br />");
      box.innerHTML = `<strong>本机诊断结论 [${d.verdict || "?"}]：</strong>${d.verdict_text || ""}<br />
        <strong>当前系统 COM 串口：</strong><code>${ports}</code>` + (actions ? `<br /><br />${actions}` : "");
      box.style.display = "block";
      log(`[本机诊断] verdict=${d.verdict} | COM=${ports}`, d.serial_ready || d.winusb_ready ? "log-ok" : "log-warn");
    } catch (e) {
      log(`[本机诊断错误] ${e.message || e}`, "log-err");
    }
    return;
  }
  try {
    const dev = await navigator.usb.requestDevice({ filters: [] });
    log(`[诊断] 浏览器可见设备：VID=0x${dev.vendorId.toString(16).padStart(4, "0")} PID=0x${dev.productId.toString(16).padStart(4, "0")} "${dev.productName || "(无名称)"}"`, "log-ok");
    const isS9 = dev.vendorId === S9_CFG.usbVid && dev.productId === S9_CFG.usbPid;
    const box = $("drvHelp");
    if (isS9) {
      box.innerHTML = `<strong>浏览器能看到 DC-S9（04DA:2370），驱动与 GUID 均正常。</strong>
        请回到第 1 步点「连接并只读校验」，在弹窗里选中它即可。`;
    } else {
      box.innerHTML = `<strong>浏览器能看到其他 USB 设备，但列表里没有 <code>04DA:2370</code>。</strong><br /><br />`
        + (NEEDS_WINUSB ? driverHelpHtml() : "请确认相机已进入服务模式，或若已进入串口模式请直接跳到第 2 步。");
    }
    box.style.display = "block";
  } catch (e) {
    const name = (e && e.name) || "";
    if (name === "NotFoundError") {
      const box = $("drvHelp");
      box.innerHTML = `<strong>诊断结果：浏览器 WebUSB 选择框为空。</strong><br /><br />`
        + (NEEDS_WINUSB ? driverHelpHtml() : "请确认相机已进入服务模式并使用支持数据的 USB-C 线。");
      box.style.display = "block";
    } else {
      log(`[诊断 错误] ${name ? name + ": " : ""}${(e && e.message) || e}`, "log-err");
    }
  }
}

async function usbSetSelector(val) {
  if (localBridgeAvailable) {
    try {
      log(`[本机 WinUSB 桥接] 正在发送纯 RAM 指令 selector(9340 <- ${val})...`);
      const r = await fetch("/api/usb/selector", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ value: val }),
      });
      const j = await r.json();
      if (!r.ok || !j.ok) throw new Error(j.error || `HTTP ${r.status}`);
      $("kvLive9340").textContent = `0x${val.toString(16).padStart(4, "0")}`;
      log(`[本机 WinUSB] ${j.message}`, "log-ok");
      if (val === 1) $("replugTip").style.display = "block";
    } catch (e) {
      log(`[本机 WinUSB 错误] ${e.message || e}`, "log-err");
    }
    return;
  }
  if (!usbDev || !usbProbeState) return;
  try {
    const st = usbProbeState;
    if (st.modelId !== "DSCD641") throw new Error(`机型不匹配 (${st.modelId} != DSCD641)，已中止`);
    if (st.w10 !== 0 || st.w11 !== 0) throw new Error(`EEPROM 保存区 9340 非零，已中止`);
    if (val === 1 && st.wLive === 1) {
      log("[WebUSB] RAM 9340 已经是 0x0001！请保持相机开机，拔插 USB 线。", "log-ok");
      $("replugTip").style.display = "block";
      return;
    }
    if (val === 1 && st.wLive !== 0) throw new Error(`RAM 9340=0x${st.wLive.toString(16)} 非预期值，已中止`);

    log(`[WebUSB] 正在发送纯 RAM 指令 selector(9340 <- ${val})...`);
    const ack = await usbExchange(usbDev, pktSelector(val), 0x01);
    if (!ack.every(b => b === 0)) throw new Error(`非零 ACK: ${hexBytes(ack)}`);

    const afterLive = await usbReadCbw(usbDev, pktConfig(0x10, true));
    const expected = new Uint8Array(st.cfgLive);
    expected[0x680] = val & 0xFF;
    expected[0x681] = 0x00;
    if (!u8Equal(afterLive, expected)) throw new Error("RAM 写后逐字节比对失败！");

    const after10 = await usbReadCbw(usbDev, pktConfig(0x10, false));
    const after11 = await usbReadCbw(usbDev, pktConfig(0x11, false));
    if (!u8Equal(after10, st.cfg10) || !u8Equal(after11, st.cfg11)) {
      throw new Error("EEPROM 保存区发生意外变化！");
    }

    st.cfgLive = afterLive;
    st.wLive = val;
    $("kvLive9340").textContent = `0x${val.toString(16).padStart(4, "0")}`;
    log(`[WebUSB] 校验通过！仅修改 RAM 偏移 0x680 (9340=${val})；EEPROM 0x10/0x11 零改动！`, "log-ok");
    if (val === 1) {
      $("replugTip").style.display = "block";
      try { await usbDev.close(); } catch (_) {}
      usbDev = null;
    }
  } catch (e) {
    log(`[WebUSB 错误] ${e.message || e}`, "log-err");
  }
}

// =========================================================================
// PART 2: WebSerial Console Transport (Byte-exact match to mlconsole.py + mlprores.py)
// =========================================================================
let serialPort = null;
let serialReader = null;
let serialWriter = null;
let serialRxBuf = "";
let serialLastRxTime = 0;
let serialReading = false;

async function serialConnect() {
  try {
    serialPort = await navigator.serial.requestPort();
    await serialPort.open({ baudRate: 115200, dataBits: 8, stopBits: 1, parity: "none", flowControl: "none" });
    try { await serialPort.setSignals({ dataTerminalReady: true, requestToSend: true }); } catch (_) {}
    serialWriter = serialPort.writable.getWriter();
    serialReader = serialPort.readable.getReader();
    serialRxBuf = "";
    serialReading = true;

    (async () => {
      const dec = new TextDecoder("utf-8");
      try {
        while (serialReading) {
          const { value, done } = await serialReader.read();
          if (done) break;
          if (value && value.length) {
            serialRxBuf += dec.decode(value, { stream: true });
            serialLastRxTime = performance.now();
          }
        }
      } catch (err) {
        if (serialReading) log(`[串口读取结束] ${err.message || err}`, "log-warn");
      }
    })();

    await serialCmd("", 400);
    const ver = await serialCmd("version", 900);
    if (!ver.includes(S9_CFG.targetModel) || !ver.includes(S9_CFG.targetVersion)) {
      log(`[串口警告] version 返回未包含 ${S9_CFG.targetModel} / ${S9_CFG.targetVersion}，重试一次...`, "log-warn");
      const ver2 = await serialCmd("version", 900);
      if (!ver2.includes(S9_CFG.targetModel) || !ver2.includes(S9_CFG.targetVersion)) {
        await serialDisconnect();
        throw new Error(`身份核验失败：期望 ${S9_CFG.targetModel} ${S9_CFG.targetVersion}，实际返回: ${JSON.stringify((ver + ver2).slice(0, 120))}`);
      }
    }

    log(`[WebSerial] 已连接并核验通过：LUMIX ${S9_CFG.targetModel} FW ${S9_CFG.targetVersion}`, "log-ok");
    setSerialUi(true);
    await doStatus();
  } catch (e) {
    log(`[WebSerial 错误] ${e.message || e}`, "log-err");
  }
}

async function serialDisconnect() {
  serialReading = false;
  try { if (serialReader) { await serialReader.cancel(); serialReader.releaseLock(); } } catch (_) {}
  try { if (serialWriter) { serialWriter.releaseLock(); } } catch (_) {}
  try { if (serialPort) { await serialPort.close(); } } catch (_) {}
  serialReader = null; serialWriter = null; serialPort = null;
  setSerialUi(false);
  log("[WebSerial] 已断开串口。");
}

function setSerialUi(connected) {
  $("serialBadge").textContent = connected ? "已连接 DC-S9 (0210)" : "未连接";
  $("serialBadge").className = "badge" + (connected ? " ok" : "");
  $("btnSerialDisconnect").disabled = !connected;
  $("btnInstall").disabled = !connected;
  $("btnSwitchMode").disabled = !connected;
  $("btnStatus").disabled = !connected;
  $("btnUninstall").disabled = !connected;
}

async function serialCmd(text, timeoutMs = 700, idleMs = 110) {
  if (!serialWriter) throw new Error("串口未连接");
  serialRxBuf = "";
  serialLastRxTime = performance.now();
  const enc = new TextEncoder().encode(text + "\r");
  await serialWriter.write(enc);
  const start = performance.now();
  while (performance.now() - start < timeoutMs) {
    await sleep(18);
    if (serialRxBuf.length > 0) {
      if (serialRxBuf.includes("\n>") || serialRxBuf.endsWith(">")) break;
      if (performance.now() - serialLastRxTime > idleMs) break;
    }
  }
  return serialRxBuf;
}

async function dqBytes(addrBig, nBytes) {
  const out = new Uint8Array(nBytes);
  const re = /([0-9A-Fa-f]{16}):\s*([0-9A-Fa-f]{16})\s+([0-9A-Fa-f]{16})/;
  let pos = 0;
  for (let off = 0; off < nBytes; off += 16) {
    const cur = addrBig + BigInt(off);
    const resp = await serialCmd(`dq ${cur.toString(16)}`, 750);
    const m = re.exec(resp);
    if (!m) throw new Error(`dq 0x${cur.toString(16)} 解析失败: ${JSON.stringify(resp.slice(0, 120))}`);
    const q0 = BigInt("0x" + m[2]);
    const q1 = BigInt("0x" + m[3]);
    for (let i = 0; i < 8 && pos < nBytes; i++, pos++) out[pos] = Number((q0 >> BigInt(i * 8)) & 0xFFn);
    for (let i = 0; i < 8 && pos < nBytes; i++, pos++) out[pos] = Number((q1 >> BigInt(i * 8)) & 0xFFn);
  }
  return out;
}

function bytesToQwordHexes(u8) {
  if (u8.length % 8 !== 0) throw new Error("length must be multiple of 8");
  const out = [];
  for (let off = 0; off < u8.length; off += 8) {
    let q = 0n;
    for (let i = 0; i < 8; i++) q |= BigInt(u8[off + i]) << BigInt(i * 8);
    out.push(toHex64(q));
  }
  return out;
}

function qwordHexesToBytes(hexArr) {
  const out = new Uint8Array(hexArr.length * 8);
  for (let idx = 0; idx < hexArr.length; idx++) {
    const q = BigInt("0x" + hexArr[idx]);
    for (let i = 0; i < 8; i++) out[idx * 8 + i] = Number((q >> BigInt(i * 8)) & 0xFFn);
  }
  return out;
}

async function eqQwords(addrBig, qwordHexArr, onStep) {
  for (let i = 0; i < qwordHexArr.length; i++) {
    const cur = addrBig + BigInt(i * 8);
    await serialCmd(`eq ${cur.toString(16)} ${qwordHexArr[i]}`, 500, 70);
    if (onStep) onStep(i + 1, qwordHexArr.length);
  }
}

function buildCtlBytes(level, forceMode, resMask) {
  const buf = new Uint8Array(32);
  const dv = new DataView(buf.buffer);
  dv.setUint32(0, S9_CFG.ctlMagic >>> 0, true);
  dv.setUint32(4, level >>> 0, true);
  dv.setUint32(8, forceMode >>> 0, true);
  dv.setUint32(12, resMask >>> 0, true);
  return buf;
}

function setBusy(busy) {
  for (const id of ["btnInstall", "btnSwitchMode", "btnStatus", "btnUninstall", "btnSerialDisconnect"]) {
    $(id).disabled = busy || !serialPort;
  }
}

async function doInstall() {
  setBusy(true);
  setProgress(2, true);
  try {
    const enable4k = $("chkEnable4k").checked;
    const resMask = enable4k ? S9_CFG.defaultResMask : S9_CFG.fhdOnlyResMask;
    const codeVa = BigInt(S9_CFG.codeVa);
    const ctlVa = BigInt(S9_CFG.ctlVa);
    const hookAddr = BigInt(S9_CFG.hookAddr);
    const p4kAddr = BigInt(S9_CFG.prores4kAddr);

    log(`开始安装：策略=${LEVEL_LABELS[selectedLevel]}，res_mask=0x${resMask.toString(16)}，4K补丁=${enable4k ? "开启" : "跳过"}`);

    // 1. Write & verify smart dispatcher
    const dispQ = S9_CFG.dispatcherQwords;
    const dispBytes = qwordHexesToBytes(dispQ);
    log(`[1/4] 写入 ${dispBytes.length} B 智能派发器 -> ${S9_CFG.codeVa}...`);
    await eqQwords(codeVa, dispQ, (i, n) => setProgress(5 + (i / n) * 55));
    const rbDisp = await dqBytes(codeVa, dispBytes.length);
    if (!u8Equal(rbDisp, dispBytes)) throw new Error("派发器 RAM 回读校验不一致！");
    log(`[1/4] 派发器 ${dispBytes.length} B 回读 100% 一致。`, "log-ok");
    setProgress(70);

    // 2. Write & verify 32B control block
    const ctlBytes = buildCtlBytes(selectedLevel, 0, resMask);
    log(`[2/4] 写入 32 B 控制块 -> ${S9_CFG.ctlVa}...`);
    await eqQwords(ctlVa, bytesToQwordHexes(ctlBytes));
    const rbCtl = await dqBytes(ctlVa, 32);
    if (!u8Equal(rbCtl, ctlBytes)) throw new Error("控制块 RAM 回读校验不一致！");
    log(`[2/4] 控制块回读一致。`, "log-ok");
    setProgress(82);

    // 3. Apply 4K/C4K Bank-7 patch if enabled
    if (enable4k) {
      const cur4k = bytesToQwordHexes(await dqBytes(p4kAddr, 8))[0];
      if (cur4k === S9_CFG.prores4kPatchQword) {
        log(`[3/4] 4K Bank-7 补丁 @ ${S9_CFG.prores4kAddr} 已激活。`, "log-ok");
      } else if (cur4k === S9_CFG.prores4kOrigQword) {
        log(`[3/4] 写入 4K Bank-7 单指令补丁 (csel -> nop) @ ${S9_CFG.prores4kAddr}...`);
        await eqQwords(p4kAddr, [S9_CFG.prores4kPatchQword]);
        const rb4k = bytesToQwordHexes(await dqBytes(p4kAddr, 8))[0];
        if (rb4k !== S9_CFG.prores4kPatchQword) throw new Error(`4K 补丁回读不一致: 0x${rb4k}`);
        log(`[3/4] 4K Bank-7 补丁回读验证通过。`, "log-ok");
      } else {
        throw new Error(`0x11F0ED7F8 当前值异常 (0x${cur4k})，为安全中止！`);
      }
    } else {
      log("[3/4] 已选择仅 FHD 模式，跳过 4K Bank-7 补丁。");
    }
    setProgress(92);

    // 4. Patch AVS_AVD_RecStart call site
    log(`[4/4] 挂接录制入口钩子 ${S9_CFG.hookAddr} -> bl ${S9_CFG.codeVa}...`);
    await eqQwords(hookAddr, [S9_CFG.hookPatchQword]);
    const rbHook = bytesToQwordHexes(await dqBytes(hookAddr, 8))[0];
    if (rbHook !== S9_CFG.hookPatchQword) throw new Error(`Hook 回读不一致: 0x${rbHook}`);
    setProgress(100);
    log("全部安装并回读校验通过！现在可安全拔掉 USB 线，在相机原生菜单中自由切换录制！", "log-ok");
    await doStatus();
  } catch (e) {
    log(`[安装失败] ${e.message || e}`, "log-err");
  } finally {
    setBusy(false);
    setTimeout(() => setProgress(0, false), 1200);
  }
}

async function doSwitchMode() {
  setBusy(true);
  try {
    const ctlVa = BigInt(S9_CFG.ctlVa);
    const cur = await dqBytes(ctlVa, 32);
    const dv = new DataView(cur.buffer);
    const magic = dv.getUint32(0, true);
    if (magic !== (S9_CFG.ctlMagic >>> 0)) {
      throw new Error("控制块尚未初始化，请先点击「一键安装并校验 ProRes」。");
    }
    const enable4k = $("chkEnable4k").checked;
    const resMask = enable4k ? S9_CFG.defaultResMask : S9_CFG.fhdOnlyResMask;
    const head = new Uint8Array(16);
    const hdv = new DataView(head.buffer);
    hdv.setUint32(0, S9_CFG.ctlMagic >>> 0, true);
    hdv.setUint32(4, selectedLevel >>> 0, true);
    hdv.setUint32(8, 0, true);
    hdv.setUint32(12, resMask >>> 0, true);
    await eqQwords(ctlVa, bytesToQwordHexes(head));
    log(`[热切换] 已切换策略 -> ${LEVEL_LABELS[selectedLevel]} (res_mask=0x${resMask.toString(16)})`, "log-ok");
    await doStatus();
  } catch (e) {
    log(`[切换失败] ${e.message || e}`, "log-err");
  } finally {
    setBusy(false);
  }
}

async function doStatus() {
  setBusy(true);
  try {
    const hookHex = bytesToQwordHexes(await dqBytes(BigInt(S9_CFG.hookAddr), 8))[0];
    const p4kHex = bytesToQwordHexes(await dqBytes(BigInt(S9_CFG.prores4kAddr), 8))[0];
    const ctl = await dqBytes(BigInt(S9_CFG.ctlVa), 32);
    const dv = new DataView(ctl.buffer);
    const magic = dv.getUint32(0, true);
    const lvl = dv.getUint32(4, true);
    const rmask = dv.getUint32(12, true);
    const lastIn = dv.getUint32(16, true);
    const lastOut = dv.getUint32(20, true);
    const lastFreq = dv.getUint32(24, true);
    const hits = dv.getUint32(28, true);

    const hookState = hookHex === S9_CFG.hookOrigQword ? "STOCK (原厂)"
      : hookHex === S9_CFG.hookPatchQword ? "ACTIVE (已激活)" : `CUSTOM (0x${hookHex})`;
    const p4kState = p4kHex === S9_CFG.prores4kPatchQword ? "PATCHED (Bank-7 1036MB)"
      : p4kHex === S9_CFG.prores4kOrigQword ? "STOCK (原厂)" : `OTHER (0x${p4kHex})`;

    $("liveTelemetryGrid").style.display = "grid";
    $("kvHook").textContent = hookState;
    $("kv4k").textContent = p4kState;
    $("kvLevel").textContent = magic === (S9_CFG.ctlMagic >>> 0)
      ? `${LEVEL_LABELS[lvl] || lvl} | mask=0x${rmask.toString(16)}`
      : "未初始化";
    $("kvHits").textContent = magic === (S9_CFG.ctlMagic >>> 0)
      ? `0x${lastIn.toString(16)} -> 0x${lastOut.toString(16)} (freq=${lastFreq}, hits=${hits})`
      : "-";

    log(`[状态] Hook=${hookState} | 4K=${p4kState} | Level=${magic === (S9_CFG.ctlMagic >>> 0) ? lvl : "uninit"} | hits=${hits}`);
  } catch (e) {
    log(`[状态读取失败] ${e.message || e}`, "log-err");
  } finally {
    setBusy(false);
  }
}

async function doUninstall() {
  if (!confirm("确认立即还原 0x11C774A20 与 0x11F0ED7F8 为原厂指令？")) return;
  setBusy(true);
  try {
    const hookAddr = BigInt(S9_CFG.hookAddr);
    const p4kAddr = BigInt(S9_CFG.prores4kAddr);
    await eqQwords(hookAddr, [S9_CFG.hookOrigQword]);
    const rbH = bytesToQwordHexes(await dqBytes(hookAddr, 8))[0];
    if (rbH !== S9_CFG.hookOrigQword) throw new Error(`Hook 还原校验失败: 0x${rbH}`);
    log(`[卸载] 已还原 ${S9_CFG.hookAddr} 为原厂指令。`, "log-ok");

    const cur4k = bytesToQwordHexes(await dqBytes(p4kAddr, 8))[0];
    if (cur4k === S9_CFG.prores4kPatchQword) {
      await eqQwords(p4kAddr, [S9_CFG.prores4kOrigQword]);
      const rb4 = bytesToQwordHexes(await dqBytes(p4kAddr, 8))[0];
      if (rb4 !== S9_CFG.prores4kOrigQword) throw new Error(`4K 补丁还原校验失败: 0x${rb4}`);
      log(`[卸载] 已还原 ${S9_CFG.prores4kAddr} 为原厂指令。`, "log-ok");
    } else {
      log(`[卸载] ${S9_CFG.prores4kAddr} 已为原厂状态。`);
    }
    await doStatus();
  } catch (e) {
    log(`[卸载失败] ${e.message || e}`, "log-err");
  } finally {
    setBusy(false);
  }
}

// ---- Wire Events ----
$("btnUsbProbe").addEventListener("click", usbProbeFlow);
$("btnUsbDiag").addEventListener("click", usbDiagFlow);
$("btnUsbEnable").addEventListener("click", () => usbSetSelector(1));
$("btnUsbDisable").addEventListener("click", () => usbSetSelector(0));
$("btnSerialConnect").addEventListener("click", serialConnect);
$("btnSerialDisconnect").addEventListener("click", serialDisconnect);
$("btnInstall").addEventListener("click", doInstall);
$("btnSwitchMode").addEventListener("click", doSwitchMode);
$("btnStatus").addEventListener("click", doStatus);
$("btnUninstall").addEventListener("click", doUninstall);
$("btnClearLog").addEventListener("click", () => { logBox.textContent = ""; });

renderPolicies();
renderMenuPreview();
checkEnvironment();
detectLocalBridge();
log(`离线激活器已加载：派发器 ${S9_CFG.dispatcherBytes}B (${S9_CFG.dispatcherQwords.length} qwords), sha256=${S9_CFG.dispatcherSha256.slice(0, 16)}...`);
</script>
</body>
</html>
"""


def render_html() -> str:
    cfg = export_payload_config()
    cfg_json = json.dumps(cfg, indent=2, ensure_ascii=False)
    return HTML_TEMPLATE.replace("__S9_CFG_JSON__", cfg_json)


def main():
    ap = argparse.ArgumentParser(description="Build or verify standalone offline WebUSB+WebSerial activator")
    ap.add_argument("--out", default=WEB_OUT)
    ap.add_argument("--check", action="store_true", help="Verify existing web/index.html matches mlprores.py byte-for-byte")
    args = ap.parse_args()

    rendered = render_html()
    if args.check:
        if not os.path.isfile(args.out):
            print(f"FAIL: missing {args.out}", file=sys.stderr)
            return 1
        actual = open(args.out, "r", encoding="utf-8").read()
        if actual != rendered:
            print(f"FAIL: {args.out} is out of sync with tools/mlprores.py (run python tools/build_web.py)", file=sys.stderr)
            return 1
        cfg = export_payload_config()
        print(
            f"WEB ACTIVATOR SYNC PASS: {args.out} ({len(rendered)} chars, "
            f"dispatcher={cfg['dispatcherBytes']}B, sha256={cfg['dispatcherSha256'][:16]}...)"
        )
        return 0

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(rendered)
    cfg = export_payload_config()
    print(
        f"Wrote standalone offline web activator: {args.out} ({len(rendered)} chars, "
        f"dispatcher={cfg['dispatcherBytes']}B, sha256={cfg['dispatcherSha256'][:16]}...)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
