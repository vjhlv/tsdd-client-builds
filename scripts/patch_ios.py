#!/usr/bin/env python3
"""恩普内部通信（方案B · 雾光淡蓝）iOS 客户端定制与 Xcode 26.6 兼容补丁脚本"""
import re
from pathlib import Path
from PIL import Image
from svg_utils import render_svg_rgba

SRC = Path("src")
ASSETS = Path("builder/assets")
SERVER_HOST = "api.154-36-185-215.sslip.io"


def objc_dynamic_color(light_rgb, dark_rgb, light_alpha=1.0, dark_alpha=1.0):
    lr, lg, lb = light_rgb
    dr, dg, db = dark_rgb
    return (
        f"(@available(iOS 13.0, *) ? "
        f"[UIColor colorWithDynamicProvider:^UIColor * _Nonnull(UITraitCollection * _Nonnull traitCollection) {{ "
        f"if ([traitCollection userInterfaceStyle] == UIUserInterfaceStyleDark || WKApp.shared.config.style == WKSystemStyleDark) {{ "
        f"return [UIColor colorWithRed:{dr:.1f}f/255.0f green:{dg:.1f}f/255.0f blue:{db:.1f}f/255.0f alpha:{dark_alpha:.2f}f]; "
        f"}} return [UIColor colorWithRed:{lr:.1f}f/255.0f green:{lg:.1f}f/255.0f blue:{lb:.1f}f/255.0f alpha:{light_alpha:.2f}f]; }}] : "
        f"[UIColor colorWithRed:{lr:.1f}f/255.0f green:{lg:.1f}f/255.0f blue:{lb:.1f}f/255.0f alpha:{light_alpha:.2f}f])"
    )


def patch_xcode_compat():
    # 1. 修复 Xcode 26.6 模块扫描器报错: Use of private header from outside its module: 'netinet6/in6.h'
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

    # 2. 升级过低部署目标 8.x~11.x -> 12.0
    dep_re = re.compile(r"IPHONEOS_DEPLOYMENT_TARGET\s*=\s*(?:8|9|10|11)\.[0-9]+;")
    dep_count = 0
    for pattern in ["Pods/**/*.pbxproj", "Pods/**/*.xcconfig", "TangSengDaoDaoiOS.xcodeproj/**/*.pbxproj"]:
        for f in SRC.glob(pattern):
            c = f.read_text(encoding="utf-8", errors="ignore")
            c2, n = dep_re.subn("IPHONEOS_DEPLOYMENT_TARGET = 12.0;", c)
            if n > 0:
                f.write_text(c2, encoding="utf-8")
                dep_count += n

    # 3. 修复 CocoaPods DT_TOOLCHAIN_DIR
    tc_count = 0
    for pattern in ["Pods/**/*.sh", "Pods/**/*.xcconfig"]:
        for f in SRC.glob(pattern):
            c = f.read_text(encoding="utf-8", errors="ignore")
            if "DT_TOOLCHAIN_DIR" in c:
                f.write_text(c.replace("DT_TOOLCHAIN_DIR", "TOOLCHAIN_DIR"), encoding="utf-8")
                tc_count += 1

    print(f"[iOS] Xcode 兼容补丁完成: in6={in6_count}, dep_targets={dep_count}, toolchain={tc_count}")


