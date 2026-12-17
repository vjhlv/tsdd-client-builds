#!/usr/bin/env python3
"""恩普内部通信（方案B · 雾光淡蓝）Windows / macOS 桌面端与服务器网页端同源换皮脚本（参数化支持任意 API URL）"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse
from PIL import Image
from svg_utils import render_svg_rgba

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
SRC = Path(os.environ.get("ENPU_SRC_DIR", "src"))
ASSETS = Path(os.environ.get("ENPU_ASSETS_DIR", "builder/brand"))
WIN7_COMPAT = os.environ.get("ENPU_WIN7_COMPAT", "").strip() == "1"
API_BASE = os.environ.get("ENPU_API_URL", "").strip().rstrip("/")
if not API_BASE:
    raise SystemExit("错误：请通过环境变量 ENPU_API_URL 指定服务端 API 地址（如 https://api.im.enpu.com）")
if API_BASE.endswith("/v1"):
    API_BASE = API_BASE[:-3]
API_V1 = f"{API_BASE}/v1/"
API_HOST = (urlparse(API_BASE).hostname or "").strip().lower()
ROOT_DOMAIN = API_HOST[4:] if API_HOST.startswith("api.") else API_HOST


def load_release_meta() -> tuple[str, int]:
    """从仓库单一权威版本源 RELEASE.json 读取语义化版本号与构建号"""
    rel_file = SCRIPT_DIR.parent / "RELEASE.json"
    if rel_file.is_file():
        try:
            data = json.loads(rel_file.read_text(encoding="utf-8"))
            ver = str(data.get("current_version") or "1.4.0").strip().lstrip("v")
            code = int(data.get("version_code") or 5)
            return ver, code
        except Exception:
            pass
    return "1.4.0", 5


RELEASE_VERSION, RELEASE_VERSION_CODE = load_release_meta()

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

.wk-message-base-bubble-box.recv .wk-message-base-bubble {
  background-color: #FFFFFF !important;
  color: #1F2937 !important;
}

.wk-message-text-recv {
  color: #1F2937 !important;
}

.semi-badge-count {
  background-color: #EF4444 !important;
  color: #FFFFFF !important;
}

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

    cfg = SRC / "apps/web/src-election/main/confing.ts"
    c = cfg.read_text(encoding="utf-8")
    c = c.replace('appId: "com.tsdaodao.im"', 'appId: "com.enpu.im"')
    c = c.replace('name: "唐僧叨叨"', 'name: "恩普内部通信"')
    c = c.replace("https://api.botgate.cn/", f"{API_BASE}/")
    cfg.write_text(c, encoding="utf-8")

    eb = SRC / "apps/web/electron-builder.js"
    e = eb.read_text(encoding="utf-8")
    e = e.replace('productName: "TangSengDaoDao"', 'productName: "EnpuIM"')
    e = e.replace('appId: "com.xinbida.macapp"', 'appId: "com.enpu.im"')
    e = e.replace('copyright: "Copyright © ShangHaiXinBiDa"', 'copyright: "Copyright © Enpu Internal IM"')
    e = e.replace('shortcutName: "唐僧叨叨"', 'shortcutName: "恩普内部通信"')
    e = e.replace("https://api.botgate.cn/v1/common/pcupdater/", f"{API_V1}common/pcupdater/")
    e = re.sub(r"electronDownload\s*:\s*\{[\s\S]*?\}\s*,?", "", e, count=1)
    if "NSCameraUsageDescription" not in e and "mac: {" in e:
        e = e.replace(
            "mac: {",
            'mac: {\n    extendInfo: {\n      NSCameraUsageDescription: "恩普内部通信需要使用摄像头进行视频通话",\n      NSMicrophoneUsageDescription: "恩普内部通信需要使用麦克风进行语音与视频通话",\n    },',
            1,
        )
    eb.write_text(e, encoding="utf-8")
    print(f"[Web/Desktop] API 路由 ({API_V1}) 与 Electron 打包配置完成")


def patch_enpu_rtc():
    # 1. 复制 EnpuRtc 前端音视频通话组件到 packages/tsdaodaobase/src/EnpuRtc/
    rtc_src_dir = Path(__file__).resolve().parent / "web_rtc"
    rtc_dst_dir = SRC / "packages/tsdaodaobase/src/EnpuRtc"
    rtc_dst_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(rtc_src_dir / "EnpuRtc.tsx", rtc_dst_dir / "index.tsx")
    shutil.copy2(rtc_src_dir / "EnpuRtc.css", rtc_dst_dir / "index.css")

    # 2. 在 packages/tsdaodaobase/src/module.tsx 中启动 EnpuRtcManager 并注册语音/视频工具栏按钮
    mod_file = SRC / "packages/tsdaodaobase/src/module.tsx"
    mt = mod_file.read_text(encoding="utf-8").replace("\r\n", "\n")

    import_anchor = 'import { notificationUtil } from "./Utils/NotificationUtil";'
    assert import_anchor in mt, "module.tsx 未找到 notificationUtil 导入"
    if "EnpuRtcManager" not in mt:
        mt = mt.replace(
            import_anchor,
            import_anchor
            + '\nimport { EnpuRtcManager, EnpuVoiceToolbarButton, EnpuVideoToolbarButton } from "./EnpuRtc";',
            1,
        )

    boot_anchor = "this.registerChatToolbars(); // 注册聊天工具栏"
    assert boot_anchor in mt, "module.tsx 未找到 registerChatToolbars() 调用"
    if "EnpuRtcManager.shared.boot()" not in mt:
        mt = mt.replace(
            boot_anchor,
            boot_anchor + "\n    EnpuRtcManager.shared.boot(); // 启动恩普 1v1 音视频信令",
            1,
        )

    toolbar_anchor = 'WKApp.endpoints.registerChatToolbar("chattoolbar.emoji", (ctx) => {'
    assert toolbar_anchor in mt, "module.tsx 未找到 chattoolbar.emoji 注册点"
    rtc_toolbars = '''WKApp.endpoints.registerChatToolbar("chattoolbar.enpu_voice_call", (ctx) => {
      const channel = ctx.channel();
      if (!channel || (channel.channelType !== ChannelTypePerson && channel.channelType !== 2)) {
        return undefined;
      }
      return <EnpuVoiceToolbarButton ctx={ctx} />;
    });

    WKApp.endpoints.registerChatToolbar("chattoolbar.enpu_video_call", (ctx) => {
      const channel = ctx.channel();
      if (!channel || (channel.channelType !== ChannelTypePerson && channel.channelType !== 2)) {
        return undefined;
      }
      return <EnpuVideoToolbarButton ctx={ctx} />;
    });

    '''
    if "chattoolbar.enpu_voice_call" not in mt:
        mt = mt.replace(toolbar_anchor, rtc_toolbars + toolbar_anchor, 1)
    mod_file.write_text(mt, encoding="utf-8")

    # 3. 为 Electron 主进程自动放行麦克风、摄像头与系统通知权限
    elec_main = SRC / "apps/web/src-election/main/index.ts"
    em = elec_main.read_text(encoding="utf-8").replace("\r\n", "\n")
    if "session," not in em:
        assert "  nativeImage," in em, "Electron main/index.ts 未找到 nativeImage 导入"
        em = em.replace("  nativeImage,", "  nativeImage,\n  session,", 1)

    ready_anchor = 'app.on("ready", () => {'
    assert ready_anchor in em, "Electron main/index.ts 未找到 app.on(ready)"
    perm_snippet = '''app.on("ready", () => {
  try {
    const enpuAllowedPerms = ["media", "audioCapture", "videoCapture", "display-capture", "desktopCapture", "fullscreen", "notifications", "mediaKeySystem"];
    session.defaultSession.setPermissionRequestHandler((_wc, permission, callback) => {
      callback(enpuAllowedPerms.includes(permission));
    });
    session.defaultSession.setPermissionCheckHandler((_wc, permission) => {
      return enpuAllowedPerms.includes(permission);
    });
    try {
      const { desktopCapturer } = require("electron");
      if (desktopCapturer && typeof (session.defaultSession as any).setDisplayMediaRequestHandler === "function") {
        (session.defaultSession as any).setDisplayMediaRequestHandler((_request: any, callback: any) => {
          desktopCapturer.getSources({ types: ["screen", "window"] }).then((sources: any[]) => {
            const primary = sources.find((s: any) => String(s.id || "").startsWith("screen:")) || sources[0];
            if (primary) {
              callback({ video: primary });
            } else {
              callback({});
            }
          }).catch(() => callback({}));
        });
      }
    } catch (_e) {}
    if (isOsx) {
      systemPreferences.askForMediaAccess("microphone").catch(() => {});
      systemPreferences.askForMediaAccess("camera").catch(() => {});
    }
  } catch (e) {
    console.log("enpu media permission setup error:", e);
  }'''
    if "setPermissionRequestHandler" not in em:
        em = em.replace(ready_anchor, perm_snippet, 1)

    # 3b. 原生截图插件安全懒加载（防止老旧 Win7 / 32位系统缺失 VC++ 运行库导致主进程闪退）
    static_shot_import = 'import Screenshots from "electron-screenshots";'
    safe_shot_loader = '''const Screenshots: any = (() => {
  try {
    const mod = require("electron-screenshots");
    return mod.default || mod;
  } catch (err) {
    console.warn("enpu electron-screenshots unavailable, fallback to dummy:", err);
    return class DummyScreenshots {
      on() {}
      startCapture() {}
      endCapture() {}
    };
  }
})();'''
    if static_shot_import in em:
        em = em.replace(static_shot_import, safe_shot_loader, 1)

    old_shot_new = '''  screenshots = new Screenshots({
    singleWindow: true,
  });'''
    safe_shot_new = '''  try {
    screenshots = new Screenshots({
      singleWindow: true,
    });
  } catch (err) {
    console.warn("enpu screenshots init failed, fallback to dummy:", err);
    screenshots = { on() {}, startCapture() {}, endCapture() {} };
  }'''
    if old_shot_new in em:
        em = em.replace(old_shot_new, safe_shot_new, 1)

    elec_main.write_text(em, encoding="utf-8")
    print("[Web/Desktop] 恩普 1v1 + 多人音视频会议组件、桌面屏幕共享与 Electron 媒体权限补丁完成")


def patch_win7_compat():
    """Windows 7 SP1 / 8.1 (32/64 位通用) 专用兼容补丁（Electron 22.3.27 LTS）"""
    if not WIN7_COMPAT:
        return

    # 1. 锁定 Electron 22.3.27（官方最后支持 Win7 SP1 的 LTS 版本）及兼容 Node 16 的依赖
    pkg_file = SRC / "apps/web/package.json"
    pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
    pkg.setdefault("devDependencies", {})["electron"] = "22.3.27"
    pkg.setdefault("devDependencies", {})["electron-builder"] = "24.13.3"
    pkg.setdefault("dependencies", {})["electron-updater"] = "5.3.0"
    pkg.setdefault("dependencies", {})["electron-log"] = "4.4.8"
    pkg_file.write_text(json.dumps(pkg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 2. 更新 electron-builder.js：关闭原生重编译并打包 x64 + ia32 双架构通用 NSIS 安装包
    eb = SRC / "apps/web/electron-builder.js"
    e = eb.read_text(encoding="utf-8").replace("\r\n", "\n")
    e = e.replace("buildDependenciesFromSource: true", "buildDependenciesFromSource: false")
    e, n_tgt = re.subn(
        r'target:\s*\["nsis",\s*"zip"\]',
        'target: [{ target: "nsis", arch: ["x64", "ia32"] }]',
        e,
        count=1,
    )
    assert n_tgt == 1, "Win7 补丁：electron-builder.js 未匹配到 win.target"
    e, n_art = re.subn(
        r'artifactName:\s*"\$\{productName\}-Setup-\$\{version\}\.\$\{ext\}"',
        'artifactName: "EnpuIM-Win7-Setup.${ext}"',
        e,
        count=1,
    )
    assert n_art == 1, "Win7 补丁：electron-builder.js 未匹配到 win.artifactName"
    eb.write_text(e, encoding="utf-8", newline="\n")

    # 3. 主进程注入：老旧 Win7/8 集显自动禁用硬件加速防白屏 + 自有企业域名缺失根证书信任兜底
    elec_main = SRC / "apps/web/src-election/main/index.ts"
    em = elec_main.read_text(encoding="utf-8").replace("\r\n", "\n")
    ready_anchor = 'app.on("ready", () => {'
    assert ready_anchor in em, "Win7 补丁：Electron main/index.ts 未找到 app.on(ready)"

    win7_pre_ready = f'''// EnpuIM Windows 7 / 8 / 8.1 专用兼容保护（老集显防白屏 + 缺失 ISRG Root X1 根证书时的企业自有域名兜底）
const ENPU_TRUSTED_API_HOST = {json.dumps(API_HOST)};
const ENPU_TRUSTED_ROOT_DOMAIN = {json.dumps(ROOT_DOMAIN)};
const isEnpuTrustedHost = (host: string): boolean => {{
  const h = (host || "").trim().toLowerCase();
  if (!h) return false;
  if (ENPU_TRUSTED_API_HOST && h === ENPU_TRUSTED_API_HOST) return true;
  if (ENPU_TRUSTED_ROOT_DOMAIN && (h === ENPU_TRUSTED_ROOT_DOMAIN || h.endsWith("." + ENPU_TRUSTED_ROOT_DOMAIN))) return true;
  return false;
}};
try {{
  const osMod = require("os");
  if (process.platform === "win32" && /^(6\\.1|6\\.2|6\\.3)\\./.test(osMod.release())) {{
    app.disableHardwareAcceleration();
  }}
}} catch (_e) {{}}

app.on("certificate-error", (event, _webContents, url, _error, _certificate, callback) => {{
  try {{
    const host = new URL(url).hostname;
    if (isEnpuTrustedHost(host)) {{
      event.preventDefault();
      callback(true);
      return;
    }}
  }} catch (_e) {{}}
  callback(false);
}});

{ready_anchor}
  try {{
    session.defaultSession.setCertificateVerifyProc((request: any, callback: (result: number) => void) => {{
      if (isEnpuTrustedHost(request?.hostname || "")) {{
        callback(0);
        return;
      }}
      callback(-3);
    }});
  }} catch (_e) {{}}'''

    if "ENPU_TRUSTED_ROOT_DOMAIN" not in em:
        em = em.replace(ready_anchor, win7_pre_ready, 1)
    elec_main.write_text(em, encoding="utf-8", newline="\n")
    print(f"[Web/Desktop] Windows 7 SP1 兼容模式 (Electron 22.3.27, x64+ia32, trusted={ROOT_DOMAIN}) 补丁完成")


def patch_enpu_oa():
    # 1. 复制 EnpuOa 企业审批工作台与组织架构原生桥接组件到 packages/tsdaodaobase/src/EnpuOa/
    oa_src_dir = Path(__file__).resolve().parent / "web_oa"
    assert (oa_src_dir / "EnpuOaBridge.tsx").exists(), f"未找到 OA 桥接源码: {oa_src_dir / 'EnpuOaBridge.tsx'}"
    assert (oa_src_dir / "EnpuOaBridge.css").exists(), f"未找到 OA 桥接样式: {oa_src_dir / 'EnpuOaBridge.css'}"
    oa_dst_dir = SRC / "packages/tsdaodaobase/src/EnpuOa"
    oa_dst_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(oa_src_dir / "EnpuOaBridge.tsx", oa_dst_dir / "index.tsx")
    shutil.copy2(oa_src_dir / "EnpuOaBridge.css", oa_dst_dir / "index.css")

    # 2. 在 packages/tsdaodaobase/src/module.tsx 中启动 EnpuOaBridge.shared.boot()
    mod_file = SRC / "packages/tsdaodaobase/src/module.tsx"
    mt = mod_file.read_text(encoding="utf-8").replace("\r\n", "\n")

    import_anchor = 'import { notificationUtil } from "./Utils/NotificationUtil";'
    assert import_anchor in mt, "module.tsx 未找到 notificationUtil 导入"
    if "EnpuOaBridge" not in mt:
        mt = mt.replace(
            import_anchor,
            import_anchor + '\nimport { EnpuOaBridge } from "./EnpuOa";',
            1,
        )

    boot_anchor = "this.registerChatToolbars(); // 注册聊天工具栏"
    assert boot_anchor in mt, "module.tsx 未找到 registerChatToolbars() 调用"
    if "EnpuOaBridge.shared.boot()" not in mt:
        mt = mt.replace(
            boot_anchor,
            boot_anchor + "\n    EnpuOaBridge.shared.boot(); // 启动恩普审批工作台与组织架构菜单桥接",
            1,
        )

    assert "EnpuOaBridge" in mt and "EnpuOaBridge.shared.boot()" in mt, "module.tsx OA 启动桥接注入校验失败"
    mod_file.write_text(mt, encoding="utf-8")
    print("[Web/Desktop] 恩普审批工作台与企业组织架构原生菜单/路由桥接补丁完成")


def patch_html_strings_and_css():
    html_file = SRC / "apps/web/public/index.html"
    h = html_file.read_text(encoding="utf-8")
    h = h.replace('<html lang="en">', '<html lang="zh-CN">')
    h = h.replace('<meta name="theme-color" content="#000000" />', '<meta name="theme-color" content="#4A90E2" />')
    h = h.replace('<meta name="description" content="唐僧叨叨" />', '<meta name="description" content="安全高效的企业内部通信平台" />')
    h = h.replace("<title>唐僧叨叨</title>", "<title>恩普内部通信</title>")
    html_file.write_text(h, encoding="utf-8")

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

    app_tsx = SRC / "packages/tsdaodaobase/src/App.tsx"
    a = app_tsx.read_text(encoding="utf-8")
    a = a.replace('appName: string = "唐僧叨叨";', 'appName: string = "恩普内部通信";')
    a = re.sub(
        r'appVersion:\s*string\s*=\s*"[^"]*"',
        f'appVersion: string = "{RELEASE_VERSION}"',
        a,
        count=1,
    )
    a = a.replace('themeColor: string = "#E46342";', 'themeColor: string = "#4A90E2";')
    app_tsx.write_text(a, encoding="utf-8")

    web_pkg = SRC / "apps/web/package.json"
    if web_pkg.exists():
        try:
            pkg_obj = json.loads(web_pkg.read_text(encoding="utf-8"))
            pkg_obj["version"] = RELEASE_VERSION
            web_pkg.write_text(json.dumps(pkg_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception as exc:
            print(f"[Web/Desktop] 更新 apps/web/package.json version 跳过: {exc}")

    login_tsx = SRC / "packages/tsdaodaologin/src/login.tsx"
    lt = login_tsx.read_text(encoding="utf-8")
    if "更愉快的与朋友交流" in lt:
        lt = lt.replace(
            "更愉快的与朋友交流",
            '恩普内部通信\n                        </div>\n                        <div className="enpu-login-sub">\n                            安全高效的企业内部通信平台',
            1,
        )
        login_tsx.write_text(lt, encoding="utf-8")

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

    idx_css = SRC / "apps/web/src/index.css"
    idx_css.write_text(idx_css.read_text(encoding="utf-8") + "\n" + ENPU_THEME_CSS, encoding="utf-8")
    print(f"[Web/Desktop] 文案、HTML 与方案B 样式替换完成 (更新源码文件 {updated_ts} 处)")


def patch_icons():
    rounded = render_svg_rgba(ASSETS / "enpu-logo-rounded.svg", 1024).convert("RGBA")

    pub = SRC / "apps/web/public"
    rounded.resize((256, 256), Image.LANCZOS).save(pub / "logo.png", format="PNG")
    rounded.resize((192, 192), Image.LANCZOS).save(pub / "logo192.png", format="PNG")
    rounded.save(pub / "favicon.ico", format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])

    icons_dir = SRC / "apps/web/resources/icons"
    for sz in [16, 24, 32, 48, 64, 128, 256, 512, 1024]:
        rounded.resize((sz, sz), Image.LANCZOS).save(icons_dir / f"{sz}x{sz}.png", format="PNG")

    rounded.save(icons_dir / "favicon.ico", format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])
    rounded.save(
        icons_dir / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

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
    patch_enpu_rtc()
    patch_win7_compat()
    patch_enpu_oa()
    patch_html_strings_and_css()
    patch_icons()
    print("[Web/Desktop] 方案B + WebRTC 1v1 音视频通话 + 企业审批与组织架构补丁应用成功！")
