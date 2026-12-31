#!/usr/bin/env python3
"""
恩普内部通信（方案B · 雾光淡蓝）高定工程发行页与离线 SVG 二维码生成器
- 基于 Google Stitch + taste-design 精修的「方案 A 高定版」：
  支持「雾光（雾光青玉微彩）」默认主题与「深海（午夜蓝宝石撞色双调）」一键切换
- 自动扫描下载目录内的 .apk / .ipa / .exe / .dmg，计算精确体积、更新时间、12 位展示摘要与 64 位完整 SHA-256
- 自动探测当前 APK 内置特性识别线上版本（v1.3.0 / v1.2.0 / v1.1.0 / v1.0.0），亦支持 --version 显式指定
- 内置离线矢量 SVG 二维码（segno）、设备系统自动推荐、微信扫码提示、5 章节技术手册与双栏更新记录
- 零外部前端 CDN 依赖，内网与离线环境同样秒开
"""
import argparse
import datetime
import hashlib
import html
import io
import json
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def format_size(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def format_date(path: Path) -> str:
    tz = datetime.timezone(datetime.timedelta(hours=8))
    dt = datetime.datetime.fromtimestamp(path.stat().st_mtime, tz=tz)
    return dt.strftime("%Y-%m-%d")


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
        dark="#132232",
        light="#FFFFFF",
        xmldecl=False,
        svgclass="qr-svg",
    )
    svg = buf.getvalue().decode("utf-8")
    # 确保自带 viewBox 以便自适应缩放容器
    if "viewBox=" not in svg:
        import re

        m = re.search(r'width="(\d+)"\s+height="(\d+)"', svg)
        if m:
            w, h = m.group(1), m.group(2)
            svg = svg.replace(
                f'width="{w}" height="{h}"',
                f'width="{w}" height="{h}" viewBox="0 0 {w} {h}"',
                1,
            )
    return svg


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
                has_oa = False
                has_rtc = False
                has_keepalive = False
                for name in zf.namelist():
                    if not name.endswith(".dex"):
                        continue
                    data = zf.read(name)
                    if b"EnpuOaManager" in data or b"EnpuOaWebActivity" in data:
                        has_oa = True
                        break
                    if b"EnpuCallActivity" in data or b"EnpuRtcManager" in data:
                        has_rtc = True
                    if b"EnpuKeepAliveService" in data:
                        has_keepalive = True
                if has_oa:
                    return "v1.3.0"
                if has_rtc:
                    return "v1.2.0"
                if has_keepalive:
                    return "v1.1.0"
        except Exception:
            pass
    return "v1.0.0"


def build_file_meta(f: Optional[Path], cta_label: str, short_btn: str) -> Dict[str, str]:
    if not f or not f.exists():
        return {
            "exists": "0",
            "name": "",
            "href": "",
            "size": "待上传",
            "date": "",
            "sha_full": "",
            "sha_short": "",
            "cta_label": cta_label,
            "short_btn": short_btn,
        }
    sha_full, sha_short = calc_sha256(f)
    return {
        "exists": "1",
        "name": f.name,
        "href": f"/download/{f.name}",
        "size": format_size(f.stat().st_size),
        "date": format_date(f),
        "sha_full": sha_full,
        "sha_short": sha_short,
        "cta_label": cta_label,
        "short_btn": short_btn,
    }


def load_release_manifest(dl_dir: Path, explicit_path: str = "") -> Optional[Dict]:
    candidates: List[Path] = []
    if explicit_path:
        candidates.append(Path(explicit_path))
    candidates.append(dl_dir / ".releases.json")
    script_repo_root = Path(__file__).resolve().parent.parent.parent
    candidates.append(script_repo_root / "RELEASE.json")
    for cand in candidates:
        if cand.is_file():
            try:
                return json.loads(cand.read_text(encoding="utf-8"))
            except Exception:
                continue
    return None


def render_changelog_rows(releases: List[Dict], live_ver_num: str, latest_date: str) -> str:
    rows: List[str] = []
    total = len(releases)
    for idx, rel in enumerate(releases):
        ver = str(rel.get("version") or "").strip().lstrip("v")
        date_s = str(rel.get("date") or rel.get("release_date") or latest_date).strip()
        title = str(rel.get("title") or "").strip()
        notes = rel.get("notes") or []
        is_force = bool(rel.get("is_force"))
        is_cur = bool(rel.get("is_current")) or (ver == live_ver_num) or (idx == 0 and not live_ver_num)

        if is_cur:
            ver_cls = "current"
            badge_html = '<span class="sem-badge emerald">当前正式版</span>'
            if is_force:
                badge_html += ' <span class="sem-badge amber">建议立即更新</span>'
            list_tone = "emerald"
        elif idx == total - 1 and ver.startswith("1.0"):
            ver_cls = ""
            badge_html = '<span class="sem-badge slate">初始首发</span>'
            list_tone = "slate"
        else:
            ver_cls = ""
            badge_html = '<span class="sem-badge slate">历史版本</span>'
            list_tone = "slate"

        title_html = (
            f'<div style="font-size:13px;font-weight:600;color:var(--ink);margin-bottom:8px;">{html.escape(title)}</div>'
            if title
            else ""
        )
        notes_li = "\n".join(f"            <li>{html.escape(str(n))}</li>" for n in notes)
        rows.append(
            "        <article class=\"release-row\">\n"
            "          <div>\n"
            f"            <span class=\"rel-ver {ver_cls} mono\">{html.escape(ver)}</span>\n"
            f"            <span class=\"rel-date mono\">{html.escape(date_s)}</span>\n"
            f"            {badge_html}\n"
            "          </div>\n"
            "          <div>\n"
            f"            {title_html}\n"
            f"            <ol class=\"rel-notes {list_tone}\">\n"
            f"{notes_li}\n"
            "            </ol>\n"
            "          </div>\n"
            "        </article>"
        )
    return "\n\n".join(rows)