def patch_api_and_branding():
    # 1. AppDelegate.m SERVER_IP
    app_delegate = SRC / "TangSengDaoDao/AppDelegate.m"
    txt = app_delegate.read_text(encoding="utf-8")
    old_def = '#define SERVER_IP @"api.botgate.cn"'
    new_def = f'#define SERVER_IP @"{SERVER_HOST}"'
    assert old_def in txt, "未找到 AppDelegate.m 中的 SERVER_IP 宏"
    txt = txt.replace(old_def, new_def, 1)
    assert "#define HTTPS_ON true" in txt, "AppDelegate.m 中 HTTPS_ON 未开启"
    app_delegate.write_text(txt, encoding="utf-8")

    # 2. Info.plist 替换名称与所有权限弹窗文案
    plist = SRC / "TangSengDaoDao/Info.plist"
    ptxt = plist.read_text(encoding="utf-8")
    assert "唐僧叨叨" in ptxt, "Info.plist 中未找到唐僧叨叨"
    plist.write_text(ptxt.replace("唐僧叨叨", "恩普内部通信"), encoding="utf-8")

    # 3. WKAppConfig.m 名称与全套雾光淡蓝色系（浅色 + 深色）
    cfg = SRC / "Modules/WuKongBase/WuKongBase/Classes/WKAppConfig.m"
    c = cfg.read_text(encoding="utf-8").replace("\r\n", "\n")

    assert 'self.appName = @"唐僧叨叨";' in c, "WKAppConfig.m 未找到 appName"
    assert 'self.shortName = @"WuKong ID";' in c, "WKAppConfig.m 未找到 shortName"
    c = c.replace('self.appName = @"唐僧叨叨";', 'self.appName = @"恩普内部通信";', 1)
    c = c.replace('self.shortName = @"WuKong ID";', 'self.shortName = @"恩普账号";', 1)

    # 品牌主色: Light #4A90E2 / Dark #5B9FF0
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

    # 聊天窗口底色 Light #EFF3F8 / Dark #111824
    c = c.replace(
        "self.backgroundColor = [self navBackgroudColorWithAlpha:1.0f];",
        "self.backgroundColor = [UIColor colorWithRed:239.0f/255.0f green:243.0f/255.0f blue:248.0f/255.0f alpha:1.0f];",
        1,
    )

    # 气泡内时间戳与状态文字色 (Light 深蓝灰 rgba(23,42,62,0.58) / Dark 柔白 rgba(238,245,253,0.65))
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

    # 分隔线 lineColor: Light #DCE6F0 / Dark #253244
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

    # 顶栏 navBackgroudColor: Light #F6F9FC / Dark #17202E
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

    # 背景 backgroundColor: Light #EFF3F8 / Dark #111824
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

    # 卡片/接收气泡 cellBackgroundColor: Light #FFFFFF / Dark #1E2736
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

    # 我方发送气泡文字 messageSendTextColor: Light #172A3E / Dark #EEF5FD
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

    # 对方接收气泡文字 messageRecvTextColor: Light #1F2937 / Dark #E5E7EB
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

    # 4. WKMessageCell.m 我方发送气泡底色 Light #DCEBFB / Dark #234A7A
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

    # 5. 替换 Modules 下用户可见文案中的旧品牌词（仅替换本地化 strings 和明确字面量，不碰类名）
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

    print(f"[iOS] 品牌文案与雾光淡蓝配色替换完成 (模块文案更新 {str_updates} 处)")


def patch_icons_and_launch():
    fullbleed_rgb = render_svg_rgba(ASSETS / "enpu-logo-fullbleed.svg", 1024).convert("RGB")
    rounded_rgba = render_svg_rgba(ASSETS / "enpu-logo-rounded.svg", 1024).convert("RGBA")

    # 1. AppIcon.appiconset 所有 PNG（不透明 24-bit RGB）
    appicon_dir = SRC / "TangSengDaoDao/Assets.xcassets/AppIcon.appiconset"
    for png in appicon_dir.glob("*.png"):
        with Image.open(png) as im:
            w, h = im.size
        fullbleed_rgb.resize((w, h), Image.LANCZOS).save(png, format="PNG")
        print(f"[iOS] 已替换 AppIcon: {png.name} ({w}x{h})")

    # 2. 启动全屏图 launch@3x.png (纯净雾光淡蓝底色 + 居中 EP 圆角图标)
    launch_png = SRC / "TangSengDaoDao/Assets.xcassets/launch.imageset/launch@3x.png"
    if launch_png.exists():
        canvas = Image.new("RGB", (1125, 2436), (239, 243, 248))  # #EFF3F8
        logo = rounded_rgba.resize((280, 280), Image.LANCZOS)
        x = (1125 - 280) // 2
        y = int(2436 * 0.36)
        canvas.paste(logo, (x, y), logo)
        canvas.save(launch_png, format="PNG")
        print("[iOS] 已替换启动页 launch@3x.png (1125x2436)")

    # 3. 启动页 Logo lanch_logo@3x.png
    lanch_logo = SRC / "TangSengDaoDao/Assets.xcassets/lanch_logo.imageset/lanch_logo@3x.png"
    if lanch_logo.exists():
        with Image.open(lanch_logo) as im:
            w, h = im.size
        side = max(w, h, 240)
        rounded_rgba.resize((side, side), Image.LANCZOS).save(lanch_logo, format="PNG")
        print(f"[iOS] 已替换 lanch_logo@3x.png ({side}x{side})")

    # 4. 清除旧版艺术字 lanch_font@3x.png
    lanch_font = SRC / "TangSengDaoDao/Assets.xcassets/lanch_font.imageset/lanch_font@3x.png"
    if lanch_font.exists():
        Image.new("RGBA", (16, 16), (0, 0, 0, 0)).save(lanch_font, format="PNG")
        print("[iOS] 已清理旧版启动艺术字 lanch_font@3x.png")


if __name__ == "__main__":
    patch_xcode_compat()
    patch_api_and_branding()
    patch_icons_and_launch()
    print("[iOS] 方案B 全部定制补丁应用成功！")
