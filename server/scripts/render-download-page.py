#!/usr/bin/env python3
"""
恩普内部通信（方案B · 雾光淡蓝）离线 SVG 二维码下载导航页生成器
- 自动扫描下载目录内的 .apk / .ipa / .exe / .dmg，计算精确体积、更新时间、完整与短 SHA256
- 自动探测当前 APK 内置特性以识别线上版本（v1.2.0 / v1.1.0 / v1.0.0），亦支持 --version 显式指定
- 内置离线矢量 SVG 二维码（segno）、设备智能推荐、微信扫码提示、深浅色主题切换、四端交互式使用手册、FAQ 与版本更新日志
- 零外部前端 CDN 依赖，内网/离线环境同样秒开
"""
import argparse
import datetime
import hashlib
import html
import io
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def format_size(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def format_mtime(path: Path) -> str:
    tz = datetime.timezone(datetime.timedelta(hours=8))
    dt = datetime.datetime.fromtimestamp(path.stat().st_mtime, tz=tz)
    return dt.strftime("%Y-%m-%d %H:%M")


def calc_sha256(path: Path) -> Tuple[str, str]:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    full = h.hexdigest()
    return full, full[:12]


def make_qr_svg(url: str) -> str:
    try:
        import segno
    except ImportError:
        return (
            '<div class="qr-fallback">安装 python3-segno 后<br/>重新运行即可生成离线二维码</div>'
        )
    qr = segno.make(url, error="m")
    buf = io.BytesIO()
    qr.save(
        buf,
        kind="svg",
        scale=5,
        border=2,
        dark="#172A3E",
        light="#FFFFFF",
        xmldecl=False,
        svgclass="qr-svg",
    )
    return buf.getvalue().decode("utf-8")


def find_first(dl_dir: Path, patterns: List[str]) -> Optional[Path]:
    for pat in patterns:
        matches = sorted(dl_dir.glob(pat))
        if matches:
            return matches[0]
    return None


def detect_live_version(apk: Optional[Path], forced: str = "auto") -> str:
    if forced and forced.lower() != "auto":
        return forced if forced.startswith("v") else f"v{forced}"
    if apk and apk.exists():
        try:
            with zipfile.ZipFile(apk, "r") as zf:
                dex_names = [n for n in zf.namelist() if n.endswith(".dex")]
                has_rtc = False
                has_keepalive = False
                for name in dex_names:
                    data = zf.read(name)
                    if b"EnpuCallActivity" in data or b"EnpuRtcManager" in data:
                        has_rtc = True
                        break
                    if b"EnpuKeepAliveService" in data:
                        has_keepalive = True
                if has_rtc:
                    return "v1.2.0"
                if has_keepalive:
                    return "v1.1.0"
        except Exception:
            pass
    return "v1.0.0"


def build_file_meta(f: Optional[Path]) -> Dict[str, str]:
    if not f or not f.exists():
        return {
            "exists": "0",
            "name": "",
            "size": "",
            "mtime": "",
            "sha_full": "",
            "sha_short": "",
        }
    sha_full, sha_short = calc_sha256(f)
    return {
        "exists": "1",
        "name": f.name,
        "size": format_size(f.stat().st_size),
        "mtime": format_mtime(f),
        "sha_full": sha_full,
        "sha_short": sha_short,
    }


def render_single_meta_html(meta: Dict[str, str]) -> str:
    if meta["exists"] != "1":
        return '<div class="meta-empty">当前尚未上传该平台安装包，请通过 GitHub Actions 编译后放入下载目录。</div>'
    return (
        '<div class="meta-grid">'
        f'<span>体积：<strong>{html.escape(meta["size"])}</strong></span>'
        f'<span>更新：<strong>{html.escape(meta["mtime"])}</strong></span>'
        f'<span class="sha-wrap">SHA256：<button type="button" class="sha-chip" '
        f'data-copy="{html.escape(meta["sha_full"])}" title="点击复制完整 64 位 SHA256 校验值">'
        f'<code>{html.escape(meta["sha_short"])}</code><span class="copy-ico">复制</span></button></span>'
        "</div>"
    )


def render_mac_meta_html(arm: Dict[str, str], x64: Dict[str, str]) -> str:
    rows = []
    if arm["exists"] == "1":
        rows.append(
            '<div class="meta-line">'
            f'<span class="arch-pill">M 芯片 (arm64)</span>'
            f'<strong>{html.escape(arm["size"])}</strong>'
            f'<span class="dot-sep">·</span><span>{html.escape(arm["mtime"])}</span>'
            f'<button type="button" class="sha-chip" data-copy="{html.escape(arm["sha_full"])}" title="点击复制完整 SHA256">'
            f'<code>{html.escape(arm["sha_short"])}</code><span class="copy-ico">复制</span></button>'
            "</div>"
        )
    if x64["exists"] == "1":
        rows.append(
            '<div class="meta-line">'
            f'<span class="arch-pill secondary">Intel (x64)</span>'
            f'<strong>{html.escape(x64["size"])}</strong>'
            f'<span class="dot-sep">·</span><span>{html.escape(x64["mtime"])}</span>'
            f'<button type="button" class="sha-chip" data-copy="{html.escape(x64["sha_full"])}" title="点击复制完整 SHA256">'
            f'<code>{html.escape(x64["sha_short"])}</code><span class="copy-ico">复制</span></button>'
            "</div>"
        )
    if not rows:
        return '<div class="meta-empty">当前尚未上传 macOS 安装包。</div>'
    return '<div class="meta-stack">' + "".join(rows) + "</div>"


def render_dl_btn(meta: Dict[str, str], label: str, cls: str = "dl-btn") -> str:
    if meta["exists"] != "1":
        return f'<span class="{cls} disabled">待上传安装包</span>'
    fname = html.escape(meta["name"])
    return f'<a class="{cls}" href="/download/{fname}" download>{html.escape(label)}</a>'


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>恩普内部通信 · 全平台客户端下载中心与使用手册</title>
  <meta name="theme-color" content="#4A90E2" />
  <meta name="description" content="恩普内部通信（方案B · 雾光淡蓝）全平台客户端下载、分平台使用手册与版本更新日志" />
  <link rel="icon" href="/favicon.ico" />
  <style>
    :root {
      --primary: #4A90E2;
      --primary-hover: #3B7CC9;
      --primary-disabled: #A9CCF2;
      --bubble-bg: #DCEBFB;
      --bubble-text: #172A3E;
      --bg: #EFF3F8;
      --header: rgba(246, 249, 252, 0.9);
      --card: #FFFFFF;
      --card-sub: #F8FBFF;
      --text: #1F2937;
      --muted: #64748B;
      --border: #DCE6F0;
      --code-bg: #F1F5F9;
      --shadow: 0 8px 24px rgba(23, 42, 62, 0.06);
      --shadow-hover: 0 12px 30px rgba(74, 144, 226, 0.14);
      --badge-green-bg: #DCFCE7;
      --badge-green-text: #166534;
      --badge-amber-bg: #FEF3C7;
      --badge-amber-text: #92400E;
      --badge-blue-bg: #DCEBFB;
      --badge-blue-text: #1D4ED8;
      --badge-gray-bg: #E2E8F0;
      --badge-gray-text: #475569;
      --warn-bg: #FFFBEB;
      --warn-border: #FCD34D;
      --warn-text: #92400E;
    }

    html[data-theme="dark"] {
      --primary: #5B9FF0;
      --primary-hover: #4A90E2;
      --primary-disabled: #2B4B72;
      --bubble-bg: #234A7A;
      --bubble-text: #EEF5FD;
      --bg: #111824;
      --header: rgba(23, 32, 46, 0.92);
      --card: #1E2736;
      --card-sub: #17202E;
      --text: #E5E7EB;
      --muted: #94A3B8;
      --border: #253244;
      --code-bg: #111824;
      --shadow: 0 10px 28px rgba(0, 0, 0, 0.28);
      --shadow-hover: 0 14px 34px rgba(91, 159, 240, 0.18);
      --badge-green-bg: rgba(34, 197, 94, 0.18);
      --badge-green-text: #86EFAC;
      --badge-amber-bg: rgba(245, 158, 11, 0.18);
      --badge-amber-text: #FDE68A;
      --badge-blue-bg: rgba(91, 159, 240, 0.22);
      --badge-blue-text: #BFDBFE;
      --badge-gray-bg: #253244;
      --badge-gray-text: #CBD5E1;
      --warn-bg: rgba(245, 158, 11, 0.12);
      --warn-border: rgba(245, 158, 11, 0.42);
      --warn-text: #FDE68A;
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }
    html { scroll-behavior: smooth; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.65;
      min-height: 100vh;
      transition: background 0.2s ease, color 0.2s ease;
    }
    a { color: var(--primary); }

    /* 吸顶毛玻璃顶栏 */
    .topbar {
      position: sticky;
      top: 0;
      z-index: 40;
      background: var(--header);
      backdrop-filter: blur(12px);
      -webkit-backdrop-filter: blur(12px);
      border-bottom: 1px solid var(--border);
      padding: 14px 20px;
    }
    .topbar-inner {
      max-width: 1080px;
      margin: 0 auto;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      flex-wrap: wrap;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      text-decoration: none;
    }
    .brand svg {
      width: 46px;
      height: 46px;
      border-radius: 12px;
      box-shadow: 0 6px 16px rgba(74, 144, 226, 0.2);
      flex-shrink: 0;
    }
    .brand h1 {
      font-size: 19px;
      color: var(--bubble-text);
      font-weight: 700;
      letter-spacing: 0.2px;
      line-height: 1.25;
    }
    .brand p {
      font-size: 12px;
      color: var(--muted);
    }
    .nav-links {
      display: flex;
      align-items: center;
      gap: 4px;
      flex-wrap: wrap;
    }
    .nav-links a {
      text-decoration: none;
      color: var(--muted);
      font-size: 14px;
      font-weight: 600;
      padding: 6px 12px;
      border-radius: 8px;
      transition: background 0.15s ease, color 0.15s ease;
    }
    .nav-links a:hover {
      background: var(--bubble-bg);
      color: var(--bubble-text);
    }
    .topbar-actions {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .theme-btn {
      width: 38px;
      height: 38px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--card);
      color: var(--text);
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      transition: border-color 0.15s ease, background 0.15s ease;
    }
    .theme-btn:hover {
      border-color: var(--primary);
      background: var(--bubble-bg);
    }
    .web-btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 9px 16px;
      background: var(--primary);
      color: #FFFFFF;
      text-decoration: none;
      border-radius: 10px;
      font-size: 14px;
      font-weight: 600;
      transition: background 0.15s ease, transform 0.12s ease;
    }
    .web-btn:hover {
      background: var(--primary-hover);
      transform: translateY(-1px);
    }

    .container {
      max-width: 1080px;
      margin: 22px auto 64px;
      padding: 0 20px;
    }

    /* 微信内置浏览器提示条 & 智能设备推荐条 */
    .wechat-banner {
      display: none;
      background: var(--warn-bg);
      border: 1px solid var(--warn-border);
      color: var(--warn-text);
      border-radius: 12px;
      padding: 12px 16px;
      margin-bottom: 16px;
      font-size: 13.5px;
      font-weight: 600;
    }
    .device-banner {
      display: none;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      flex-wrap: wrap;
      background: linear-gradient(135deg, var(--bubble-bg) 0%, var(--card) 100%);
      border: 1px solid var(--primary);
      border-radius: 14px;
      padding: 14px 18px;
      margin-bottom: 18px;
      box-shadow: var(--shadow);
    }
    .device-banner-text {
      display: flex;
      align-items: center;
      gap: 10px;
      font-size: 14px;
      color: var(--bubble-text);
    }
    .device-dot {
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: #22C55E;
      box-shadow: 0 0 0 4px rgba(34, 197, 94, 0.2);
      flex-shrink: 0;
    }

    /* 英雄区与双离线二维码 */
    .hero-qr {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 26px;
      margin-bottom: 24px;
      box-shadow: var(--shadow);
      display: grid;
      grid-template-columns: 1.25fr 1fr;
      gap: 24px;
      align-items: center;
    }
    @media (max-width: 820px) {
      .hero-qr { grid-template-columns: 1fr; padding: 20px; }
      .nav-links { display: none; }
    }
    .badge-row {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      background: var(--bubble-bg);
      color: var(--bubble-text);
      font-size: 12px;
      font-weight: 700;
      padding: 4px 11px;
      border-radius: 999px;
    }
    .badge.live {
      background: var(--badge-green-bg);
      color: var(--badge-green-text);
    }
    .hero-text h2 {
      font-size: 25px;
      color: var(--bubble-text);
      margin-bottom: 10px;
      line-height: 1.3;
    }
    .hero-text p {
      font-size: 14px;
      color: var(--muted);
      margin-bottom: 10px;
    }
    .hero-quick-actions {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      margin-top: 14px;
    }
    .ghost-btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 14px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--card-sub);
      color: var(--bubble-text);
      font-size: 13px;
      font-weight: 600;
      text-decoration: none;
      cursor: pointer;
      transition: background 0.15s ease, border-color 0.15s ease;
    }
    .ghost-btn:hover {
      background: var(--bubble-bg);
      border-color: var(--primary);
    }
    .qr-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 14px;
    }
    .qr-box {
      background: var(--card-sub);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px 12px;
      text-align: center;
    }
    .qr-box svg.qr-svg {
      width: 144px;
      height: 144px;
      max-width: 100%;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: #FFFFFF;
      padding: 4px;
    }
    .qr-fallback {
      width: 144px;
      height: 144px;
      margin: 0 auto;
      display: flex;
      align-items: center;
      justify-content: center;
      border: 1px dashed var(--primary-disabled);
      border-radius: 10px;
      font-size: 12px;
      color: var(--muted);
      padding: 8px;
    }
    .qr-label {
      margin-top: 8px;
      font-size: 13px;
      font-weight: 700;
      color: var(--bubble-text);
    }
    .qr-sub {
      font-size: 11px;
      color: var(--muted);
    }

    /* 通用区块标题 */
    .section-head {
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin: 30px 0 14px;
    }
    .section-head h3 {
      font-size: 20px;
      font-weight: 700;
      color: var(--bubble-text);
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .section-head p {
      font-size: 13px;
      color: var(--muted);
    }
    .anchor-offset { scroll-margin-top: 84px; }

    /* 下载卡片 */
    .cards {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 18px;
    }
    @media (max-width: 740px) {
      .cards { grid-template-columns: 1fr; }
    }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 22px;
      box-shadow: var(--shadow);
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 14px;
      transition: transform 0.16s ease, box-shadow 0.16s ease, border-color 0.16s ease;
    }
    .card:hover {
      transform: translateY(-2px);
      box-shadow: var(--shadow-hover);
      border-color: var(--primary-disabled);
    }
    .card.recommended {
      border: 2px solid var(--primary);
      box-shadow: var(--shadow-hover);
    }
    .card-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
    }
    .card-title-wrap {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .plat-icon {
      width: 38px;
      height: 38px;
      border-radius: 10px;
      background: var(--bubble-bg);
      color: var(--primary);
      display: inline-flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
    }
    .card-title {
      font-size: 17px;
      font-weight: 700;
      color: var(--bubble-text);
    }
    .card-sub {
      font-size: 12px;
      color: var(--muted);
    }
    .tag {
      font-size: 12px;
      padding: 3px 9px;
      border-radius: 6px;
      background: var(--bubble-bg);
      color: var(--bubble-text);
      font-weight: 700;
      white-space: nowrap;
    }
    .card-desc {
      font-size: 13.5px;
      color: var(--muted);
      margin-top: 10px;
    }
    .meta-grid {
      margin-top: 12px;
      padding: 10px 12px;
      border-radius: 10px;
      background: var(--card-sub);
      border: 1px solid var(--border);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px 14px;
      font-size: 12.5px;
      color: var(--muted);
    }
    .meta-stack {
      margin-top: 12px;
      padding: 10px 12px;
      border-radius: 10px;
      background: var(--card-sub);
      border: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      gap: 8px;
      font-size: 12.5px;
      color: var(--muted);
    }
    .meta-line {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
    }
    .arch-pill {
      font-size: 11px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 5px;
      background: var(--bubble-bg);
      color: var(--bubble-text);
    }
    .arch-pill.secondary {
      background: var(--badge-gray-bg);
      color: var(--badge-gray-text);
    }
    .dot-sep { opacity: 0.45; }
    .meta-empty {
      margin-top: 10px;
      font-size: 12.5px;
      color: var(--muted);
    }
    .sha-wrap {
      display: inline-flex;
      align-items: center;
      gap: 4px;
    }
    .sha-chip {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      border: 1px solid var(--border);
      background: var(--card);
      color: var(--bubble-text);
      padding: 2px 7px;
      border-radius: 6px;
      cursor: pointer;
      font-size: 12px;
      transition: border-color 0.15s ease, background 0.15s ease;
    }
    .sha-chip:hover {
      border-color: var(--primary);
      background: var(--bubble-bg);
    }
    .sha-chip code {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11.5px;
    }
    .copy-ico {
      font-size: 11px;
      color: var(--primary);
      font-weight: 600;
    }
    .btn-row {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
    }
    .dl-btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      padding: 10px 16px;
      background: var(--primary);
      color: #FFFFFF;
      text-decoration: none;
      border-radius: 10px;
      font-size: 14px;
      font-weight: 600;
      flex: 1;
      min-width: 148px;
      text-align: center;
      transition: background 0.15s ease;
    }
    .dl-btn:hover { background: var(--primary-hover); }
    .dl-btn.secondary {
      background: var(--card-sub);
      color: var(--bubble-text);
      border: 1px solid var(--border);
    }
    .dl-btn.secondary:hover { background: var(--bubble-bg); border-color: var(--primary); }
    .dl-btn.disabled {
      background: var(--primary-disabled);
      cursor: not-allowed;
      pointer-events: none;
    }

    .web-strip {
      margin-top: 16px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px 22px;
      box-shadow: var(--shadow);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      flex-wrap: wrap;
    }

    /* 使用手册交互式 Tab 面板 */
    .panel {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 22px;
      box-shadow: var(--shadow);
    }
    .tab-bar {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      border-bottom: 1px solid var(--border);
      padding-bottom: 14px;
      margin-bottom: 18px;
    }
    .tab-btn {
      border: 1px solid var(--border);
      background: var(--card-sub);
      color: var(--muted);
      padding: 8px 15px;
      border-radius: 10px;
      font-size: 13.5px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .tab-btn:hover {
      border-color: var(--primary);
      color: var(--bubble-text);
    }
    .tab-btn.active {
      background: var(--primary);
      border-color: var(--primary);
      color: #FFFFFF;
    }
    .tab-pane { display: none; }
    .tab-pane.active { display: block; }

    .step-grid {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 14px;
    }
    @media (max-width: 740px) {
      .step-grid { grid-template-columns: 1fr; }
    }
    .step-card {
      background: var(--card-sub);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px;
    }
    .step-card h4 {
      font-size: 15px;
      color: var(--bubble-text);
      margin-bottom: 8px;
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .step-num {
      width: 24px;
      height: 24px;
      border-radius: 50%;
      background: var(--primary);
      color: #FFFFFF;
      font-size: 12px;
      font-weight: 700;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
    }
    .step-card p, .step-card li {
      font-size: 13.5px;
      color: var(--muted);
    }
    .step-card ul, .step-card ol {
      padding-left: 18px;
      margin-top: 6px;
    }
    .step-card li { margin-bottom: 5px; }
    .step-card strong { color: var(--text); }
    .inline-code {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      background: var(--code-bg);
      color: var(--bubble-text);
      padding: 2px 6px;
      border-radius: 5px;
      border: 1px solid var(--border);
      word-break: break-all;
    }
    .callout {
      margin-top: 14px;
      padding: 13px 16px;
      border-radius: 12px;
      background: var(--bubble-bg);
      color: var(--bubble-text);
      font-size: 13.5px;
      border-left: 4px solid var(--primary);
    }
    .callout.warn {
      background: var(--warn-bg);
      color: var(--warn-text);
      border-left-color: #F59E0B;
    }

    /* FAQ 折叠面板 */
    .faq-list {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    details.faq-item {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px 18px;
      box-shadow: var(--shadow);
    }
    details.faq-item summary {
      cursor: pointer;
      list-style: none;
      font-size: 15px;
      font-weight: 700;
      color: var(--bubble-text);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }
    details.faq-item summary::-webkit-details-marker { display: none; }
    details.faq-item summary::after {
      content: "+";
      font-size: 18px;
      color: var(--primary);
      font-weight: 700;
      flex-shrink: 0;
    }
    details.faq-item[open] summary::after { content: "−"; }
    .faq-body {
      margin-top: 10px;
      padding-top: 10px;
      border-top: 1px solid var(--border);
      font-size: 13.5px;
      color: var(--muted);
    }
    .faq-body p { margin-bottom: 6px; }
    .cmd-box {
      margin-top: 6px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      background: var(--code-bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 10px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      color: var(--bubble-text);
      overflow-x: auto;
    }

    /* 时间轴更新日志 */
    .timeline {
      position: relative;
      padding-left: 26px;
      display: flex;
      flex-direction: column;
      gap: 18px;
    }
    .timeline::before {
      content: "";
      position: absolute;
      left: 8px;
      top: 10px;
      bottom: 10px;
      width: 2px;
      background: var(--border);
    }
    .release {
      position: relative;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 20px 22px;
      box-shadow: var(--shadow);
    }
    .release::before {
      content: "";
      position: absolute;
      left: -23px;
      top: 24px;
      width: 12px;
      height: 12px;
      border-radius: 50%;
      background: var(--primary);
      border: 3px solid var(--bg);
      box-shadow: 0 0 0 2px var(--primary);
    }
    .release-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    .release-ver-group {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }
    .release-ver {
      font-size: 18px;
      font-weight: 800;
      color: var(--bubble-text);
    }
    .status-pill {
      font-size: 11.5px;
      font-weight: 700;
      padding: 3px 9px;
      border-radius: 999px;
    }
    .status-pill.latest { background: var(--badge-green-bg); color: var(--badge-green-text); }
    .status-pill.rolling { background: var(--badge-amber-bg); color: var(--badge-amber-text); }
    .status-pill.history { background: var(--badge-gray-bg); color: var(--badge-gray-text); }
    .plat-pill {
      font-size: 11.5px;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 6px;
      background: var(--card-sub);
      border: 1px solid var(--border);
      color: var(--muted);
    }
    .release-date {
      font-size: 12.5px;
      color: var(--muted);
      font-weight: 600;
    }
    .log-list {
      list-style: none;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .log-list li {
      font-size: 13.5px;
      color: var(--text);
      display: flex;
      align-items: flex-start;
      gap: 8px;
    }
    .log-tag {
      font-size: 11px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 5px;
      flex-shrink: 0;
      margin-top: 2px;
    }
    .log-tag.add { background: var(--badge-blue-bg); color: var(--badge-blue-text); }
    .log-tag.opt { background: var(--badge-green-bg); color: var(--badge-green-text); }
    .log-tag.fix { background: var(--badge-amber-bg); color: var(--badge-amber-text); }

    .footer {
      text-align: center;
      margin-top: 38px;
      padding-top: 18px;
      border-top: 1px solid var(--border);
      font-size: 12.5px;
      color: var(--muted);
    }

    /* 轻提示 Toast */
    .toast {
      position: fixed;
      left: 50%;
      bottom: 28px;
      transform: translateX(-50%) translateY(20px);
      background: #172A3E;
      color: #FFFFFF;
      padding: 10px 18px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 600;
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.2s ease, transform 0.2s ease;
      z-index: 99;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.25);
    }
    .toast.show {
      opacity: 1;
      transform: translateX(-50%) translateY(0);
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="#top">
        __LOGO_SVG__
        <div>
          <h1>恩普内部通信</h1>
          <p>安全高效的企业内部通信平台 · 私有服务器直连版</p>
        </div>
      </a>
      <nav class="nav-links" aria-label="页面导航">
        <a href="#downloads">客户端下载</a>
        <a href="#manual">使用手册</a>
        <a href="#faq">常见问题</a>
        <a href="#changelog">更新日志</a>
      </nav>
      <div class="topbar-actions">
        <button type="button" class="theme-btn" id="themeToggle" title="切换浅色 / 深色主题" aria-label="切换主题">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="12" r="4"></circle>
            <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"></path>
          </svg>
        </button>
        <a class="web-btn" href="__WEB_URL__/" target="_blank" rel="noopener">打开网页版直连聊天</a>
      </div>
    </div>
  </header>

  <main class="container" id="top">
    <div class="wechat-banner" id="wechatBanner">
      检测到您正在微信内置浏览器中访问：微信会拦截安装包直接下载，请点击右上角「⋯」选择「在浏览器打开」后下载安装。
    </div>

    <div class="device-banner" id="deviceBanner">
      <div class="device-banner-text">
        <span class="device-dot"></span>
        <span id="deviceBannerMsg">已为您匹配适合当前设备的客户端版本</span>
      </div>
      <a class="web-btn" id="deviceBannerBtn" href="#downloads">立即前往下载</a>
    </div>

    <section class="hero-qr">
      <div class="hero-text">
        <div class="badge-row">
          <span class="badge">方案B · 雾光淡蓝定制版</span>
          <span class="badge live">当前线上版本：__LIVE_VERSION__</span>
        </div>
        <h2>全平台客户端下载中心</h2>
        <p>所有客户端均已内置企业私有加密服务器通道与 EP 品牌标识，<strong>安装打开即可直接登录互通</strong>，无需手动配置任何服务器地址。</p>
        <p>右侧二维码纯离线矢量生成，无外部依赖，手机微信或浏览器扫码即刻打开。</p>
        <div class="hero-quick-actions">
          <a class="ghost-btn" href="#manual">查看新手与保活使用手册</a>
          <a class="ghost-btn" href="#changelog">查看版本更新日志</a>
          <button type="button" class="ghost-btn" data-copy="__PORTAL_URL__">复制本下载页链接</button>
        </div>
      </div>
      <div class="qr-grid">
        <div class="qr-box">
          __QR_PORTAL__
          <div class="qr-label">扫码打开下载中心</div>
          <div class="qr-sub">手机查看全平台安装包与手册</div>
        </div>
        <div class="qr-box">
          __QR_APK__
          <div class="qr-label">Android / 鸿蒙扫码直装</div>
          <div class="qr-sub">系统浏览器扫码直接下载 APK</div>
        </div>
      </div>
    </section>

    <div class="section-head anchor-offset" id="downloads">
      <div>
        <h3>全平台客户端下载</h3>
        <p>支持 Android / 鸿蒙、iPhone / iPad、Windows、macOS 与网页版五端消息实时同步</p>
      </div>
      <p>点击校验码可一键复制完整 64 位 SHA256</p>
    </div>

    <section class="cards">
      <article class="card" data-platform="android">
        <div>
          <div class="card-head">
            <div class="card-title-wrap">
              <div class="plat-icon" aria-hidden="true">
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="5" y="2" width="14" height="20" rx="2" ry="2"></rect>
                  <line x1="12" y1="18" x2="12.01" y2="18"></line>
                </svg>
              </div>
              <div>
                <div class="card-title">Android 安卓 / 鸿蒙端</div>
                <div class="card-sub">Android 7.0+ · 鸿蒙 3/4 &amp; 5+ 卓易通</div>
              </div>
            </div>
            <span class="tag">__ANDROID_TAG__</span>
          </div>
          <p class="card-desc">__ANDROID_DESC__</p>
          __ANDROID_META__
        </div>
        <div class="btn-row">
          __ANDROID_BTN__
          <a class="dl-btn secondary" href="#manual" data-jump-tab="android">查看保活设置</a>
        </div>
      </article>

      <article class="card" data-platform="ios">
        <div>
          <div class="card-head">
            <div class="card-title-wrap">
              <div class="plat-icon" aria-hidden="true">
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M12 20.94c1.5 0 2.75 1.06 4 1.06 3 0 6-8 6-12.22A4.91 4.91 0 0 0 17 5c-2.22 0-4 1.44-5 2-1-.56-2.78-2-5-2a4.9 4.9 0 0 0-5 4.78C2 14 5 22 8 22c1.25 0 2.5-1.06 4-1.06Z"></path>
                  <path d="M10 2c1 .5 2 2 2 5"></path>
                </svg>
              </div>
              <div>
                <div class="card-title">iPhone / iPad（iOS 端）</div>
                <div class="card-sub">iOS 13.0+ · 免越狱个人 Apple ID 侧载</div>
              </div>
            </div>
            <span class="tag">免费自签 / 巨魔直装</span>
          </div>
          <p class="card-desc">已剔除不兼容免费个人 Apple ID 的推送扩展，兼容 Sideloadly / 爱思助手免越狱自签及巨魔商店（TrollStore）永久直装。</p>
          __IOS_META__
        </div>
        <div class="btn-row">
          __IOS_BTN__
          <a class="dl-btn secondary" href="#manual" data-jump-tab="ios">3 步安装指引</a>
        </div>
      </article>

      <article class="card" data-platform="windows">
        <div>
          <div class="card-head">
            <div class="card-title-wrap">
              <div class="plat-icon" aria-hidden="true">
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="2" y="3" width="20" height="14" rx="2" ry="2"></rect>
                  <line x1="8" y1="21" x2="16" y2="21"></line>
                  <line x1="12" y1="17" x2="12" y2="21"></line>
                </svg>
              </div>
              <div>
                <div class="card-title">Windows 桌面客户端</div>
                <div class="card-sub">Windows 10 / Windows 11 (64 位)</div>
              </div>
            </div>
            <span class="tag">Win10 / Win11</span>
          </div>
          <p class="card-desc">原生桌面安装程序，自动创建「恩普内部通信」桌面快捷方式，支持托盘后台常驻、快捷键截屏与本地离线消息缓存。</p>
          __WIN_META__
        </div>
        <div class="btn-row">
          __WIN_BTN__
          <a class="dl-btn secondary" href="#manual" data-jump-tab="desktop">安装说明</a>
        </div>
      </article>

      <article class="card" data-platform="macos">
        <div>
          <div class="card-head">
            <div class="card-title-wrap">
              <div class="plat-icon" aria-hidden="true">
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="3" y="4" width="18" height="12" rx="2"></rect>
                  <path d="M2 20h20"></path>
                </svg>
              </div>
              <div>
                <div class="card-title">macOS 桌面客户端</div>
                <div class="card-sub">macOS 11+ · Apple Silicon M1–M4 / Intel</div>
              </div>
            </div>
            <span class="tag">双架构原生包</span>
          </div>
          <p class="card-desc">提供 Apple Silicon（M1–M4 系列）与 Intel 双架构原生安装包，打开 DMG 拖入「应用程序」文件夹即可使用。</p>
          __MAC_META__
        </div>
        <div class="btn-row">
          __MAC_ARM_BTN__
          __MAC_X64_BTN__
        </div>
      </article>
    </section>

    <section class="web-strip">
      <div>
        <div class="card-title" style="font-size:16px;">免安装网页聊天端（Web 极速版）</div>
        <p class="card-sub" style="margin-top:3px;">临时使用公共电脑或不想安装软件？直接用 Chrome / Edge / Safari 浏览器访问即可收发消息、传输文件与加密通话。</p>
      </div>
      <div class="btn-row" style="flex:0 0 auto;">
        <a class="web-btn" href="__WEB_URL__/" target="_blank" rel="noopener">立即打开网页版</a>
        <button type="button" class="ghost-btn" data-copy="__WEB_URL__/">复制网页版网址</button>
      </div>
    </section>

    <!-- 使用手册 -->
    <div class="section-head anchor-offset" id="manual">
      <div>
        <h3>使用手册</h3>
        <p>涵盖新员工快速上手、安卓后台保活防漏提醒、iPhone 免越狱自签续签及电脑端放行指引</p>
      </div>
    </div>

    <section class="panel">
      <div class="tab-bar" role="tablist">
        <button type="button" class="tab-btn active" data-tab="quickstart" role="tab">1. 快速上手</button>
        <button type="button" class="tab-btn" data-tab="android" role="tab">2. Android / 鸿蒙保活必设</button>
        <button type="button" class="tab-btn" data-tab="ios" role="tab">3. iPhone / iPad 安装与续签</button>
        <button type="button" class="tab-btn" data-tab="desktop" role="tab">4. Windows / macOS 与网页版</button>
      </div>

      <!-- Tab 1: 快速上手 -->
      <div class="tab-pane active" id="tab-quickstart">
        <div class="step-grid">
          <div class="step-card">
            <h4><span class="step-num">1</span>免配置直连企业私有服</h4>
            <p>所有端客户端在打包时均已内置企业私有服务器地址与 HTTPS/WSS 加密通道，打开应用直接进入登录页，<strong>无需填写 IP、端口或域名</strong>。</p>
          </div>
          <div class="step-card">
            <h4><span class="step-num">2</span>账号登录与自助注册</h4>
            <ul>
              <li><strong>管理员已分配账号</strong>：直接输入手机号与初始密码登录（登录后建议在「我的 → 账号与安全」修改密码）。</li>
              <li><strong>自助注册新账号</strong>：点击「注册」→ 输入手机号、设置密码并填入企业内部注册验证码（联系管理员获取）。</li>
              <li><strong>电脑端扫码登录</strong>：手机端点击右上角「+ → 扫一扫」扫描电脑/网页端二维码即可秒登，支持手机 + 电脑<strong>多端同时在线</strong>。</li>
            </ul>
          </div>
          <div class="step-card">
            <h4><span class="step-num">3</span>添加同事与发起沟通</h4>
            <ul>
              <li>点击右上角「<strong>+ → 添加朋友</strong>」，输入同事的<strong>手机号</strong>或<strong>恩普账号</strong>搜索添加，或面对面扫二维码名片。</li>
              <li>支持单聊、企业多人群聊、<code>@</code> 指定成员提醒、消息引用回复、2 分钟内撤回、图片/语音/大文件传输及历史消息云端漫游。</li>
            </ul>
          </div>
          <div class="step-card">
            <h4><span class="step-num">4</span>实时语音与视频通话（1v1）</h4>
            <ul>
              <li>在单聊窗口中，电脑/网页端点击输入框上方工具栏的<strong>话筒 / 摄像机图标</strong>，手机端点击右下角「<strong>+ → 语音通话 / 视频通话</strong>」即可发起。</li>
              <li>音视频流经由企业自建加密中继传输，不经过任何第三方商业云；首次通话时请在弹窗点击<strong>允许麦克风与摄像头权限</strong>。</li>
            </ul>
          </div>
        </div>
      </div>

      <!-- Tab 2: Android / 鸿蒙 -->
      <div class="tab-pane" id="tab-android">
        <div class="step-grid">
          <div class="step-card">
            <h4><span class="step-num">1</span>下载安装与鸿蒙兼容说明</h4>
            <ul>
              <li>若微信扫码后无法直接下载 APK，请点右上角「<strong>⋯ → 在浏览器打开</strong>」。</li>
              <li><strong>鸿蒙 HarmonyOS NEXT（5.0+）</strong>：先在华为应用市场安装「卓易通」，即可正常安装运行本 APK。</li>
              <li>若曾安装过早期 <code>v1.0</code> 内部测试包且提示「签名冲突」，请先卸载旧版再安装新版（聊天记录会从服务端自动同步）。</li>
            </ul>
          </div>
          <div class="step-card">
            <h4><span class="step-num">2</span>开启全部通知权限（锁屏/横幅必开）</h4>
            <p>进入手机 <strong>设置 → 应用 → 恩普内部通信 → 通知管理</strong>：</p>
            <ul>
              <li>打开总开关「<strong>允许通知</strong>」；</li>
              <li>进入「新消息通知 / 音视频来电」，开启<strong>横幅通知、锁屏显示、响铃与震动</strong>；</li>
              <li>请<strong>保留</strong>状态栏静音常驻的「消息实时接收服务运行中」通知渠道，这是后台保活核心守护进程。</li>
            </ul>
          </div>
          <div class="step-card">
            <h4><span class="step-num">3</span>关闭省电限制并允许自启动</h4>
            <p>进入应用详情页的 <strong>电池 / 耗电管理 / 省电策略</strong>：</p>
            <ul>
              <li>设为「<strong>无限制 / 允许后台高耗电 / 不优化电池使用</strong>」；</li>
              <li>开启「<strong>允许自启动</strong>」与「<strong>允许后台活动</strong>」（小米/华为/OPPO/vivo 等国产系统均需开启，否则锁屏 5 分钟后会被冻结网络）。</li>
            </ul>
          </div>
          <div class="step-card">
            <h4><span class="step-num">4</span>多任务后台卡片加锁（强烈推荐）</h4>
            <p>从屏幕底部上滑打开「最近任务」多任务视图，找到<strong>恩普内部通信</strong>卡片，下拉或点击右上角菜单选择<strong>「锁定」（出现小锁图标）</strong>，防止一键清理内存时将后台连接杀掉。</p>
          </div>
        </div>
        <div class="callout">
          <strong>提示：</strong><code>v1.1.0</code> 及以上版本已彻底修复原版退至后台自动断开长连接的缺陷，并内置 <code>EnpuKeepAliveService</code> 前台守护与断网重连机制。按上述 3 步放行后即可在后台与锁屏状态稳定接收新消息与来电提醒。
        </div>
      </div>

      <!-- Tab 3: iPhone / iPad -->
      <div class="tab-pane" id="tab-ios">
        <div class="step-grid">
          <div class="step-card">
            <h4><span class="step-num">1</span>准备免费自签工具并连接手机</h4>
            <p>在 Windows 或 Mac 电脑安装免费签名工具 <strong>Sideloadly</strong>（官网 <span class="inline-code">sideloadly.io</span>，推荐）或 <strong>爱思助手</strong>，用数据线连接 iPhone 并在手机弹窗点击「<strong>信任此电脑</strong>」。</p>
          </div>
          <div class="step-card">
            <h4><span class="step-num">2</span>导入 IPA 使用个人 Apple ID 签名</h4>
            <p>将本页下载的 <span class="inline-code">EnpuIM-iOS-sideload.ipa</span> 拖入工具，输入任意普通个人 <strong>Apple ID</strong> 与密码（仅提交至 Apple 官方服务器验证，无需付费开发者账号），点击 <strong>Start</strong> 等待安装至桌面。</p>
          </div>
          <div class="step-card">
            <h4><span class="step-num">3</span>信任证书与开启开发者模式</h4>
            <ul>
              <li>打开 iPhone <strong>设置 → 通用 → VPN 与设备管理</strong>，在「开发者 App」下点击您的 Apple ID 并选择「<strong>信任</strong>」。</li>
              <li><strong>iOS 16 / 17 / 18+ 用户</strong>：首次安装侧载应用需打开 <strong>设置 → 隐私与安全性 → 开发者模式</strong>（页面底部），开启后按提示重启手机并确认即可正常启动。</li>
            </ul>
          </div>
          <div class="step-card">
            <h4><span class="step-num">4</span>7 天无损续签与巨魔永久方案</h4>
            <ul>
              <li>苹果限制免费个人 Apple ID 签名有效期为 <strong>7 天</strong>。到期后点击图标闪退时，<strong>切勿卸载 App</strong>，直接用同一 Apple ID 重新覆盖签名一次即可恢复，本地数据零丢失。</li>
              <li><strong>省心技巧</strong>：在 Sideloadly 中勾选「<strong>Wi-Fi Sideloading</strong>」，手机与电脑同在一个 Wi-Fi 下会自动无感续签。</li>
              <li>已安装 <strong>TrollStore（巨魔商店）</strong> 的设备直接在 Safari 下载 IPA 分享给巨魔安装即可永久免续签。</li>
            </ul>
          </div>
        </div>
      </div>

      <!-- Tab 4: Windows / macOS / Web -->
      <div class="tab-pane" id="tab-desktop">
        <div class="step-grid">
          <div class="step-card">
            <h4><span class="step-num">1</span>Windows 客户端安装与放行</h4>
            <ul>
              <li>双击 <span class="inline-code">EnpuIM-Windows-Setup.exe</span> 一键安装，桌面将自动创建「恩普内部通信」图标。</li>
              <li>首次运行若弹出 <strong>Windows SmartScreen 蓝色提示</strong>（企业内网自编译包未走商业代码签名），点击「<strong>更多信息</strong>」→「<strong>仍要运行</strong>」即可。</li>
              <li>点击右上角关闭按钮默认最小化到右下角系统托盘常驻接收消息，右键托盘图标可彻底退出。</li>
            </ul>
          </div>
          <div class="step-card">
            <h4><span class="step-num">2</span>macOS 架构选择（M 芯片 vs Intel）</h4>
            <p>点击屏幕左上角 <strong> → 关于本机</strong>：</p>
            <ul>
              <li>处理器/芯片显示 <strong>Apple M1 / M2 / M3 / M4</strong>：请下载 <strong>M 芯片版（arm64.dmg）</strong>；</li>
              <li>处理器显示 <strong>Intel Core</strong>：请下载 <strong>Intel 版（x64.dmg）</strong>；</li>
              <li>双击打开 DMG，将「恩普内部通信」拖入右侧 <strong>Applications（应用程序）</strong> 文件夹完成安装。</li>
            </ul>
          </div>
          <div class="step-card">
            <h4><span class="step-num">3</span>macOS 首次打开提示「未验证开发者」处理</h4>
            <ul>
              <li><strong>图形界面法</strong>：先尝试打开一次提示弹窗后点击取消，接着前往 <strong>系统设置 → 隐私与安全性</strong>，滑到底部点击「<strong>仍要打开</strong>」并输入开机密码放行。</li>
              <li><strong>终端一键放行</strong>：打开「终端」粘贴执行：<br/><span class="inline-code">sudo xattr -rd com.apple.quarantine /Applications/EnpuIM.app</span></li>
            </ul>
          </div>
          <div class="step-card">
            <h4><span class="step-num">4</span>网页版浏览器使用建议</h4>
            <ul>
              <li>推荐使用最新版 <strong>Chrome / Edge / Safari</strong> 访问网页端 <span class="inline-code">__WEB_URL__/</span>。</li>
              <li>如需接收新消息桌面弹窗通知或进行 1v1 音视频通话，请在浏览器地址栏左侧权限弹窗中选择「<strong>允许通知 / 麦克风 / 摄像头</strong>」。</li>
            </ul>
          </div>
        </div>
      </div>
    </section>

    <!-- 常见问题 FAQ -->
    <div class="section-head anchor-offset" id="faq">
      <div>
        <h3>常见问题（FAQ）</h3>
        <p>遇到连接、校验或音视频权限疑问？先看这里快速定位</p>
      </div>
    </div>

    <section class="faq-list">
      <details class="faq-item">
        <summary>Q1：手机端一直显示「连接中」或收不到消息怎么办？</summary>
        <div class="faq-body">
          <p>网页版与电脑端通过 HTTPS/WSS 443 端口通信，而 Android / iOS 手机端采用独立加密长连接（TCP <code>5100</code> 端口）以降低耗电。</p>
          <p>若公司内网 Wi-Fi 封禁了非常规端口，请先切换手机 4G/5G 网络验证；若 4G/5G 正常而公司内网无法连接，请联系企业 IT 放行出口 TCP <code>5100</code> 端口。</p>
        </div>
      </details>

      <details class="faq-item">
        <summary>Q2：如何通过 SHA256 核对下载的安装包是否完整、未被篡改？</summary>
        <div class="faq-body">
          <p>点击上方任意下载卡片中的 SHA256 徽章即可复制官方完整 64 位校验值，随后在本机终端执行对应命令比对即可：</p>
          <div class="cmd-box">
            <span>Windows PowerShell: Get-FileHash .\EnpuIM-Windows-Setup.exe -Algorithm SHA256</span>
            <button type="button" class="sha-chip" data-copy="Get-FileHash .\EnpuIM-Windows-Setup.exe -Algorithm SHA256"><span class="copy-ico">复制</span></button>
          </div>
          <div class="cmd-box">
            <span>macOS / Linux 终端: shasum -a 256 EnpuIM-macOS-arm64.dmg</span>
            <button type="button" class="sha-chip" data-copy="shasum -a 256 EnpuIM-macOS-arm64.dmg"><span class="copy-ico">复制</span></button>
          </div>
        </div>
      </details>

      <details class="faq-item">
        <summary>Q3：发起语音或视频通话时没有声音或黑屏怎么办？</summary>
        <div class="faq-body">
          <p>1. 请检查系统与浏览器是否已授予「恩普内部通信」<strong>麦克风与摄像头权限</strong>（macOS 桌面端授权后若未立即生效，重启一次应用即可）。</p>
          <p>2. 台式机若未连接摄像头，发起或接听视频通话时会自动降级为<strong>纯麦克风语音参与</strong>，仍可正常听到并看到对方画面。</p>
          <p>3. 严苛内网环境下请确认出口允许访问自建中继端口（UDP/TCP <code>3478</code> 及 UDP <code>49160-49200</code>）。</p>
        </div>
      </details>

      <details class="faq-item">
        <summary>Q4：更换新手机或卸载重装后，之前的聊天记录与群组还在吗？</summary>
        <div class="faq-body">
          <p><strong>都在。</strong>所有好友关系、群组与消息记录均安全存储在企业私有服务器上，使用同一账号在新设备登录即可自动同步最近会话与历史记录。</p>
        </div>
      </details>
    </section>

    <!-- 版本更新日志 -->
    <div class="section-head anchor-offset" id="changelog">
      <div>
        <h3>版本更新日志</h3>
        <p>记录恩普内部通信客户端与服务端的核心功能迭代与稳定性修复</p>
      </div>
    </div>

    <section class="timeline">
      <article class="release">
        <div class="release-head">
          <div class="release-ver-group">
            <span class="release-ver">v1.2.0</span>
            __V120_BADGE__
            <span class="plat-pill">全平台（Android / iOS / Win / macOS / Web）</span>
            <span class="plat-pill">服务端</span>
          </div>
          <span class="release-date">__V120_DATE__</span>
        </div>
        <ul class="log-list">
          <li><span class="log-tag add">新增</span><span><strong>全平台 100% 私有化 1v1 加密语音与视频通话</strong>：基于自建开源 <code>coturn</code> STUN/TURN 中继与 <code>enpu-rtc</code> 动态 HMAC-SHA1 鉴权信令微服务，音视频媒体流全程留存企业自有服务器，零第三方商业云依赖，实现五端互联互通。</span></li>
          <li><span class="log-tag add">新增</span><span><strong>完整通话控制与多端协同体验</strong>：支持来电振铃与桌面/手机通知提醒、锁屏唤醒接听、静音、扬声器/听筒切换、前后镜头切换与画中画预览、实时计时、忙线/离线反馈、多端登录一端接听其他设备自动止铃，以及挂断后自动发送通话时长记录气泡。</span></li>
          <li><span class="log-tag opt">优化</span><span><strong>下载中心全面升级</strong>：新增分平台交互式使用手册、常见问题排查（FAQ）、访问设备自动识别与微信内置浏览器下载引导、完整 SHA256 一键复制、方案B 深浅色护眼主题切换以及版本更新日志时间轴。</span></li>
        </ul>
      </article>

      <article class="release">
        <div class="release-head">
          <div class="release-ver-group">
            <span class="release-ver">v1.1.0</span>
            __V110_BADGE__
            <span class="plat-pill">Android / 鸿蒙</span>
          </div>
          <span class="release-date">2026-12-17</span>
        </div>
        <ul class="log-list">
          <li><span class="log-tag add">新增</span><span>新增 <code>EnpuKeepAliveService</code> 前台消息守护服务（适配 Android 14+ <code>dataSync</code> 规范），并集成网络切换监听与自动重连，大幅提升锁屏与后台在线稳定性。</span></li>
          <li><span class="log-tag opt">优化</span><span>升级消息通知渠道至 <code>enpu_msg_high_v2</code>（高优先级横幅弹窗 + 锁屏公开可见 + 震动提示），按不同会话分配独立通知 ID，避免多条消息互相覆盖。</span></li>
          <li><span class="log-tag fix">修复</span><span>修复原版退至后台自动断开 TCP 长连接与注销监听导致收不到消息的问题，并修复首次陌生会话 <code>channel == null</code> 时偶发漏弹通知的缺陷。</span></li>
        </ul>
      </article>

      <article class="release">
        <div class="release-head">
          <div class="release-ver-group">
            <span class="release-ver">v1.0.0</span>
            <span class="status-pill history">初始首发</span>
            <span class="plat-pill">全平台 + 管理后台 + 服务端</span>
          </div>
          <span class="release-date">2026-12-16</span>
        </div>
        <ul class="log-list">
          <li><span class="log-tag add">新增</span><span>「恩普内部通信（方案B · 雾光淡蓝）」全栈私有化首发上线，完成 Android / iOS / Windows / macOS / Web 五端与管理后台的品牌名称、专属 EP 矢量图标及深浅双色护眼主题定制。</span></li>
          <li><span class="log-tag add">新增</span><span>上线自动化服务端一键部署与健康巡检体系（WuKongIM v2 + TangSengDaoDao + MySQL + Redis + MinIO + Caddy 自动 HTTPS）、DiceBear 默认头像国内加速反代、iOS 免费个人 Apple ID 侧载包及离线矢量二维码下载页。</span></li>
        </ul>
      </article>
    </section>

    <footer class="footer">
      <div>恩普内部通信 · 企业私有部署专用下载中心（方案B · 雾光淡蓝）</div>
      <div style="margin-top:4px;">页面自动同步服务器最新安装包元数据 · 最后渲染时间：__RENDER_TIME__ (UTC+8)</div>
    </footer>
  </main>

  <div class="toast" id="toast" role="status" aria-live="polite"></div>

  <script>
    (function () {
      // 1. 深浅色主题切换（记忆用户偏好，默认跟随系统）
      var root = document.documentElement;
      var savedTheme = null;
      try { savedTheme = localStorage.getItem("enpu_dl_theme"); } catch (e) {}
      var prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      root.setAttribute("data-theme", savedTheme || (prefersDark ? "dark" : "light"));

      var toggleBtn = document.getElementById("themeToggle");
      if (toggleBtn) {
        toggleBtn.addEventListener("click", function () {
          var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
          root.setAttribute("data-theme", next);
          try { localStorage.setItem("enpu_dl_theme", next); } catch (e) {}
          showToast(next === "dark" ? "已切换至深色护眼主题" : "已切换至雾光淡蓝浅色主题");
        });
      }

      // 2. Toast 轻提示与一键复制（支持 HTTPS clipboard 与兼容降级）
      var toastEl = document.getElementById("toast");
      var toastTimer = null;
      function showToast(msg) {
        if (!toastEl) return;
        toastEl.textContent = msg;
        toastEl.classList.add("show");
        clearTimeout(toastTimer);
        toastTimer = setTimeout(function () {
          toastEl.classList.remove("show");
        }, 2200);
      }

      function copyText(text) {
        if (!text) return;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(function () {
            showToast("已复制到剪贴板");
          }).catch(function () {
            fallbackCopy(text);
          });
        } else {
          fallbackCopy(text);
        }
      }

      function fallbackCopy(text) {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        try {
          document.execCommand("copy");
          showToast("已复制到剪贴板");
        } catch (e) {
          showToast("复制失败，请手动选中复制");
        }
        document.body.removeChild(ta);
      }

      document.querySelectorAll("[data-copy]").forEach(function (el) {
        el.addEventListener("click", function () {
          copyText(el.getAttribute("data-copy"));
        });
      });

      // 3. 使用手册 Tab 切换与卡片内快捷跳转
      function activateTab(tabName) {
        document.querySelectorAll(".tab-btn").forEach(function (btn) {
          btn.classList.toggle("active", btn.getAttribute("data-tab") === tabName);
        });
        document.querySelectorAll(".tab-pane").forEach(function (pane) {
          pane.classList.toggle("active", pane.id === "tab-" + tabName);
        });
      }

      document.querySelectorAll(".tab-btn").forEach(function (btn) {
        btn.addEventListener("click", function () {
          activateTab(btn.getAttribute("data-tab"));
        });
      });

      document.querySelectorAll("[data-jump-tab]").forEach(function (link) {
        link.addEventListener("click", function () {
          activateTab(link.getAttribute("data-jump-tab"));
        });
      });

      // 4. 微信内置浏览器检测 & 当前设备系统智能推荐
      var ua = navigator.userAgent || "";
      if (/MicroMessenger/i.test(ua)) {
        var wb = document.getElementById("wechatBanner");
        if (wb) wb.style.display = "block";
      }

      var detected = "";
      var label = "";
      var manualTab = "quickstart";
      if (/Android|HarmonyOS|OpenHarmony/i.test(ua)) {
        detected = "android";
        label = "检测到您当前使用 Android / 鸿蒙设备，推荐下载安卓直装版并查看后台保活设置";
        manualTab = "android";
      } else if (/iPhone|iPad|iPod/i.test(ua)) {
        detected = "ios";
        label = "检测到您当前使用 iPhone / iPad，推荐下载 iOS 侧载安装包（支持 Sideloadly / 爱思助手免越狱安装）";
        manualTab = "ios";
      } else if (/Mac OS X|Macintosh/i.test(ua)) {
        detected = "macos";
        label = "检测到您当前使用 macOS 电脑，请按芯片类型选择 M 芯片版或 Intel 版安装";
        manualTab = "desktop";
      } else if (/Windows/i.test(ua)) {
        detected = "windows";
        label = "检测到您当前使用 Windows 电脑，推荐下载 Windows 桌面安装包（或直接使用网页版）";
        manualTab = "desktop";
      }

      if (detected) {
        var card = document.querySelector('.card[data-platform="' + detected + '"]');
        var banner = document.getElementById("deviceBanner");
        var msgEl = document.getElementById("deviceBannerMsg");
        var btnEl = document.getElementById("deviceBannerBtn");
        if (card) {
          card.classList.add("recommended");
          var firstLink = card.querySelector("a.dl-btn");
          if (banner && msgEl && btnEl) {
            msgEl.textContent = label;
            if (firstLink && firstLink.getAttribute("href")) {
              btnEl.setAttribute("href", firstLink.getAttribute("href"));
              btnEl.setAttribute("download", "");
              btnEl.textContent = firstLink.textContent;
            }
            banner.style.display = "flex";
          }
        }
        activateTab(manualTab);
      }
    })();
  </script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="生成恩普内部通信方案B离线二维码下载导航页（含使用手册与更新日志）")
    parser.add_argument("--web-url", required=True, help="网页端主地址，如 https://im.enpu.com")
    parser.add_argument("--download-dir", default="/var/www/tsdd-download", help="下载目录路径")
    parser.add_argument("--logo", default="brand/enpu-logo-rounded.svg", help="圆角 EP SVG 图标路径")
    parser.add_argument("--version", default="auto", help="线上展示版本号（默认 auto 自动从 APK 特征识别）")
    args = parser.parse_args()

    web_url = args.web_url.rstrip("/")
    dl_dir = Path(args.download_dir)
    dl_dir.mkdir(parents=True, exist_ok=True)

    logo_path = Path(args.logo)
    if logo_path.exists():
        logo_svg = logo_path.read_text(encoding="utf-8").replace(
            'width="1024" height="1024"', 'width="64" height="64"'
        )
    else:
        logo_svg = ""

    apk = find_first(dl_dir, ["EnpuIM-Android.apk", "*.apk"])
    ipa = find_first(dl_dir, ["EnpuIM-iOS-sideload.ipa", "*.ipa"])
    exe = find_first(dl_dir, ["EnpuIM-Windows-Setup.exe", "*.exe"])
    dmg_arm = find_first(dl_dir, ["*arm64*.dmg"])
    dmg_x64 = find_first(dl_dir, ["*x64*.dmg", "*amd64*.dmg"])

    live_ver = detect_live_version(apk, args.version)
    is_v120_live = live_ver >= "v1.2.0"

    apk_meta = build_file_meta(apk)
    ipa_meta = build_file_meta(ipa)
    exe_meta = build_file_meta(exe)
    arm_meta = build_file_meta(dmg_arm)
    x64_meta = build_file_meta(dmg_x64)

    portal_url = f"{web_url}/download/"
    apk_url = f"{web_url}/download/{apk.name}" if apk else portal_url
    qr_portal = make_qr_svg(portal_url)
    qr_apk = make_qr_svg(apk_url)

    if is_v120_live:
        android_tag = f"{live_ver} 推荐直装 · 支持音视频"
        android_desc = (
            f"支持 Android 7.0+ 与鸿蒙（含鸿蒙 5+ 卓易通），内置 1v1 加密语音/视频通话、后台前台保活守护与高优先级横幅通知（{live_ver}）。"
        )
        v120_badge = '<span class="status-pill latest">当前最新版本</span>'
        v110_badge = '<span class="status-pill history">历史版本</span>'
        v120_date = apk_meta["mtime"].split(" ")[0] if apk_meta["mtime"] else "2026-12-17"
    else:
        android_tag = f"{live_ver} 稳定版 · 推荐直装"
        android_desc = (
            f"支持 Android 7.0+ 与鸿蒙（含鸿蒙 5+ 卓易通），已内置后台保活守护与高优先级横幅通知（{live_ver}，早期 v1.0 测试版请先卸载后安装）。"
        )
        v120_badge = '<span class="status-pill rolling">服务端已就绪 · 客户端打包上线中</span>'
        v110_badge = '<span class="status-pill latest">当前正式版</span>'
        v120_date = "2026-12-17（发布中）"

    now_str = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")

    replacements = {
        "__LOGO_SVG__": logo_svg,
        "__WEB_URL__": html.escape(web_url),
        "__PORTAL_URL__": html.escape(portal_url),
        "__LIVE_VERSION__": html.escape(live_ver),
        "__QR_PORTAL__": qr_portal,
        "__QR_APK__": qr_apk,
        "__ANDROID_TAG__": html.escape(android_tag),
        "__ANDROID_DESC__": html.escape(android_desc),
        "__ANDROID_META__": render_single_meta_html(apk_meta),
        "__ANDROID_BTN__": render_dl_btn(apk_meta, f"下载 {apk_meta['name']}" if apk_meta["exists"] == "1" else "下载 Android APK"),
        "__IOS_META__": render_single_meta_html(ipa_meta),
        "__IOS_BTN__": render_dl_btn(ipa_meta, f"下载 {ipa_meta['name']}" if ipa_meta["exists"] == "1" else "下载 iOS IPA"),
        "__WIN_META__": render_single_meta_html(exe_meta),
        "__WIN_BTN__": render_dl_btn(exe_meta, "下载 Windows 安装包 (.exe)"),
        "__MAC_META__": render_mac_meta_html(arm_meta, x64_meta),
        "__MAC_ARM_BTN__": render_dl_btn(arm_meta, "下载 M 芯片版 (.dmg)"),
        "__MAC_X64_BTN__": render_dl_btn(x64_meta, "下载 Intel 版 (.dmg)", "dl-btn secondary"),
        "__V120_BADGE__": v120_badge,
        "__V110_BADGE__": v110_badge,
        "__V120_DATE__": html.escape(v120_date),
        "__RENDER_TIME__": html.escape(now_str),
    }

    rendered = HTML_TEMPLATE
    for key, val in replacements.items():
        rendered = rendered.replace(key, val)

    out = dl_dir / "index.html"
    out.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"已生成下载导航页: {out} ({out.stat().st_size} bytes, live_version={live_ver})")


if __name__ == "__main__":
    main()
