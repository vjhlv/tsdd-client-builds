#!/usr/bin/env python3
"""恩普内部通信（方案B · 雾光淡蓝）iOS 客户端定制与 Xcode 16/26 兼容补丁脚本（参数化支持任意 API URL）"""
import base64
import json
import os
import re
import ssl
import sys
from pathlib import Path
from urllib.parse import urlparse
from PIL import Image
from svg_utils import render_svg_rgba

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
SRC = Path(os.environ.get("ENPU_SRC_DIR", "src"))
ASSETS = Path(os.environ.get("ENPU_ASSETS_DIR", "builder/brand"))
RAW_API = os.environ.get("ENPU_API_URL", "").strip().rstrip("/")
if not RAW_API:
    raise SystemExit("错误：请通过环境变量 ENPU_API_URL 指定服务端 API 地址（如 https://api.im.enpu.com）")

parsed = urlparse(RAW_API if "://" in RAW_API else f"https://{RAW_API}")
SERVER_HOST = parsed.netloc
HTTPS_ON = "true" if parsed.scheme.lower() == "https" else "false"
assert SERVER_HOST, f"无法解析 ENPU_API_URL 主机名: {RAW_API}"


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


def patch_xcode_compat():
    in6_count = 0
    for root in [SRC / "Pods", SRC / "Modules"]:
        if not root.exists():
            continue
        for ext in ("*.h", "*.m", "*.c", "*.mm"):
            for f in root.rglob(ext):
                c = f.read_text(encoding="utf-8", errors="ignore")
                if "netinet6/in6.h" in c:
                    c2 = c.replace("#import <netinet6/in6.h>", "#import <netinet/in.h>")
                    c2 = c2.replace("#include <netinet6/in6.h>", "#include <netinet/in.h>")
                    if c2 != c:
                        f.write_text(c2, encoding="utf-8")
                        in6_count += 1
                        print(f"[iOS] 已修复私有头文件引用: {f}")

    dep_re = re.compile(r"IPHONEOS_DEPLOYMENT_TARGET\s*=\s*(?:8|9|10|11|12)\.[0-9]+(;?)")
    dep_count = 0
    for pattern in ["Pods/**/*.pbxproj", "Pods/**/*.xcconfig", "TangSengDaoDaoiOS.xcodeproj/**/*.pbxproj"]:
        for f in SRC.glob(pattern):
            c = f.read_text(encoding="utf-8", errors="ignore")
            c2, n = dep_re.subn(r"IPHONEOS_DEPLOYMENT_TARGET = 13.0\1", c)
            if n > 0:
                f.write_text(c2, encoding="utf-8", newline="\n")
                dep_count += n

    tc_count = 0
    for pattern in ["Pods/**/*.sh", "Pods/**/*.xcconfig"]:
        for f in SRC.glob(pattern):
            c = f.read_text(encoding="utf-8", errors="ignore")
            if "DT_TOOLCHAIN_DIR" in c:
                f.write_text(c.replace("DT_TOOLCHAIN_DIR", "TOOLCHAIN_DIR"), encoding="utf-8")
                tc_count += 1

    print(f"[iOS] Xcode 兼容补丁完成: in6={in6_count}, dep_targets={dep_count}, toolchain={tc_count}")


