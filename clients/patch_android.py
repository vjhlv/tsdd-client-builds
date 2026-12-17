#!/usr/bin/env python3
"""恩普内部通信（方案B · 雾光淡蓝）Android 客户端定制补丁脚本（参数化支持任意服务端 API URL）"""
import os
import re
import sys
from pathlib import Path
from PIL import Image, ImageDraw
from svg_utils import render_svg_rgba

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SRC = Path(os.environ.get("ENPU_SRC_DIR", "src"))
ASSETS = Path(os.environ.get("ENPU_ASSETS_DIR", "builder/brand"))
API_URL = os.environ.get("ENPU_API_URL", "").strip().rstrip("/")
if not API_URL:
    raise SystemExit("错误：请通过环境变量 ENPU_API_URL 指定服务端 API 地址（如 https://api.im.enpu.com）")
if API_URL.endswith("/v1"):
    API_URL = API_URL[:-3]


def replace_xml_color(text: str, name: str, value: str) -> str:
    pattern = re.compile(rf'(<color\s+name="{re.escape(name)}"[^>]*>)([^<]*)(</color>)')
    return pattern.sub(rf"\g<1>{value}\g<3>", text)


def make_circle_icon(img: Image.Image, size: int) -> Image.Image:
    big = size * 4
    resized = img.resize((big, big), Image.LANCZOS).convert("RGBA")
    mask = Image.new("L", (big, big), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, big - 1, big - 1), fill=255)
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    out.paste(resized, (0, 0), mask)
    return out.resize((size, size), Image.LANCZOS)


def patch_api_and_gradle():
    ts_app = SRC / "app/src/main/java/com/test/demo2/TSApplication.kt"
    text = ts_app.read_text(encoding="utf-8").replace("\r\n", "\n")
    old_init = "\n".join([
        "    private fun initApi() {",
        '        val apiURL = WKSharedPreferencesUtil.getInstance().getSP("api_base_url")',
        "        if (TextUtils.isEmpty(apiURL)) {",
        '//            apiURL = ""',
        "//            WKApiConfig.initBaseURL(apiURL)",
        '            throw IllegalStateException("api_base_url 未设置，请先配置接口地址")',
        "        } else {",
        "            WKApiConfig.initBaseURLIncludeIP(apiURL)",
        "        }",
        "    }",
    ])
    new_init = "\n".join([
        "    private fun initApi() {",
        '        var apiURL = WKSharedPreferencesUtil.getInstance().getSP("api_base_url")',
        "        if (TextUtils.isEmpty(apiURL)) {",
        f'            apiURL = "{API_URL}"',
        "            WKApiConfig.initBaseURL(apiURL)",
        "        } else {",
        "            WKApiConfig.initBaseURLIncludeIP(apiURL.trimEnd('/'))",
        "        }",
        "    }",
    ])
    assert old_init in text, "未找到 TSApplication.kt 中的 initApi() 代码块"
    ts_app.write_text(text.replace(old_init, new_init, 1), encoding="utf-8")

    gradle_file = SRC / "app/build.gradle"
    g = gradle_file.read_text(encoding="utf-8").replace("\r\n", "\n")
    signing_block = "\n".join([
        "android {",
        "    signingConfigs {",
        "        release {",
        "            storeFile rootProject.file('tsdd-release.jks')",
        "            storePassword 'tsdd123456'",
        "            keyAlias 'tsdd'",
        "            keyPassword 'tsdd123456'",
        "            v1SigningEnabled true",
        "            v2SigningEnabled true",
        "        }",
        "    }",
    ])
    assert "android {" in g, "未找到 app/build.gradle 中的 android {"
    g = g.replace("android {", signing_block, 1)

    release_pattern = re.compile(
        r"(release\s*\{[\s\S]*?)minifyEnabled\s+true([\s\S]*?)shrinkResources\s+true([\s\S]*?)//\s*signingConfig\s+signingConfigs\.release",
        re.MULTILINE,
    )
    g_new, count = release_pattern.subn(
        r"\1minifyEnabled false\2shrinkResources false\3signingConfig signingConfigs.release",
        g,
        count=1,
    )
    assert count == 1, "未匹配到 app/build.gradle 中的 release buildType"
    g_new = g_new.replace("proguard-android.txt", "proguard-android-optimize.txt")
    gradle_file.write_text(g_new, encoding="utf-8")
    print(f"[Android] API ({API_URL}) 与签名配置完成")


