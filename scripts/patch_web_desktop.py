#!/usr/bin/env python3
"""恩普内部通信（方案B · 雾光淡蓝）Windows / macOS 桌面端与服务器网页端同源换皮脚本"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from PIL import Image
from svg_utils import render_svg_rgba

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC = Path("src")
ASSETS = Path("builder/assets")
API_BASE = "https://api.154-36-185-215.sslip.io"
API_V1 = f"{API_BASE}/v1/"

ENPU_THEME_CSS = """
/* =========================================================
 * 恩普内部通信 · 方案B（雾光淡蓝）全套浅色/深色主题覆写
 * ========================================================= */
:root {
  --wk-color-theme: #4A90E2 !important;
  --wk-color-secondary: #F6F9FC !important;
  --wk-color-secondary-2: #EFF3F8 !important;
  --wk-color-hover: #E6F0FB !important;
  --wk-line: 1px solid #DCE6F0 !important;
  --wk-line-color: #DCE6F0 !important;
  --wk-color-item: #FFFFFF !important;
  --wk-text-item: #1F2937 !important;
  --wk-message-item: #FFFFFF !important;
  --wk-message-color: #1F2937 !important;

  --semi-color-primary: #4A90E2 !important;
  --semi-color-primary-hover: #3B7CC9 !important;
  --semi-color-primary-active: #3B7CC9 !important;
  --semi-color-primary-disabled: #A9CCF2 !important;
  --semi-color-primary-light-default: #EBF4FD !important;
  --semi-color-primary-light-hover: #DCEBFB !important;
  --semi-color-primary-light-active: #C8E0FA !important;
  --semi-color-link: #4A90E2 !important;
  --semi-color-link-hover: #3B7CC9 !important;
}

body {
  --wk-color-theme: #4A90E2 !important;
  --semi-color-primary: #4A90E2 !important;
  --semi-color-primary-hover: #3B7CC9 !important;
  --semi-color-primary-active: #3B7CC9 !important;
  --semi-color-primary-disabled: #A9CCF2 !important;
  color: #1F2937;
}

/* 聊天窗口背景 / 顶栏 / 底栏 / 边框 */
.page,
.wk-conversation-content,
.wk-conversation-messages,
.wk-chat-content {
  background-color: #EFF3F8 !important;
}

.wk-conversation-header,
.wk-chat-header,
.wk-header {
  background-color: #F6F9FC !important;
  border-bottom-color: #DCE6F0 !important;
}

.wk-message-input,
.wk-conversation-footer,
.wk-chat-input {
  background-color: #FFFFFF !important;
  border-top-color: #DCE6F0 !important;
}

/* 我方发送气泡（浅色雾光淡蓝 + 深蓝字） */
.wk-message-base-bubble-box.send .wk-message-base-bubble {
  background-color: #DCEBFB !important;
  color: #172A3E !important;
  box-shadow: 0 1px 2px rgba(74, 144, 226, 0.14) !important;
}

.wk-message-base-bubble-box.send .wk-message-text,
.wk-message-base-bubble-box.send .wk-message-text-send,
.wk-message-base-bubble-box.send .wk-message-text-content,
.wk-message-base-bubble-box.send .wk-message-text-richtext,
.wk-message-text-send {
  color: #172A3E !important;
}

.wk-message-base-bubble-box.send .messageMeta,
.wk-message-base-bubble-box.send .messageTime,
.wk-message-base-bubble-box.send .messageStatus {
  color: rgba(23, 42, 62, 0.58) !important;
}

.wk-message-base-bubble-box.send .wk-message-text-reply {
  color: rgba(23, 42, 62, 0.65) !important;
}

.wk-message-base-bubble-box.send a {
  color: #2563EB !important;
}

/* 对方接收气泡（浅色纯白 + 深灰字） */
.wk-message-base-bubble-box.recv .wk-message-base-bubble {
  background-color: #FFFFFF !important;
  color: #1F2937 !important;
}

.wk-message-text-recv {
  color: #1F2937 !important;
}

/* 未读红点角标 */
.semi-badge-count {
  background-color: #EF4444 !important;
  color: #FFFFFF !important;
}