def patch_api_and_branding():
    app_delegate = SRC / "TangSengDaoDao/AppDelegate.m"
    txt = app_delegate.read_text(encoding="utf-8")
    old_def = '#define SERVER_IP @"api.botgate.cn"'
    new_def = f'#define SERVER_IP @"{SERVER_HOST}"'
    assert old_def in txt, "未找到 AppDelegate.m 中的 SERVER_IP 宏"
    txt = txt.replace(old_def, new_def, 1)
    txt = re.sub(r"#define\s+HTTPS_ON\s+(?:true|false|YES|NO)", f"#define HTTPS_ON {HTTPS_ON}", txt, count=1)
    app_delegate.write_text(txt, encoding="utf-8")

    plist = SRC / "TangSengDaoDao/Info.plist"
    ptxt = plist.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "唐僧叨叨" in ptxt, "Info.plist 中未找到唐僧叨叨"
    ptxt = ptxt.replace("唐僧叨叨", "恩普内部通信")

    cam_desc = "“恩普内部通信”需要您的同意，才能访问相机，用于拍照聊天、扫一扫及视频通话"
    mic_desc = "“恩普内部通信”需要您的同意，才能访问麦克风，用于语音消息、语音通话及视频通话"
    ptxt, cam_n = re.subn(
        r"(<key>NSCameraUsageDescription</key>\s*<string>)[^<]*(</string>)",
        rf"\g<1>{cam_desc}\g<2>",
        ptxt,
        count=1,
    )
    ptxt, mic_n = re.subn(
        r"(<key>NSMicrophoneUsageDescription</key>\s*<string>)[^<]*(</string>)",
        rf"\g<1>{mic_desc}\g<2>",
        ptxt,
        count=1,
    )
    ptxt, _ = re.subn(
        r"(<key>NSMicrophoneUsageDescriptionApp</key>\s*<string>)[^<]*(</string>)",
        rf"\g<1>{mic_desc}\g<2>",
        ptxt,
        count=1,
    )
    assert cam_n == 1 and mic_n == 1, f"Info.plist 相机/麦克风权限描述更新失败: cam={cam_n}, mic={mic_n}"
    ptxt, _ = re.subn(
        r"(<key>CFBundleShortVersionString</key>\s*<string>)[^<]*(</string>)",
        rf"\g<1>{RELEASE_VERSION}\g<2>",
        ptxt,
        count=1,
    )
    ptxt, _ = re.subn(
        r"(<key>CFBundleVersion</key>\s*<string>)[^<]*(</string>)",
        rf"\g<1>{RELEASE_VERSION_CODE}\g<2>",
        ptxt,
        count=1,
    )
    plist.write_text(ptxt, encoding="utf-8", newline="\n")

    cfg = SRC / "Modules/WuKongBase/WuKongBase/Classes/WKAppConfig.m"
    c = cfg.read_text(encoding="utf-8").replace("\r\n", "\n")

    assert 'self.appName = @"唐僧叨叨";' in c, "WKAppConfig.m 未找到 appName"
    assert 'self.shortName = @"WuKong ID";' in c, "WKAppConfig.m 未找到 shortName"
    c = c.replace('self.appName = @"唐僧叨叨";', 'self.appName = @"恩普内部通信";', 1)
    c = c.replace('self.shortName = @"WuKong ID";', 'self.shortName = @"恩普账号";', 1)

    old_theme = "self.themeColor = [UIColor colorWithRed:228.0f/255.0f green:99.0f/255.0f blue:66.0f/255.0f alpha:1.0];"
    assert old_theme in c, "WKAppConfig.m 未找到原始 themeColor"
    new_theme = (
        "if (@available(iOS 13.0, *)) {\n"
        "            self.themeColor = [UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {\n"
        "                if ([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || self.style == WKSystemStyleDark) {\n"
        "                    return [UIColor colorWithRed:91.0f/255.0f green:159.0f/255.0f blue:240.0f/255.0f alpha:1.0f];\n"
        "                }\n"
        "                return [UIColor colorWithRed:74.0f/255.0f green:144.0f/255.0f blue:226.0f/255.0f alpha:1.0f];\n"
        "            }];\n"
        "        } else {\n"
        "            self.themeColor = [UIColor colorWithRed:74.0f/255.0f green:144.0f/255.0f blue:226.0f/255.0f alpha:1.0f];\n"
        "        }"
    )
    c = c.replace(old_theme, new_theme, 1)

    c = c.replace(
        "self.backgroundColor = [self navBackgroudColorWithAlpha:1.0f];",
        "self.backgroundColor = [UIColor colorWithRed:239.0f/255.0f green:243.0f/255.0f blue:248.0f/255.0f alpha:1.0f];",
        1,
    )

    old_tip = "self.messageTipColor = [UIColor colorWithRed:255.0f/255.0f green:255.0f/255.0f blue:255.0f/255.0f alpha:0.5f];"
    if old_tip in c:
        new_tip = (
            "if (@available(iOS 13.0, *)) {\n"
            "            self.messageTipColor = [UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {\n"
            "                if ([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || self.style == WKSystemStyleDark) {\n"
            "                    return [UIColor colorWithRed:238.0f/255.0f green:245.0f/255.0f blue:253.0f/255.0f alpha:0.65f];\n"
            "                }\n"
            "                return [UIColor colorWithRed:23.0f/255.0f green:42.0f/255.0f blue:62.0f/255.0f alpha:0.58f];\n"
            "            }];\n"
            "        } else {\n"
            "            self.messageTipColor = [UIColor colorWithRed:23.0f/255.0f green:42.0f/255.0f blue:62.0f/255.0f alpha:0.58f];\n"
            "        }"
        )
        c = c.replace(old_tip, new_tip, 1)

    c = re.sub(
        r"-\s*\(UIColor\s*\*\)\s*lineColor\s*\{[\s\S]*?\n\}",
        """- (UIColor *)lineColor {
    if (@available(iOS 13.0, *)) {
        return [UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {
            if([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || self.style == WKSystemStyleDark) {
                return [UIColor colorWithRed:37.0f/255.0f green:50.0f/255.0f blue:68.0f/255.0f alpha:1.0f];
            }
            return [UIColor colorWithRed:220.0f/255.0f green:230.0f/255.0f blue:240.0f/255.0f alpha:1.0f];
        }];
    } else {
        return [UIColor colorWithRed:220.0f/255.0f green:230.0f/255.0f blue:240.0f/255.0f alpha:1.0f];
    }
}""",
        c,
        count=1,
    )

    c = re.sub(
        r"-\s*\(UIColor\s*\*\)\s*navBackgroudColor\s*\{[\s\S]*?\n\}",
        """- (UIColor *)navBackgroudColor {
    if (@available(iOS 13.0, *)) {
        return [UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {
            if([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || self.style == WKSystemStyleDark) {
                return [UIColor colorWithRed:23.0f/255.0f green:32.0f/255.0f blue:46.0f/255.0f alpha:1.0f];
            }
            return self->_navBackgroudColor;
        }];
    } else {
        return _navBackgroudColor;
    }
}""",
        c,
        count=1,
    )

    c = re.sub(
        r"-\s*\(UIColor\s*\*\)\s*navBackgroudColorWithAlpha:\(CGFloat\)\s*alpha\s*\{[\s\S]*?\n\}",
        """- (UIColor *)navBackgroudColorWithAlpha:(CGFloat) alpha {
    return [UIColor colorWithRed:246.0f/255.0f green:249.0f/255.0f blue:252.0f/255.0f alpha:alpha];
}""",
        c,
        count=1,
    )

    c = re.sub(
        r"-\s*\(UIColor\s*\*\)\s*backgroundColor\s*\{[\s\S]*?\n\}",
        """- (UIColor *)backgroundColor {
    if (@available(iOS 13.0, *)) {
        return [UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {
            if([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || self.style == WKSystemStyleDark) {
                return [UIColor colorWithRed:17.0f/255.0f green:24.0f/255.0f blue:36.0f/255.0f alpha:1.0f];
            }
            return self->_backgroundColor;
        }];
    } else {
        return _backgroundColor;
    }
}""",
        c,
        count=1,
    )

    c = re.sub(
        r"-\s*\(UIColor\s*\*\)\s*cellBackgroundColor\s*\{[\s\S]*?\n\}",
        """- (UIColor *)cellBackgroundColor {
    if (@available(iOS 13.0, *)) {
        return [UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {
            if([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || self.style == WKSystemStyleDark) {
                return [UIColor colorWithRed:30.0f/255.0f green:39.0f/255.0f blue:54.0f/255.0f alpha:1.0f];
            }
            return [UIColor whiteColor];
        }];
    } else {
        return [UIColor whiteColor];
    }
}""",
        c,
        count=1,
    )

    c = re.sub(
        r"-\s*\(UIColor\s*\*\)\s*messageSendTextColor\s*\{[\s\S]*?\n\}",
        """- (UIColor *)messageSendTextColor {
    if (@available(iOS 13.0, *)) {
        return [UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {
            if([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || self.style == WKSystemStyleDark) {
                return [UIColor colorWithRed:238.0f/255.0f green:245.0f/255.0f blue:253.0f/255.0f alpha:1.0f];
            }
            return [UIColor colorWithRed:23.0f/255.0f green:42.0f/255.0f blue:62.0f/255.0f alpha:1.0f];
        }];
    } else {
        return [UIColor colorWithRed:23.0f/255.0f green:42.0f/255.0f blue:62.0f/255.0f alpha:1.0f];
    }
}""",
        c,
        count=1,
    )

    c = re.sub(
        r"-\s*\(UIColor\s*\*\)\s*messageRecvTextColor\s*\{[\s\S]*?\n\}",
        """- (UIColor *)messageRecvTextColor {
    if (@available(iOS 13.0, *)) {
        return [UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {
            if([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || self.style == WKSystemStyleDark) {
                return [UIColor colorWithRed:229.0f/255.0f green:231.0f/255.0f blue:235.0f/255.0f alpha:1.0f];
            }
            return [UIColor colorWithRed:31.0f/255.0f green:41.0f/255.0f blue:55.0f/255.0f alpha:1.0f];
        }];
    } else {
        return [UIColor colorWithRed:31.0f/255.0f green:41.0f/255.0f blue:55.0f/255.0f alpha:1.0f];
    }
}""",
        c,
        count=1,
    )

    cfg.write_text(c, encoding="utf-8")

    msg_cell = SRC / "Modules/WuKongBase/WuKongBase/Classes/Sections/Messages/WKMessageCell.m"
    mc = msg_cell.read_text(encoding="utf-8").replace("\r\n", "\n")
    old_bubble = "self.bubbleBackgroundView.tintColor = WKApp.shared.config.themeColor;"
    assert old_bubble in mc, "WKMessageCell.m 未找到我方气泡 tintColor 设置"
    new_bubble = (
        "if (@available(iOS 13.0, *)) {\n"
        "            self.bubbleBackgroundView.tintColor = [UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {\n"
        "                if ([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || WKApp.shared.config.style == WKSystemStyleDark) {\n"
        "                    return [UIColor colorWithRed:35.0f/255.0f green:74.0f/255.0f blue:122.0f/255.0f alpha:1.0f];\n"
        "                }\n"
        "                return [UIColor colorWithRed:220.0f/255.0f green:235.0f/255.0f blue:251.0f/255.0f alpha:1.0f];\n"
        "            }];\n"
        "        } else {\n"
        "            self.bubbleBackgroundView.tintColor = [UIColor colorWithRed:220.0f/255.0f green:235.0f/255.0f blue:251.0f/255.0f alpha:1.0f];\n"
        "        }"
    )
    msg_cell.write_text(mc.replace(old_bubble, new_bubble, 1), encoding="utf-8")

    str_updates = 0
    for mod in ["WuKongBase", "WuKongLogin", "WuKongContacts"]:
        mroot = SRC / "Modules" / mod
        if not mroot.exists():
            continue
        for f in list(mroot.rglob("*.strings")) + list(mroot.rglob("*.m")):
            raw_txt = f.read_text(encoding="utf-8", errors="ignore")
            new_txt = (
                raw_txt.replace("唐僧叨叨", "恩普内部通信")
                       .replace("WuKong ID", "恩普账号")
                       .replace("悟空ID", "恩普账号")
                       .replace("叨叨号", "恩普账号")
            )
            if new_txt != raw_txt:
                f.write_text(new_txt, encoding="utf-8")
                str_updates += 1

    print(f"[iOS] 服务端 ({SERVER_HOST}, HTTPS={HTTPS_ON})、文案与配色替换完成 (模块更新 {str_updates} 处)")


