#!/usr/bin/env python3
"""
恩普内部通信（方案B · 雾光淡蓝）离线 SVG 二维码下载导航页生成器
- 自动扫描下载目录内的 .apk / .ipa / .exe / .dmg 计算精确大小与 SHA256
- 若安装了 segno 则直接内联生成零外部 CDN 依赖的 SVG 二维码；未安装时优雅降级并提示安装 segno
"""
import argparse
import hashlib
import io
from pathlib import Path


def format_size(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def sha256_short(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def make_qr_svg(url: str) -> str:
    try:
        import segno
    except ImportError:
        return (
            '<div style="width:148px;height:148px;margin:0 auto;display:flex;align-items:center;'
            'justify-content:center;border:1px dashed #B6D7FA;border-radius:8px;font-size:12px;'
            'color:#64748B;padding:8px;">安装 python3-segno 后<br/>重新运行即可生成二维码</div>'
        )
    qr = segno.make(url, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=5, border=2, dark="#172A3E", light="#FFFFFF", xmldecl=False, svgclass="qr-svg")
    return buf.getvalue().decode("utf-8")


def find_first(dl_dir: Path, patterns: list[str]) -> Path | None:
    for pat in patterns:
        matches = sorted(dl_dir.glob(pat))
        if matches:
            return matches[0]
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="生成恩普内部通信方案B离线二维码下载导航页")
    parser.add_argument("--web-url", required=True, help="网页端主地址，如 https://im.enpu.com")
    parser.add_argument("--download-dir", default="/var/www/tsdd-download", help="下载目录路径")
    parser.add_argument("--logo", default="brand/enpu-logo-rounded.svg", help="圆角 EP SVG 图标路径")
    args = parser.parse_args()

    web_url = args.web_url.rstrip("/")
    dl_dir = Path(args.download_dir)
    dl_dir.mkdir(parents=True, exist_ok=True)

    logo_path = Path(args.logo)
    if logo_path.exists():
        logo_svg = logo_path.read_text(encoding="utf-8").replace('width="1024" height="1024"', 'width="64" height="64"')
    else:
        logo_svg = ""

    apk = find_first(dl_dir, ["EnpuIM-Android.apk", "*.apk"])
    ipa = find_first(dl_dir, ["EnpuIM-iOS-sideload.ipa", "*.ipa"])
    exe = find_first(dl_dir, ["EnpuIM-Windows-Setup.exe", "*.exe"])
    dmg_arm = find_first(dl_dir, ["*arm64*.dmg"])
    dmg_x64 = find_first(dl_dir, ["*x64*.dmg", "*amd64*.dmg"])

    portal_url = f"{web_url}/download/"
    apk_url = f"{web_url}/download/{apk.name}" if apk else portal_url
    qr_portal = make_qr_svg(portal_url)
    qr_apk = make_qr_svg(apk_url)

    def card_meta(f: Path | None) -> str:
        if not f:
            return '当前尚未上传该平台安装包，请先通过 GitHub Actions 编译后放入下载目录。'
        return f'文件大小：<strong>{format_size(f.stat().st_size)}</strong> &nbsp;|&nbsp; SHA256：<code>{sha256_short(f)}</code>'

    def card_btn(f: Path | None, label: str, cls: str = "dl-btn") -> str:
        if not f:
            return f'<span class="{cls} disabled">待上传安装包</span>'
        return f'<a class="{cls}" href="/download/{f.name}">{label}</a>'

    mac_meta_parts = []
    if dmg_arm:
        mac_meta_parts.append(f'M 芯片：<strong>{format_size(dmg_arm.stat().st_size)}</strong> (<code>{sha256_short(dmg_arm)}</code>)')
    if dmg_x64:
        mac_meta_parts.append(f'Intel：<strong>{format_size(dmg_x64.stat().st_size)}</strong> (<code>{sha256_short(dmg_x64)}</code>)')
    mac_meta = " &nbsp;|&nbsp; ".join(mac_meta_parts) if mac_meta_parts else "当前尚未上传 macOS 安装包。"

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>恩普内部通信 · 全平台客户端下载中心</title>
  <meta name="theme-color" content="#4A90E2" />
  <link rel="icon" href="/favicon.ico" />
  <style>
    :root {{
      --primary: #4A90E2; --primary-hover: #3B7CC9; --bubble-bg: #DCEBFB; --bubble-text: #172A3E;
      --bg: #EFF3F8; --header: #F6F9FC; --card: #FFFFFF; --text: #1F2937; --muted: #64748B; --border: #DCE6F0;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif; background: var(--bg); color: var(--text); line-height: 1.6; }}
    .topbar {{ background: var(--header); border-bottom: 1px solid var(--border); padding: 18px 20px; }}
    .topbar-inner {{ max-width: 1040px; margin: 0 auto; display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; }}
    .brand {{ display: flex; align-items: center; gap: 14px; }}
    .brand svg {{ width: 52px; height: 52px; border-radius: 13px; box-shadow: 0 6px 16px rgba(74, 144, 226, 0.18); flex-shrink: 0; }}
    .brand h1 {{ font-size: 21px; color: var(--bubble-text); font-weight: 700; }}
    .brand p {{ font-size: 13px; color: var(--muted); }}
    .web-btn {{ display: inline-flex; padding: 10px 18px; background: var(--primary); color: #FFF; text-decoration: none; border-radius: 10px; font-size: 14px; font-weight: 600; }}
    .web-btn:hover {{ background: var(--primary-hover); }}
    .container {{ max-width: 1040px; margin: 26px auto 52px; padding: 0 20px; }}
    .hero-qr {{ background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 24px; margin-bottom: 22px; display: grid; grid-template-columns: 1.2fr 1fr; gap: 24px; align-items: center; }}
    @media (max-width: 780px) {{ .hero-qr {{ grid-template-columns: 1fr; }} }}
    .badge {{ display: inline-block; background: var(--bubble-bg); color: var(--bubble-text); font-size: 12px; font-weight: 600; padding: 4px 10px; border-radius: 999px; margin-bottom: 10px; }}
    .hero-text h2 {{ font-size: 22px; color: var(--bubble-text); margin-bottom: 8px; }}
    .hero-text p {{ font-size: 14px; color: var(--muted); margin-bottom: 10px; }}
    .qr-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
    .qr-box {{ background: #F8FBFF; border: 1px solid var(--border); border-radius: 14px; padding: 14px 12px; text-align: center; }}
    .qr-box svg.qr-svg {{ width: 148px; height: 148px; max-width: 100%; border-radius: 8px; border: 1px solid var(--border); background: #FFF; }}
    .qr-label {{ margin-top: 8px; font-size: 13px; font-weight: 600; color: var(--bubble-text); }}
    .qr-sub {{ font-size: 11px; color: var(--muted); }}
    .cards {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 18px; }}
    @media (max-width: 720px) {{ .cards {{ grid-template-columns: 1fr; }} }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 22px; display: flex; flex-direction: column; justify-content: space-between; gap: 14px; }}
    .card-head {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; }}
    .card-title {{ font-size: 17px; font-weight: 700; color: var(--bubble-text); }}
    .tag {{ font-size: 12px; padding: 3px 9px; border-radius: 6px; background: var(--bubble-bg); color: var(--bubble-text); font-weight: 600; }}
    .meta {{ font-size: 13px; color: var(--muted); }}
    .meta code {{ background: #F1F5F9; padding: 2px 6px; border-radius: 5px; font-size: 12px; color: var(--bubble-text); }}
    .btn-row {{ display: flex; gap: 10px; flex-wrap: wrap; }}
    .dl-btn {{ display: inline-flex; align-items: center; justify-content: center; padding: 10px 16px; background: var(--primary); color: #FFF; text-decoration: none; border-radius: 10px; font-size: 14px; font-weight: 600; flex: 1; min-width: 140px; text-align: center; }}
    .dl-btn:hover {{ background: var(--primary-hover); }}
    .dl-btn.secondary {{ background: #F6F9FC; color: var(--bubble-text); border: 1px solid var(--border); }}
    .dl-btn.secondary:hover {{ background: var(--bubble-bg); }}
    .dl-btn.disabled {{ background: #A9CCF2; cursor: not-allowed; pointer-events: none; }}
    .guide {{ margin-top: 22px; background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 22px; }}
    .guide h3 {{ font-size: 16px; color: var(--bubble-text); margin-bottom: 12px; }}
    .guide ol {{ padding-left: 20px; font-size: 14px; }}
    .guide li {{ margin-bottom: 8px; }}
    .footer {{ text-align: center; margin-top: 28px; font-size: 12px; color: var(--muted); }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        {logo_svg}
        <div>
          <h1>恩普内部通信</h1>
          <p>安全高效的企业内部通信平台 · 私有服务器直连版</p>
        </div>
      </div>
      <a class="web-btn" href="{web_url}/" target="_blank" rel="noopener">打开网页版直连聊天</a>
    </div>
  </header>

  <main class="container">
    <section class="hero-qr">
      <div class="hero-text">
        <span class="badge">方案B · 雾光淡蓝定制版</span>
        <h2>全平台客户端下载中心</h2>
        <p>客户端已内置企业私有服务端地址与 EP 品牌标识，安装后直接登录即可互通，无需手动配置服务器。</p>
        <p>右侧二维码离线矢量生成，手机微信或浏览器扫码即刻打开。</p>
      </div>
      <div class="qr-grid">
        <div class="qr-box">{qr_portal}<div class="qr-label">扫码打开下载中心</div><div class="qr-sub">手机查看全平台安装包</div></div>
        <div class="qr-box">{qr_apk}<div class="qr-label">Android / 鸿蒙扫码直装</div><div class="qr-sub">浏览器扫码直接下载 APK</div></div>
      </div>
    </section>

    <section class="cards">
      <article class="card">
        <div>
          <div class="card-head"><div class="card-title">Android 安卓 / 鸿蒙端</div><span class="tag">推荐直装</span></div>
          <p class="meta" style="margin-top:8px;">支持 Android 7.0+ 与鸿蒙（含鸿蒙 5+ 卓易通），内置发布签名，下载后点击即可安装。</p>
          <p class="meta" style="margin-top:8px;">{card_meta(apk)}</p>
        </div>
        <div class="btn-row">{card_btn(apk, f"下载 {apk.name}" if apk else "下载 Android APK")}</div>
      </article>

      <article class="card">
        <div>
          <div class="card-head"><div class="card-title">iPhone / iPad（iOS 端）</div><span class="tag">免费 Apple ID 侧载</span></div>
          <p class="meta" style="margin-top:8px;">已剔除不兼容免费个人 Apple ID 的推送扩展，支持 Sideloadly / 爱思助手自签及巨魔直装。</p>
          <p class="meta" style="margin-top:8px;">{card_meta(ipa)}</p>
        </div>
        <div class="btn-row">{card_btn(ipa, f"下载 {ipa.name}" if ipa else "下载 iOS IPA")}</div>
      </article>

      <article class="card">
        <div>
          <div class="card-head"><div class="card-title">Windows 桌面客户端</div><span class="tag">Win10 / Win11</span></div>
          <p class="meta" style="margin-top:8px;">原生桌面安装包，自动创建「恩普内部通信」桌面快捷方式与系统托盘常驻。</p>
          <p class="meta" style="margin-top:8px;">{card_meta(exe)}</p>
        </div>
        <div class="btn-row">{card_btn(exe, "下载 Windows 安装包 (.exe)")}</div>
      </article>

      <article class="card">
        <div>
          <div class="card-head"><div class="card-title">macOS 桌面客户端</div><span class="tag">M 系列 / Intel</span></div>
          <p class="meta" style="margin-top:8px;">提供 Apple Silicon（M1–M4）与 Intel 双架构安装包，拖入「应用程序」文件夹即可运行。</p>
          <p class="meta" style="margin-top:8px;">{mac_meta}</p>
        </div>
        <div class="btn-row">
          {card_btn(dmg_arm, "下载 M 芯片版 (.dmg)")}
          {card_btn(dmg_x64, "下载 Intel 版 (.dmg)", "dl-btn secondary")}
        </div>
      </article>
    </section>

    <section class="guide">
      <h3>iPhone 免开发者账号 3 步快速安装指引（Sideloadly / 爱思助手）</h3>
      <ol>
        <li>在电脑安装免费签名工具 <strong>Sideloadly</strong>（sideloadly.io）或 <strong>爱思助手</strong>，数据线连接 iPhone 并点击「信任此电脑」。</li>
        <li>将下载的 <code>.ipa</code> 拖入工具，输入普通个人 Apple ID 完成自签安装（免费账号每 7 天可一键无损续签）。</li>
        <li>在 iPhone 打开 <strong>设置 → 通用 → VPN 与设备管理</strong> 信任开发者证书（iOS 16+ 同步开启「隐私与安全性 → 开发者模式」）即可启动。</li>
      </ol>
    </section>

    <footer class="footer">恩普内部通信 · 企业私有部署专用下载页</footer>
  </main>
</body>
</html>
"""
    out = dl_dir / "index.html"
    out.write_text(html, encoding="utf-8", newline="\n")
    print(f"已生成下载导航页: {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
