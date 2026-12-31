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
from PIL import Image, ImageDraw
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

.wk-login-content-phonelogin {
  width: 340px;
  max-width: 92vw;
  margin: 0 auto !important;
  box-sizing: border-box;
}

.wk-login-content-logo {
  width: 100% !important;
  min-width: 0 !important;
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
  margin-bottom: 28px;
}

.wk-login-content-form {
  width: 320px;
  max-width: 100%;
  margin: 28px auto 0 !important;
  box-sizing: border-box;
}

.wk-login-content-form input[type="text"],
.wk-login-content-form input[type="password"] {
  width: 100% !important;
  height: 42px !important;
  box-sizing: border-box !important;
  border-color: #DCE6F0 !important;
  background-color: #FFFFFF !important;
  color: #172A3E !important;
  border-radius: 8px !important;
  margin-left: auto;
  margin-right: auto;
}

.wk-login-content-form input[type="text"]:focus,
.wk-login-content-form input[type="password"]:focus {
  border-color: #4A90E2 !important;
  box-shadow: 0 0 0 3px rgba(74, 144, 226, 0.14);
  outline: none;
}

.enpu-login-pwd-wrap {
  position: relative;
  width: 100%;
  margin: 0 auto 12px;
}

.enpu-login-pwd-wrap input[type="text"],
.enpu-login-pwd-wrap input[type="password"] {
  margin-bottom: 0 !important;
  padding-right: 52px !important;
}

.enpu-login-pwd-toggle {
  position: absolute;
  right: 10px;
  top: 50%;
  transform: translateY(-50%);
  border: none;
  background: transparent;
  color: #64748B;
  font-size: 12px;
  cursor: pointer;
  padding: 4px 6px;
  line-height: 1;
}

.enpu-login-pwd-toggle:hover {
  color: #4A90E2;
}

.enpu-login-options {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  box-sizing: border-box;
  padding: 0 2px;
  margin: 10px auto 14px;
  font-size: 13px;
  color: #475569;
  user-select: none;
}

.enpu-login-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.enpu-login-check input[type="checkbox"] {
  width: 15px !important;
  height: 15px !important;
  margin: 0 !important;
  padding: 0 !important;
  accent-color: #4A90E2;
  cursor: pointer;
}

