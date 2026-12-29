"""On-demand loopback HTTP mobile switcher panel for Antigravity Mobile localhost preview.

Pure stdlib (http.server + threading), strictly bound to 127.0.0.1 on an ephemeral port,
authenticated with a per-session random token, validated against DNS rebinding via Host header,
and using pure HTTP fetch/polling (zero WebSockets/SSE for Antigravity Mobile preview compatibility).
"""

from __future__ import annotations

import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
import time
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

DEFAULT_IDLE_TIMEOUT_SEC = 900.0  # 15 minutes
_MAX_BODY_BYTES = 16_384


def _render_mobile_panel_html(token: str) -> str:
    # Token is embedded once into the authenticated HTML response and sent back via X-AGY-Token header.
    safe_token_js = json.dumps(token)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover" />
<meta name="referrer" content="no-referrer" />
<title>AGY 移动切号台</title>
<style>
:root {{
  color-scheme: light dark;
  --bg: #f6f7f9;
  --surface: #ffffff;
  --surface-2: #f1f3f6;
  --border: rgba(15, 23, 42, 0.10);
  --border-strong: rgba(15, 23, 42, 0.20);
  --text: #0f172a;
  --muted: #64748b;
  --accent: #2563eb;
  --accent-soft: rgba(37, 99, 235, 0.12);
  --ok: #16a34a;
  --ok-soft: rgba(22, 163, 74, 0.12);
  --warn: #d97706;
  --warn-soft: rgba(217, 119, 6, 0.13);
  --err: #dc2626;
  --err-soft: rgba(220, 38, 38, 0.12);
  --radius: 14px;
  --radius-sm: 10px;
  --shadow: 0 2px 10px rgba(15, 23, 42, 0.05);
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #0b0e14;
    --surface: #131822;
    --surface-2: #1a2130;
    --border: rgba(255, 255, 255, 0.09);
    --border-strong: rgba(255, 255, 255, 0.18);
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #60a5fa;
    --accent-soft: rgba(96, 165, 250, 0.16);
    --ok: #4ade80;
    --ok-soft: rgba(74, 222, 128, 0.14);
    --warn: #fbbf24;
    --warn-soft: rgba(251, 191, 36, 0.15);
    --err: #f87171;
    --err-soft: rgba(248, 113, 113, 0.16);
    --shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
  }}
}}
* {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; }}
body {{
  margin: 0; padding: 0;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif;
  background: var(--bg); color: var(--text);
  font-size: 14px; line-height: 1.45;
  padding-bottom: calc(28px + env(safe-area-inset-bottom));
}}
.wrap {{ max-width: 560px; margin: 0 auto; padding: 14px 14px 24px; display: grid; gap: 12px; }}
.topbar {{
  position: sticky; top: 0; z-index: 20;
  background: color-mix(in srgb, var(--bg) 88%, transparent);
  backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
  padding: 10px 14px; border-bottom: 1px solid var(--border);
}}
.topbar-inner {{
  max-width: 560px; margin: 0 auto;
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
}}
.brand {{ display: flex; align-items: center; gap: 8px; min-width: 0; }}
.brand-dot {{
  width: 9px; height: 9px; border-radius: 50%; background: var(--ok);
  box-shadow: 0 0 0 3px var(--ok-soft); flex: none;
}}
.brand-dot.is-off {{ background: var(--err); box-shadow: 0 0 0 3px var(--err-soft); }}
.brand-title {{ font-weight: 700; font-size: 15px; letter-spacing: -0.01em; }}
.brand-sub {{ font-size: 11px; color: var(--muted); }}
.top-actions {{ display: flex; align-items: center; gap: 6px; }}