def patch_icons_and_launch():
    fullbleed_rgb = render_svg_rgba(ASSETS / "enpu-logo-fullbleed.svg", 1024).convert("RGB")
    rounded_rgba = render_svg_rgba(ASSETS / "enpu-logo-rounded.svg", 1024).convert("RGBA")

    appicon_dir = SRC / "TangSengDaoDao/Assets.xcassets/AppIcon.appiconset"
    for png in appicon_dir.glob("*.png"):
        with Image.open(png) as im:
            w, h = im.size
        fullbleed_rgb.resize((w, h), Image.LANCZOS).save(png, format="PNG")
        print(f"[iOS] 已替换 AppIcon: {png.name} ({w}x{h})")

    launch_png = SRC / "TangSengDaoDao/Assets.xcassets/launch.imageset/launch@3x.png"
    if launch_png.exists():
        canvas = Image.new("RGB", (1125, 2436), (239, 243, 248))
        logo = rounded_rgba.resize((280, 280), Image.LANCZOS)
        canvas.paste(logo, ((1125 - 280) // 2, int(2436 * 0.36)), logo)
        canvas.save(launch_png, format="PNG")
        print("[iOS] 已替换启动页 launch@3x.png (1125x2436)")

    lanch_logo = SRC / "TangSengDaoDao/Assets.xcassets/lanch_logo.imageset/lanch_logo@3x.png"
    if lanch_logo.exists():
        with Image.open(lanch_logo) as im:
            w, h = im.size
        side = max(w, h, 240)
        rounded_rgba.resize((side, side), Image.LANCZOS).save(lanch_logo, format="PNG")

    lanch_font = SRC / "TangSengDaoDao/Assets.xcassets/lanch_font.imageset/lanch_font@3x.png"
    if lanch_font.exists():
        Image.new("RGBA", (16, 16), (0, 0, 0, 0)).save(lanch_font, format="PNG")


def patch_webrtc_integration():
    rtc_dir = Path(__file__).resolve().parent / "ios_rtc"
    dst_dir = SRC / "TangSengDaoDao"
    for fname in ("EnpuRtcManager.h", "EnpuRtcManager.m"):
        src_file = rtc_dir / fname
        assert src_file.exists(), f"未找到 iOS WebRTC 源文件: {src_file}"
        content = src_file.read_text(encoding="utf-8").replace("\r\n", "\n")
        (dst_dir / fname).write_text(content, encoding="utf-8", newline="\n")

    # Unity Build 接入 AppDelegate.m（避免修改 .pbxproj UUID）
    app_delegate = dst_dir / "AppDelegate.m"
    txt = app_delegate.read_text(encoding="utf-8").replace("\r\n", "\n")
    if '#import "EnpuRtcManager.h"' not in txt:
        anchor_import = '#import "AppDelegate.h"'
        assert anchor_import in txt, 'AppDelegate.m 中未找到 #import "AppDelegate.h"'
        txt = txt.replace(anchor_import, f'{anchor_import}\n#import "EnpuRtcManager.h"', 1)

    if "[[EnpuRtcManager shared] start];" not in txt:
        launch_re = re.compile(
            r"(-\s*\(BOOL\)\s*application:\(UIApplication\s*\*\)\s*application\s+didFinishLaunchingWithOptions:[\s\S]*?)(\n\s*return\s+YES\s*;)"
        )
        txt, n_launch = launch_re.subn(r"\1\n    [[EnpuRtcManager shared] start];\2", txt, count=1)
        assert n_launch == 1, "AppDelegate.m 中未找到 didFinishLaunchingWithOptions 的 return YES;"

    if '#import "EnpuRtcManager.m"' not in txt:
        txt = txt.rstrip() + '\n\n#import "EnpuRtcManager.m"\n'

    assert '#import "EnpuRtcManager.h"' in txt, "AppDelegate.m 缺少 EnpuRtcManager.h 引入"
    assert "[[EnpuRtcManager shared] start];" in txt, "AppDelegate.m 缺少 EnpuRtcManager 启动调用"
    assert '#import "EnpuRtcManager.m"' in txt, "AppDelegate.m 缺少 Unity Build #import EnpuRtcManager.m"
    app_delegate.write_text(txt, encoding="utf-8", newline="\n")

    # 仅为主 App Target 的 CocoaPods xcconfig 注入 WebRTC 检索路径与链接参数
    # （避免在 xcodebuild CLI 全局传入 OTHER_LDFLAGS 时因 Pods.xcodeproj 的 SRCROOT=src/Pods 导致 Pod 动态库链接失败）
    xcconfig_dir = SRC / "Pods/Target Support Files/Pods-TangSengDaoDaoiOSBase-TangSengDaoDaoiOS"
    xcconfig_patched = 0
    for cfg_name in (
        "Pods-TangSengDaoDaoiOSBase-TangSengDaoDaoiOS.release.xcconfig",
        "Pods-TangSengDaoDaoiOSBase-TangSengDaoDaoiOS.debug.xcconfig",
    ):
        cfg_path = xcconfig_dir / cfg_name
        if not cfg_path.exists():
            continue
        c = cfg_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        if '"${SRCROOT}/Vendor"' not in c:
            c, n1 = re.subn(
                r"^(FRAMEWORK_SEARCH_PATHS\s*=.*)$",
                r'\1 "${SRCROOT}/Vendor"',
                c,
                count=1,
                flags=re.MULTILINE,
            )
            assert n1 == 1, f"{cfg_name} 未找到 FRAMEWORK_SEARCH_PATHS"
        if '"${SRCROOT}/Vendor/WebRTC.framework/Headers"' not in c:
            c, n2 = re.subn(
                r"^(HEADER_SEARCH_PATHS\s*=.*)$",
                r'\1 "${SRCROOT}/Vendor/WebRTC.framework/Headers"',
                c,
                count=1,
                flags=re.MULTILINE,
            )
            assert n2 == 1, f"{cfg_name} 未找到 HEADER_SEARCH_PATHS"
        if '-framework "WebRTC"' not in c:
            c, n3 = re.subn(
                r"^(OTHER_LDFLAGS\s*=.*)$",
                r'\1 "-F${SRCROOT}/Vendor" -framework "WebRTC" -framework "AudioToolbox" -Wl,-rpath,@executable_path/Frameworks',
                c,
                count=1,
                flags=re.MULTILINE,
            )
            assert n3 == 1, f"{cfg_name} 未找到 OTHER_LDFLAGS"
        cfg_path.write_text(c, encoding="utf-8", newline="\n")
        xcconfig_patched += 1

    assert xcconfig_patched >= 1, f"未找到主 App Target 的 CocoaPods xcconfig 目录: {xcconfig_dir}"
    print(f"[iOS] WebRTC 原生音视频通话与 xcconfig ({xcconfig_patched} 份) 集成完成")


def patch_oa_integration():
    oa_dir = Path(__file__).resolve().parent / "ios_oa"
    dst_dir = SRC / "TangSengDaoDao"
    for fname in ("EnpuOaManager.h", "EnpuOaManager.m"):
        src_file = oa_dir / fname
        assert src_file.exists(), f"未找到 iOS OA 源文件: {src_file}"
        content = src_file.read_text(encoding="utf-8").replace("\r\n", "\n")
        (dst_dir / fname).write_text(content, encoding="utf-8", newline="\n")

    # Unity Build 挂载到 AppDelegate.m（无需变动 .pbxproj 文件引用 UUID）
    app_delegate = dst_dir / "AppDelegate.m"
    txt = app_delegate.read_text(encoding="utf-8").replace("\r\n", "\n")
    if '#import "EnpuOaManager.h"' not in txt:
        anchor_import = '#import "AppDelegate.h"'
        assert anchor_import in txt, 'AppDelegate.m 中未找到 #import "AppDelegate.h"'
        txt = txt.replace(anchor_import, f'{anchor_import}\n#import "EnpuOaManager.h"', 1)

    if "[[EnpuOaManager shared] start];" not in txt:
        launch_re = re.compile(
            r"(-\s*\(BOOL\)\s*application:\(UIApplication\s*\*\)\s*application\s+didFinishLaunchingWithOptions:[\s\S]*?)(\n\s*return\s+YES\s*;)"
        )
        txt, n_launch = launch_re.subn(r"\1\n    [[EnpuOaManager shared] start];\2", txt, count=1)
        assert n_launch == 1, "AppDelegate.m 中未找到 didFinishLaunchingWithOptions 的 return YES;"

    if '#import "EnpuOaManager.m"' not in txt:
        txt = txt.rstrip() + '\n\n#import "EnpuOaManager.m"\n'

    assert '#import "EnpuOaManager.h"' in txt, "AppDelegate.m 缺少 EnpuOaManager.h 引入"
    assert "[[EnpuOaManager shared] start];" in txt, "AppDelegate.m 缺少 EnpuOaManager 启动调用"
    assert '#import "EnpuOaManager.m"' in txt, "AppDelegate.m 缺少 Unity Build #import EnpuOaManager.m"
    app_delegate.write_text(txt, encoding="utf-8", newline="\n")

    # 确保主 App Target 的 CocoaPods xcconfig 显式链接系统 WebKit.framework
    xcconfig_dir = SRC / "Pods/Target Support Files/Pods-TangSengDaoDaoiOSBase-TangSengDaoDaoiOS"
    xcconfig_patched = 0
    for cfg_name in (
        "Pods-TangSengDaoDaoiOSBase-TangSengDaoDaoiOS.release.xcconfig",
        "Pods-TangSengDaoDaoiOSBase-TangSengDaoDaoiOS.debug.xcconfig",
    ):
        cfg_path = xcconfig_dir / cfg_name
        if not cfg_path.exists():
            continue
        c = cfg_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        if '-framework "WebKit"' not in c:
            c, n_wk = re.subn(
                r"^(OTHER_LDFLAGS\s*=.*)$",
                r'\1 -framework "WebKit"',
                c,
                count=1,
                flags=re.MULTILINE,
            )
            assert n_wk == 1, f"{cfg_name} 未找到 OTHER_LDFLAGS"
            cfg_path.write_text(c, encoding="utf-8", newline="\n")
        xcconfig_patched += 1

    assert xcconfig_patched >= 1, f"未找到主 App Target 的 CocoaPods xcconfig 目录: {xcconfig_dir}"
    print(f"[iOS] WKWebView 免登审批工作台/组织架构与 WebKit.framework ({xcconfig_patched} 份) 集成完成")


def _load_internal_ca_der_b64() -> str:
    ca_file = ASSETS / "enpu-internal-ca.crt"
    if not ca_file.is_file():
        return ""
    pem_text = ca_file.read_text(encoding="utf-8")
    der_bytes = ssl.PEM_cert_to_DER_cert(pem_text)
    return base64.b64encode(der_bytes).decode("ascii")


def patch_internal_ca_trust():
    """若 ASSETS/enpu-internal-ca.crt 存在，将 DER Base64 锚点注入 iOS 端针对 SERVER_IP 的证书链校验"""
    der_b64 = _load_internal_ca_der_b64()
    if not der_b64:
        print("[iOS] 未检测到 enpu-internal-ca.crt，跳过内网根证书锚点注入")
        return

    trusted_host = (parsed.hostname or "").strip().lower()
    dst_dir = SRC / "TangSengDaoDao"
    for fname in ("EnpuOaManager.m", "EnpuRtcManager.m"):
        fpath = dst_dir / fname
        if not fpath.is_file():
            continue
        txt = fpath.read_text(encoding="utf-8").replace("\r\n", "\n")
        txt = re.sub(
            r'#define\s+ENPU_INTERNAL_CA_DER_B64\s+@"[^"]*"',
            f'#define ENPU_INTERNAL_CA_DER_B64 @"{der_b64}"',
            txt,
            count=1,
        )
        txt = re.sub(
            r'#define\s+ENPU_TRUSTED_SERVER_HOST\s+@"[^"]*"',
            f'#define ENPU_TRUSTED_SERVER_HOST @"{trusted_host}"',
            txt,
            count=1,
        )
        fpath.write_text(txt, encoding="utf-8", newline="\n")
    print(f"[iOS] 已注入内网 CA DER 锚点 (host={trusted_host}, b64_len={len(der_b64)})")


if __name__ == "__main__":
    patch_xcode_compat()
    patch_api_and_branding()
    patch_webrtc_integration()
    patch_oa_integration()
    patch_internal_ca_trust()
    patch_icons_and_launch()
    print("[iOS] 方案B + WebRTC 1v1 音视频通话 + 企业审批与组织架构全部定制补丁应用成功！")
