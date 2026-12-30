"""桌面端（Windows / Win7 / macOS）新消息与来电任务栏/托盘闪烁补丁自动化验证测试"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CLIENTS_DIR = REPO_ROOT / "clients"
BRAND_DIR = REPO_ROOT / "brand"
TSC_BIN = CLIENTS_DIR / "oa_web" / "node_modules" / ".bin" / ("tsc.cmd" if os.name == "nt" else "tsc")


def _build_upstream_sandbox(root: Path) -> None:
    """按上游 TangSengDaoDaoWeb 真实目录结构与锚点构造沙箱源码树"""
    files: dict[str, str] = {
        "apps/web/src/index.tsx": '''const apiURL = "https://api.botgate.cn/v1/"
if((window as any).__TAURI_IPC__) {
  WKApp.apiClient.config.apiURL = apiURL
} else {
  if(process.env.NODE_ENV === "development") {
    WKApp.apiClient.config.apiURL = apiURL
  } else {
    WKApp.apiClient.config.apiURL = "/api/v1/"
  }
}
''',
        "apps/web/src/index.css": "body { margin: 0; }\n",
        "apps/web/public/index.html": (
            '<html lang="en"><head>'
            '<meta name="theme-color" content="#000000" />'
            '<meta name="description" content="唐僧叨叨" />'
            "<title>唐僧叨叨</title></head><body></body></html>\n"
        ),
        "apps/web/public/manifest.json": "{}\n",
        "apps/web/package.json": json.dumps(
            {
                "name": "@tsdaodao/web",
                "version": "1.0.6",
                "dependencies": {"electron-updater": "^6.1.8", "electron-log": "^5.1.2"},
                "devDependencies": {"electron": "26.0.0", "electron-builder": "^26.0.12"},
            }
        ),
        "apps/web/electron-builder.js": '''module.exports = {
  productName: "TangSengDaoDao",
  appId: "com.xinbida.macapp",
  copyright: "Copyright © ShangHaiXinBiDa",
  buildDependenciesFromSource: true,
  electronDownload: { mirror: "https://example.invalid/" },
  mac: {
    target: ["dmg"],
  },
  win: {
    target: ["nsis", "zip"],
    artifactName: "${productName}-Setup-${version}.${ext}",
  },
  nsis: {
    shortcutName: "唐僧叨叨",
  },
  publish: {
    url: "https://api.botgate.cn/v1/common/pcupdater/",
  },
};
''',
        "apps/web/src-election/main/confing.ts": '''export default {
  appId: "com.tsdaodao.im",
  name: "唐僧叨叨",
  apiUrl: "https://api.botgate.cn/",
};
''',
        "apps/web/src-election/main/logo.ts": '''import path from "path";
import { app, screen } from "electron";

export default path.join(app.getAppPath(), "./resources/logo.png");

export function getNoMessageTrayIcon() {
  if (process.platform === "darwin") {
    return path.join(app.getAppPath(), "./resources/tray/macTrayTemplate.png");
  } else if (process.platform === "win32") {
    return path.join(app.getAppPath(), "./resources/tray/128x128.png");
  } else if (screen.getPrimaryDisplay().scaleFactor > 1) {
    return path.join(app.getAppPath(), "./resources/tray/128x128.png");
  } else {
    return path.join(app.getAppPath(), "./resources/tray/128x128.png");
  }
}
''',
        "apps/web/src-election/main/notification.ts": '''import { Notification, BrowserWindow, ipcMain, nativeImage } from "electron";
import { join } from "path";

export interface ElectronNotificationOptions {
  title: string;
  body: string;
  icon?: string;
  tag?: string;
  silent?: boolean;
  urgency?: "normal" | "critical" | "low";
  timeoutType?: "default" | "never";
}

class ElectronNotificationManager {
  private mainWindow: BrowserWindow | null = null;
  public setMainWindow(window: BrowserWindow): void {
    this.mainWindow = window;
  }
  public showNotification(options: ElectronNotificationOptions): boolean {
    try {
      const notification = new Notification({
        title: options.title,
        body: options.body,
        icon: nativeImage.createEmpty(),
      });
      // Show the notification
      notification.show();
      return true;
    } catch (_e) {
      return false;
    }
  }
}
export const electronNotificationManager = new ElectronNotificationManager();
export default ElectronNotificationManager;
''',
        "apps/web/src-election/main/index.ts": '''import {
  app,
  BrowserWindow,
  screen,
  globalShortcut,
  ipcMain,
  nativeImage as NativeImage,
  systemPreferences,
  Menu,
  Tray,
  nativeImage,
} from "electron";
import fs from "fs";
import Screenshots from "electron-screenshots";
import { join } from "path";

import logo, { getNoMessageTrayIcon } from "./logo";
import TSDD_FONFIG from "./confing";
import { electronNotificationManager } from "./notification";
import { getRandomSid } from "./utils/search";

let forceQuit = false;
let mainWindow: any;
let screenshots: any;
let tray: any;
let trayIcon: any;
let settings: any = {};
let isOsx = process.platform === "darwin";
let isWin = !isOsx;

let trayMenu: Electron.MenuItemConstructorOptions[] = [
  {
    label: "显示窗口",
    click() {
      let isVisible = mainWindow.isVisible();
      isVisible ? mainWindow.hide() : mainWindow.show();
    },
  },
];

let flashTimer: any = null;
function updateTray(unread = 0, isFlash= false): any {
  settings.showOnTray = true;
  if (process.platform === "linux") {
    return;
  }
  if (settings.showOnTray) {
    let contextmenu = Menu.buildFromTemplate(trayMenu);
    if (!trayIcon) {
      trayIcon = getNoMessageTrayIcon();
    }
    setTimeout(() => {
      if (!tray) {
        tray = new Tray(trayIcon);
        tray.on("click", () => {
          mainWindow.show();
        });
      }
      if (isOsx) {
        tray.setTitle(unread > 0 ? " " + unread : "");
      }
      mainWindow.flashFrame(isFlash);
      if (isFlash) {
        clearInterval(flashTimer);
        let flag = false;
        flashTimer = setInterval(() => {
          flag = !flag;
          tray.setImage(flag ? NativeImage.createEmpty() : trayIcon);
        }, 1000);
      } else {
        tray.setImage(trayIcon);
        clearInterval(flashTimer);
      }
    });
  }
}

function createMenu() {
  void logo;
  void TSDD_FONFIG;
  void screen;
  void globalShortcut;
  void nativeImage;
  void join;
  void forceQuit;
}

const createNewWindow = () => {
  const newWindow = new BrowserWindow({});
  const WEB_URL = join(__dirname, "../build/index.html");
  newWindow.loadFile(WEB_URL, { query: { sid: getRandomSid() } });
  return newWindow;
};

const createMainWindow = async () => {
  mainWindow = new BrowserWindow({});
  const WEB_URL = join(__dirname, "../build/index.html");
  mainWindow.loadFile(WEB_URL, { query: { sid: getRandomSid() } });
  // 会话未读消息消息数量托盘提醒
  ipcMain.on("conversation-anager-unread-count", (event, num) => {
    // const isFlag = num > 0 && isWin ? true : false;
    updateTray(num, false); // 不需要闪烁，闪烁很消耗性能
  });
  createMenu();
  electronNotificationManager.setMainWindow(mainWindow);
};

app.on("ready", () => {
  createMainWindow();
  if (isWin) {
    app.setAppUserModelId("唐僧叨叨");
  }
  screenshots = new Screenshots({
    singleWindow: true,
  });
  updateTray();
});
''',
        "apps/web/src-election/main/utils/search.ts": "export function getRandomSid() { return 'abc123'; }\n",
        "apps/web/src-election/preload/index.ts": '''import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld("__POWERED_ELECTRON__", true);
contextBridge.exposeInMainWorld("electronNotification", {
  show: (options: any) => ipcRenderer.invoke('show-native-notification', options),
  onClicked: (callback: (data: any) => void) => {
    console.log("onClicked");
    ipcRenderer.on('notification-clicked', (event, data) => callback(data));
  },
  onActionClicked: (callback: (data: any) => void) => {
    ipcRenderer.on('notification-action-clicked', (event, data) => callback(data));
  },
});
''',
        "packages/tsdaodaobase/src/App.tsx": '''export default class WKApp {
  appName: string = "唐僧叨叨";
  appVersion: string = "1.0.0";
  themeColor: string = "#E46342";
  startup() {
    WKApp.loginInfo.load(); // 加载登录信息
  }
  logout() {
    WKApp.loginInfo.logout();
    window.location.reload();
  }
}
''',
        "packages/tsdaodaobase/src/App.css": (
            ":root { --wk-color-theme: #E46342; --semi-color-primary: #E46342; color: rgb(228, 99, 66,0.5); }\n"
        ),
        "packages/tsdaodaobase/src/Messages/Base/index.css": ".b { background-color: var(--wk-color-theme); }\n",
        "packages/tsdaodaobase/src/Messages/Text/index.css": ".wk-message-text-send {\n    color: white;\n}\n",
        "packages/tsdaodaologin/src/login.tsx": "export const S = () => <div>更愉快的与朋友交流</div>;\n",
        "packages/tsdaodaobase/src/module.tsx": '''import { notificationUtil } from "./Utils/NotificationUtil";
export default class BaseModule {
  init(): void {
    this.registerChatToolbars(); // 注册聊天工具栏
    if (true) {
      if (true) {
        this.tipsAudio();
      }
    }
  }
  tipsAudio() {}
  registerChatToolbars() {
    WKApp.endpoints.registerChatToolbar("chattoolbar.emoji", (ctx) => {
      return null;
    });
  }
}
''',
    }

    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8", newline="\n")
    (root / "apps/web/resources/icons").mkdir(parents=True, exist_ok=True)
    (root / "apps/web/resources/tray").mkdir(parents=True, exist_ok=True)


def _run_patch(src_dir: Path, win7: bool = False) -> None:
    """在隔离环境中导入并运行 patch_web_desktop.py（缺少 resvg_py 时优雅使用纯 Pillow 渲染桩）"""
    if str(CLIENTS_DIR) not in sys.path:
        sys.path.insert(0, str(CLIENTS_DIR))

    os.environ["ENPU_SRC_DIR"] = str(src_dir)
    os.environ["ENPU_ASSETS_DIR"] = str(BRAND_DIR)
    os.environ["ENPU_API_URL"] = "https://api.im.enpu.test"
    os.environ["ENPU_WIN7_COMPAT"] = "1" if win7 else "0"

    if importlib.util.find_spec("resvg_py") is None:
        from PIL import Image

        stub_svg = types.ModuleType("svg_utils")

        def _fake_render(svg_path: Path, size: int = 1024) -> Image.Image:
            assert svg_path.is_file(), f"SVG 不存在: {svg_path}"
            return Image.new("RGBA", (size, size), (74, 144, 226, 255))

        stub_svg.render_svg_rgba = _fake_render  # type: ignore[attr-defined]
        sys.modules["svg_utils"] = stub_svg

    spec = importlib.util.spec_from_file_location("enpu_patch_web_desktop", CLIENTS_DIR / "patch_web_desktop.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    mod.patch_api_and_electron_config()
    mod.patch_enpu_rtc()
    mod.patch_win7_compat()
    mod.patch_enpu_oa()
    mod.patch_desktop_notification_flash()
    mod.patch_login_remember_and_autologin()
    mod.patch_html_strings_and_css()
    mod.patch_icons()


def test_desktop_flash_patch_idempotent_and_icons_generated(tmp_path: Path):
    from PIL import Image

    sandbox = tmp_path / "tsdd-web"
    _build_upstream_sandbox(sandbox)

    # 连续运行两次验证 100% 幂等无报错
    _run_patch(sandbox, win7=False)
    _run_patch(sandbox, win7=False)

    main_ts = (sandbox / "apps/web/src-election/main/index.ts").read_text(encoding="utf-8")
    logo_ts = (sandbox / "apps/web/src-election/main/logo.ts").read_text(encoding="utf-8")
    notif_ts = (sandbox / "apps/web/src-election/main/notification.ts").read_text(encoding="utf-8")
    mod_tsx = (sandbox / "packages/tsdaodaobase/src/module.tsx").read_text(encoding="utf-8")

    # 1. 上游关闭闪烁的写死调用已被彻底移除
    assert "updateTray(num, false); // 不需要闪烁" not in main_ts
    # 2. 核心闪烁、止闪、托盘唤醒、角标与 AppUserModelId 均已注入
    assert "function startAttentionFlash(" in main_ts
    assert "function stopAttentionFlash(" in main_ts
    assert "mainWindow.flashFrame(true)" in main_ts
    assert "mainWindow.flashFrame(false)" in main_ts
    assert 'mainWindow.on("focus"' in main_ts
    assert 'ipcMain.on("enpu-attention-notify"' in main_ts
    assert "mainWindow.setOverlayIcon(" in main_ts
    assert 'app.setAppUserModelId("com.enpu.im")' in main_ts
    # 3. logo.ts 导出未读托盘与任务栏角标图标
    assert "export function getUnreadMessageTrayIcon(): string" in logo_ts
    assert "export function getTaskbarBadgeIcon(): string" in logo_ts
    # 4. notification.ts 与 module.tsx 后台兜底联动
    assert 'ipcMain.emit("enpu-attention-notify"' in notif_ts
    assert 'send?.("enpu-attention-notify"' in mod_tsx
    # 5. EnpuRtc.tsx 含来电强闪烁与服务端能力探测；EnpuOaBridge.tsx 已移除阻挡菜单的 EnpuOaPersistentHost
    rtc_tsx = (sandbox / "packages/tsdaodaobase/src/EnpuRtc/index.tsx").read_text(encoding="utf-8")
    assert "probeGroupCapability" in rtc_tsx
    assert "livekit_configured" in rtc_tsx
    assert 'send?.("enpu-attention-notify", { kind: "call", urgent: true })' in rtc_tsx

    oa_tsx = (sandbox / "packages/tsdaodaobase/src/EnpuOa/index.tsx").read_text(encoding="utf-8")
    assert "EnpuOaPersistentHost" not in oa_tsx
    assert 'className="enpu-oa-iframe"' in oa_tsx
    assert "enpu-update-secondary-btn" in oa_tsx
    assert "if (!isElectron) return;" in oa_tsx
    assert "if (!manual && isElectron && !isForce) return;" in oa_tsx

    idx_css = (sandbox / "apps/web/src/index.css").read_text(encoding="utf-8")
    assert ".wk-login-content-form {\n  width: 320px;" in idx_css

    # 5b. 主窗口已移除随机 sid（重启保活会话），多窗口新建仍保留随机 sid；preload 通知监听去重
    assert "mainWindow.loadFile(WEB_URL);" in main_ts
    assert "mainWindow.loadFile(WEB_URL, { query: { sid: getRandomSid() } });" not in main_ts
    assert "newWindow.loadFile(WEB_URL, { query: { sid: getRandomSid() } });" in main_ts
    assert "isWin7Host" in main_ts
    preload_ts = (sandbox / "apps/web/src-election/preload/index.ts").read_text(encoding="utf-8")
    assert "ipcRenderer.removeAllListeners('notification-clicked')" in preload_ts

    # 5c. App.tsx 与 login.tsx 已具备记住密码、自动登录、回车提交与手动退出保护
    app_tsx = (sandbox / "packages/tsdaodaobase/src/App.tsx").read_text(encoding="utf-8")
    assert "enpu_runtime_alive" in app_tsx
    assert "enpu_manual_logout_once" in app_tsx
    login_tsx = (sandbox / "packages/tsdaodaologin/src/login.tsx").read_text(encoding="utf-8")
    assert "记住密码" in login_tsx and "自动登录" in login_tsx
    assert "encodeLocalCred" in login_tsx and "decodeLocalCred" in login_tsx
    assert 'e.key === "Enter"' in login_tsx

    # 6. 全套恩普托盘与未读红点角标图标已生成且尺寸/颜色准确
    expected_icons = {
        "apps/web/resources/logo.png": (256, 256),
        "apps/web/resources/tray/128x128.png": (128, 128),
        "apps/web/resources/tray/32x32.png": (32, 32),
        "apps/web/resources/tray/30x30.png": (30, 30),
        "apps/web/resources/tray/tray_unread.png": (128, 128),
        "apps/web/resources/tray/taskbar_badge.png": (32, 32),
        "apps/web/resources/tray/macTrayTemplate.png": (22, 22),
        "apps/web/resources/tray/macTrayTemplate@3x.png": (66, 66),
    }
    for rel, size in expected_icons.items():
        img_path = sandbox / rel
        assert img_path.is_file() and img_path.stat().st_size > 100, f"缺少图标: {rel}"
        with Image.open(img_path) as im:
            assert im.size == size, f"图标尺寸不符 {rel}: {im.size} != {size}"

    # 校验 tray_unread.png 右上角确实绘制了 #EF4444 红色未读圆点
    with Image.open(sandbox / "apps/web/resources/tray/tray_unread.png") as im:
        r, g, b, a = im.convert("RGBA").getpixel((99, 29))
        assert (r, g, b, a) == (239, 68, 68, 255), f"未读红点像素异常: {(r, g, b, a)}"


def test_patched_electron_main_passes_strict_tsc(tmp_path: Path):
    """使用真实 TypeScript strict 模式校验补丁后的 Electron 主进程源码零语法与类型错误"""
    sandbox = tmp_path / "tsdd-win7"
    _build_upstream_sandbox(sandbox)
    _run_patch(sandbox, win7=True)

    assert TSC_BIN.is_file(), f"未找到本地 TypeScript 编译器: {TSC_BIN}"

    # 为沙箱提供最小 Electron + Node 环境声明，专注校验补丁代码在 strict: true 下的类型与语法
    types_dts = sandbox / "apps/web/src-election/ambient-check.d.ts"
    types_dts.write_text(
        '''declare module "electron" {
  export const app: any;
  export const BrowserWindow: any;
  export const screen: any;
  export const globalShortcut: any;
  export const ipcMain: any;
  export const nativeImage: any;
  export const systemPreferences: any;
  export const Menu: any;
  export const Tray: any;
  export const session: any;
  export const Notification: any;
  export const contextBridge: any;
  export const ipcRenderer: any;
  export type BrowserWindow = any;
}
declare namespace Electron {
  export type MenuItemConstructorOptions = any;
  export type MenuItem = any;
}
declare module "fs" { const fs: any; export default fs; }
declare module "path" { const p: any; export const join: any; export default p; }
declare module "electron-screenshots" { const s: any; export default s; }
declare const process: any;
declare const require: any;
declare const __dirname: string;
declare const console: any;
declare class URL { constructor(input: string); hostname: string; }
declare function setTimeout(fn: (...args: any[]) => void, ms?: number): any;
declare function setInterval(fn: (...args: any[]) => void, ms?: number): any;
declare function clearInterval(id: any): void;
''',
        encoding="utf-8",
        newline="\n",
    )

    tsconfig = sandbox / "apps/web/src-election/tsconfig.check.json"
    tsconfig.write_text(
        json.dumps(
            {
                "compilerOptions": {
                    "target": "ES2020",
                    "module": "commonjs",
                    "lib": ["ES2020"],
                    "strict": True,
                    "esModuleInterop": True,
                    "skipLibCheck": True,
                    "noEmit": True,
                    "types": [],
                },
                "include": ["ambient-check.d.ts", "main/**/*.ts", "preload/**/*.ts"],
            }
        ),
        encoding="utf-8",
        newline="\n",
    )

    res = subprocess.run(
        [str(TSC_BIN), "-p", str(tsconfig)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert res.returncode == 0, f"TypeScript strict 校验失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        test_desktop_flash_patch_idempotent_and_icons_generated(p / "t1")
        print("[PASS] test_desktop_flash_patch_idempotent_and_icons_generated")
        test_patched_electron_main_passes_strict_tsc(p / "t2")
        print("[PASS] test_patched_electron_main_passes_strict_tsc")