def render_ledger_row(
    row_key: str,
    badge_tone: str,
    icon_svg: str,
    plat_title: str,
    plat_req: str,
    meta: Dict[str, str],
    is_default_match: bool = False,
) -> str:
    tr_cls = ' class="is-match"' if is_default_match else ""
    if meta["exists"] == "1":
        sha_cell = (
            f'<button type="button" class="sha-btn mono" data-copy="{html.escape(meta["sha_full"])}" '
            f'title="点击复制完整 64 位 SHA-256 校验值">sha256:{html.escape(meta["sha_short"])}</button>'
        )
        dl_cell = (
            f'<a class="dl-pill" href="{html.escape(meta["href"])}" download>'
            f'{html.escape(meta["short_btn"])}</a>'
        )
    else:
        sha_cell = '<span class="sha-empty mono">—</span>'
        dl_cell = '<span class="dl-pill disabled">待上传</span>'

    return (
        f'<tr data-os="{html.escape(row_key)}"{tr_cls}>'
        "<td>"
        '<div class="plat-cell">'
        f'<span class="plat-badge {html.escape(badge_tone)}" aria-hidden="true">{icon_svg}</span>'
        f'<div><span class="plat-name">{html.escape(plat_title)}</span>'
        f'<span class="plat-req">{html.escape(plat_req)}</span></div>'
        "</div>"
        "</td>"
        f'<td class="cell-size mono">{html.escape(meta["size"])}</td>'
        f"<td>{sha_cell}</td>"
        f"<td>{dl_cell}</td>"
        "</tr>"
    )


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN" data-style="mist">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>IM · 客户端发行中心与技术手册</title>
  <meta name="theme-color" content="#4A90E2" />
  <meta name="description" content="IM 私有化部署全平台客户端下载中心、安装保活使用手册与版本更新记录" />
  <link rel="icon" href="/favicon.ico" />
  <style>
    :root {
      --canvas: #F6F9FC;
      --surface: #FFFFFF;
      --ink: #132232;
      --prose: #4E6073;
      --muted: #7B8EA1;
      --rule: #D8E4F0;
      --rule-soft: #E8F0F7;
      --accent: #3B82D6;
      --accent-dark: #2A6BB8;
      --shadow-card: 0 1px 2px rgba(19, 34, 50, 0.04), 0 14px 36px -10px rgba(36, 82, 140, 0.10);
      --shadow-cta: 0 8px 20px -4px rgba(46, 111, 190, 0.36);

      /* 默认主题：雾光（雾光青玉微彩高定版） */
      --top-bg: rgba(255, 255, 255, 0.84);
      --top-border: rgba(213, 227, 242, 0.88);
      --top-ink: #132232;
      --top-muted: #56697C;
      --hero-bg: radial-gradient(62% 110% at 14% 0%, rgba(216, 235, 253, 0.78) 0%, rgba(216, 235, 253, 0) 68%),
                 radial-gradient(50% 95% at 88% 6%, rgba(218, 245, 240, 0.65) 0%, rgba(218, 245, 240, 0) 66%),
                 linear-gradient(180deg, #EEF5FD 0%, #F6F9FC 100%);
      --hero-dot: rgba(59, 130, 214, 0.13);
      --hero-ink: #132232;
      --hero-muted: #5C7084;
      --hero-chip-bg: rgba(255, 255, 255, 0.92);
      --hero-chip-border: #D5E3F2;
      --hero-chip-ink: #24384D;
      --hero-link: #3B5571;
      --online-bg: #ECFDF5;
      --online-border: #A7F3D0;
      --online-ink: #047857;
      --top-btn-bg: rgba(255, 255, 255, 0.92);
      --top-btn-border: #D5E3F2;
      --top-btn-ink: #1E3247;
    }

    /* 切换主题：深海（午夜蓝宝石撞色双调版） */
    html[data-style="sapphire"] {
      --top-bg: rgba(14, 28, 47, 0.86);
      --top-border: rgba(255, 255, 255, 0.10);
      --top-ink: #F1F6FC;
      --top-muted: #9CB2C9;
      --hero-bg: radial-gradient(55% 115% at 18% 0%, rgba(56, 139, 235, 0.24) 0%, rgba(14, 28, 47, 0) 66%),
                 radial-gradient(42% 90% at 86% 12%, rgba(20, 184, 166, 0.18) 0%, rgba(14, 28, 47, 0) 62%),
                 linear-gradient(180deg, #0D1B2E 0%, #162B47 100%);
      --hero-dot: rgba(148, 197, 255, 0.12);
      --hero-ink: #F8FAFC;
      --hero-muted: #9FB5CC;
      --hero-chip-bg: rgba(255, 255, 255, 0.08);
      --hero-chip-border: rgba(255, 255, 255, 0.16);
      --hero-chip-ink: #E2EEF9;
      --hero-link: #C8DDF4;
      --online-bg: rgba(16, 185, 129, 0.14);
      --online-border: rgba(52, 211, 153, 0.34);
      --online-ink: #6EE7B7;
      --top-btn-bg: rgba(255, 255, 255, 0.08);
      --top-btn-border: rgba(255, 255, 255, 0.16);
      --top-btn-ink: #EEF5FD;
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }
    html { scroll-behavior: smooth; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", sans-serif;
      background: var(--canvas);
      color: var(--ink);
      font-size: 14px;
      line-height: 1.65;
      -webkit-font-smoothing: antialiased;
    }
    .mono {
      font-family: ui-monospace, "JetBrains Mono", "Cascadia Code", SFMono-Regular, Menlo, Consolas, monospace;
      font-variant-numeric: tabular-nums;
    }
    a { color: var(--accent); text-decoration: none; }
    a:hover { color: var(--accent-dark); }

    /* 毛玻璃吸顶导航栏 */
    .topbar {
      position: sticky;
      top: 0;
      z-index: 40;
      height: 58px;
      background: var(--top-bg);
      backdrop-filter: blur(16px);
      -webkit-backdrop-filter: blur(16px);
      border-bottom: 1px solid var(--top-border);
      transition: background 0.25s ease, border-color 0.25s ease;
    }
    .topbar-inner {
      max-width: 1240px;
      height: 100%;
      margin: 0 auto;
      padding: 0 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      color: var(--top-ink);
      font-weight: 600;
      font-size: 14.5px;
      white-space: nowrap;
      flex-shrink: 0;
    }
    .brand svg {
      width: 28px;
      height: 28px;
      border-radius: 7px;
      box-shadow: 0 3px 10px rgba(59, 130, 214, 0.22);
      flex-shrink: 0;
    }
    .brand-slash { color: var(--top-muted); font-weight: 400; font-size: 13px; white-space: nowrap; }
    .nav-right { display: flex; align-items: center; gap: 16px; flex-shrink: 0; }
    .nav-links { display: flex; align-items: center; gap: 18px; flex-shrink: 0; }
    .nav-links a {
      color: var(--top-muted);
      font-size: 13.5px;
      font-weight: 500;
      padding: 4px 0;
      border-bottom: 2px solid transparent;
      white-space: nowrap;
    }
    .nav-links a:hover, .nav-links a.active {
      color: var(--top-ink);
      border-bottom-color: #4A90E2;
    }
    .top-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }

    .style-pill {
      display: inline-flex;
      padding: 2px;
      border-radius: 8px;
      background: var(--top-btn-bg);
      border: 1px solid var(--top-btn-border);
      flex-shrink: 0;
    }
    .style-pill button {
      border: none;
      background: transparent;
      color: var(--top-muted);
      font-size: 12px;
      font-weight: 600;
      padding: 4px 10px;
      border-radius: 6px;
      cursor: pointer;
      transition: all 0.15s ease;
      white-space: nowrap;
    }
    .style-pill button.active {
      background: #3B82D6;
      color: #FFFFFF;
    }
    .top-btn {
      display: inline-flex;
      align-items: center;
      height: 31px;
      padding: 0 11px;
      border-radius: 8px;
      border: 1px solid var(--top-btn-border);
      background: var(--top-btn-bg);
      color: var(--top-btn-ink);
      font-size: 12.5px;
      font-weight: 500;
      white-space: nowrap;
      flex-shrink: 0;
    }
    .top-btn:hover { border-color: #4A90E2; color: #4A90E2; }
    .online-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      height: 31px;
      padding: 0 11px;
      border-radius: 999px;
      background: var(--online-bg);
      border: 1px solid var(--online-border);
      color: var(--online-ink);
      font-size: 12px;
      font-weight: 600;
      white-space: nowrap;
      flex-shrink: 0;
    }
    .online-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: #10B981;
    }

    /* 微信内置浏览器顶部提示条 */
    .wechat-strip {
      display: none;
      background: #FFFBEB;
      border-bottom: 1px solid #FDE68A;
      color: #92400E;
      font-size: 13px;
      font-weight: 600;
      padding: 10px 20px;
      text-align: center;
    }

    /* 首屏雾光漫射层与建筑点阵 */
    .hero-band {
      position: relative;
      padding-bottom: 54px;
      border-bottom: 1px solid var(--rule-soft);
      overflow: hidden;
    }
    .hero-backdrop {
      position: absolute;
      inset: 0 0 auto 0;
      height: 100%;
      background: var(--hero-bg);
      transition: background 0.3s ease;
      z-index: 0;
    }
    html[data-style="sapphire"] .hero-backdrop {
      height: 292px;
    }
    .hero-backdrop::after {
      content: "";
      position: absolute;
      inset: 0;
      background-image: radial-gradient(var(--hero-dot) 1px, transparent 1px);
      background-size: 20px 20px;
      mask-image: linear-gradient(180deg, rgba(0, 0, 0, 0.8) 0%, rgba(0, 0, 0, 0) 92%);
      -webkit-mask-image: linear-gradient(180deg, rgba(0, 0, 0, 0.8) 0%, rgba(0, 0, 0, 0) 92%);
    }

    .wrap {
      position: relative;
      z-index: 2;
      max-width: 1120px;
      margin: 0 auto;
      padding: 0 28px;
    }

    .hero-grid {
      padding-top: 44px;
      display: grid;
      grid-template-columns: minmax(0, 1.86fr) 316px;
      gap: 38px;
      align-items: start;
    }
    .page-title {
      font-size: 32px;
      font-weight: 700;
      letter-spacing: -0.03em;
      color: var(--hero-ink);
      line-height: 1.2;
    }
    .release-meta {
      margin-top: 8px;
      font-size: 13px;
      color: var(--hero-muted);
    }

    .primary-bar {
      margin-top: 22px;
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }
    .btn-primary {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      height: 42px;
      padding: 0 20px;
      border-radius: 10px;
      background: linear-gradient(180deg, #4E96E8 0%, #2D6FBE 100%);
      color: #FFFFFF;
      font-size: 14px;
      font-weight: 600;
      box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.28), var(--shadow-cta);
      transition: transform 0.12s ease, filter 0.15s ease;
    }
    .btn-primary:hover { filter: brightness(1.05); color: #FFFFFF; transform: translateY(-1px); }
    .btn-primary:active { transform: translateY(1px); }

    .sha-bar {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      height: 42px;
      padding: 0 10px 0 12px;
      border-radius: 10px;
      background: var(--hero-chip-bg);
      border: 1px solid var(--hero-chip-border);
      backdrop-filter: blur(10px);
      font-size: 12.5px;
      color: var(--hero-chip-ink);
    }
    .shield-ico { color: #10B981; flex-shrink: 0; display: inline-flex; }
    .copy-pill {
      border: none;
      border-radius: 6px;
      background: #EBF4FF;
      color: #2563EB;
      font-size: 12px;
      font-weight: 600;
      padding: 4px 9px;
      cursor: pointer;
    }
    html[data-style="sapphire"] .copy-pill {
      background: rgba(96, 165, 250, 0.22);
      color: #BFDBFE;
    }
    .copy-pill:hover { filter: brightness(0.95); }
    .hero-quiet-link {
      font-size: 13.5px;
      color: var(--hero-link);
      font-weight: 500;
      margin-left: 4px;
    }
    .hero-quiet-link:hover { color: #60A5FA; }

    /* 白瓷 5 端发行清单表 */
    .ledger {
      margin-top: 26px;
      background: var(--surface);
      border: 1px solid var(--rule);
      border-radius: 14px;
      box-shadow: var(--shadow-card);
      overflow: hidden;
    }
    .ledger-table { width: 100%; border-collapse: collapse; }
    .ledger-table th {
      text-align: left;
      font-size: 12px;
      font-weight: 600;
      color: var(--muted);
      padding: 12px 18px;
      background: #F8FBFF;
      border-bottom: 1px solid var(--rule-soft);
    }
    .ledger-table th:last-child, .ledger-table td:last-child { text-align: right; }
    .ledger-table td {
      padding: 14px 18px;
      border-bottom: 1px solid var(--rule-soft);
      vertical-align: middle;
    }
    .ledger-table tbody tr:last-child td { border-bottom: none; }
    .ledger-table tbody tr { transition: background 0.14s ease; }
    .ledger-table tbody tr:hover { background: #FAFDFE; }
    .ledger-table tbody tr.is-match {
      background: #F2F8FF;
      box-shadow: inset 3px 0 0 #3B82D6;
    }

    .plat-cell { display: flex; align-items: center; gap: 12px; }
    .plat-badge {
      width: 34px;
      height: 34px;
      border-radius: 9px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      border: 1px solid transparent;
    }
    .plat-badge.emerald { background: #ECFDF5; border-color: #A7F3D0; color: #059669; }
    .plat-badge.indigo  { background: #EEF2FF; border-color: #C7D2FE; color: #4F46E5; }
    .plat-badge.blue    { background: #EBF4FF; border-color: #BFDBFE; color: #2563EB; }
    .plat-badge.cyan    { background: #ECFEFF; border-color: #A5F3FC; color: #0891B2; }
    .plat-badge.amber   { background: #FFFBEB; border-color: #FDE68A; color: #D97706; }
    .plat-badge.slate   { background: #F1F5F9; border-color: #CBD5E1; color: #334155; }

    .plat-name { font-size: 14.5px; font-weight: 600; color: var(--ink); display: block; line-height: 1.3; }
    .plat-req  { font-size: 12px; color: var(--muted); display: block; margin-top: 2px; }
    .cell-size { font-size: 13px; color: var(--prose); white-space: nowrap; }
    .sha-btn {
      border: none;
      background: transparent;
      color: var(--muted);
      font-size: 12px;
      cursor: pointer;
      padding: 4px 7px;
      border-radius: 6px;
      transition: background 0.14s ease, color 0.14s ease;
    }
    .sha-btn:hover { background: #EBF4FF; color: #2563EB; }
    .sha-empty { font-size: 12px; color: var(--muted); }
    .dl-pill {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 6px 12px;
      border-radius: 999px;
      background: #F0F7FF;
      border: 1px solid #CEE3FA;
      color: #2563EB;
      font-size: 12.5px;
      font-weight: 600;
      white-space: nowrap;
      transition: all 0.15s ease;
    }
    .dl-pill:hover { background: #2563EB; border-color: #2563EB; color: #FFFFFF; }
    .dl-pill.disabled { background: #F1F5F9; border-color: #E2E8F0; color: #94A3B8; pointer-events: none; }

    /* 右侧精工扫码凭证卡 */
    .qr-card {
      background: linear-gradient(180deg, #EBF4FE 0%, #FFFFFF 36%);
      border: 1px solid var(--rule);
      border-radius: 16px;
      padding: 18px;
      box-shadow: var(--shadow-card);
      text-align: center;
    }
    .qr-switch {
      display: grid;
      grid-template-columns: 1fr 1fr;
      padding: 3px;
      border-radius: 999px;
      background: rgba(255, 255, 255, 0.72);
      border: 1px solid #D5E4F4;
      margin-bottom: 18px;
    }
    .qr-switch button {
      height: 30px;
      border: none;
      border-radius: 999px;
      background: transparent;
      color: var(--prose);
      font-size: 12.5px;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .qr-switch button.active {
      background: #FFFFFF;
      color: var(--ink);
      font-weight: 600;
      box-shadow: 0 2px 6px rgba(19, 34, 50, 0.08);
    }
    .qr-pedestal {
      position: relative;
      width: 214px;
      height: 214px;
      margin: 0 auto;
      padding: 16px;
      background: #FFFFFF;
      border-radius: 12px;
      border: 1px solid #E5EEF8;
      box-shadow: 0 4px 14px rgba(59, 130, 214, 0.07);
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .vf { position: absolute; width: 14px; height: 14px; border-color: #4A90E2; border-style: solid; pointer-events: none; }
    .vf.tl { top: 8px; left: 8px; border-width: 2px 0 0 2px; border-top-left-radius: 3px; }
    .vf.tr { top: 8px; right: 8px; border-width: 2px 2px 0 0; border-top-right-radius: 3px; }
    .vf.bl { bottom: 8px; left: 8px; border-width: 0 0 2px 2px; border-bottom-left-radius: 3px; }
    .vf.br { bottom: 8px; right: 8px; border-width: 0 2px 2px 0; border-bottom-right-radius: 3px; }
    .qr-pedestal svg.qr-svg { width: 100%; height: 100%; display: block; }
    .qr-fallback { font-size: 12px; color: var(--muted); line-height: 1.5; }

    .qr-caption { margin-top: 14px; font-size: 12.5px; font-weight: 600; color: var(--ink); }
    .qr-verified { margin-top: 4px; font-size: 12px; font-weight: 600; color: #047857; }
    .qr-amber-note {
      margin-top: 12px;
      padding: 8px 10px;
      border-radius: 9px;
      background: #FFFBEB;
      border: 1px solid #FDE68A;
      color: #B45309;
      font-size: 11.5px;
      font-weight: 500;
      line-height: 1.45;
    }

    /* 使用手册：左目录 + 白瓷阅读卡 + 3D 键帽 + 深海黑曜石终端 */
    .doc-section {
      padding: 58px 0;
      border-bottom: 1px solid var(--rule-soft);
      scroll-margin-top: 66px;
    }
    .sec-title {
      font-size: 21px;
      font-weight: 700;
      letter-spacing: -0.02em;
      color: var(--ink);
      margin-bottom: 26px;
    }
    .doc-grid {
      display: grid;
      grid-template-columns: 236px minmax(0, 1fr);
      gap: 38px;
      align-items: start;
    }
    .doc-rail {
      position: sticky;
      top: 80px;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .rail-item {
      text-align: left;
      border: none;
      border-left: 3px solid transparent;
      border-radius: 0 9px 9px 0;
      background: transparent;
      padding: 10px 14px;
      font-size: 13.5px;
      color: var(--prose);
      cursor: pointer;
      display: flex;
      align-items: baseline;
      gap: 10px;
      transition: all 0.14s ease;
    }
    .rail-item:hover { color: var(--ink); background: rgba(235, 244, 255, 0.55); }
    .rail-item.active {
      border-left-color: #3B82D6;
      background: #EBF4FF;
      color: #1D4ED8;
      font-weight: 600;
    }
    .rail-num { font-size: 12px; color: var(--muted); }
    .rail-item.active .rail-num { color: #2563EB; }

    .doc-card {
      background: var(--surface);
      border: 1px solid var(--rule);
      border-radius: 16px;
      padding: 28px 32px;
      box-shadow: var(--shadow-card);
      max-width: 720px;
    }
    .doc-pane { display: none; }
    .doc-pane.active { display: block; }
    .doc-pane h3 { font-size: 18px; font-weight: 700; color: var(--ink); margin-bottom: 10px; }
    .doc-lead { font-size: 14px; color: var(--prose); line-height: 1.75; margin-bottom: 18px; }
    .doc-lead code, .def-desc code, .rel-notes code {
      font-family: ui-monospace, "JetBrains Mono", SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      padding: 2px 6px;
      border-radius: 5px;
      background: #F1F5F9;
      color: #1E3A5F;
      border: 1px solid #DCE6F2;
    }

    .keycap-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      margin-bottom: 20px;
    }
    .keycap {
      display: inline-flex;
      align-items: center;
      padding: 4px 10px;
      border-radius: 7px;
      background: linear-gradient(180deg, #FFFFFF 0%, #F4F7FB 100%);
      border: 1px solid #CBD9E8;
      box-shadow: 0 2px 0 #D5E2F0;
      font-size: 12.5px;
      font-weight: 600;
      color: var(--ink);
    }
    .keycap-sep { color: var(--muted); font-size: 12px; }

    .def-list { border-top: 1px solid var(--rule-soft); }
    .def-row {
      display: grid;
      grid-template-columns: 160px minmax(0, 1fr);
      gap: 18px;
      padding: 15px 0;
      border-bottom: 1px solid var(--rule-soft);
      align-items: start;
    }
    .def-term {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 13.5px;
      font-weight: 600;
      color: var(--ink);
    }
    .jewel-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }
    .jewel-dot.blue { background: #3B82D6; }
    .jewel-dot.amber { background: #D97706; }
    .jewel-dot.emerald { background: #059669; }
    .jewel-dot.indigo { background: #4F46E5; }
    .def-desc { font-size: 13.5px; color: var(--prose); line-height: 1.7; }

    .cmd-label { margin-top: 20px; margin-bottom: 8px; font-size: 12.5px; color: var(--muted); }
    .terminal-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 12px 14px 12px 16px;
      border-radius: 11px;
      background: linear-gradient(180deg, #132338 0%, #0D1928 100%);
      border: 1px solid #223854;
      box-shadow: 0 10px 24px -8px rgba(13, 25, 40, 0.42);
      color: #E2ECF7;
      font-size: 12.5px;
      overflow-x: auto;
    }
    .term-prompt { color: #34D399; font-weight: 700; margin-right: 6px; }
    .term-flag { color: #7DD3FC; }
    .term-copy {
      flex-shrink: 0;
      border: 1px solid rgba(255, 255, 255, 0.16);
      background: rgba(255, 255, 255, 0.08);
      color: #E2ECF7;
      border-radius: 6px;
      padding: 4px 10px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    .term-copy:hover { background: rgba(255, 255, 255, 0.16); }

    /* 更新记录 */
    .changelog-section { padding: 56px 0 64px; scroll-margin-top: 66px; }
    .release-list { border-top: 1px solid var(--rule); }
    .release-row {
      display: grid;
      grid-template-columns: 210px minmax(0, 1fr);
      gap: 36px;
      padding: 26px 0;
      border-bottom: 1px solid var(--rule-soft);
      align-items: start;
    }
    .rel-ver { font-size: 17px; font-weight: 700; color: var(--ink); display: block; }
    .rel-ver.current { color: #2563EB; }
    .rel-date { font-size: 12.5px; color: var(--muted); display: block; margin-top: 2px; }
    .sem-badge {
      display: inline-flex;
      align-items: center;
      margin-top: 8px;
      padding: 2px 9px;
      border-radius: 999px;
      font-size: 11.5px;
      font-weight: 600;
      border: 1px solid transparent;
    }
    .sem-badge.amber { background: #FFFBEB; border-color: #FDE68A; color: #B45309; }
    .sem-badge.emerald { background: #ECFDF5; border-color: #A7F3D0; color: #047857; }
    .sem-badge.slate { background: #F1F5F9; border-color: #CBD5E1; color: #475569; }

    .rel-notes {
      list-style: none;
      counter-reset: relnote;
      max-width: 680px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .rel-notes li {
      counter-increment: relnote;
      font-size: 14px;
      color: var(--prose);
      line-height: 1.72;
      padding-left: 22px;
      position: relative;
    }
    .rel-notes li::before {
      content: counter(relnote) ".";
      position: absolute;
      left: 0;
      top: 0;
      font-weight: 700;
      font-size: 13px;
      color: var(--dot-color, #64748B);
      font-variant-numeric: tabular-nums;
    }
    .rel-notes.amber { --dot-color: #D97706; }
    .rel-notes.emerald { --dot-color: #10B981; }
    .rel-notes.slate { --dot-color: #64748B; }

    .footer {
      border-top: 1px solid var(--rule);
      padding: 22px 0 38px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      font-size: 12.5px;
      color: var(--muted);
    }

    .toast {
      position: fixed;
      left: 50%;
      bottom: 24px;
      transform: translateX(-50%) translateY(12px);
      background: #0F1D2E;
      color: #F8FAFC;
      padding: 9px 16px;
      border-radius: 999px;
      font-size: 12.5px;
      font-weight: 500;
      opacity: 0;
      pointer-events: none;
      transition: all 0.16s ease;
      z-index: 80;
      box-shadow: 0 10px 28px rgba(15, 29, 46, 0.3);
    }
    .toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }

    @media (max-width: 900px) {
      .hero-grid { grid-template-columns: 1fr; gap: 26px; }
      .doc-grid { grid-template-columns: 1fr; gap: 22px; }
      .doc-rail { position: static; flex-direction: row; overflow-x: auto; }
      .rail-item { border-left: none; border-bottom: 2px solid transparent; border-radius: 8px; white-space: nowrap; }
      .rail-item.active { border-bottom-color: #3B82D6; }
      .release-row { grid-template-columns: 1fr; gap: 12px; }
      .nav-links, .online-pill { display: none; }
    }
    @media (max-width: 600px) {
      .wrap, .topbar-inner { padding: 0 16px; }
      .ledger-table th:nth-child(3), .ledger-table td:nth-child(3) { display: none; }
      .def-row { grid-template-columns: 1fr; gap: 6px; }
      .doc-card { padding: 20px; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="#downloads">
        __LOGO_SVG__
        <span>IM</span>
        <span class="brand-slash">/ 客户端与文档</span>
      </a>
      <div class="nav-right">
        <nav class="nav-links" aria-label="页面导航">
          <a href="#downloads" class="active">下载</a>
          <a href="#manual">使用手册</a>
          <a href="#changelog">更新记录</a>
        </nav>
        <div class="top-actions">
          <div class="style-pill" title="切换首屏视觉风格">
            <button type="button" class="active" data-set-style="mist">雾光</button>
            <button type="button" data-set-style="sapphire">深海</button>
          </div>
          <a class="top-btn" href="manual.html">📖 图文手册 ↗</a>
          <a class="top-btn" href="__WEB_URL__/" target="_blank" rel="noopener">网页版直连 ↗</a>
          <a class="top-btn" href="__WEB_URL__/oa-web/" target="_blank" rel="noopener">审批管理中心 ↗</a>
          <span class="online-pill"><span class="online-dot"></span>私有节点在线</span>
        </div>
      </div>
    </div>
  </header>

  <div class="wechat-strip" id="wechatStrip">
    检测到微信内置浏览器：请点击右上角「⋯」选择「在浏览器打开」，即可直接下载安装包。
  </div>

  <section class="hero-band" id="downloads">
    <div class="hero-backdrop" aria-hidden="true"></div>
    <div class="wrap">
      <div class="hero-grid">
        <div>
          <h1 class="page-title">客户端下载</h1>
          <p class="release-meta mono">Release __LIVE_VER_NUM__ · 更新于 __LATEST_DATE__ · __HERO_TAGLINE__</p>

          <div class="primary-bar">
            <a class="btn-primary" id="primaryCta" href="__DEFAULT_CTA_HREF__" download>__DEFAULT_CTA_LABEL__</a>
            <div class="sha-bar mono" id="primaryShaWrap" style="__DEFAULT_SHA_STYLE__">
              <span class="shield-ico" aria-hidden="true">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>
              </span>
              <span id="primaryShaText">SHA-256: __DEFAULT_SHA_SHORT__</span>
              <button type="button" class="copy-pill" id="primaryShaCopy" data-copy="__DEFAULT_SHA_FULL__">复制</button>
            </div>
            <a class="hero-quiet-link" href="__WEB_URL__/" target="_blank" rel="noopener">或直接打开网页版 ↗</a>
          </div>

          <div class="ledger">
            <table class="ledger-table">
              <thead>
                <tr>
                  <th>平台与系统要求</th>
                  <th>体积</th>
                  <th>校验摘要</th>
                  <th>安装包</th>
                </tr>
              </thead>
              <tbody>
                __LEDGER_ROWS__
              </tbody>
            </table>
          </div>
        </div>

        <aside class="qr-card">
          <div class="qr-switch" role="tablist">
            <button type="button" class="active" data-qr="apk">Android 直装</button>
            <button type="button" data-qr="portal">手机访问本页</button>
          </div>
          <div class="qr-pedestal">
            <span class="vf tl"></span><span class="vf tr"></span><span class="vf bl"></span><span class="vf br"></span>
            <div id="qrApk" style="width:100%;height:100%;display:flex;align-items:center;justify-content:center;">__QR_APK__</div>
            <div id="qrPortal" style="display:none;width:100%;height:100%;align-items:center;justify-content:center;">__QR_PORTAL__</div>
          </div>
          <div class="qr-caption mono" id="qrCaption">__QR_APK_CAPTION__</div>
          <div class="qr-verified" id="qrSub">✓ 已签名安装包直链</div>
          <div class="qr-amber-note">微信扫码后请点右上角「⋯」在浏览器打开下载</div>
        </aside>
      </div>
    </div>
  </section>

  <main class="wrap">
    <section class="doc-section" id="manual">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px;margin-bottom:18px;">
        <h2 class="sec-title" style="margin:0;">使用手册</h2>
        <a class="top-btn" href="manual.html" style="font-weight:600;color:#2563EB;border-color:#BFDBFE;background:#EFF6FF;">📖 查看完整图文版《管理员与全端安装手册》（含高清界面图） →</a>
      </div>
      <div class="doc-grid">
        <div class="doc-rail" role="tablist">
          <button type="button" class="rail-item" data-doc="doc1"><span class="rail-num mono">01</span><span>登录与多端同步</span></button>
          <button type="button" class="rail-item active" data-doc="doc2"><span class="rail-num mono">02</span><span>Android 后台保活与提醒</span></button>
          <button type="button" class="rail-item" data-doc="doc3"><span class="rail-num mono">03</span><span>iPhone 侧载与 7 天续签</span></button>
          <button type="button" class="rail-item" data-doc="doc4"><span class="rail-num mono">04</span><span>Windows / macOS 安全放行</span></button>
          <button type="button" class="rail-item" data-doc="doc5"><span class="rail-num mono">05</span><span>完整性校验与排障</span></button>
        </div>

        <div class="doc-card">
          <article class="doc-pane" id="doc1">
            <h3>01 登录与多端同步</h3>
            <p class="doc-lead">所有安装包均已预置企业私有节点地址，安装后打开即可直接登录，无需手动配置 IP、端口或域名。</p>
            <div class="def-list">
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot blue"></span>账号登录与注册</div>
                <div class="def-desc">已分配账号的员工直接使用手机号与初始密码登录；新员工可在登录页点击「注册」，填写手机号、密码及管理员提供的企业内部注册验证码。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot emerald"></span>多端同时在线</div>
                <div class="def-desc">支持手机端与 Windows / macOS / 网页端同时在线，聊天记录与文件在私有服务器实时同步。电脑端与网页端支持用手机「扫一扫」免密登录。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot indigo"></span>添加同事与通话</div>
                <div class="def-desc">点击「+ → 添加朋友」通过手机号、IM号或二维码添加同事。单聊窗口支持 1v1 加密实时语音与视频通话，首次发起请授予麦克风与摄像头权限。</div>
              </div>
            </div>
          </article>

          <article class="doc-pane active" id="doc2">
            <h3>02 Android 后台保活与提醒</h3>
            <p class="doc-lead">私有化部署环境下，IM 不依赖第三方厂商推送通道，而是通过内置的 <code>EnpuKeepAliveService</code> 前台守护服务维持长连接。为确保锁屏与切后台后消息即时送达，请按以下路径完成三项系统放行：</p>
            <div class="keycap-row">
              <span class="keycap">设置</span><span class="keycap-sep">›</span>
              <span class="keycap">应用</span><span class="keycap-sep">›</span>
              <span class="keycap">IM</span><span class="keycap-sep">›</span>
              <span class="keycap">通知管理</span>
            </div>
            <div class="def-list">
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot blue"></span>通知与横幅权限</div>
                <div class="def-desc">开启「允许通知」，并在 <code>enpu_msg_high_v2</code> 渠道中勾选锁屏显示、横幅通知与响铃震动；请勿关闭状态栏静音常驻的守护条。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot amber"></span>电池无限制与自启动</div>
                <div class="def-desc">在电池优化中设为「无限制 / 允许后台高耗电」，同时开启应用「允许自启动」与「关联启动」，防止系统休眠断连。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot emerald"></span>最近任务卡片加锁</div>
                <div class="def-desc">呼出系统多任务视图，下拉或长按 IM 卡片并点击锁定图标，避免一键清理误杀进程。鸿蒙 5+ 用户可先装「卓易通」后直接安装本 APK。</div>
              </div>
            </div>
            <div class="cmd-label">安装包完整性校验示例（macOS / Linux）：</div>
            <div class="terminal-bar mono">
              <span><span class="term-prompt">$</span>shasum <span class="term-flag">-a 256</span> IM-macOS-arm64.dmg</span>
              <button type="button" class="term-copy" data-copy="shasum -a 256 IM-macOS-arm64.dmg">复制</button>
            </div>
          </article>

          <article class="doc-pane" id="doc3">
            <h3>03 iPhone 侧载与 7 天续签</h3>
            <p class="doc-lead">已剔除不兼容个人免费 Apple ID 的推送扩展，无需越狱与付费开发者账号，可通过 Sideloadly 或爱思助手直接自签安装。</p>
            <div class="keycap-row">
              <span class="keycap">设置</span><span class="keycap-sep">›</span>
              <span class="keycap">通用</span><span class="keycap-sep">›</span>
              <span class="keycap">VPN 与设备管理</span><span class="keycap-sep">›</span>
              <span class="keycap">信任证书</span>
            </div>
            <div class="def-list">
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot indigo"></span>电脑端自签安装</div>
                <div class="def-desc">在电脑安装 Sideloadly（<code>sideloadly.io</code>）或爱思助手，数据线连接 iPhone 点击「信任此电脑」，拖入 <code>.ipa</code> 输入普通个人 Apple ID 完成安装。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot amber"></span>iOS 16+ 开发者模式</div>
                <div class="def-desc">首次安装后除信任描述文件外，需前往「设置 → 隐私与安全性 → 开发者模式」开启开关并按提示重启一次手机。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot emerald"></span>7 天无损续签</div>
                <div class="def-desc">免费 Apple ID 签名有效期 7 天，到期闪退时<strong>切勿卸载 App</strong>，用同一 Apple ID 覆盖重签即可 100% 保留聊天数据。在 Sideloadly 勾选 Wi-Fi Sideloading 后同局域网自动续签；巨魔商店（TrollStore）可永久直装。</div>
              </div>
            </div>
          </article>

          <article class="doc-pane" id="doc4">
            <h3>04 Windows / macOS 安全放行</h3>
            <p class="doc-lead">企业内网自编译桌面端未走应用商店商业公证，首次运行若遇系统安全提示，按下列步骤放行一次即可。</p>
            <div class="def-list">
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot blue"></span>Windows 10 / 11</div>
                <div class="def-desc">双击 <code>.exe</code> 若弹出 Windows SmartScreen 蓝色提示框，点击「更多信息」→「仍要运行」。关闭主窗口默认最小化至右下角托盘常驻。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot indigo"></span>Windows 7 SP1（32/64 位）</div>
                <div class="def-desc">老旧办公电脑请下载「<strong>Windows 7 兼容版</strong>」（<code>IM-Win7-Setup.exe</code>，支持 32 位与 64 位系统自动适配）。已内置老旧集显防白屏保护与缺失根证书直连兜底，安装后即可直接登录聊天、音视频通话与使用审批工作台。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot emerald"></span>macOS 架构区分</div>
                <div class="def-desc">点击屏幕左上角  → 关于本机：Apple M1–M4 请下载 <code>arm64.dmg</code>，Intel 处理器请下载 <code>x64.dmg</code>，打开后拖入「应用程序」文件夹。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot amber"></span>macOS 未验证开发者</div>
                <div class="def-desc">先尝试打开一次后前往「系统设置 → 隐私与安全性」底部点击「仍要打开」；或在终端运行下方命令一键解除隔离标记。</div>
              </div>
            </div>
            <div class="cmd-label">macOS 终端一键放行命令：</div>
            <div class="terminal-bar mono">
              <span><span class="term-prompt">$</span>sudo xattr <span class="term-flag">-rd</span> com.apple.quarantine /Applications/IM.app</span>
              <button type="button" class="term-copy" data-copy="sudo xattr -rd com.apple.quarantine /Applications/IM.app">复制</button>
            </div>
          </article>

          <article class="doc-pane" id="doc5">
            <h3>05 完整性校验与排障</h3>
            <p class="doc-lead">点击上方发行清单中的任意 <code>sha256</code> 摘要可复制完整 64 位校验值，用于核对安装包在传输过程中是否完整无损。</p>
            <div class="def-list">
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot amber"></span>手机端一直「连接中」</div>
                <div class="def-desc">手机原生客户端通过加密 TCP <code>5100</code> 端口连接；若公司内网限制非 443 端口，请切 4G/5G 验证并联系 IT 放行出口 <code>5100/tcp</code>。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot blue"></span>音视频无声或黑屏</div>
                <div class="def-desc">确认授予应用与浏览器麦克风和摄像头权限；无摄像头的台式机接听视频通话会自动降级为纯语音参与。严苛内网需放行自建中继端口 <code>3478</code> 与 UDP <code>49160-49200</code>。</div>
              </div>
              <div class="def-row">
                <div class="def-term"><span class="jewel-dot emerald"></span>换机与历史记录</div>
                <div class="def-desc">好友、群组与消息均安全同步于企业私有服务器，更换设备或重装后登录同一账号即可自动恢复最近会话与历史聊天记录。</div>
              </div>
            </div>
            <div class="cmd-label">Windows PowerShell 校验示例：</div>
            <div class="terminal-bar mono">
              <span><span class="term-prompt">PS&gt;</span>Get-FileHash .\IM-Windows-Setup.exe <span class="term-flag">-Algorithm SHA256</span></span>
              <button type="button" class="term-copy" data-copy="Get-FileHash .\IM-Windows-Setup.exe -Algorithm SHA256">复制</button>
            </div>
          </article>
        </div>
      </div>
    </section>

    <section class="changelog-section" id="changelog">
      <h2 class="sec-title">更新记录</h2>
      <div class="release-list">
__CHANGELOG_ROWS__
      </div>
    </section>

    <footer class="footer">
      <span>IM · 私有化部署内部发行站</span>
      <span class="mono">同步时间 __RENDER_TIME__ UTC+8</span>
    </footer>
  </main>

  <div class="toast" id="toast" role="status" aria-live="polite">已复制到剪贴板</div>

  <script>
    (function () {
      var ENPU_PACKAGES = __PACKAGES_JSON__;
      var PORTAL_HOST = "__PORTAL_HOST__";
      var APK_CAPTION = "__QR_APK_CAPTION__";

      var toast = document.getElementById("toast");
      var tmr = null;
      function showToast(msg) {
        if (!toast) return;
        toast.textContent = msg;
        toast.classList.add("show");
        clearTimeout(tmr);
        tmr = setTimeout(function () { toast.classList.remove("show"); }, 1900);
      }

      function copyStr(s) {
        if (!s) return;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(s).then(function () {
            showToast("已复制到剪贴板");
          }).catch(function () { fb(s); });
        } else { fb(s); }
      }
      function fb(s) {
        var ta = document.createElement("textarea");
        ta.value = s; ta.style.position = "fixed"; ta.style.opacity = "0";
        document.body.appendChild(ta); ta.select();
        try { document.execCommand("copy"); showToast("已复制到剪贴板"); } catch (e) {}
        document.body.removeChild(ta);
      }
      document.querySelectorAll("[data-copy]").forEach(function (el) {
        el.addEventListener("click", function () { copyStr(el.getAttribute("data-copy")); });
      });

      // 首屏视觉风格切换（雾光 / 深海，持久化偏好）
      function applyStyle(st, silent) {
        document.documentElement.setAttribute("data-style", st);
        document.querySelectorAll("[data-set-style]").forEach(function (b) {
          b.classList.toggle("active", b.getAttribute("data-set-style") === st);
        });
        try { localStorage.setItem("enpu_dl_style", st); } catch (e) {}
        if (!silent) showToast(st === "sapphire" ? "已切换：深海蓝宝石双调首屏" : "已切换：雾光青玉浅色首屏");
      }
      var savedStyle = null;
      try { savedStyle = localStorage.getItem("enpu_dl_style"); } catch (e) {}
      if (savedStyle === "mist" || savedStyle === "sapphire") {
        applyStyle(savedStyle, true);
      }
      document.querySelectorAll("[data-set-style]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          applyStyle(btn.getAttribute("data-set-style"), false);
        });
      });

      // 二维码切换
      var qrApk = document.getElementById("qrApk");
      var qrPortal = document.getElementById("qrPortal");
      var qrCaption = document.getElementById("qrCaption");
      var qrSub = document.getElementById("qrSub");
      document.querySelectorAll(".qr-switch button").forEach(function (btn) {
        btn.addEventListener("click", function () {
          document.querySelectorAll(".qr-switch button").forEach(function (b) { b.classList.remove("active"); });
          btn.classList.add("active");
          var isApk = btn.getAttribute("data-qr") === "apk";
          qrApk.style.display = isApk ? "flex" : "none";
          qrPortal.style.display = isApk ? "none" : "flex";
          qrCaption.textContent = isApk ? APK_CAPTION : PORTAL_HOST + "/download/";
          qrSub.textContent = isApk ? "✓ 已签名安装包直链" : "✓ 手机浏览器直接访问";
        });
      });

      // 使用手册左目录切换
      function activateDoc(docId) {
        document.querySelectorAll(".rail-item").forEach(function (b) {
          b.classList.toggle("active", b.getAttribute("data-doc") === docId);
        });
        document.querySelectorAll(".doc-pane").forEach(function (p) {
          p.classList.toggle("active", p.id === docId);
        });
      }
      document.querySelectorAll(".rail-item").forEach(function (btn) {
        btn.addEventListener("click", function () { activateDoc(btn.getAttribute("data-doc")); });
      });

      // 微信内置浏览器识别 + 当前设备智能匹配推荐按钮与高亮行
      var ua = navigator.userAgent || "";
      if (/MicroMessenger/i.test(ua)) {
        var ws = document.getElementById("wechatStrip");
        if (ws) ws.style.display = "block";
      }

      var osKey = "";
      var autoDoc = "";
      if (/Android|HarmonyOS|OpenHarmony/i.test(ua)) {
        osKey = "android";
        autoDoc = "doc2";
      } else if (/iPhone|iPad|iPod/i.test(ua)) {
        osKey = "ios";
        autoDoc = "doc3";
      } else if (/Mac OS X|Macintosh/i.test(ua)) {
        osKey = "macos";
      } else if (/Windows NT 6\.[123]/i.test(ua) && ENPU_PACKAGES["windows_win7"] && ENPU_PACKAGES["windows_win7"].exists === "1") {
        osKey = "windows_win7";
        autoDoc = "doc4";
      } else if (/Windows/i.test(ua)) {
        osKey = "windows";
      }

      if (osKey && ENPU_PACKAGES[osKey] && ENPU_PACKAGES[osKey].exists === "1") {
        var pkg = ENPU_PACKAGES[osKey];
        var cta = document.getElementById("primaryCta");
        var shaWrap = document.getElementById("primaryShaWrap");
        var shaText = document.getElementById("primaryShaText");
        var shaCopy = document.getElementById("primaryShaCopy");
        if (cta) {
          cta.href = pkg.href;
          cta.textContent = pkg.cta_label;
        }
        if (shaWrap && shaText && shaCopy && pkg.sha_short) {
          shaWrap.style.display = "inline-flex";
          shaText.textContent = "SHA-256: " + pkg.sha_short;
          shaCopy.setAttribute("data-copy", pkg.sha_full);
        }
        document.querySelectorAll(".ledger-table tbody tr").forEach(function (tr) {
          tr.classList.toggle("is-match", tr.getAttribute("data-os") === osKey);
        });
      }
      if (autoDoc) {
        activateDoc(autoDoc);
      }
    })();
  </script>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(
        description="生成恩普内部通信高定工程发行页与离线二维码下载中心"
    )
    parser.add_argument("--web-url", required=True, help="网页端主地址，如 https://im.enpu.com")
    parser.add_argument("--download-dir", default="/var/www/tsdd-download", help="下载目录路径")
    parser.add_argument("--logo", default="brand/enpu-logo-rounded.svg", help="圆角 EP SVG 图标路径")
    parser.add_argument("--version", default="auto", help="线上展示版本号（默认 auto 自动从 RELEASE.json / APK 识别）")
    parser.add_argument("--releases-json", default="", help="统一版本与更新日志 JSON 清单路径（默认自动查找 .releases.json 或 RELEASE.json）")
    args = parser.parse_args()

    web_url = args.web_url.rstrip("/")
    portal_host = web_url.replace("https://", "").replace("http://", "")
    dl_dir = Path(args.download_dir)
    dl_dir.mkdir(parents=True, exist_ok=True)

    logo_path = Path(args.logo)
    if logo_path.exists():
        logo_svg = logo_path.read_text(encoding="utf-8").replace(
            'width="1024" height="1024"', 'width="28" height="28"'
        )
    else:
        logo_svg = ""

    apk = find_first(dl_dir, ["IM-Android.apk", "EnpuIM-Android.apk", "*.apk"])
    ipa = find_first(dl_dir, ["IM-iOS-sideload.ipa", "EnpuIM-iOS-sideload.ipa", "*.ipa"])
    exe_win7 = find_first(dl_dir, ["IM-Win7-Setup.exe", "EnpuIM-Win7-Setup.exe", "*Win7*.exe", "*win7*.exe"])
    exe = find_first(dl_dir, ["IM-Windows-Setup.exe", "EnpuIM-Windows-Setup.exe"])
    if not exe:
        for cand in sorted(dl_dir.glob("*.exe")):
            if exe_win7 and cand == exe_win7:
                continue
            exe = cand
            break
    dmg_arm = find_first(dl_dir, ["IM-macOS-arm64.dmg", "EnpuIM-macOS-arm64.dmg", "*arm64*.dmg"])
    dmg_x64 = find_first(dl_dir, ["IM-macOS-x64.dmg", "EnpuIM-macOS-x64.dmg", "*x64*.dmg", "*amd64*.dmg"])

    manifest = load_release_manifest(dl_dir, args.releases_json)
    if args.version and args.version.lower() != "auto":
        live_ver = args.version if args.version.startswith("v") else f"v{args.version}"
    elif manifest and manifest.get("current_version"):
        cv = str(manifest["current_version"]).strip().lstrip("v")
        live_ver = f"v{cv}"
    else:
        live_ver = detect_live_version(apk, args.version)
    live_ver_num = live_ver.lstrip("v")

    apk_meta = build_file_meta(apk, "下载 Android / 鸿蒙安装包 (.apk)", "下载 .apk ↓")
    ipa_meta = build_file_meta(ipa, "下载 iPhone / iPad 安装包 (.ipa)", "下载 .ipa ↓")
    exe_meta = build_file_meta(exe, "下载 Windows 10/11 安装包 (.exe)", "下载 .exe ↓")
    win7_meta = build_file_meta(exe_win7, "下载 Windows 7 兼容版 (.exe)", "下载 Win7 版 ↓")
    arm_meta = build_file_meta(dmg_arm, "下载 macOS M 芯片安装包 (.dmg)", "下载 .dmg ↓")
    x64_meta = build_file_meta(dmg_x64, "下载 macOS Intel 安装包 (.dmg)", "下载 .dmg ↓")

    all_existing = [p for p in [apk, ipa, exe, exe_win7, dmg_arm, dmg_x64] if p and p.exists()]
    if all_existing:
        latest_file = max(all_existing, key=lambda p: p.stat().st_mtime)
        latest_date = format_date(latest_file)
    else:
        latest_date = datetime.datetime.now(
            datetime.timezone(datetime.timedelta(hours=8))
        ).strftime("%Y-%m-%d")

    # 选择服务端默认首屏主推包（桌面端默认 Windows，缺失时顺延）
    default_pkg = next(
        (m for m in [exe_meta, apk_meta, arm_meta, ipa_meta, x64_meta] if m["exists"] == "1"),
        None,
    )
    if default_pkg:
        default_cta_href = default_pkg["href"]
        default_cta_label = default_pkg["cta_label"]
        default_sha_short = default_pkg["sha_short"]
        default_sha_full = default_pkg["sha_full"]
        default_sha_style = "display:inline-flex;"
        default_match_key = (
            "windows"
            if default_pkg is exe_meta
            else "android"
            if default_pkg is apk_meta
            else "macos"
            if default_pkg is arm_meta
            else "ios"
            if default_pkg is ipa_meta
            else "macos_intel"
        )
    else:
        default_cta_href = f"{web_url}/"
        default_cta_label = "打开网页版直连聊天"
        default_sha_short = ""
        default_sha_full = ""
        default_sha_style = "display:none;"
        default_match_key = ""

    svg_android = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="2" width="14" height="20" rx="2"/><line x1="12" y1="18" x2="12.01" y2="18"/></svg>'
    svg_ios = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="6" y="2" width="12" height="20" rx="3"/><line x1="10" y1="5" x2="14" y2="5"/></svg>'
    svg_win = '<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M3 3h8v8H3V3zm10 0h8v8h-8V3zM3 13h8v8H3v-8zm10 0h8v8h-8v-8z"/></svg>'
    svg_mac = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M2 20h20"/></svg>'

    ledger_rows = "\n".join(
        [
            render_ledger_row(
                "android",
                "emerald",
                svg_android,
                "Android / 鸿蒙",
                "Android 7.0+, HarmonyOS 5+ 卓易通",
                apk_meta,
                is_default_match=(default_match_key == "android"),
            ),
            render_ledger_row(
                "ios",
                "indigo",
                svg_ios,
                "iPhone / iPad",
                "iOS 13.0+ 个人 Apple ID 侧载 / 巨魔",
                ipa_meta,
                is_default_match=(default_match_key == "ios"),
            ),
            render_ledger_row(
                "windows",
                "blue",
                svg_win,
                "Windows 10 / 11",
                "Windows 10 / 11 (64-bit)",
                exe_meta,
                is_default_match=(default_match_key == "windows"),
            ),
            render_ledger_row(
                "windows_win7",
                "slate",
                svg_win,
                "Windows 7 兼容版",
                "Windows 7 SP1 / 8.1 (32/64 位通用)",
                win7_meta,
                is_default_match=False,
            ),
            render_ledger_row(
                "macos",
                "cyan",
                svg_mac,
                "macOS (Apple Silicon)",
                "Apple M1 – M4 芯片 (arm64)",
                arm_meta,
                is_default_match=(default_match_key == "macos"),
            ),
            render_ledger_row(
                "macos_intel",
                "amber",
                svg_mac,
                "macOS (Intel)",
                "Intel 处理器 (x64)",
                x64_meta,
                is_default_match=(default_match_key == "macos_intel"),
            ),
        ]
    )

    portal_url = f"{web_url}/download/"
    apk_url = f"{web_url}/download/{apk.name}" if apk else portal_url
    qr_portal = make_qr_svg(portal_url)
    qr_apk = make_qr_svg(apk_url)
    qr_apk_caption = (
        f"{apk_meta['name']} · {apk_meta['size']}" if apk_meta["exists"] == "1" else f"{portal_host}/download/"
    )

    releases_list: List[Dict] = (manifest.get("releases") or []) if manifest else []
    if not releases_list:
        releases_list = [
            {
                "version": live_ver_num,
                "date": latest_date,
                "title": "最新正式发行版本",
                "is_current": True,
                "notes": ["IM 企业私有化全平台客户端正式版。"],
            }
        ]
    hero_tagline = (
        str(manifest.get("hero_tagline") or "").strip()
        if manifest
        else "内置企业审批中心、组织架构权限、全端在线更新与 1v1 加密音视频"
    )
    changelog_rows_html = render_changelog_rows(releases_list, live_ver_num, latest_date)

    now_str = datetime.datetime.now(
        datetime.timezone(datetime.timedelta(hours=8))
    ).strftime("%Y-%m-%d %H:%M")

    packages_json = json.dumps(
        {
            "android": apk_meta,
            "ios": ipa_meta,
            "windows": exe_meta,
            "windows_win7": win7_meta,
            "macos": arm_meta,
            "macos_intel": x64_meta,
        },
        ensure_ascii=False,
    )

    replacements = {
        "__LOGO_SVG__": logo_svg,
        "__WEB_URL__": html.escape(web_url),
        "__PORTAL_HOST__": html.escape(portal_host),
        "__LIVE_VER_NUM__": html.escape(live_ver_num),
        "__LATEST_DATE__": html.escape(latest_date),
        "__HERO_TAGLINE__": html.escape(hero_tagline),
        "__DEFAULT_CTA_HREF__": html.escape(default_cta_href),
        "__DEFAULT_CTA_LABEL__": html.escape(default_cta_label),
        "__DEFAULT_SHA_STYLE__": default_sha_style,
        "__DEFAULT_SHA_SHORT__": html.escape(default_sha_short),
        "__DEFAULT_SHA_FULL__": html.escape(default_sha_full),
        "__LEDGER_ROWS__": ledger_rows,
        "__QR_APK__": qr_apk,
        "__QR_PORTAL__": qr_portal,
        "__QR_APK_CAPTION__": html.escape(qr_apk_caption),
        "__CHANGELOG_ROWS__": changelog_rows_html,
        "__RENDER_TIME__": html.escape(now_str),
        "__PACKAGES_JSON__": packages_json,
    }

    rendered = HTML_TEMPLATE
    for k, v in replacements.items():
        rendered = rendered.replace(k, v)

    out = dl_dir / "index.html"
    out.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"已生成高定下载发行页: {out} ({out.stat().st_size} bytes, live_version={live_ver})")

    # 同步在下载目录生成单文件带图在线手册 manual.html（自动替换当前企业真实域名，不外泄 IT 运维文档）
    try:
        import sys as _sys

        _scripts_dir = Path(__file__).resolve().parent
        if str(_scripts_dir) not in _sys.path:
            _sys.path.insert(0, str(_scripts_dir))
        from build_html_manuals import build_manual_html  # type: ignore

        _repo_root = _scripts_dir.parent.parent
        _admin_md = _repo_root / "docs" / "04-管理员与全端软件安装使用手册.md"
        if _admin_md.is_file():
            manual_out, img_cnt = build_manual_html(
                md_path=_admin_md,
                out_html_path=dl_dir / "manual.html",
                logo_path=logo_path if logo_path.exists() else (_repo_root / "brand" / "enpu-logo-rounded.svg"),
                web_url=web_url,
                version_badge=live_ver,
                portal_mode=True,
            )
            print(
                f"已同步生成下载站在线图文手册: {manual_out} "
                f"({manual_out.stat().st_size / 1024:.1f} KB, 内嵌图片={img_cnt})"
            )
    except Exception as exc:
        print(f"[WARN] 生成下载站在线图文手册 manual.html 跳过: {exc}")


if __name__ == "__main__":
    main()