.btn {{
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  min-height: 36px; padding: 0 13px; border-radius: 10px;
  border: 1px solid var(--border); background: var(--surface); color: var(--text);
  font-size: 13px; font-weight: 600; cursor: pointer;
  transition: transform 90ms ease, opacity 120ms ease, background 120ms ease;
}}
.btn:active {{ transform: scale(0.97); }}
.btn:disabled {{ opacity: 0.45; cursor: not-allowed; transform: none; }}
.btn-primary {{ background: var(--accent); color: #fff; border-color: transparent; }}
.btn-danger {{ background: var(--err); color: #fff; border-color: transparent; }}
.btn-sm {{ min-height: 30px; padding: 0 10px; font-size: 12px; border-radius: 8px; }}

.card {{
  background: var(--surface); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 13px 14px; box-shadow: var(--shadow);
  display: grid; gap: 10px;
}}
.card.is-active {{
  border-color: color-mix(in srgb, var(--ok) 48%, var(--border));
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--ok) 25%, transparent), var(--shadow);
}}

.banner {{
  border-radius: var(--radius); padding: 13px 14px; display: grid; gap: 8px;
  border: 1px solid var(--border); background: var(--surface);
}}
.banner.is-info {{ border-color: color-mix(in srgb, var(--accent) 45%, var(--border)); background: var(--accent-soft); }}
.banner.is-ok {{ border-color: color-mix(in srgb, var(--ok) 45%, var(--border)); background: var(--ok-soft); }}
.banner.is-warn {{ border-color: color-mix(in srgb, var(--warn) 45%, var(--border)); background: var(--warn-soft); }}
.banner.is-err {{ border-color: color-mix(in srgb, var(--err) 45%, var(--border)); background: var(--err-soft); }}
.banner-title {{ font-weight: 700; font-size: 14px; }}
.banner-desc {{ font-size: 12.5px; color: var(--text); opacity: 0.88; line-height: 1.5; }}
.banner-actions {{ display: flex; flex-wrap: wrap; gap: 8px; padding-top: 2px; }}

.pill {{
  display: inline-flex; align-items: center; gap: 4px;
  height: 21px; padding: 0 8px; border-radius: 999px;
  font-size: 11px; font-weight: 600; background: var(--surface-2); color: var(--muted);
  border: 1px solid var(--border); white-space: nowrap;
}}
.pill.is-ok {{ color: var(--ok); background: var(--ok-soft); border-color: transparent; }}
.pill.is-accent {{ color: var(--accent); background: var(--accent-soft); border-color: transparent; }}
.pill.is-warn {{ color: var(--warn); background: var(--warn-soft); border-color: transparent; }}
.pill.is-err {{ color: var(--err); background: var(--err-soft); border-color: transparent; }}
button.pill {{ cursor: pointer; font-family: inherit; }}
button.pill:active {{ transform: scale(0.96); }}

.sec-head {{
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
}}
.sec-title {{ font-weight: 700; font-size: 13.5px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}

.toggle-row {{
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding-top: 9px; border-top: 1px solid var(--border);
}}
.toggle-row:first-child {{ border-top: 0; padding-top: 0; }}
.toggle-row.is-disabled {{ opacity: 0.5; }}
.toggle-text {{ display: grid; gap: 2px; min-width: 0; }}
.toggle-label {{ font-weight: 600; font-size: 13px; }}
.toggle-desc {{ font-size: 11.5px; color: var(--muted); line-height: 1.4; }}

.switch {{
  position: relative; width: 44px; height: 26px; border-radius: 999px; flex: none;
  border: 0; background: var(--border-strong); cursor: pointer; padding: 0;
  transition: background 150ms ease;
}}
.switch[aria-checked="true"] {{ background: var(--accent); }}
.switch:disabled {{ opacity: 0.45; cursor: not-allowed; }}
.switch-thumb {{
  position: absolute; top: 3px; left: 3px; width: 20px; height: 20px;
  border-radius: 50%; background: #fff; box-shadow: 0 1px 3px rgba(0,0,0,0.28);
  transition: transform 150ms ease;
}}
.switch[aria-checked="true"] .switch-thumb {{ transform: translateX(18px); }}

.seg {{
  display: grid; grid-template-columns: repeat(3, 1fr); gap: 3px; padding: 3px;
  border-radius: 10px; background: var(--surface-2); border: 1px solid var(--border);
}}
.seg-btn {{
  min-height: 30px; border: 0; border-radius: 7px; background: transparent;
  color: var(--muted); font-size: 12px; font-weight: 600; cursor: pointer;
}}
.seg-btn.is-active {{ background: var(--surface); color: var(--text); box-shadow: 0 1px 3px rgba(0,0,0,0.12); }}

.acc-top {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }}
.acc-ident {{ display: grid; gap: 4px; min-width: 0; }}
.acc-email {{ font-weight: 700; font-size: 14px; word-break: break-all; }}
.acc-tags {{ display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }}

.quota-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }}
.qbox {{
  background: var(--surface-2); border: 1px solid var(--border);
  border-radius: var(--radius-sm); padding: 8px 10px; display: grid; gap: 5px;
}}
.qbox-top {{ display: flex; align-items: baseline; justify-content: space-between; gap: 6px; }}
.qbox-lbl {{ font-size: 11px; color: var(--muted); font-weight: 600; }}
.qbox-pct {{ font-size: 14px; font-weight: 700; font-variant-numeric: tabular-nums; }}
.qbox-pct.is-ok {{ color: var(--ok); }}
.qbox-pct.is-warn {{ color: var(--warn); }}
.qbox-pct.is-err {{ color: var(--err); }}
.bar {{ height: 6px; border-radius: 999px; background: var(--border); overflow: hidden; }}
.bar-fill {{ height: 100%; border-radius: 999px; transition: width 220ms ease; }}
.bar-fill.is-ok {{ background: var(--ok); }}
.bar-fill.is-warn {{ background: var(--warn); }}
.bar-fill.is-err {{ background: var(--err); }}
.qbox-sub {{ font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; }}

.sec-strip {{
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  font-size: 11.5px; color: var(--muted); padding: 5px 9px;
  border-radius: 8px; background: var(--surface-2); font-variant-numeric: tabular-nums;
}}
.acc-foot {{
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding-top: 2px;
}}
.acc-meta {{ font-size: 11.5px; color: var(--muted); }}
.acc-btns {{ display: flex; gap: 6px; }}

.sheet-backdrop {{
  position: fixed; inset: 0; z-index: 50; background: rgba(0, 0, 0, 0.52);
  display: flex; align-items: flex-end; justify-content: center;
  padding: 12px; backdrop-filter: blur(4px);
}}
.sheet {{
  width: 100%; max-width: 520px; background: var(--surface);
  border: 1px solid var(--border); border-radius: 18px;
  padding: 18px 16px calc(16px + env(safe-area-inset-bottom));
  display: grid; gap: 12px; box-shadow: 0 12px 36px rgba(0,0,0,0.35);
}}
.sheet-title {{ font-size: 16px; font-weight: 700; }}
.sheet-email {{
  padding: 9px 11px; border-radius: 10px; background: var(--surface-2);
  font-weight: 700; word-break: break-all; font-size: 13.5px;
}}
.sheet-note {{ font-size: 12.5px; color: var(--muted); line-height: 1.5; }}
.sheet-warn {{
  padding: 9px 11px; border-radius: 10px; background: var(--warn-soft); color: var(--warn);
  font-size: 12.5px; font-weight: 600; line-height: 1.45;
}}
.sheet-warn.is-err {{ background: var(--err-soft); color: var(--err); }}
.sheet-actions {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; padding-top: 4px; }}