def patch_strings_and_colors():
    zh_str = SRC / "app/src/main/res/values/strings.xml"
    t = zh_str.read_text(encoding="utf-8")
    t = re.sub(r'(<string\s+name="app_name"[^>]*>)[^<]*(</string>)', r"\g<1>恩普内部通信\g<2>", t)
    t = re.sub(r'(<string\s+name="app_slogan"[^>]*>)[^<]*(</string>)', r"\g<1>安全高效的企业内部通信平台\g<2>", t)
    zh_str.write_text(t, encoding="utf-8")

    en_str = SRC / "app/src/main/res/values-en/strings.xml"
    if en_str.exists():
        te = en_str.read_text(encoding="utf-8")
        te = re.sub(r'(<string\s+name="app_name"[^>]*>)[^<]*(</string>)', r"\g<1>Enpu Internal IM\g<2>", te)
        te = re.sub(r'(<string\s+name="app_slogan"[^>]*>)[^<]*(</string>)', r"\g<1>Secure &amp; Efficient Enterprise Messaging\g<2>", te)
        en_str.write_text(te, encoding="utf-8")

    replaced_files = 0
    for f in SRC.rglob("strings.xml"):
        c = f.read_text(encoding="utf-8", errors="ignore")
        c2 = (
            c.replace("唐僧叨叨", "恩普内部通信")
             .replace("WuKong ID", "恩普账号")
             .replace("悟空ID", "恩普账号")
             .replace("悟空 ID", "恩普账号")
             .replace("叨叨号", "恩普账号")
        )
        if c2 != c:
            f.write_text(c2, encoding="utf-8")
            replaced_files += 1

    theme_java = SRC / "wkbase/src/main/java/com/chat/base/ui/Theme.java"
    tj = theme_java.read_text(encoding="utf-8")
    tj2 = re.sub(r"0x[fF]{2}[fF]65835", "0xFF4A90E2", tj)
    tj2 = re.sub(r"0x95[fF]65835", "0x954A90E2", tj2)
    assert tj2 != tj, "Theme.java 中未匹配到原始主色 0xFFf65835"
    theme_java.write_text(tj2, encoding="utf-8")

    light_map = {
        "colorAccent": "#4A90E2",
        "colorAccentUn": "#954A90E2",
        "colorAccentDisabled": "#A9CCF2",
        "color_text_select_cursor": "#954A90E2",
        "chat_send_bg_normal": "#DCEBFB",
        "chat_send_bg_select": "#C2DCF7",
        "send_text_color": "#172A3E",
        "homeColor": "#EFF3F8",
        "screen_bg": "#EFF3F8",
        "lineColor": "#DCE6F0",
    }
    dark_map = {
        "colorAccent": "#5B9FF0",
        "colorAccentUn": "#955B9FF0",
        "colorAccentDisabled": "#2B4B72",
        "color_text_select_cursor": "#955B9FF0",
        "chat_send_bg_normal": "#234A7A",
        "chat_send_bg_select": "#2D5B94",
        "send_text_color": "#EEF5FD",
        "homeColor": "#111824",
        "screen_bg": "#111824",
        "lineColor": "#253244",
    }
    for f in SRC.rglob("color*.xml"):
        if "res/values" not in f.as_posix():
            continue
        is_night = "values-night" in f.as_posix()
        cmap = dark_map if is_night else light_map
        txt = f.read_text(encoding="utf-8", errors="ignore")
        orig = txt
        for k, v in cmap.items():
            txt = replace_xml_color(txt, k, v)
        if not is_night:
            txt = re.sub(r"#[fF]65835", "#4A90E2", txt)
            txt = re.sub(r"#95[fF]65835", "#954A90E2", txt)
        if txt != orig:
            f.write_text(txt, encoding="utf-8")
            print(f"[Android] 已更新色板: {f}")

    print(f"[Android] 文案与配色替换完成 (strings.xml 更新 {replaced_files} 处)")


def patch_icons():
    fullbleed = render_svg_rgba(ASSETS / "enpu-logo-fullbleed.svg", 1024)
    rounded = render_svg_rgba(ASSETS / "enpu-logo-rounded.svg", 1024)

    densities = {
        "mipmap-mdpi": 48,
        "mipmap-hdpi": 72,
        "mipmap-xhdpi": 96,
        "mipmap-xxhdpi": 144,
        "mipmap-xxxhdpi": 192,
    }
    for folder, px in densities.items():
        d = SRC / "app/src/main/res" / folder
        if d.exists():
            fullbleed.resize((px, px), Image.LANCZOS).save(d / "ic_logo.webp", format="WEBP", quality=95)
            make_circle_icon(fullbleed, px).save(d / "ic_logo_round.webp", format="WEBP", quality=95)
            print(f"[Android] 已替换启动图标: {d}/ic_logo*.webp ({px}x{px})")

    wklogin_res = SRC / "wklogin/src/main/res"
    if wklogin_res.exists():
        for img_file in wklogin_res.rglob("*"):
            if img_file.suffix.lower() in (".png", ".webp") and ("logo" in img_file.stem.lower()):
                try:
                    with Image.open(img_file) as im:
                        w, h = im.size
                    fmt = "WEBP" if img_file.suffix.lower() == ".webp" else "PNG"
                    rounded.resize((w, h), Image.LANCZOS).save(img_file, format=fmt)
                    print(f"[Android] 已替换登录页 Logo: {img_file} ({w}x{h})")
                except Exception as e:
                    print(f"[Android] 跳过 {img_file}: {e}")


if __name__ == "__main__":
    patch_api_and_gradle()
    patch_strings_and_colors()
    patch_icons()
    print("[Android] 方案B 全部定制补丁应用成功！")