/* 登录页雾光淡蓝精修 */
.wk-login {
  background: linear-gradient(180deg, #F6F9FC 0%, #EFF3F8 100%) !important;
}

.wk-login-content-logo img {
  width: 84px !important;
  height: 84px !important;
  border-radius: 20px;
  box-shadow: 0 10px 24px rgba(74, 144, 226, 0.16);
}

.wk-login-content-slogan {
  color: #172A3E !important;
  font-weight: 600 !important;
  margin-bottom: 12px !important;
}

.enpu-login-sub {
  text-align: center;
  color: #64748B;
  font-size: 15px;
  margin-bottom: 32px;
}

.wk-login-content-form input {
  border-color: #DCE6F0 !important;
  background-color: #FFFFFF !important;
  border-radius: 8px !important;
}

.wk-login-content-form input:focus {
  border-color: #4A90E2 !important;
  box-shadow: 0 0 0 3px rgba(74, 144, 226, 0.14);
}

/* =========================================================
 * 深色模式（Dark Mode）方案B 完整色板
 * ========================================================= */
body[theme-mode=dark] {
  --wk-color-theme: #5B9FF0 !important;
  --wk-color-secondary: #17202E !important;
  --wk-color-secondary-2: #111824 !important;
  --wk-color-hover: #1E2C40 !important;
  --wk-line: 1px solid #253244 !important;
  --wk-line-color: #253244 !important;
  --wk-color-item: #17202E !important;
  --wk-text-item: #E5E7EB !important;
  --wk-message-item: #1E2736 !important;
  --wk-message-color: #E5E7EB !important;

  --semi-color-primary: #5B9FF0 !important;
  --semi-color-primary-hover: #4A90E2 !important;
  --semi-color-primary-active: #4A90E2 !important;
  --semi-color-primary-disabled: #2B4B72 !important;
}

body[theme-mode=dark] .page,
body[theme-mode=dark] .wk-conversation-content,
body[theme-mode=dark] .wk-conversation-messages,
body[theme-mode=dark] .wk-chat-content {
  background-color: #111824 !important;
}

body[theme-mode=dark] .wk-conversation-header,
body[theme-mode=dark] .wk-chat-header,
body[theme-mode=dark] .wk-header,
body[theme-mode=dark] .wk-message-input,
body[theme-mode=dark] .wk-conversation-footer,
body[theme-mode=dark] .wk-chat-input {
  background-color: #17202E !important;
  border-color: #253244 !important;
}

body[theme-mode=dark] .wk-message-base-bubble-box.send .wk-message-base-bubble {
  background-color: #234A7A !important;
  color: #EEF5FD !important;
}

body[theme-mode=dark] .wk-message-base-bubble-box.send .wk-message-text,
body[theme-mode=dark] .wk-message-base-bubble-box.send .wk-message-text-send,
body[theme-mode=dark] .wk-message-base-bubble-box.send .wk-message-text-content,
body[theme-mode=dark] .wk-message-base-bubble-box.send .wk-message-text-richtext,
body[theme-mode=dark] .wk-message-text-send {
  color: #EEF5FD !important;
}

body[theme-mode=dark] .wk-message-base-bubble-box.send .messageMeta,
body[theme-mode=dark] .wk-message-base-bubble-box.send .messageTime,
body[theme-mode=dark] .wk-message-base-bubble-box.send .messageStatus {
  color: rgba(238, 245, 253, 0.68) !important;
}

body[theme-mode=dark] .wk-message-base-bubble-box.recv .wk-message-base-bubble {
  background-color: #1E2736 !important;
  color: #E5E7EB !important;
}

body[theme-mode=dark] .wk-message-text-recv {
  color: #E5E7EB !important;
}
"""


def patch_api_and_electron_config():
    # 1. apps/web/src/index.tsx 智能路由（桌面端直连域名，服务器网页端走 /api/v1/ 同源反代）
    idx = SRC / "apps/web/src/index.tsx"
    t = idx.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert 'const apiURL = "https://api.botgate.cn/v1/"' in t, "index.tsx 未找到 apiURL"
    new_block = (
        f'const apiURL = "{API_V1}"\n\n'
        'if((window as any).__TAURI_IPC__ || (window as any)?.__POWERED_ELECTRON__ || window.location.protocol === "file:") {\n'
        '  WKApp.apiClient.config.apiURL = apiURL\n'
        '} else if(process.env.NODE_ENV === "development") {\n'
        '  WKApp.apiClient.config.apiURL = apiURL\n'
        '} else {\n'
        '  WKApp.apiClient.config.apiURL = "/api/v1/"\n'
        '}'
    )
    old_block_re = re.compile(
        r'const apiURL = "https://api\.botgate\.cn/v1/"[\s\S]*?WKApp\.apiClient\.config\.apiURL = "/api/v1/"[^\n]*\n\s*\}\n\}',
        re.MULTILINE,
    )
    t2, cnt = old_block_re.subn(new_block, t, count=1)
    assert cnt == 1, "index.tsx API 分流块替换失败"
    idx.write_text(t2, encoding="utf-8")

    # 2. apps/web/src-election/main/confing.ts
    cfg = SRC / "apps/web/src-election/main/confing.ts"
    c = cfg.read_text(encoding="utf-8")
    c = c.replace('appId: "com.tsdaodao.im"', 'appId: "com.enpu.im"')
    c = c.replace('name: "唐僧叨叨"', 'name: "恩普内部通信"')
    c = c.replace("https://api.botgate.cn/", f"{API_BASE}/")
    cfg.write_text(c, encoding="utf-8")

    # 3. apps/web/electron-builder.js
    eb = SRC / "apps/web/electron-builder.js"
    e = eb.read_text(encoding="utf-8")
    e = e.replace('productName: "TangSengDaoDao"', 'productName: "EnpuIM"')
    e = e.replace('appId: "com.xinbida.macapp"', 'appId: "com.enpu.im"')
    e = e.replace('copyright: "Copyright © ShangHaiXinBiDa"', 'copyright: "Copyright © Enpu Internal IM"')
    e = e.replace('shortcutName: "唐僧叨叨"', 'shortcutName: "恩普内部通信"')
    e = e.replace("https://api.botgate.cn/v1/common/pcupdater/", f"{API_V1}common/pcupdater/")
    e = re.sub(r"electronDownload\s*:\s*\{[\s\S]*?\}\s*,?", "", e, count=1)
    eb.write_text(e, encoding="utf-8")
    print("[Web/Desktop] API 路由与 Electron 打包配置完成")


def patch_html_strings_and_css():
    # 1. apps/web/public/index.html
    html_file = SRC / "apps/web/public/index.html"
    h = html_file.read_text(encoding="utf-8")
    h = h.replace('<html lang="en">', '<html lang="zh-CN">')
    h = h.replace('<meta name="theme-color" content="#000000" />', '<meta name="theme-color" content="#4A90E2" />')
    h = h.replace('<meta name="description" content="唐僧叨叨" />', '<meta name="description" content="安全高效的企业内部通信平台" />')
    h = h.replace("<title>唐僧叨叨</title>", "<title>恩普内部通信</title>")
    html_file.write_text(h, encoding="utf-8")

    # 2. apps/web/public/manifest.json
    manifest_file = SRC / "apps/web/public/manifest.json"
    manifest = {
        "short_name": "恩普通信",
        "name": "恩普内部通信",
        "icons": [
            {"src": "favicon.ico", "sizes": "64x64 32x32 24x24 16x16", "type": "image/x-icon"},
            {"src": "logo192.png", "type": "image/png", "sizes": "192x192"},
        ],
        "start_url": ".",
        "display": "standalone",
        "theme_color": "#4A90E2",
        "background_color": "#EFF3F8",
    }
    manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # 3. packages/tsdaodaobase/src/App.tsx
    app_tsx = SRC / "packages/tsdaodaobase/src/App.tsx"
    a = app_tsx.read_text(encoding="utf-8")
    a = a.replace('appName: string = "唐僧叨叨";', 'appName: string = "恩普内部通信";')
    a = a.replace('themeColor: string = "#E46342";', 'themeColor: string = "#4A90E2";')
    app_tsx.write_text(a, encoding="utf-8")

    # 4. packages/tsdaodaologin/src/login.tsx
    login_tsx = SRC / "packages/tsdaodaologin/src/login.tsx"
    lt = login_tsx.read_text(encoding="utf-8")
    if "更愉快的与朋友交流" in lt:
        lt = lt.replace(
            "更愉快的与朋友交流",
            '恩普内部通信\n                        </div>\n                        <div className="enpu-login-sub">\n                            安全高效的企业内部通信平台',
            1,
        )
        login_tsx.write_text(lt, encoding="utf-8")

    # 5. 全局用户可见文案替换
    updated_ts = 0
    for root in [SRC / "packages", SRC / "apps/web/src", SRC / "apps/web/src-election"]:
        if not root.exists():
            continue
        for f in list(root.rglob("*.ts")) + list(root.rglob("*.tsx")):
            txt = f.read_text(encoding="utf-8", errors="ignore")
            txt2 = (
                txt.replace("唐僧叨叨", "恩普内部通信")
                   .replace("WuKong ID", "恩普账号")
                   .replace("悟空ID", "恩普账号")
                   .replace("悟空 ID", "恩普账号")
                   .replace("叨叨号", "恩普账号")
            )
            if txt2 != txt:
                f.write_text(txt2, encoding="utf-8")
                updated_ts += 1

    # 6. CSS 主题替换
    app_css = SRC / "packages/tsdaodaobase/src/App.css"
    ac = app_css.read_text(encoding="utf-8")
    ac = ac.replace("--wk-color-theme: #E46342;", "--wk-color-theme: #4A90E2;")
    ac = ac.replace("--semi-color-primary: #E46342;", "--semi-color-primary: #4A90E2;")
    ac = ac.replace("rgb(228, 99, 66,0.5)", "rgba(74, 144, 226, 0.5)")
    app_css.write_text(ac, encoding="utf-8")

    base_css = SRC / "packages/tsdaodaobase/src/Messages/Base/index.css"
    bc = base_css.read_text(encoding="utf-8")
    bc = bc.replace("background-color: var(--wk-color-theme) ;", "background-color: #DCEBFB;")
    bc = bc.replace("background-color: var(--wk-color-theme);", "background-color: #DCEBFB;")
    base_css.write_text(bc, encoding="utf-8")

    text_css = SRC / "packages/tsdaodaobase/src/Messages/Text/index.css"
    tc = text_css.read_text(encoding="utf-8")
    tc = tc.replace(".wk-message-text-send {\n    color: white;\n}", ".wk-message-text-send {\n    color: #172A3E;\n}")
    text_css.write_text(tc, encoding="utf-8")

    # 7. 追加完整方案B 高优先级 CSS 至 apps/web/src/index.css
    idx_css = SRC / "apps/web/src/index.css"
    idx_css.write_text(idx_css.read_text(encoding="utf-8") + "\n" + ENPU_THEME_CSS, encoding="utf-8")
    print(f"[Web/Desktop] 文案、HTML 与方案B 样式替换完成 (更新源码文件 {updated_ts} 处)")


def patch_icons():
    rounded = render_svg_rgba(ASSETS / "enpu-logo-rounded.svg", 1024).convert("RGBA")

    # 1. apps/web/public
    pub = SRC / "apps/web/public"
    rounded.resize((256, 256), Image.LANCZOS).save(pub / "logo.png", format="PNG")
    rounded.resize((192, 192), Image.LANCZOS).save(pub / "logo192.png", format="PNG")
    rounded.save(pub / "favicon.ico", format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])

    # 2. apps/web/resources/icons
    icons_dir = SRC / "apps/web/resources/icons"
    for sz in [16, 24, 32, 48, 64, 128, 256, 512, 1024]:
        rounded.resize((sz, sz), Image.LANCZOS).save(icons_dir / f"{sz}x{sz}.png", format="PNG")

    rounded.save(icons_dir / "favicon.ico", format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])
    rounded.save(
        icons_dir / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

    # 3. macOS 原生 icon.icns 生成
    if sys.platform == "darwin" and shutil.which("iconutil"):
        iconset = Path("EnpuIM.iconset")
        if iconset.exists():
            shutil.rmtree(iconset)
        iconset.mkdir()
        for base in [16, 32, 128, 256, 512]:
            rounded.resize((base, base), Image.LANCZOS).save(iconset / f"icon_{base}x{base}.png", format="PNG")
            rounded.resize((base * 2, base * 2), Image.LANCZOS).save(iconset / f"icon_{base}x{base}@2x.png", format="PNG")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icons_dir / "icon.icns")], check=True)
        shutil.rmtree(iconset)
        print("[Web/Desktop] 已通过 iconutil 生成 macOS 原生 icon.icns")

    print("[Web/Desktop] 全套图标生成完成")


if __name__ == "__main__":
    patch_api_and_electron_config()
    patch_html_strings_and_css()
    patch_icons()
    print("[Web/Desktop] 方案B 全部定制补丁应用成功！")