.toast {{
  position: fixed; left: 50%; bottom: calc(18px + env(safe-area-inset-bottom));
  transform: translateX(-50%); z-index: 60;
  background: #0f172a; color: #f8fafc; padding: 9px 15px; border-radius: 999px;
  font-size: 12.5px; font-weight: 600; box-shadow: 0 6px 20px rgba(0,0,0,0.28);
  max-width: calc(100vw - 28px); text-align: center;
}}
.toast.is-err {{ background: var(--err); color: #fff; }}
.hidden {{ display: none !important; }}
.mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }}
</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-inner">
    <div class="brand">
      <span class="brand-dot" id="liveDot"></span>
      <div>
        <div class="brand-title">AGY 移动切号台</div>
        <div class="brand-sub" id="subStatus">正在连接桌面端…</div>
      </div>
    </div>
    <div class="top-actions">
      <button type="button" class="btn btn-sm" id="btnSettings">设置</button>
      <button type="button" class="btn btn-sm" id="btnRefresh">刷新</button>
    </div>
  </div>
</header>

<main class="wrap">
  <div id="bannerSlot"></div>
  <section id="settingsCard" class="card hidden"></section>
  <section id="accountsSlot" style="display:grid;gap:10px;"></section>
</main>

<div id="sheetBackdrop" class="sheet-backdrop hidden"></div>
<div id="toastEl" class="toast hidden"></div>