body[theme-mode=dark] .wk-login {
  background: linear-gradient(180deg, #17202E 0%, #111824 100%) !important;
}

body[theme-mode=dark] .wk-login-content-slogan {
  color: #F1F5F9 !important;
}

body[theme-mode=dark] .enpu-login-sub {
  color: #94A3B8;
}

body[theme-mode=dark] .wk-login-content-form input[type="text"],
body[theme-mode=dark] .wk-login-content-form input[type="password"] {
  background-color: #1E293B !important;
  border-color: #334155 !important;
  color: #F1F5F9 !important;
}

body[theme-mode=dark] .enpu-login-options {
  color: #CBD5E1;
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

.wk-versioncheckview-updateinfo pre {
  white-space: pre-wrap !important;
  word-break: break-word !important;
  overflow-x: hidden !important;
  font-family: inherit !important;
  line-height: 1.65 !important;
}
"""


def patch_api_and_electron_config():
    idx = SRC / "apps/web/src/index.tsx"
    t = idx.read_text(encoding="utf-8").replace("\r\n", "\n")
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
    if new_block not in t:
        assert 'const apiURL = "https://api.botgate.cn/v1/"' in t, "index.tsx 未找到 apiURL"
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
    c = c.replace('name: "唐僧叨叨"', 'name: "IM"')
    c = c.replace("https://api.botgate.cn/", f"{API_BASE}/")
    cfg.write_text(c, encoding="utf-8")

    eb = SRC / "apps/web/electron-builder.js"
    e = eb.read_text(encoding="utf-8")
    e = e.replace('productName: "TangSengDaoDao"', 'productName: "IM"')
    e = e.replace('appId: "com.xinbida.macapp"', 'appId: "com.enpu.im"')
    e = e.replace('copyright: "Copyright © ShangHaiXinBiDa"', 'copyright: "Copyright © IM"')
    e = e.replace('shortcutName: "唐僧叨叨"', 'shortcutName: "IM"')
    e = e.replace("https://api.botgate.cn/v1/common/pcupdater/", f"{API_V1}common/pcupdater/")
    e = re.sub(r"electronDownload\s*:\s*\{[\s\S]*?\}\s*,?", "", e, count=1)
    if not WIN7_COMPAT:
        nsh_file = SRC / "apps/web/resources/win10-only.nsh"
        nsh_file.parent.mkdir(parents=True, exist_ok=True)
        nsh_file.write_text(
            '!include "WinVer.nsh"\n'
            "!macro customInit\n"
            "  ${IfNot} ${AtLeastWin10}\n"
            '    MessageBox MB_OK|MB_ICONSTOP "当前安装包（IM-Windows-Setup.exe）仅支持 Windows 10 / 11 系统。$\\r$\\n$\\r$\\n检测到当前电脑为 Windows 7 / 8 系统，请下载并安装专用兼容版「IM-Win7-Setup.exe」（在下载中心选择“Windows 7 兼容版”）。"\n'
            "    Quit\n"
            "  ${EndIf}\n"
            "!macroend\n",
            encoding="utf-8",
            newline="\n",
        )
        if 'include: "resources/win10-only.nsh"' not in e and "nsis: {" in e:
            e = e.replace(
                "nsis: {",
                'nsis: {\n    include: "resources/win10-only.nsh",',
                1,
            )
    if "NSCameraUsageDescription" not in e and "mac: {" in e:
        e = e.replace(
            "mac: {",
            'mac: {\n    extendInfo: {\n      NSCameraUsageDescription: "IM 需要使用摄像头进行视频通话",\n      NSMicrophoneUsageDescription: "IM 需要使用麦克风进行语音与视频通话",\n    },',
            1,
        )
    eb.write_text(e, encoding="utf-8")

    # 按系统内核自动选择 Electron autoUpdater 通道（Win7/8 走 latest-win7）
    update_ts = SRC / "apps/web/src-election/main/update.ts"
    if update_ts.exists():
        ut = update_ts.read_text(encoding="utf-8").replace("\r\n", "\n")
        if "autoUpdater.setFeedURL(feedUrl);" in ut:
            ut = ut.replace(
                "autoUpdater.setFeedURL(feedUrl);",
                'const isLegacyWin = process.platform === "win32" && /^(6\\.1|6\\.2|6\\.3)\\./.test(require("os").release());\n'
                "  autoUpdater.setFeedURL(\n"
                "    isLegacyWin\n"
                '      ? ({ provider: "generic", url: feedUrl, channel: "latest-win7" } as any)\n'
                "      : feedUrl\n"
                "  );",
                1,
            )
            update_ts.write_text(ut, encoding="utf-8", newline="\n")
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
    session.defaultSession.setPermissionRequestHandler((_wc: any, permission: string, callback: (allowed: boolean) => void) => {
      callback(enpuAllowedPerms.includes(permission));
    });
    session.defaultSession.setPermissionCheckHandler((_wc: any, permission: string) => {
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


def patch_trusted_host_and_internal_ca():
    """所有 Electron 桌面端通用：严格限定仅信任内置服务端域名/IP，并注入内网 CA 根证书供 Node https / electron-updater 校验"""
    elec_main = SRC / "apps/web/src-election/main/index.ts"
    em = elec_main.read_text(encoding="utf-8").replace("\r\n", "\n")
    ready_anchor = 'app.on("ready", () => {'
    assert ready_anchor in em, "Electron main/index.ts 未找到 app.on(ready)"

    ca_pem = ""
    ca_file = ASSETS / "enpu-internal-ca.crt"
    if ca_file.is_file():
        ca_pem = ca_file.read_text(encoding="utf-8").strip()

    pre_ready_snippet = f'''// 更名 IM 平滑升级保护：1) 继承旧 EnpuIM userData 避免丢失登录态；2) 清理旧桌面快捷方式
try {{
  const pathMod = require("path");
  const appDataDir = app.getPath("appData");
  const legacyUserData = pathMod.join(appDataDir, "EnpuIM");
  const newUserData = pathMod.join(appDataDir, "IM");
  if (fs.existsSync(legacyUserData) && !fs.existsSync(newUserData)) {{
    app.setPath("userData", legacyUserData);
  }}
}} catch (_e) {{}}

// EnpuIM 通用自有服务端 TLS 信任保护（严格限定仅匹配内置 API_HOST/ROOT_DOMAIN，绝不放行第三方域名）
const ENPU_TRUSTED_API_HOST = {json.dumps(API_HOST)};
const ENPU_TRUSTED_ROOT_DOMAIN = {json.dumps(ROOT_DOMAIN)};
const ENPU_INTERNAL_CA_PEM = {json.dumps(ca_pem)};
const isEnpuTrustedHost = (host: string): boolean => {{
  const h = (host || "").trim().toLowerCase();
  if (!h) return false;
  if (ENPU_TRUSTED_API_HOST && h === ENPU_TRUSTED_API_HOST) return true;
  if (ENPU_TRUSTED_ROOT_DOMAIN && (h === ENPU_TRUSTED_ROOT_DOMAIN || h.endsWith("." + ENPU_TRUSTED_ROOT_DOMAIN))) return true;
  return false;
}};
if (ENPU_INTERNAL_CA_PEM) {{
  try {{
    const httpsMod = require("https");
    const tlsMod = require("tls");
    const existingCa = httpsMod.globalAgent?.options?.ca;
    const baseCa: any[] = Array.isArray(existingCa)
      ? existingCa.slice()
      : existingCa
      ? [existingCa]
      : (Array.isArray(tlsMod.rootCertificates) ? tlsMod.rootCertificates.slice() : []);
    baseCa.push(ENPU_INTERNAL_CA_PEM);
    httpsMod.globalAgent.options.ca = baseCa;
    const origCreateSecureContext = tlsMod.createSecureContext;
    if (typeof origCreateSecureContext === "function") {{
      tlsMod.createSecureContext = function (options: any) {{
        const opts = options ? Object.assign({{}}, options) : {{}};
        if (!opts.ca) {{
          opts.ca = baseCa;
        }} else if (Array.isArray(opts.ca)) {{
          opts.ca = opts.ca.concat([ENPU_INTERNAL_CA_PEM]);
        }} else {{
          opts.ca = [opts.ca, ENPU_INTERNAL_CA_PEM];
        }}
        return origCreateSecureContext.call(this, opts);
      }};
    }}
  }} catch (e) {{
    console.log("enpu internal CA node trust setup error:", e);
  }}
}}

app.on("certificate-error", (event: any, _webContents: any, url: string, _error: any, _certificate: any, callback: (allow: boolean) => void) => {{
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
  }} catch (_e) {{}}
  if (process.platform === "win32") {{
    try {{
      const pathMod = require("path");
      const desktopDir = app.getPath("desktop");
      const newLnk = pathMod.join(desktopDir, "IM.lnk");
      const oldLnk = pathMod.join(desktopDir, "恩普内部通信.lnk");
      if (fs.existsSync(newLnk) && fs.existsSync(oldLnk)) {{
        fs.unlinkSync(oldLnk);
      }}
    }} catch (_e) {{}}
  }}'''

    if "ENPU_TRUSTED_ROOT_DOMAIN" not in em:
        em = em.replace(ready_anchor, pre_ready_snippet, 1)
    elec_main.write_text(em, encoding="utf-8", newline="\n")
    ca_status = f"含内网 CA ({len(ca_pem)}B)" if ca_pem else "未内置额外 CA"
    print(f"[Web/Desktop] 通用自有主机 TLS 信任保护已注入 (trusted={ROOT_DOMAIN}, {ca_status})")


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
        'artifactName: "IM-Win7-Setup.${ext}"',
        e,
        count=1,
    )
    assert n_art == 1, "Win7 补丁：electron-builder.js 未匹配到 win.artifactName"
    eb.write_text(e, encoding="utf-8", newline="\n")

    # 3. 主进程注入：老旧 Win7/8 集显自动禁用硬件加速防白屏
    elec_main = SRC / "apps/web/src-election/main/index.ts"
    em = elec_main.read_text(encoding="utf-8").replace("\r\n", "\n")
    ready_anchor = 'app.on("ready", () => {'
    assert ready_anchor in em, "Win7 补丁：Electron main/index.ts 未找到 app.on(ready)"

    win7_pre_ready = f'''// EnpuIM Windows 7 / 8 / 8.1 老集显防白屏
try {{
  const osMod = require("os");
  if (process.platform === "win32" && /^(6\\.1|6\\.2|6\\.3)\\./.test(osMod.release())) {{
    app.disableHardwareAcceleration();
  }}
}} catch (_e) {{}}

{ready_anchor}'''

    if "disableHardwareAcceleration" not in em:
        em = em.replace(ready_anchor, win7_pre_ready, 1)
    elec_main.write_text(em, encoding="utf-8", newline="\n")
    print(f"[Web/Desktop] Windows 7 SP1 兼容模式 (Electron 22.3.27, x64+ia32) 补丁完成")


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


def patch_desktop_notification_flash():
    """修复桌面端收到新消息/来电时任务栏橙色闪烁、托盘红点闪烁、窗口获焦自动止闪及 Windows AppUserModelId 对齐"""
    # 1. apps/web/src-election/main/logo.ts：导出未读红点托盘图标与任务栏角标图标路径
    logo_ts = SRC / "apps/web/src-election/main/logo.ts"
    lt = logo_ts.read_text(encoding="utf-8").replace("\r\n", "\n")
    if "getUnreadMessageTrayIcon" not in lt:
        extra_logo = '''
export function getUnreadMessageTrayIcon(): string {
  const fsMod = require("fs");
  if (process.platform === "darwin") {
    return getNoMessageTrayIcon();
  }
  const unreadPath = path.join(app.getAppPath(), "./resources/tray/tray_unread.png");
  if (fsMod.existsSync(unreadPath)) {
    return unreadPath;
  }
  return getNoMessageTrayIcon();
}

export function getTaskbarBadgeIcon(): string {
  return path.join(app.getAppPath(), "./resources/tray/taskbar_badge.png");
}
'''
        lt = lt.rstrip() + "\n" + extra_logo
        logo_ts.write_text(lt, encoding="utf-8", newline="\n")

    # 2. apps/web/src-election/main/index.ts：替换写死 false 的 updateTray，升级为对标微信/企业微信的闪烁与角标控制器
    elec_main = SRC / "apps/web/src-election/main/index.ts"
    em = elec_main.read_text(encoding="utf-8").replace("\r\n", "\n")

    old_logo_imp = 'import logo, { getNoMessageTrayIcon } from "./logo";'
    new_logo_imp = 'import logo, { getNoMessageTrayIcon, getUnreadMessageTrayIcon, getTaskbarBadgeIcon } from "./logo";'
    if "getUnreadMessageTrayIcon" not in em:
        assert old_logo_imp in em, "Electron main/index.ts 未找到 logo 导入"
        em = em.replace(old_logo_imp, new_logo_imp, 1)

    old_tray_menu_click = '''  {
    label: "显示窗口",
    click() {
      let isVisible = mainWindow.isVisible();
      isVisible ? mainWindow.hide() : mainWindow.show();
    },
  },'''
    new_tray_menu_click = '''  {
    label: "显示主窗口",
    click() {
      enpuShowMainWindow();
    },
  },'''
    if old_tray_menu_click in em:
        em = em.replace(old_tray_menu_click, new_tray_menu_click, 1)

    new_tray_block = '''let flashTimer: any = null;
let trayUnreadIcon: any = null;
let taskbarBadgeImg: any = null;
let trayContextMenu: any = null;
let currentUnreadCount: number = 0;
let lastUnreadCount: number = 0;
let lastAppliedUnread: number = -1;
let lastAppliedFlashing: boolean = false;
let isAttentionFlashing: boolean = false;
let enpuAttentionIpcBound: boolean = false;
const isWin7Host: boolean = (() => {
  try {
    const osMod = require("os");
    return process.platform === "win32" && /^6\\.1\\./.test(String(osMod.release() || ""));
  } catch (_e) {
    return false;
  }
})();

function needWindowAttention(): boolean {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return false;
  }
  return !mainWindow.isVisible() || mainWindow.isMinimized() || !mainWindow.isFocused();
}

function enpuShowMainWindow(): void {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  try {
    if (mainWindow.isMinimized()) {
      mainWindow.restore();
    }
    mainWindow.show();
    mainWindow.focus();
  } catch (_e) {}
  stopAttentionFlash();
}

function ensureTrayAssets(): void {
  if (!trayIcon) {
    trayIcon = getNoMessageTrayIcon();
  }
  if (!trayUnreadIcon) {
    trayUnreadIcon = getUnreadMessageTrayIcon();
  }
  if (!trayContextMenu) {
    trayContextMenu = Menu.buildFromTemplate(trayMenu);
  }
  if (!taskbarBadgeImg && isWin && !isWin7Host) {
    try {
      const badgePath = getTaskbarBadgeIcon();
      if (fs.existsSync(badgePath)) {
        const img = NativeImage.createFromPath(badgePath);
        if (!img.isEmpty()) {
          taskbarBadgeImg = img;
        }
      }
    } catch (_e) {}
  }
}

function applyStaticTrayAndBadge(force: boolean = false): void {
  ensureTrayAssets();
  const unread = Math.max(0, Number(currentUnreadCount) || 0);
  if (!force && unread === lastAppliedUnread && !lastAppliedFlashing) {
    return;
  }
  lastAppliedUnread = unread;
  lastAppliedFlashing = false;
  if (tray && !tray.isDestroyed()) {
    try {
      tray.setImage(unread > 0 && isWin ? trayUnreadIcon : trayIcon);
      if (isOsx) {
        tray.setTitle(unread > 0 ? " " + unread : "");
      } else {
        tray.setToolTip(unread > 0 ? `IM (${unread} 条未读消息)` : "IM");
      }
    } catch (_e) {}
  }
  if (isOsx) {
    try {
      app.setBadgeCount(unread);
    } catch (_e) {}
  }
  if (isWin && !isWin7Host && mainWindow && !mainWindow.isDestroyed()) {
    try {
      if (unread > 0 && taskbarBadgeImg) {
        mainWindow.setOverlayIcon(taskbarBadgeImg, `${unread} 条未读消息`);
      } else {
        mainWindow.setOverlayIcon(null, "");
      }
    } catch (_e) {}
  }
}

function stopAttentionFlash(): void {
  const wasFlashing = isAttentionFlashing || Boolean(flashTimer);
  if (flashTimer) {
    clearInterval(flashTimer);
    flashTimer = null;
  }
  isAttentionFlashing = false;
  if (wasFlashing && mainWindow && !mainWindow.isDestroyed()) {
    try {
      mainWindow.flashFrame(false);
    } catch (_e) {}
  }
  applyStaticTrayAndBadge(wasFlashing);
}

function startAttentionFlash(urgent: boolean = false): void {
  ensureTrayAssets();
  applyStaticTrayAndBadge(false);
  if (!needWindowAttention()) {
    return;
  }
  if (isOsx) {
    try {
      if (app.dock && typeof app.dock.bounce === "function") {
        app.dock.bounce(urgent ? "critical" : "informational");
      }
    } catch (_e) {}
    return;
  }
  if (mainWindow && !mainWindow.isDestroyed()) {
    try {
      mainWindow.flashFrame(true);
    } catch (_e) {}
  }
  if (tray && !tray.isDestroyed()) {
    try {
      const tip =
        currentUnreadCount > 0
          ? `IM (${currentUnreadCount} 条未读消息)`
          : urgent
          ? "IM - 语音/视频来电"
          : "IM - 有新消息";
      tray.setToolTip(tip);
    } catch (_e) {}
  }
  if (isAttentionFlashing && flashTimer) {
    return;
  }
  isAttentionFlashing = true;
  lastAppliedFlashing = true;
  if (flashTimer) {
    clearInterval(flashTimer);
    flashTimer = null;
  }
  let showBlank: boolean = false;
  const activeTrayImg = trayUnreadIcon || trayIcon;
  flashTimer = setInterval(() => {
    if (!isAttentionFlashing || !needWindowAttention()) {
      stopAttentionFlash();
      return;
    }
    if (!tray || tray.isDestroyed()) {
      return;
    }
    showBlank = !showBlank;
    try {
      tray.setImage(showBlank ? NativeImage.createEmpty() : activeTrayImg);
    } catch (_e) {}
  }, 550);
}

function updateTray(unread: number = 0, isFlash: boolean = false): any {
  settings.showOnTray = true;
  currentUnreadCount = Math.max(0, Number(unread) || 0);

  // linux 系统不支持 tray
  if (process.platform === "linux") {
    return;
  }

  if (settings.showOnTray) {
    ensureTrayAssets();

    const applyUpdate = () => {
      if (!tray || tray.isDestroyed()) {
        tray = new Tray(trayIcon);
        tray.setToolTip("IM");

        tray.on("right-click", () => {
          tray.popUpContextMenu(trayContextMenu);
        });

        tray.on("click", () => {
          enpuShowMainWindow();
        });

        tray.on("double-click", () => {
          enpuShowMainWindow();
        });
      }

      if (currentUnreadCount === 0 && !isFlash) {
        stopAttentionFlash();
      } else if (isFlash) {
        startAttentionFlash(false);
      } else {
        applyStaticTrayAndBadge(false);
      }
    };

    if (!tray) {
      setTimeout(applyUpdate, 0);
    } else {
      applyUpdate();
    }
  } else {
    if (!tray) return;
    stopAttentionFlash();
    tray.destroy();
    tray = null;
  }
}'''

    if "function startAttentionFlash(" not in em:
        old_tray_re = re.compile(
            r"let flashTimer:\s*any\s*=\s*null;\nfunction updateTray\(unread = 0, isFlash= false\): any \{[\s\S]*?\n\}\n\nfunction createMenu\(\)",
            re.MULTILINE,
        )
        em2, cnt = old_tray_re.subn(new_tray_block + "\n\nfunction createMenu()", em, count=1)
        assert cnt == 1, "Electron main/index.ts 未匹配到 updateTray 函数块"
        em = em2

    old_unread_ipc_re = re.compile(
        r'  // 会话未读消息消息数量托盘提醒\n  ipcMain\.on\("conversation-anager-unread-count",\s*\(event,\s*num\)\s*=>\s*\{[\s\S]*?\n  \}\);',
        re.MULTILINE,
    )
    new_unread_ipc = '''  // 主窗口获焦/恢复/关闭时自动停止任务栏与托盘闪烁（对标微信/企业微信体验）
  mainWindow.on("focus", () => {
    stopAttentionFlash();
  });
  mainWindow.on("restore", () => {
    if (mainWindow && !mainWindow.isDestroyed() && mainWindow.isFocused()) {
      stopAttentionFlash();
    }
  });
  mainWindow.on("closed", () => {
    stopAttentionFlash();
  });

  if (!enpuAttentionIpcBound) {
    enpuAttentionIpcBound = true;
    // 会话未读消息数量：后台新增未读时自动触发任务栏橙色闪烁 + 托盘红点闪烁，多端已读归零时自动清除
    ipcMain.on("conversation-anager-unread-count", (_event: any, rawNum: any) => {
      const num = Math.max(0, Number(rawNum) || 0);
      const increased = num > lastUnreadCount;
      lastUnreadCount = num;
      if (num === 0) {
        updateTray(0, false);
        return;
      }
      const shouldFlash = increased && needWindowAttention();
      updateTray(num, shouldFlash);
    });

    // 兜底提醒通道：即使当前会话已打开（未读数为 0）或收到语音/视频来电，只要窗口在后台即刻触发闪烁提醒
    ipcMain.on("enpu-attention-notify", (_event: any, payload: any) => {
      startAttentionFlash(Boolean(payload && payload.urgent));
    });
  }'''
    if 'ipcMain.on("enpu-attention-notify"' not in em:
        em2, cnt = old_unread_ipc_re.subn(new_unread_ipc, em, count=1)
        assert cnt == 1, "Electron main/index.ts 未匹配到 conversation-anager-unread-count IPC 监听"
        em = em2

    # 固定主窗口加载路径（移除随机 sid，使重启电脑客户端后登录态持久保留，多窗口新建窗口仍保持随机 sid）
    em = em.replace(
        "mainWindow.loadFile(WEB_URL, { query: { sid: getRandomSid() } });",
        "mainWindow.loadFile(WEB_URL);",
    )

    # 对齐 Windows AppUserModelId 为 electron-builder.js 的 appId ("com.enpu.im")
    em = re.sub(
        r'app\.setAppUserModelId\("[^"]*"\);',
        'app.setAppUserModelId("com.enpu.im");',
        em,
    )
    elec_main.write_text(em, encoding="utf-8", newline="\n")

    # 2b. apps/web/src-election/preload/index.ts：通知点击回调改为覆盖式绑定，避免收到多条消息后叠加监听器
    preload_ts = SRC / "apps/web/src-election/preload/index.ts"
    if preload_ts.exists():
        pt = preload_ts.read_text(encoding="utf-8").replace("\r\n", "\n")
        old_onclick = """  onClicked: (callback: (data: any) => void) => {
    console.log("onClicked");
    ipcRenderer.on('notification-clicked', (event, data) => callback(data));
  },
  onActionClicked: (callback: (data: any) => void) => {
    ipcRenderer.on('notification-action-clicked', (event, data) => callback(data));
  },"""
        new_onclick = """  onClicked: (callback: (data: any) => void) => {
    ipcRenderer.removeAllListeners('notification-clicked');
    ipcRenderer.on('notification-clicked', (_event: any, data: any) => callback(data));
  },
  onActionClicked: (callback: (data: any) => void) => {
    ipcRenderer.removeAllListeners('notification-action-clicked');
    ipcRenderer.on('notification-action-clicked', (_event: any, data: any) => callback(data));
  },"""
        if old_onclick in pt:
            pt = pt.replace(old_onclick, new_onclick, 1)
            preload_ts.write_text(pt, encoding="utf-8", newline="\n")

    # 3. apps/web/src-election/main/notification.ts：原生系统通知展示时自动联动任务栏与托盘闪烁
    notif_ts = SRC / "apps/web/src-election/main/notification.ts"
    if notif_ts.exists():
        nt = notif_ts.read_text(encoding="utf-8").replace("\r\n", "\n")
        if 'ipcMain.emit("enpu-attention-notify"' not in nt:
            notif_anchor = "      // Show the notification\n      notification.show();"
            assert notif_anchor in nt, "Electron main/notification.ts 未找到 notification.show() 锚点"
            notif_patch = (
                notif_anchor
                + '''

      // 窗口未聚焦/最小化/隐藏到托盘时，同步联动任务栏与系统托盘闪烁提醒
      try {
        if (this.mainWindow && !this.mainWindow.isDestroyed()) {
          const needsAttention =
            !this.mainWindow.isVisible() ||
            this.mainWindow.isMinimized() ||
            !this.mainWindow.isFocused();
          if (needsAttention) {
            ipcMain.emit("enpu-attention-notify", null, {
              kind: "notification",
              urgent: options.urgency === "critical",
            });
          }
        }
      } catch (_e) {}'''
            )
            nt = nt.replace(notif_anchor, notif_patch, 1)
            notif_ts.write_text(nt, encoding="utf-8", newline="\n")

    # 4. packages/tsdaodaobase/src/module.tsx：渲染层收到新消息且窗口不在前台时兜底触发 Electron 闪烁 IPC
    mod_file = SRC / "packages/tsdaodaobase/src/module.tsx"
    mt = mod_file.read_text(encoding="utf-8").replace("\r\n", "\n")
    if 'send?.("enpu-attention-notify"' not in mt:
        tips_anchor = "        this.tipsAudio();"
        assert tips_anchor in mt, "module.tsx 未找到 this.tipsAudio() 锚点"
        renderer_flash = (
            tips_anchor
            + '''
        try {
          if ((window as any).__POWERED_ELECTRON__ && (document.hidden || !document.hasFocus())) {
            (window as any).ipc?.send?.("enpu-attention-notify", { kind: "message" });
          }
        } catch (_e) {}'''
        )
        mt = mt.replace(tips_anchor, renderer_flash, 1)
        mod_file.write_text(mt, encoding="utf-8", newline="\n")

    print("[Web/Desktop] 电脑端新消息与来电任务栏闪烁、托盘红点闪烁及 AppUserModelId 对齐补丁完成")


def patch_login_remember_and_autologin():
    """为登录界面增加「记住密码」「自动登录」「回车登录」「密码显隐切换」及冷启动自动登录控制"""
    # 1. packages/tsdaodaobase/src/App.tsx：手动退出时标记跳过一次自动登录；未勾自动登录时冷启动回到预填登录页
    app_tsx = SRC / "packages/tsdaodaobase/src/App.tsx"
    a = app_tsx.read_text(encoding="utf-8").replace("\r\n", "\n")
    if "enpu_runtime_alive" not in a:
        startup_anchor = "    WKApp.loginInfo.load(); // 加载登录信息"
        if startup_anchor in a:
            cold_guard = (
                "    try {\n"
                '      const isColdLaunch = !sessionStorage.getItem("enpu_runtime_alive");\n'
                '      sessionStorage.setItem("enpu_runtime_alive", "1");\n'
                '      if (isColdLaunch && localStorage.getItem("enpu_auto_login") === "0") {\n'
                "        WKApp.loginInfo.logout();\n"
                "      }\n"
                "    } catch (_e) {}\n"
                + startup_anchor
            )
            a = a.replace(startup_anchor, cold_guard, 1)

    if "enpu_manual_logout_once" not in a:
        logout_anchor = "  logout() {\n    WKApp.loginInfo.logout();"
        if logout_anchor in a:
            logout_patch = (
                "  logout() {\n"
                "    try {\n"
                '      localStorage.setItem("enpu_manual_logout_once", "1");\n'
                "    } catch (_e) {}\n"
                "    WKApp.loginInfo.logout();"
            )
            a = a.replace(logout_anchor, logout_patch, 1)
    app_tsx.write_text(a, encoding="utf-8", newline="\n")

    # 2. packages/tsdaodaologin/src/login.tsx：增强登录界面（记住密码 + 自动登录 + 回车提交 + 密码显隐）
    login_tsx = SRC / "packages/tsdaodaologin/src/login.tsx"
    enhanced_login = '''import React, { Component } from "react";
import { Button, Spin, Toast } from '@douyinfe/semi-ui';
import './login.css'
import QRCode from 'qrcode.react';
import { WKApp, Provider } from "@tsdaodao/base"
import { LoginType, LoginVM } from "./login_vm";
import classNames from "classnames";

const KEY_SAVED_PHONE = "enpu_saved_phone_v1";
const KEY_SAVED_CRED = "enpu_saved_cred_v1";
const KEY_REMEMBER_PWD = "enpu_remember_pwd";
const KEY_AUTO_LOGIN = "enpu_auto_login";
const KEY_MANUAL_LOGOUT = "enpu_manual_logout_once";
const CRED_MASK = "EnpuIM#2026!Key";

function encodeLocalCred(plain: string): string {
    try {
        const utf8 = unescape(encodeURIComponent(plain));
        let out = "";
        for (let i = 0; i < utf8.length; i++) {
            out += String.fromCharCode(utf8.charCodeAt(i) ^ CRED_MASK.charCodeAt(i % CRED_MASK.length));
        }
        return btoa(out);
    } catch (_e) {
        return "";
    }
}

function decodeLocalCred(encoded: string): string {
    if (!encoded) return "";
    try {
        const raw = atob(encoded);
        let out = "";
        for (let i = 0; i < raw.length; i++) {
            out += String.fromCharCode(raw.charCodeAt(i) ^ CRED_MASK.charCodeAt(i % CRED_MASK.length));
        }
        return decodeURIComponent(escape(out));
    } catch (_e) {
        return "";
    }
}

function formatFullPhone(rawPhone: string): string {
    const clean = (rawPhone || "").trim();
    if (clean.length === 11 && clean.substring(0, 1) === "1") {
        return `0086${clean}`;
    }
    if (clean.startsWith("+")) {
        return `00${clean.substring(1)}`;
    }
    if (!clean.startsWith("00")) {
        return `00${clean}`;
    }
    return clean;
}

type LoginState = {
    phone: string
    password: string
    rememberPwd: boolean
    autoLogin: boolean
    showPassword: boolean
    autoLoggingIn: boolean
}

class Login extends Component<any, LoginState> {
    private vmRef?: LoginVM;
    private autoLoginTried: boolean = false;
    private autoTimer?: number;

    constructor(props: any) {
        super(props);
        const isDesktop = Boolean(
            typeof window !== "undefined" &&
            ((window as any).__POWERED_ELECTRON__ || (window as any).__TAURI_IPC__)
        );
        let savedPhone = "";
        let savedPwd = "";
        let rememberPwd = true;
        let autoLogin = isDesktop;
        try {
            savedPhone = localStorage.getItem(KEY_SAVED_PHONE) || "";
            const remFlag = localStorage.getItem(KEY_REMEMBER_PWD);
            if (remFlag !== null) {
                rememberPwd = remFlag === "1";
            }
            const autoFlag = localStorage.getItem(KEY_AUTO_LOGIN);
            if (autoFlag !== null) {
                autoLogin = autoFlag === "1";
            }
            if (rememberPwd) {
                savedPwd = decodeLocalCred(localStorage.getItem(KEY_SAVED_CRED) || "");
            }
        } catch (_e) {}

        this.state = {
            phone: savedPhone,
            password: savedPwd,
            rememberPwd,
            autoLogin: rememberPwd && autoLogin,
            showPassword: false,
            autoLoggingIn: false,
        };
    }

    componentDidMount() {
        const { phone, password, rememberPwd, autoLogin } = this.state;
        let manualLogout = false;
        try {
            manualLogout = localStorage.getItem(KEY_MANUAL_LOGOUT) === "1";
        } catch (_e) {}

        if (autoLogin && rememberPwd && phone && password && !manualLogout && !this.autoLoginTried) {
            this.autoLoginTried = true;
            this.autoTimer = window.setTimeout(() => {
                if (this.vmRef && !WKApp.loginInfo.isLogined()) {
                    this.setState({ autoLoggingIn: true });
                    this.doSubmitLogin(this.vmRef, true);
                }
            }, 180);
        }
    }

    componentWillUnmount() {
        if (this.autoTimer !== undefined) {
            window.clearTimeout(this.autoTimer);
        }
    }

    private persistLoginPrefs(phone: string, password: string, rememberPwd: boolean, autoLogin: boolean) {
        try {
            localStorage.setItem(KEY_SAVED_PHONE, phone.trim());
            localStorage.setItem(KEY_REMEMBER_PWD, rememberPwd ? "1" : "0");
            localStorage.setItem(KEY_AUTO_LOGIN, rememberPwd && autoLogin ? "1" : "0");
            if (rememberPwd && password) {
                localStorage.setItem(KEY_SAVED_CRED, encodeLocalCred(password));
            } else {
                localStorage.removeItem(KEY_SAVED_CRED);
            }
        } catch (_e) {}
    }

    private async doSubmitLogin(vm: LoginVM, isAuto: boolean = false) {
        const phone = (this.state.phone || "").trim();
        const password = this.state.password || "";
        if (!phone) {
            if (!isAuto) Toast.error("手机号不能为空！");
            this.setState({ autoLoggingIn: false });
            return;
        }
        if (!password) {
            if (!isAuto) Toast.error("密码不能为空！");
            this.setState({ autoLoggingIn: false });
            return;
        }
        vm.username = phone;
        vm.password = password;
        this.persistLoginPrefs(phone, password, this.state.rememberPwd, this.state.autoLogin);
        try {
            await vm.requestLoginWithUsernameAndPwd(formatFullPhone(phone), password);
            try {
                localStorage.removeItem(KEY_MANUAL_LOGOUT);
                sessionStorage.setItem("enpu_runtime_alive", "1");
            } catch (_e) {}
        } catch (err: any) {
            this.setState({ autoLoggingIn: false });
            if (isAuto) {
                try {
                    localStorage.setItem(KEY_MANUAL_LOGOUT, "1");
                } catch (_e) {}
            }
            Toast.error(err?.msg || (isAuto ? "自动登录失败，请重新输入密码" : "登录失败，请检查账号或密码"));
        }
    }

    render() {
        const { phone, password, rememberPwd, autoLogin, showPassword, autoLoggingIn } = this.state;
        return <Provider create={() => {
            const vm = new LoginVM();
            vm.username = phone;
            vm.password = password;
            this.vmRef = vm;
            return vm;
        }} render={(vm: LoginVM) => {
            this.vmRef = vm;
            return <div className="wk-login">
                <div className="wk-login-content">
                    <div className="wk-login-content-phonelogin" style={{ "display": vm.loginType === LoginType.phone ? "block" : "none" }}>
                        <div className="wk-login-content-logo">
                            <img src={`${process.env.PUBLIC_URL}/logo.png`} alt="logo" />
                        </div>
                        <div className="wk-login-content-slogan">
                            IM
                        </div>
                        <div className="enpu-login-sub">
                            安全高效的企业内部通信平台
                        </div>
                        <div className="wk-login-content-form">
                            <input
                                type="text"
                                placeholder="手机号"
                                autoComplete="username"
                                value={phone}
                                onChange={(e) => {
                                    const val = e.target.value;
                                    vm.username = val;
                                    this.setState({ phone: val });
                                }}
                                onKeyDown={(e) => {
                                    if (e.key === "Enter") {
                                        this.doSubmitLogin(vm, false);
                                    }
                                }}
                            />
                            <div className="enpu-login-pwd-wrap">
                                <input
                                    type={showPassword ? "text" : "password"}
                                    placeholder="密码"
                                    autoComplete="current-password"
                                    value={password}
                                    onChange={(e) => {
                                        const val = e.target.value;
                                        vm.password = val;
                                        this.setState({ password: val });
                                    }}
                                    onKeyDown={(e) => {
                                        if (e.key === "Enter") {
                                            this.doSubmitLogin(vm, false);
                                        }
                                    }}
                                />
                                <button
                                    type="button"
                                    className="enpu-login-pwd-toggle"
                                    tabIndex={-1}
                                    onClick={() => this.setState({ showPassword: !showPassword })}
                                >
                                    {showPassword ? "隐藏" : "显示"}
                                </button>
                            </div>
                            <div className="enpu-login-options">
                                <label className="enpu-login-check">
                                    <input
                                        type="checkbox"
                                        checked={rememberPwd}
                                        onChange={(e) => {
                                            const checked = e.target.checked;
                                            const nextAuto = checked ? autoLogin : false;
                                            this.setState({ rememberPwd: checked, autoLogin: nextAuto });
                                            this.persistLoginPrefs(phone, password, checked, nextAuto);
                                        }}
                                    />
                                    <span>记住密码</span>
                                </label>
                                <label className="enpu-login-check">
                                    <input
                                        type="checkbox"
                                        checked={autoLogin}
                                        onChange={(e) => {
                                            const checked = e.target.checked;
                                            const nextRem = checked ? true : rememberPwd;
                                            this.setState({ autoLogin: checked, rememberPwd: nextRem });
                                            this.persistLoginPrefs(phone, password, nextRem, checked);
                                        }}
                                    />
                                    <span>自动登录</span>
                                </label>
                            </div>
                            <div className="wk-login-content-form-buttons">
                                <Button
                                    loading={vm.loginLoading || autoLoggingIn}
                                    className="wk-login-content-form-ok"
                                    type='primary'
                                    theme='solid'
                                    onClick={() => this.doSubmitLogin(vm, false)}
                                >
                                    {autoLoggingIn ? "正在自动登录..." : "登录"}
                                </Button>
                            </div>
                            <div className="wk-login-content-form-others">
                                <div className="wk-login-content-form-scanlogin" onClick={() => {
                                    vm.loginType = LoginType.qrcode
                                }}>
                                    扫描登录
                                </div>
                            </div>
                        </div>
                    </div>
                    <div className={classNames("wk-login-content-scanlogin", vm.loginType === LoginType.qrcode ? "wk-login-content-scanlogin-show" : undefined)}>
                        <Spin size="large" spinning={vm.qrcodeLoading}>
                            <div className="wk-login-content-scanlogin-qrcode">
                                {
                                    vm.qrcodeLoading || !vm.qrcode ? undefined : <QRCode value={vm.qrcode} size={280} fgColor={WKApp.config.themeColor}></QRCode>
                                }
                                {
                                    <div className={classNames("wk-login-content-scanlogin-qrcode-avatar", vm.showAvatar() ? "wk-login-content-scanlogin-qrcode-avatar-show" : undefined)}>
                                        {vm.showAvatar() ? <img src={WKApp.shared.avatarUser(vm.uid!)}></img> : undefined}
                                    </div>
                                }
                                {
                                    !vm.autoRefresh ? <div className="wk-login-content-scanlogin-qrcode-expire">
                                        <p>二维码已失效，点击刷新</p>
                                        <img onClick={() => {
                                            vm.reStartAdvance()
                                        }} src={require("./assets/refresh.png")}></img>
                                    </div> : undefined
                                }
                            </div>
                        </Spin>
                        <div className="wk-login-content-scanlogin-qrcode-title">
                            <h3>使用手机{WKApp.config.appName}扫码登录</h3>
                        </div>
                        <div className="wk-login-content-scanlogin-qrcode-desc">
                            <ul>
                                <li>在手机上打开{WKApp.config.appName}</li>
                                <li>进入 <b>消息</b> &nbsp; &gt; &nbsp; <b>+</b> &nbsp; &gt; &nbsp;<b>扫一扫</b></li>
                                <li>将你的手机摄像头对准上面二维码进行扫描</li>
                                <li>在手机上确认登录</li>
                            </ul>
                        </div>
                        <div className="wk-login-footer-buttons">
                            <button onClick={() => {
                                vm.loginType = LoginType.phone
                            }}>使用手机号登录</button>
                        </div>
                    </div>
                </div>
            </div>
        }}>
        </Provider>
    }
}

export default Login
'''
    login_tsx.write_text(enhanced_login, encoding="utf-8", newline="\n")
    print("[Web/Desktop] 登录界面「记住密码 + 自动登录 + 回车提交」补丁完成")


def patch_html_strings_and_css():
    html_file = SRC / "apps/web/public/index.html"
    h = html_file.read_text(encoding="utf-8")
    h = h.replace('<html lang="en">', '<html lang="zh-CN">')
    h = h.replace('<meta name="theme-color" content="#000000" />', '<meta name="theme-color" content="#4A90E2" />')
    h = h.replace('<meta name="description" content="唐僧叨叨" />', '<meta name="description" content="安全高效的企业内部通信平台" />')
    h = h.replace("<title>唐僧叨叨</title>", "<title>IM</title>")
    html_file.write_text(h, encoding="utf-8")

    manifest_file = SRC / "apps/web/public/manifest.json"
    manifest = {
        "short_name": "IM",
        "name": "IM",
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
    a = a.replace('appName: string = "唐僧叨叨";', 'appName: string = "IM";')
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
            'IM\n                        </div>\n                        <div className="enpu-login-sub">\n                            安全高效的企业内部通信平台',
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
                txt.replace("唐僧叨叨", "IM")
                   .replace("WuKong ID", "IM号")
                   .replace("悟空ID", "IM号")
                   .replace("悟空 ID", "IM号")
                   .replace("叨叨号", "IM号")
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

    # 同步替换 Electron 托盘与默认通知图标，并生成带红色未读圆点的闪烁托盘图标及任务栏角标图标
    resources_dir = SRC / "apps/web/resources"
    resources_dir.mkdir(parents=True, exist_ok=True)
    rounded.resize((256, 256), Image.LANCZOS).save(resources_dir / "logo.png", format="PNG")

    tray_dir = resources_dir / "tray"
    tray_dir.mkdir(parents=True, exist_ok=True)
    for sz in [30, 32, 128]:
        rounded.resize((sz, sz), Image.LANCZOS).save(tray_dir / f"{sz}x{sz}.png", format="PNG")
    rounded.resize((22, 22), Image.LANCZOS).save(tray_dir / "macTrayTemplate.png", format="PNG")
    rounded.resize((66, 66), Image.LANCZOS).save(tray_dir / "macTrayTemplate@3x.png", format="PNG")

    # 128x128 带醒目白边红点的未读消息托盘图标（用于未读静态展示与交替闪烁）
    tray_unread = rounded.resize((128, 128), Image.LANCZOS).copy()
    draw_unread = ImageDraw.Draw(tray_unread)
    draw_unread.ellipse((74, 4, 124, 54), fill=(255, 255, 255, 255))
    draw_unread.ellipse((79, 9, 119, 49), fill=(239, 68, 68, 255))
    tray_unread.save(tray_dir / "tray_unread.png", format="PNG")

    # 32x32 Windows 任务栏右下角红点叠加角标（供 BrowserWindow.setOverlayIcon 使用）
    taskbar_badge = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    draw_badge = ImageDraw.Draw(taskbar_badge)
    draw_badge.ellipse((1, 1, 30, 30), fill=(255, 255, 255, 255))
    draw_badge.ellipse((4, 4, 27, 27), fill=(239, 68, 68, 255))
    taskbar_badge.save(tray_dir / "taskbar_badge.png", format="PNG")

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
    patch_trusted_host_and_internal_ca()
    patch_win7_compat()
    patch_enpu_oa()
    patch_desktop_notification_flash()
    patch_login_remember_and_autologin()
    patch_html_strings_and_css()
    patch_icons()
    print("[Web/Desktop] 方案B + WebRTC 音视频通话 + 企业审批与组织架构 + 桌面端消息闪烁提醒 + 记住密码自动登录补丁应用成功！")
