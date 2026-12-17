# 恩普内部通信 · 品牌定制最终定稿（方案 B）

## 1. 基础品牌信息
- **应用全称**：`恩普内部通信`
- **英文标识**：`Enpu Internal IM`（Electron `productName` 可用 `EnpuIM` 避免路径编码问题，快捷方式与窗口标题统一为 `恩普内部通信`）
- **账号称呼**：`恩普账号`（替换原版 `WuKong ID`）
- **品牌标语**：`安全高效的企业内部通信平台`

## 2. 矢量 Logo 源文件（1024×1024 无损 SVG）
- **桌面端 / 网页端圆角版**（生成 `.ico` / `.icns` / Favicon / 下载页图标）：
  [enpu-logo-rounded.svg](./enpu-logo-rounded.svg)
- **移动端满铺版**（生成 iOS `AppIcon.appiconset` 与 Android `mipmap-*`，由系统自动裁切圆角无白边）：
  [enpu-logo-fullbleed.svg](./enpu-logo-fullbleed.svg)

## 3. 雾光淡蓝色系完整色值表

| 视觉角色 | 浅色模式（Light） | 深色模式（Dark） | 说明 |
| :--- | :--- | :--- | :--- |
| **品牌主色（Primary）** | `#4A90E2` | `#5B9FF0` | 按钮、选中 Tab、发送键、链接 |
| **主色按压态（Active）** | `#3B7CC9` | `#4A90E2` | 按钮 Hover / Pressed |
| **主色禁用态（Disabled）** | `#A9CCF2` | `#2B4B72` | 未激活按钮（Android `colorAccountDisable`: `0x954A90E2`） |
| **我方发送气泡底色** | `#DCEBFB` | `#234A7A` | 柔和雾光淡蓝，长时间办公护眼 |
| **我方发送气泡文字** | `#172A3E` | `#EEF5FD` | 高对比度清晰字体 |
| **对方接收气泡底色** | `#FFFFFF` | `#1E2736` | 纯净白底 / 深蓝灰底 |
| **对方接收气泡文字** | `#1F2937` | `#E5E7EB` | 正文主色 |
| **聊天窗口背景底色** | `#EFF3F8` | `#111824` | 浅灰蓝底色，衬托气泡层次 |
| **顶部导航栏底色** | `#F6F9FC` | `#17202E` | 顶栏背景 |
| **底部导航 / 输入栏底色** | `#FFFFFF` | `#17202E` | 底栏与输入区 |
| **分隔线 / 边框色** | `#DCE6F0` | `#253244` | 细描边 |
| **未读红点角标（Badge）** | `#EF4444` | `#EF4444` | 未读消息提醒 |

## 4. 唐僧叨叨全端源码替换对照清单

1. **Android 端（`TangSengDaoDaoAndroid`）**
   - `app/src/main/res/values/strings.xml`：`app_name` 改为 `恩普内部通信`，`app_slogan` 改为 `安全高效的企业内部通信平台`。
   - `wkbase/src/main/java/com/chat/base/ui/Theme.java`：`colorAccount = 0xFF4A90E2`、`colorAccountDisable = 0x954A90E2`。
   - 启动图标：`enpu-logo-fullbleed.svg` 栅格化替换 `app/src/main/res/mipmap-*/ic_launcher*.png`。
2. **iOS 端（`TangSengDaoDaoiOS`）**
   - `Modules/WuKongBase/WuKongBase/Classes/WKAppConfig.m`：`self.appName = @"恩普内部通信"`、`self.shortName = @"恩普账号"`、`self.themeColor = [UIColor colorWithRed:74.0f/255.0f green:144.0f/255.0f blue:226.0f/255.0f alpha:1.0]`。
   - `TangSengDaoDao/Info.plist`：`CFBundleDisplayName` 设为 `恩普内部通信`。
   - 应用图标：`enpu-logo-fullbleed.svg` 栅格化替换 `AppIcon.appiconset` 各尺寸 PNG。
3. **Windows / macOS 桌面端与服务器网页端（`TangSengDaoDaoWeb`）**
   - `apps/web/src-election/main/confing.ts`：`name: "恩普内部通信"`。
   - `apps/web/electron-builder.js`：`nsis.shortcutName: "恩普内部通信"`。
   - `apps/web/public/index.html`：`<title>恩普内部通信</title>`，并替换 `favicon.ico`、`logo*.png` 与 `apps/web/resources/icons/icon.ico` / `icon.icns`（由 `enpu-logo-rounded.svg` 生成）。
   - CSS 主题覆写：覆盖原版橙红主题变量为 `#4A90E2`，发送气泡设为 `#DCEBFB`（文字 `#172A3E`），聊天底色设为 `#EFF3F8`。