<script>
(() => {{
  const TOKEN = {safe_token_js};
  const state = {{
    ov: null,
    loading: false,
    busy: false,
    showSettings: false,
    handoff: null,
    pendingConfirm: null,
    toastTimer: null,
  }};

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));

  function showToast(msg, isErr = false) {{
    const el = document.getElementById("toastEl");
    el.textContent = msg;
    el.className = "toast" + (isErr ? " is-err" : "");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => el.classList.add("hidden"), 2800);
  }}

  async function copyText(text) {{
    try {{
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        await navigator.clipboard.writeText(text);
        showToast("已复制：" + text);
        return;
      }}
    }} catch (_) {{}}
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    try {{ document.execCommand("copy"); showToast("已复制：" + text); }}
    catch (_) {{ showToast("请长按手动复制：" + text, true); }}
    finally {{ ta.remove(); }}
  }}

  async function api(path, body = null) {{
    const opts = {{
      method: body === null ? "GET" : "POST",
      headers: {{ "X-AGY-Token": TOKEN, "Accept": "application/json" }},
      cache: "no-store",
    }};
    if (body !== null) {{
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }}
    const res = await fetch(path, opts);
    const data = await res.json().catch(() => ({{}}));
    if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
    return data;
  }}

  function fmtPct(val) {{
    if (typeof val !== "number" || !Number.isFinite(val)) return "—";
    return Math.abs(val - Math.round(val)) < 0.05 ? `${{Math.round(val)}}%` : `${{val.toFixed(1)}}%`;
  }}

  function toneOf(val) {{
    if (typeof val !== "number" || !Number.isFinite(val)) return "";
    if (val <= 10) return "is-err";
    if (val <= 30) return "is-warn";
    return "is-ok";
  }}

  function fmtReset(win, isActive) {{
    if (!win) return "重置未知";
    const now = Date.now();
    const passed = win.isResetPassed === true || (typeof win.resetAtMs === "number" && win.resetAtMs <= now);
    if (passed) {{
      if (!isActive && typeof win.projectedNextResetAtMs === "number" && win.projectedNextResetAtMs > now) {{
        return "≈ 已重置 · 下次 " + fmtEta(win.projectedNextResetAtMs - now);
      }}
      return isActive ? "已过重置点" : "≈ 已重置";
    }}
    if (typeof win.resetAtMs === "number" && win.resetAtMs > now) {{
      return fmtEta(win.resetAtMs - now) + " 后重置";
    }}
    return "重置未知";
  }}

  function fmtEta(ms) {{
    const mins = Math.max(1, Math.round(ms / 60000));
    const d = Math.floor(mins / 1440);
    const h = Math.floor((mins % 1440) / 60);
    const m = mins % 60;
    if (d > 0) return `${{d}}d ${{h}}h`;
    if (h > 0) return `${{h}}h ${{m}}m`;
    return `${{m}}m`;
  }}

  function renderBanner(ov) {{
    const slot = document.getElementById("bannerSlot");
    const parts = [];
    const sw = ov.switchState || {{}};
    const mode = ov.remoteClientMode || "mobile_app";

    if (ov.codexBusy) {{
      parts.push(`<div class="banner is-warn">
        <div class="banner-title">Codex 后台任务正在运行</div>
        <div class="banner-desc">现在切号会重启 Antigravity 桌面端并中断当前 Codex 任务，建议等任务完成后再切。</div>
      </div>`);
    }}

    if (sw.status === "restart_pending" || state.handoff) {{
      const email = sw.targetEmail || state.handoff?.targetEmail || "";
      const isSeamless = (sw.switchMode || state.handoff?.switchMode) === "service_reload";
      const chooser = state.handoff?.handoffUrl || "";
      const desc = mode === "desktop_only"
        ? (isSeamless ? "桌面端正在无感重载语言服务（约 2–4 秒）。" : "桌面端正在重启（约 10–30 秒）。")
        : mode === "web"
          ? "桌面端正在切换。请点击下方按钮在手机浏览器切到同一 Google 账号。"
          : (isSeamless
              ? "桌面端正在无感热重载（约 2–4 秒）。若手机端显示离线，请在手机 App 切到下方同一账号并重连主机。"
              : "桌面端正在整窗重启（约 10–30 秒）以重建远程隧道。请复制下方邮箱，在 Antigravity 手机 App 切换至同一 Google 账号并通过面容/指纹重连主机。");
      parts.push(`<div class="banner is-info">
        <div class="banner-title">正在切换桌面端至 ${{esc(email)}}</div>
        <div class="banner-desc">${{esc(desc)}}</div>
        <div class="banner-actions">
          ${{email ? `<button type="button" class="btn btn-primary" data-act="copy" data-val="${{esc(email)}}">复制目标邮箱</button>` : ""}}
          ${{mode === "web" && chooser ? `<a class="btn" href="${{esc(chooser)}}" target="_blank" rel="noopener">打开 Google 切号</a>` : ""}}
        </div>
      </div>`);
    }} else if (sw.status === "failed") {{
      parts.push(`<div class="banner is-err">
        <div class="banner-title">上次切号未完成</div>
        <div class="banner-desc">原因：${{esc(sw.messageCode || "switch_failed")}}（回滚状态：${{esc(sw.rollback || "not_needed")}}）</div>
      </div>`);
    }}

    if (ov.autoSwitch?.reasonCode === "no_mobile_ready_candidates") {{
      parts.push(`<div class="banner is-warn">
        <div class="banner-title">手机远程保护：暂无手机可用备用号</div>
        <div class="banner-desc">当前开启了防断联保护，请在下方账号卡点亮「手机可用」标记。</div>
      </div>`);
    }}
    const lr = ov.autoSwitch?.lastAutoResume;
    const lrFresh = typeof lr?.atMs === "number" && Math.abs(Date.now() - lr.atMs) <= 15 * 60 * 1000;
    if (
      lr?.status === "notified"
      && lrFresh
      && sw.status === "verified"
      && lr.targetEmail
      && sw.targetEmail
      && lr.targetEmail.toLowerCase() === sw.targetEmail.toLowerCase()
    ) {{
      parts.push(`<div class="banner is-info">
        <div class="banner-title">已无损切至 ${{esc(lr.targetEmail)}}</div>
        <div class="banner-desc">未新开对话。回到原对话发送「继续」即可保留完整上下文继续任务。</div>
      </div>`);
    }}
    slot.innerHTML = parts.join("");
  }}

  function renderSettings(ov) {{
    const card = document.getElementById("settingsCard");
    if (!state.showSettings) {{ card.classList.add("hidden"); return; }}
    card.classList.remove("hidden");
    const mode = ov.remoteClientMode || "mobile_app";
    const guard = ov.mobileRemoteGuardEnabled === true;
    const fullRestart = ov.remotePreferFullRestart === true;
    const resumeMode = ov.autoSwitch?.autoResumeMode || (ov.autoSwitch?.autoResumeAfterSwitch === false ? "off" : "structured_handoff");
    const seamless = ov.seamlessReloadEnabled !== false;
    card.innerHTML = `
      <div class="sec-head">
        <div class="sec-title">远程控制与切号保护</div>
        <button type="button" class="btn btn-sm" data-act="close-settings">收起</button>
      </div>
      <div class="toggle-row">
        <div class="toggle-text">
          <div class="toggle-label">远程客户端类型</div>
          <div class="toggle-desc">按常用远程方式调整切号重连指引</div>
        </div>
      </div>
      <div class="seg">
        <button type="button" class="seg-btn ${{mode === "desktop_only" ? "is-active" : ""}}" data-act="set-mode" data-mode="desktop_only">仅桌面</button>
        <button type="button" class="seg-btn ${{mode === "web" ? "is-active" : ""}}" data-act="set-mode" data-mode="web">Web 远程</button>
        <button type="button" class="seg-btn ${{mode === "mobile_app" ? "is-active" : ""}}" data-act="set-mode" data-mode="mobile_app">原生 App</button>
      </div>
      <div class="toggle-row">
        <div class="toggle-text">
          <div class="toggle-label">手机远程防断联保护</div>
          <div class="toggle-desc">禁用提前自动切号，仅在 0% 耗尽时自动切到「手机可用」账号</div>
        </div>
        <button type="button" class="switch" role="switch" aria-checked="${{guard}}" data-act="toggle-guard" ${{state.busy ? "disabled" : ""}}><span class="switch-thumb"></span></button>
      </div>
      <div class="toggle-row ${{guard ? "" : "is-disabled"}}">
        <div class="toggle-text">
          <div class="toggle-label">远程保护时切号整窗重启</div>
          <div class="toggle-desc">默认优先无感切号。若手机远程无法重连，可开启整窗重启</div>
        </div>
        <button type="button" class="switch" role="switch" aria-checked="${{fullRestart}}" data-act="toggle-full-restart" ${{!guard || state.busy ? "disabled" : ""}}><span class="switch-thumb"></span></button>
      </div>
      <div class="toggle-row">
        <div class="toggle-text">
          <div class="toggle-label">优先无感热重载</div>
          <div class="toggle-desc">仅重载语言服务（约 2–4 秒，不关主窗口）</div>
        </div>
        <button type="button" class="switch" role="switch" aria-checked="${{seamless}}" data-act="toggle-seamless" ${{state.busy ? "disabled" : ""}}><span class="switch-thumb"></span></button>
      </div>
      <div class="toggle-row">
        <div class="toggle-text">
          <div class="toggle-label">配额耗尽切号后续跑策略</div>
          <div class="toggle-desc">推荐「原对话提示」保持 100% 上下文，无人值守可选「自动结构化续跑」</div>
        </div>
      </div>
      <div class="seg">
        <button type="button" class="seg-btn ${{resumeMode === "notify_in_place" ? "is-active" : ""}}" data-act="set-auto-resume-mode" data-resume-mode="notify_in_place" ${{state.busy ? "disabled" : ""}}>原对话提示</button>
        <button type="button" class="seg-btn ${{resumeMode === "structured_handoff" ? "is-active" : ""}}" data-act="set-auto-resume-mode" data-resume-mode="structured_handoff" ${{state.busy ? "disabled" : ""}}>自动结构化续跑</button>
        <button type="button" class="seg-btn ${{resumeMode === "off" ? "is-active" : ""}}" data-act="set-auto-resume-mode" data-resume-mode="off" ${{state.busy ? "disabled" : ""}}>关闭</button>
      </div>
    `;
  }}

  function renderAccounts(ov) {{
    const slot = document.getElementById("accountsSlot");
    const accounts = ov.accounts || [];
    const nextEmail = (ov.autoSwitch?.nextCandidate?.email || "").toLowerCase();
    const restartBlocked = ov.switchState?.status === "restart_pending";
    if (!accounts.length) {{
      slot.innerHTML = `<div class="card"><div class="toggle-desc">未检测到已保存的 AGY 账号。</div></div>`;
      return;
    }}
    slot.innerHTML = accounts.map((acc) => {{
      const pools = acc.pools || [];
      const gem = pools.find((p) => p.poolKey === "shared_gemini_main") || {{}};
      const sec = pools.find((p) => p.poolKey === "shared_3p_pool");
      const h5 = gem.fiveHour;
      const w7 = gem.weekly;
      const now = Date.now();
      const h5Assumed = !acc.isActive && h5 && (h5.isResetPassed || (typeof h5.resetAtMs === "number" && h5.resetAtMs <= now));
      const w7Assumed = !acc.isActive && w7 && (w7.isResetPassed || (typeof w7.resetAtMs === "number" && w7.resetAtMs <= now));
      const h5Pct = h5Assumed ? 100 : (typeof h5?.remainingPct === "number" ? h5.remainingPct : null);
      const w7Pct = w7Assumed ? 100 : (typeof w7?.remainingPct === "number" ? w7.remainingPct : null);
      const isNext = !acc.isActive && nextEmail && acc.email.toLowerCase() === nextEmail;

      const mobileBadge = acc.remoteSupported === false
        ? `<span class="pill is-err">Enterprise · 不支持手机</span>`
        : `<button type="button" class="pill ${{acc.mobileReady ? "is-accent" : ""}}" data-act="toggle-mobile-ready" data-id="${{esc(acc.accountId)}}" ${{state.busy ? "disabled" : ""}}>${{acc.mobileReady ? "✓ 手机可用" : "+ 手机可用"}}</button>`;
      const autoIn = acc.autoSwitchEnabled !== false;
      const queueBadge = `<button type="button" class="pill ${{autoIn ? "is-accent" : "is-warn"}}" data-act="toggle-auto-switch" data-id="${{esc(acc.accountId)}}" ${{state.busy ? "disabled" : ""}}>${{autoIn ? "✓ 自动切号" : "仅手动"}}</button>`;

      const secHtml = sec ? `<div class="sec-strip">
        <span>CLAUDE / GPT</span>
        <span>5H ${{esc(sec.fiveHour?.isResetPassed && !acc.isActive ? "≈ 已重置" : fmtPct(sec.fiveHour?.remainingPct))}} · 7D ${{esc(fmtPct(sec.weekly?.remainingPct))}}</span>
      </div>` : "";

      let actionBtn = "";
      if (acc.isActive) {{
        actionBtn = `<button type="button" class="btn btn-sm" data-act="copy" data-val="${{esc(acc.email)}}">复制邮箱</button>`;
      }} else if (!acc.switchable) {{
        actionBtn = `<span class="pill">${{esc(acc.switchBlockReason || "不可切")}}</span>`;
      }} else {{
        actionBtn = `<button type="button" class="btn btn-primary btn-sm" data-act="ask-switch" data-id="${{esc(acc.accountId)}}" ${{state.busy || restartBlocked ? "disabled" : ""}}>切换到此号</button>`;
      }}

      return `<article class="card ${{acc.isActive ? "is-active" : ""}}">
        <div class="acc-top">
          <div class="acc-ident">
            <div class="acc-email">${{esc(acc.email)}}</div>
            <div class="acc-tags">
              ${{acc.isActive ? `<span class="pill is-ok">当前在线</span>` : ""}}
              ${{isNext ? `<span class="pill is-accent">下次优先</span>` : ""}}
              ${{acc.tierLabel ? `<span class="pill">${{esc(acc.tierLabel)}}</span>` : ""}}
              ${{queueBadge}}
              ${{mobileBadge}}
            </div>
          </div>
        </div>
        <div class="quota-grid">
          <div class="qbox">
            <div class="qbox-top">
              <span class="qbox-lbl">Gemini 5H</span>
              <span class="qbox-pct ${{h5Assumed ? "is-ok" : toneOf(h5Pct)}}">${{h5Assumed ? "≈ 已重置" : fmtPct(h5Pct)}}</span>
            </div>
            <div class="bar"><div class="bar-fill ${{h5Assumed ? "is-ok" : toneOf(h5Pct)}}" style="width:${{h5Pct ?? 0}}%"></div></div>
            <div class="qbox-sub">${{esc(fmtReset(h5, acc.isActive))}}</div>
          </div>
          <div class="qbox">
            <div class="qbox-top">
              <span class="qbox-lbl">Gemini 7D</span>
              <span class="qbox-pct ${{w7Assumed ? "is-ok" : toneOf(w7Pct)}}">${{w7Assumed ? "≈ 已重置" : fmtPct(w7Pct)}}</span>
            </div>
            <div class="bar"><div class="bar-fill ${{w7Assumed ? "is-ok" : toneOf(w7Pct)}}" style="width:${{w7Pct ?? 0}}%"></div></div>
            <div class="qbox-sub">${{esc(fmtReset(w7, acc.isActive))}}</div>
          </div>
        </div>
        ${{secHtml}}
        <div class="acc-foot">
          <span class="acc-meta">${{acc.isActive ? "桌面端正在运行"
            : acc.switchGroup === "manual_only" ? "仅手动切入"
            : acc.switchGroup === "low_weekly_warning" ? "周额预警 · 已降低优先级"
            : acc.switchGroup === "tail_fallback" ? "尾量兜底号 (<5%)" : "待命"}}</span>
          <div class="acc-btns">
            <button type="button" class="btn btn-sm" data-act="refresh-one" data-id="${{esc(acc.accountId)}}" ${{state.busy ? "disabled" : ""}}>刷新</button>
            ${{actionBtn}}
          </div>
        </div>
      </article>`;
    }}).join("");
  }}

  function renderSheet() {{
    const bg = document.getElementById("sheetBackdrop");
    const c = state.pendingConfirm;
    if (!c) {{ bg.classList.add("hidden"); bg.innerHTML = ""; return; }}
    bg.classList.remove("hidden");
    const ov = state.ov || {{}};
    const guard = ov.mobileRemoteGuardEnabled === true;
    const fullRestart = (ov.seamlessReloadEnabled === false) || (guard && ov.remotePreferFullRestart === true);
    const warns = [];
    if (c.acc.remoteSupported === false) {{
      warns.push(`<div class="sheet-warn is-err">⚠️ 该账号为 Gemini Enterprise，官方不支持手机端 Remote Control，切换后手机端将无法重连！</div>`);
    }} else if (!c.acc.mobileReady) {{
      warns.push(`<div class="sheet-warn">⚠️ 该账号尚未标记「手机可用」，请确认手机端已登录此账号，否则切换后 Remote Control 会断开。</div>`);
    }}
    if (ov.codexBusy) {{
      warns.push(`<div class="sheet-warn is-err">⚠️ 当前有 Codex 后台任务运行中，继续切号会中断该任务。</div>`);
    }}
    if (c.confirmationId) {{
      warns.push(`<div class="sheet-warn is-err">⚠️ 当前活跃账号缺少本地备份刷新令牌，切出后可能需要重新登录才能切回。</div>`);
    }}
    bg.innerHTML = `<div class="sheet" role="dialog" aria-modal="true">
      <div class="sheet-title">${{c.confirmationId ? "二次确认切换账号" : "确认切换桌面端账号"}}</div>
      <div class="sheet-email">${{esc(c.acc.email)}}</div>
      <div class="sheet-note">预计方式：<b>${{fullRestart ? "整窗重启（约 10–30 秒，重建远程隧道）" : "无感热重载（约 2–4 秒，不关主窗口）"}}</b></div>
      ${{warns.join("")}}
      <div class="sheet-actions">
        <button type="button" class="btn" data-act="cancel-sheet" ${{state.busy ? "disabled" : ""}}>取消</button>
        <button type="button" class="btn ${{warns.length ? "btn-danger" : "btn-primary"}}" data-act="confirm-switch" ${{state.busy ? "disabled" : ""}}>${{state.busy ? "切换中…" : "确认切换"}}</button>
      </div>
    </div>`;
  }}

  function render() {{
    const ov = state.ov;
    const dot = document.getElementById("liveDot");
    const sub = document.getElementById("subStatus");
    if (!ov) return;
    const online = ov.available !== false;
    dot.className = "brand-dot" + (online ? "" : " is-off");
    const guardTag = ov.mobileRemoteGuardEnabled ? " · 远程保护开" : "";
    sub.textContent = (ov.active?.email || "桌面离线") + guardTag;
    renderBanner(ov);
    renderSettings(ov);
    renderAccounts(ov);
    renderSheet();
  }}

  async function refresh(silent = false) {{
    if (state.loading) return;
    state.loading = true;
    try {{
      const data = await api("/api/overview");
      state.ov = data;
      if (data.switchState?.status === "verified" && state.handoff) {{
        state.handoff = null;
      }}
      render();
    }} catch (err) {{
      if (!silent) showToast("刷新失败：" + (err.message || err), true);
    }} finally {{
      state.loading = false;
    }}
  }}

  async function updateSettings(patch) {{
    if (state.busy) return;
    state.busy = true; render();
    try {{
      const res = await api("/api/settings", patch);
      const persistFailed = res?.autoSwitch?.reasonCode === "auto_switch_persistence_failed"
        || (patch.autoResumeMode !== undefined && res?.autoSwitch?.autoResumeMode !== patch.autoResumeMode);
      showToast(persistFailed ? "保存失败" : "已保存设置", persistFailed);
      await refresh(true);
    }} catch (err) {{
      showToast("保存失败：" + (err.message || err), true);
    }} finally {{
      state.busy = false; render();
    }}
  }}

  async function doSwitch() {{
    const c = state.pendingConfirm;
    if (!c || state.busy) return;
    state.busy = true; renderSheet();
    try {{
      const payload = {{ accountId: c.acc.accountId }};
      if (c.confirmationId) payload.confirmationId = c.confirmationId;
      const res = await api("/api/switch", payload);
      if (res.status === "confirmation_required" && res.confirmationId) {{
        state.pendingConfirm = {{ acc: c.acc, confirmationId: res.confirmationId }};
        state.busy = false; renderSheet();
        return;
      }}
      state.pendingConfirm = null;
      if (res.status === "restart_scheduled") {{
        state.handoff = {{
          targetEmail: res.targetEmail || c.acc.email,
          handoffUrl: res.handoffUrl || null,
          switchMode: res.switchMode || null,
        }};
        showToast("已触发切号：" + (res.targetEmail || c.acc.email));
      }} else if (res.status === "already_active") {{
        showToast("当前已在线此账号");
      }} else {{
        showToast("切号被拦截：" + (res.reason || res.status), true);
      }}
      await refresh(true);
    }} catch (err) {{
      showToast("切号失败：" + (err.message || err), true);
    }} finally {{
      state.busy = false; render();
    }}
  }}

  document.addEventListener("click", async (ev) => {{
    const btn = ev.target.closest("[data-act],#btnRefresh,#btnSettings");
    if (!btn) return;
    if (btn.id === "btnRefresh") {{ await refresh(false); showToast("已刷新"); return; }}
    if (btn.id === "btnSettings") {{ state.showSettings = !state.showSettings; render(); return; }}
    const act = btn.dataset.act;
    if (act === "close-settings") {{ state.showSettings = false; render(); }}
    else if (act === "copy") {{ await copyText(btn.dataset.val || ""); }}
    else if (act === "set-mode") {{ await updateSettings({{ remoteClientMode: btn.dataset.mode }}); }}
    else if (act === "toggle-guard") {{ await updateSettings({{ mobileRemoteGuardEnabled: !(state.ov?.mobileRemoteGuardEnabled === true) }}); }}
    else if (act === "toggle-full-restart") {{ await updateSettings({{ remotePreferFullRestart: !(state.ov?.remotePreferFullRestart === true) }}); }}
    else if (act === "set-auto-resume-mode") {{ await updateSettings({{ autoResumeMode: btn.dataset.resumeMode }}); }}
    else if (act === "toggle-seamless") {{ await updateSettings({{ seamlessReloadEnabled: !(state.ov?.seamlessReloadEnabled !== false) }}); }}
    else if (act === "toggle-mobile-ready") {{
      const acc = (state.ov?.accounts || []).find((a) => a.accountId === btn.dataset.id);
      if (acc) await updateSettings({{ mobileReadyAccountId: acc.accountId, mobileReady: !acc.mobileReady }});
    }}
    else if (act === "toggle-auto-switch") {{
      const acc = (state.ov?.accounts || []).find((a) => a.accountId === btn.dataset.id);
      if (acc) await updateSettings({{ autoSwitchAccountId: acc.accountId, autoSwitchEnabled: acc.autoSwitchEnabled === false }});
    }}
    else if (act === "refresh-one") {{
      if (state.busy) return;
      state.busy = true; render();
      try {{
        const res = await api("/api/refresh", {{ accountId: btn.dataset.id }});
        showToast(res.status === "updated" ? "额度已刷新" : ("状态：" + (res.reason || res.status)));
        await refresh(true);
      }} catch (err) {{
        showToast("刷新失败：" + (err.message || err), true);
      }} finally {{
        state.busy = false; render();
      }}
    }}
    else if (act === "ask-switch") {{
      const acc = (state.ov?.accounts || []).find((a) => a.accountId === btn.dataset.id);
      if (acc) {{ state.pendingConfirm = {{ acc, confirmationId: null }}; renderSheet(); }}
    }}
    else if (act === "cancel-sheet") {{ state.pendingConfirm = null; renderSheet(); }}
    else if (act === "confirm-switch") {{ await doSwitch(); }}
  }});

  refresh(true);
  setInterval(() => {{
    if (!document.hidden && !state.busy) refresh(true);
  }}, 10000);
}})();
</script>
</body>
</html>
"""


class MobilePanelServer:
    """On-demand loopback HTTP server rendering a mobile-first AGY account switcher."""

    def __init__(
        self,
        *,
        get_overview: Callable[[], dict[str, Any]],
        refresh_quota: Callable[[str], dict[str, Any]],
        set_settings: Callable[[dict[str, Any]], dict[str, Any]],
        switch_account: Callable[[str, str | None], tuple[dict[str, Any], str | None]],
        finish_restart: Callable[[str, bool], bool],
        is_codex_busy: Callable[[], bool] = lambda: False,
        idle_timeout_sec: float = DEFAULT_IDLE_TIMEOUT_SEC,
        now_ms_fn: Callable[[], int] | None = None,
    ) -> None:
        self._get_overview = get_overview
        self._refresh_quota = refresh_quota
        self._set_settings = set_settings
        self._switch_account = switch_account
        self._finish_restart = finish_restart
        self._is_codex_busy = is_codex_busy
        self._idle_timeout_sec = max(10.0, float(idle_timeout_sec))
        self._now_ms = now_ms_fn or (lambda: int(time.time() * 1000))

        self._lock = threading.Lock()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._idle_timer: threading.Timer | None = None
        self._token: str = ""
        self._port: int = 0
        self._expires_at_ms: int = 0
        self._closed = False

    def ensure_started(self) -> dict[str, Any]:
        with self._lock:
            if self._closed:
                raise RuntimeError("MobilePanelServer is closed.")
            if self._httpd is not None and self._port > 0:
                self._touch_locked()
                return {
                    "url": f"http://localhost:{self._port}/?token={self._token}",
                    "port": self._port,
                    "expiresAtMs": self._expires_at_ms,
                }
            token = secrets.token_urlsafe(24)
            panel = self

            class _Handler(BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                    return

                def _valid_host(self) -> bool:
                    host = str(self.headers.get("Host") or "").strip().lower()
                    return host in {f"localhost:{panel._port}", f"127.0.0.1:{panel._port}"}

                def _valid_token(self, query_token: str | None = None) -> bool:
                    expected = panel._token
                    if not expected:
                        return False
                    cand = query_token if query_token is not None else str(self.headers.get("X-AGY-Token") or "")
                    return bool(cand) and hmac.compare_digest(cand, expected)

                def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
                    self.send_response(status)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store, max-age=0")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header(
                        "Content-Security-Policy",
                        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; base-uri 'none'",
                    )
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    self.wfile.flush()

                def _send_json(self, status: int, payload: dict[str, Any]) -> None:
                    self._send_bytes(
                        status,
                        "application/json; charset=utf-8",
                        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    )

                def _read_json(self) -> dict[str, Any] | None:
                    raw_len = self.headers.get("Content-Length") or "0"
                    try:
                        length = int(raw_len)
                    except ValueError:
                        return None
                    if length < 0 or length > _MAX_BODY_BYTES:
                        return None
                    if length == 0:
                        return {}
                    raw = self.rfile.read(length)
                    try:
                        parsed = json.loads(raw.decode("utf-8"))
                        return parsed if isinstance(parsed, dict) else None
                    except Exception:
                        return None

                def do_GET(self) -> None:  # noqa: N802
                    if not self._valid_host():
                        self._send_json(HTTPStatus.FORBIDDEN, {"error": "invalid_host"})
                        return
                    parsed = urlparse(self.path)
                    if parsed.path in {"/", ""}:
                        q_tok = (parse_qs(parsed.query).get("token") or [""])[0]
                        if not self._valid_token(q_tok):
                            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                            return
                        panel._touch()
                        html = _render_mobile_panel_html(panel._token).encode("utf-8")
                        self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html)
                        return
                    if parsed.path == "/api/overview":
                        if not self._valid_token():
                            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                            return
                        panel._touch()
                        try:
                            ov = panel._get_overview()
                            ov = {**ov, "available": True, "codexBusy": bool(panel._is_codex_busy())}
                            self._send_json(HTTPStatus.OK, ov)
                        except Exception:
                            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "overview_failed"})
                        return
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

                def do_POST(self) -> None:  # noqa: N802
                    if not self._valid_host():
                        self._send_json(HTTPStatus.FORBIDDEN, {"error": "invalid_host"})
                        return
                    if not self._valid_token():
                        self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                        return
                    panel._touch()
                    body = self._read_json()
                    if body is None:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json"})
                        return
                    path = urlparse(self.path).path
                    if path == "/api/settings":
                        allowed = {
                            "enabled",
                            "proactiveEarliestReset",
                            "lowQuotaThresholdPct",
                            "directBackupQueryEnabled",
                            "seamlessReloadEnabled",
                            "remoteClientMode",
                            "mobileRemoteGuardEnabled",
                            "remotePreferFullRestart",
                            "autoResumeMode",
                            "autoResumeAfterSwitch",
                            "mobileReadyAccountId",
                            "mobileReady",
                            "autoSwitchAccountId",
                            "autoSwitchEnabled",
                            "dismissSwitchNotice",
                        }
                        clean = {k: v for k, v in body.items() if k in allowed}
                        if not clean:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "empty_patch"})
                            return
                        try:
                            res = panel._set_settings(clean)
                            self._send_json(HTTPStatus.OK, res)
                        except ValueError:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_settings"})
                        except Exception:
                            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "settings_failed"})
                        return
                    if path == "/api/refresh":
                        acc_id = str(body.get("accountId") or "").strip()
                        if not acc_id:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "missing_account_id"})
                            return
                        try:
                            res = panel._refresh_quota(acc_id)
                            self._send_json(HTTPStatus.OK, res)
                        except Exception:
                            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "refresh_failed"})
                        return
                    if path == "/api/switch":
                        acc_id = str(body.get("accountId") or "").strip()
                        conf_id = body.get("confirmationId")
                        if not acc_id:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "missing_account_id"})
                            return
                        try:
                            res, release_id = panel._switch_account(
                                acc_id,
                                str(conf_id) if isinstance(conf_id, str) and conf_id else None,
                            )
                        except Exception:
                            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "switch_failed"})
                            return
                        self._send_json(HTTPStatus.OK, res)
                        if release_id and res.get("status") == "restart_scheduled":
                            # Give the HTTP client a brief window to read and render the handoff card before restart.
                            timer = threading.Timer(0.15, panel._finish_restart, args=(release_id, True))
                            timer.daemon = True
                            timer.start()
                        elif release_id:
                            panel._finish_restart(release_id, False)
                        return
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            httpd.daemon_threads = True
            self._token = token
            self._httpd = httpd
            self._port = int(httpd.server_address[1])
            self._thread = threading.Thread(
                target=httpd.serve_forever,
                kwargs={"poll_interval": 0.25},
                name="agy-mobile-panel",
                daemon=True,
            )
            self._thread.start()
            self._touch_locked()
            return {
                "url": f"http://localhost:{self._port}/?token={self._token}",
                "port": self._port,
                "expiresAtMs": self._expires_at_ms,
            }

    def _touch(self) -> None:
        with self._lock:
            self._touch_locked()

    def _touch_locked(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
        self._expires_at_ms = int(self._now_ms() + self._idle_timeout_sec * 1000.0)
        timer = threading.Timer(self._idle_timeout_sec, self.stop)
        timer.daemon = True
        timer.start()
        self._idle_timer = timer

    def stop(self) -> None:
        with self._lock:
            timer = self._idle_timer
            self._idle_timer = None
            httpd = self._httpd
            self._httpd = None
            self._port = 0
            self._token = ""
            self._expires_at_ms = 0
        if timer is not None:
            timer.cancel()
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self._closed = True
        self.stop()
