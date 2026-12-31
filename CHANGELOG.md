# 恩普内部通信（EnpuIM）更新日志

> 本文件与根目录 [`RELEASE.json`](./RELEASE.json) 保持同步，五端客户端构建、在线检查更新接口及下载中心更新记录均统一以 `RELEASE.json` 为单一权威数据源。

## v1.5.16 (2026-12-31) · 修复 Android 自动升级签名冲突与 Windows 7 启动报错
- **Android 签名固化与旧版无缝过渡**：
  - 仓库 Secret `ANDROID_KEYSTORE_B64` 固化永久 RSA-2048 签名密钥（同时离线备份于服务器 `/opt/tsdd/android-release.jks`），并在 `.github/workflows/build.yml` 移除临时随机生成密钥兜底逻辑，缺失 Secret 时直接中止构建。
  - 将 Android `applicationId` 从测试包名 `com.test.ts` 切换为正式包名 `com.enpu.im`（保持 `namespace "com.test.ts"` 兼容既有 `R`/DataBinding），解决旧版 `v1.5.9` 在线升级报「签名冲突」的问题；新版启动后若检测到旧版 `com.test.ts` 会弹窗提供「一键卸载旧版」。
  - 顺带修复 `WKIMUtils.java` 兜底标题残留与 `DownloadApkUtils.java` 语义化版本号去点转整数比较隐患。
- **Windows 7 自动分流与安装包防呆拦截**：
  - `server/oa/enpu_oa/routers/release_router.py` 新增 `_is_legacy_win7_request(request)`，在 `latest.yml`、`/v1/oa/releases/check`、`/v1/common/appversion/windows/*` 与 `/v1/common/updater/windows/*` 中自动识别 Windows 7/8 与 Electron 22 / Chrome 108 客户端并分发 `IM-Win7-Setup.exe`。
  - `clients/web_oa/EnpuOaBridge.tsx` 与 `update.ts` 显式区分 `windows_win7` / `latest-win7` 更新通道；标准 Win10/11 安装包注入 NSIS `win10-only.nsh` 系统版本前置校验，防止在 Win7/8 上误装后启动报 `KERNEL32.dll!DiscardVirtualMemory`。

## v1.5.15 (2026-12-31) · 全平台软件统一更名为 IM（支持在线自动升级无损改名）
- 全面更新六端客户端补丁脚本与原生桥接组件（`patch_android.py`、`patch_ios.py`、`patch_web_desktop.py`、`android_oa/*`、`android_rtc/*`、`ios_rtc/*`、`web_oa/*`、`web_rtc/*`）、OA 工作台（`clients/oa_web`）、多人会议室（`clients/rtc_web`）、底层管理后台补丁（`patch_manager_ui.py`）、下载发行页（`render-download-page.py`）与服务端提示文案：主名称统一为 **IM**，账号短号统一为 **IM号**，工作台/会议室/告警文案全面去除旧品牌字样，默认根部门调整为 **总部**，保留原 EP 图标不变。
- 自动升级无损迁移保障：严格保持 Android `applicationId=com.test.ts` 与签名密钥、桌面端 `appId=com.enpu.im` 不变；Electron 主进程新增启动前继承旧 `%APPDATA%/EnpuIM` 目录（避免丢失记住密码与登录态）与 Windows 桌面旧快捷方式 `恩普内部通信.lnk` 自动清理逻辑。
- 更新 `.github/workflows/build.yml` 六端产物命名为 `IM-*`（服务端 `release_router.py` 与 `render-download-page.py` 同时兼容 `IM-*` 与 `EnpuIM-*`），并重新触发全平台六端云编译打包发布。

## v1.5.14 (2026-12-30) · 新增钉钉 OA 审批模板批量迁移导入工具
- 新增 `server/oa/enpu_oa/dingtalk_importer.py` 并在 `workflow_router.py` 挂载 `/v1/oa/dingtalk/parse`、`/v1/oa/dingtalk/fetch-openapi`、`/v1/oa/dingtalk/commit`（均受 `wf:template:design` RBAC 保护），支持采集包 `.json`、浏览器 `.har` 与钉钉开放平台 `AppKey/AppSecret` 三种输入源。
- 完整支持 17 类控件、`TableField` 明细子表、`DDHolidayField` 请假套件展开、数组型日期区间标题清洗及 `processConfig` 条件分支转换；未建号指定审批人自动降级为 `INITIATOR_SELECT` 并保留 `[原: 姓名]` 备注，默认跳过「智能财务」「智能薪酬」「码上放心」等专有套件单据，导入后默认设为停用并支持自动停用同名内置示例模板。
- 新增前端弹窗 `clients/oa_web/src/components/DingTalkImportModal.tsx`（内置右上角悬浮采集脚本一键复制与分组勾选预览）并接入 `FlowDesignerView.tsx`，重新构建 `server/oa/web_dist` 与 `server/dist/enpu-oa-web-dist.tar.gz`，补充自动化测试 `server/oa/tests/test_dingtalk_import.py`。

## v1.5.13 (2026-12-30) · 修复修改恩普内部通信号（短号）强制要求包含数字的校验缺陷
- 在 `server/oa/enpu_oa/routers/im_user_hook_router.py`（`PUT /v1/user/current`）直接接管 `short_no`（恩普内部通信号）校验与原子落库，复用 `auth.py` 缓存反查与 `/v1/user/qrcode` 原生鉴权，彻底修复上游 `TangSengDaoDaoServer` 写死 `!isIncludeNum` 导致 `Devil_zhan` 等不含数字组合误报格式错误的缺陷。
- 统一校验规则为 `^[A-Za-z][A-Za-z0-9_-]{5,19}$`（以英文字母开头，6～20 位字母、数字、下划线 `_`、减号 `-` 自由组合，不强制包含数字），保留全员大小写不敏感唯一性校验、`short_status=0` 仅限修改一次的原子更新与 `TS_SHORTNO_EDITOFF` 开关控制；纯服务端热修复，无需重装任何客户端。
- 同步补充单元测试 `test_user_short_no_update_allows_free_combination_without_mandatory_digit`，并刷新离线/在线图文手册。

## v1.5.12 (2026-12-30) · 新员工自主注册默认以手机号为昵称并支持改名后台自动同步
- 新增 `im_user_hook_router` 透明代理钩子并接入 Caddy：`POST /v1/user/register` 未填姓名时自动将初始昵称设为申请注册的手机号码（避免 TangSengDaoDao 随机分配花名），注册成功后立即建档入库企业组织架构；`PUT /v1/user/current` 修改昵称后立即失效鉴权缓存并同步至 `enpu_org_member`。
- 升级 `org_service.py` 同库用户对账机制：`sync_users_from_tsdd_mysql` 支持同步更新已存在员工的 IM 昵称，`GET /v1/oa/org/members` 查询前执行轻量节流对账（`auto_reconcile_im_users_throttled`），实现员工手机端改名与管理员后台改名双向一致。
- 同步更新 `server/scripts/create-user.sh` 默认昵称为注册手机号，补充单元测试与 Caddy 渲染断言。

## v1.5.11 (2026-12-30) · 修复手机端误弹旧版（1.5.8）升级提示与版本号说明错位
- 彻底修复手机客户端已安装 `v1.5.9` 却误弹 `最新版本：1.5.8`（正文显示 `v1.5.10`）升级弹窗的问题：根因为服务端 `OA_HOTFIX_CLIENT_BASE` 基线误配为 `1.5.8`，且上游 Go `getNewVersion` 与 Android 原生 `TabActivity` 仅判断字符串 `!=` 不比大小，同时 `sync_to_tsdd_app_version()` 写入了当前热更版本说明。
- 升级 `server/oa/enpu_oa/routers/release_router.py` 与 `app.py`：新增 `common_version_router` 接管 `/v1/common/appversion/*/*` 与 `/v1/common/updater/*/*`（同步更新 `Caddyfile.template` 与 `install.sh`），严格按语义化版本号比大小并从下载目录真实 `.apk`/`.ipa` 自动提取并缓存客户端真实版本号，保证 `app_version` 与 `update_desc` 严格一致；同步优化 `clients/android_oa/EnpuOaManager.kt` 避免未来非强制更新双重弹窗。
- `server/install.sh` 保留已有 `OA_HOTFIX_CLIENT_BASE` 配置项，并在 `server/oa/tests/test_release_management.py` 与 `test_debian13_physical_rehearsal.py` 补充防降级弹窗回归测试。

## v1.5.10 (2026-12-30) · 修复登录界面排版错位与网页端误弹版本升级窗口
- 修复网页端与电脑桌面端登录界面排版错位：为 `.wk-login-content-phonelogin` 与 `.wk-login-content-form` 增加居中宽度约束（`340px` / `320px`），解决宽屏下密码框、「显示」按钮及「记住密码 / 自动登录」勾选框左右贴边裂开的问题；同步补齐深色模式样式并修复手机窄屏下工作台容器 `left` / `bottom` 偏移。
- 修复误弹「发现新版本」弹窗与按钮隐形问题：`EnpuOaBridge` 移除登录前抢跑弹窗，网页端不再自动弹升级框，桌面端仅在管理员开启强制更新时弹拦截窗（普通更新交由原生 `electron-updater` 统一提示），并将「稍后提醒」改为高对比度 `.enpu-update-secondary-btn` 样式。
- 升级服务端 `release_router.py` 热更新基线机制：`OA_HOTFIX_CLIENT_BASE` 支持区间匹配并自动清理原生 MySQL `app_version` 表高于基线的虚高版本行，确保纯服务端/网页热修后已安装最新包的客户端免重复弹窗。

## v1.5.9 (2026-12-30) · 公网专线直连正式版（im.hbepyy.com:8443）与全平台六端绿锁证书升级
- 全面切换至企业自有物理服务器公网专线直连（`https://im.hbepyy.com:8443`），适配运营商机房 80/443 入站封锁环境；全平台六端客户端均已按 `https://api.im.hbepyy.com:8443` 重新编译，开箱直连无需手动输入端口。
- 启用 Cloudflare DNS-01 签发的 Let's Encrypt 真实通配符 TLS 证书（`im.hbepyy.com` / `*.im.hbepyy.com`），并配置免端口快捷跳转域名 `https://chat.hbepyy.com`。
- 升级 `server/install.sh` 与 `server/caddy/Caddyfile.template`：新增 `--https-port`、`--tls-cert`、`--tls-key` 与 `auto_https disable_redirects` 支持，避免多域名非标端口误切为 `tls internal`；修正 `api.` 子域 `X-Frame-Options` 为 `@api_non_embed not path /oa-web* /rtc-web*` 以保护桌面端 `<iframe>` 嵌套；`ops-watchdog.sh` 新增巡检 `/etc/caddy/certs/*.crt` 到期预警。

## v1.5.8 (2026-12-30) · 正式域名（im.hbepyy.com）全平台六端发行版与公网/内网证书无缝兼容
- 预编译发布指向企业正式域名（`im.hbepyy.com` / `api.im.hbepyy.com`）的全平台六端安装包（Android / iOS / Windows 10-11 / Windows 7 / macOS Apple Silicon / macOS Intel），服务器绑定公网 IP 后即可开箱使用。
- 优化 `clients/ios_oa/EnpuOaManager.m` 与 `clients/ios_rtc/EnpuRtcManager.m` 证书校验策略：`SecTrustSetAnchorCertificatesOnly` 调整为 `false`（校验失败时重置默认锚点），同时兼容 Let's Encrypt 正式证书与企业内网根证书。
- 修复 `server/install.sh` 由纯内网单 IP 模式重跑 `--domain` 切换公网正式域名时未覆盖 `USE_INTERNAL_TLS` 与 `ADMIN_DOMAIN` 的问题；将 Caddy 探针拦截规则 `handle @blocked_probes { respond 403 }` 同步固化至 `server/caddy/Caddyfile.template` 与 `server/install.sh`。

## v1.5.7 (2026-12-21) · 纯内网单 IP HTTPS 免域名部署、全端内网根证书自动信任与防火墙端口修复
- 升级 `server/install.sh` 支持纯内网单 IP HTTPS 模式（新增 `is_private_ipv4()` 与 `--tls-internal`）：私有 IPv4 未指定域名时自动合并单主站（不设 `X-Frame-Options` 保护五端 `<iframe>`），独立暴露 `:8443`（底层管理后台）与 `:9443`（MinIO HTTPS），Caddy 重载后自动将 Local CA 安装至宿主机并导出 `enpu-internal-ca.crt` 至下载目录；内网模式下 `coturn` 自动放行私有网段对端转发（保留 `127.0.0.0/8`、`169.254.0.0/16` 与 `no-loopback-peers` 防本机 SSRF）。
- 修复 `server/scripts/optimize-and-harden-debian13.sh` 防火墙端口配置：`5200/tcp` 修正为 `5100/tcp`，`49152:49400/udp` 修正为 `49160:49600/udp`，新增放行 `8443/tcp` 与 `9443/tcp`；升级 `server/healthcheck.sh` 兼容纯 IPv4 直连（跳过 `--resolve`）与带端口 URL；修复 `clients/oa_web/src/App.tsx` 中 `resolveAuditAdminUrl()` 纯 IP 场景错误拼接 `admin.<ip>` 的问题。
- 全平台客户端内网 CA 信任适配：`clients/patch_web_desktop.py` 将自有服务端证书校验提升至全部 Electron 桌面端通用生效并注入 `enpu-internal-ca.crt` 到 Node `tls`/`https` 信任根；`clients/patch_android.py` 注入 `res/raw/enpu_internal_ca.crt` 与 `res/xml/enpu_network_security_config.xml`；`clients/patch_ios.py`（及 `EnpuOaManager.m`、`EnpuRtcManager.m`）注入 DER Base64 CA 锚点并在 `NSURLSession`/`WKWebView` 回调中严格校验服务端证书链。
- 同步更新 `server/tests/test_debian13_physical_rehearsal.py` 新增纯内网单 IP 演练断言，并同步刷新三份图文手册及单文件离线 HTML。

## v1.5.6 (2026-12-19) · 修复电脑端左侧功能菜单卡死问题，新增登录页「记住密码」与「自动登录」
- 彻底修复 `EnpuOaBridge.tsx` 全局浮层 `EnpuOaPersistentHost` 在上游 `historyRoutePaths`（`display: block/none` 不卸载路由）机制下永不隐藏导致左侧「会话 / 审批工作台 / 组织架构 / 通讯录」无法切换的问题：移除全局浮层，改回在 `.enpu-oa-route-host` 内直接渲染保活 `<iframe>`，同时优化 Win7 主进程托盘菜单缓存、`setOverlayIcon` 兼容保护与 `preload` 通知回调去重。
- 固定 Electron 主窗口加载路径（移除 `createMainWindow` 的随机 `sid`，仅保留新建多窗口随机 `sid`），解决每次重启电脑端丢失登录态的问题；登录界面新增「记住密码」「自动登录」「密码显隐切换」与「回车键登录」，且与手动「退出登录」及冷启动自动登录控制联动。
- 同步更新自动化测试 `clients/tests/test_desktop_flash_patch.py`、《04 - 管理员与全端软件安装使用手册》与全部单文件离线 HTML 手册。

## v1.5.5 (2026-12-19) · 修复电脑客户端自动更新弹窗缺少「更新」按钮及文案截断问题
1. 由 `enpu-oa` 统一接管 `/v1/common/pcupdater/latest*.yml` 与 `/api/v1/common/pcupdater/latest*.yml`（并在 `server/caddy/Caddyfile.template` 同步增加反代规则），彻底修复原生 TangSengDaoDao 返回双重拼接地址（`/v1/https://...`）导致后台静默下载 404 失败的问题。
2. 补齐 `electron-updater` 所需标准 YAML 字段（`version`、`files[].url/sha512/size`、`path`、`sha512`、`releaseDate`、`releaseNotes`），并将桌面端校验码从 hex SHA-256 修正为真实 Base64 SHA-512（同步修复 `sync_to_tsdd_app_version` 写入 `app_version.signature`），同时补齐 `latest-win7.yml` 与 `latest-mac-x64.yml` 清单支持。
3. 服务端自动按东亚显示宽度软换行 `releaseNotes` 解决旧版桌面端更新弹窗横向滚动条与右侧文字截断问题，`clients/patch_web_desktop.py` 同步补充 `.wk-versioncheckview-updateinfo pre` 自动换行样式；联动 `OA_HOTFIX_CLIENT_BASE` 确保桌面端升级后不出现死循环弹窗。

## v1.5.4 (2026-12-19) · 电脑端新消息与来电任务栏橙色闪烁及系统托盘红点闪烁提醒
- 修复上游 Electron 主进程写死 `updateTray(num, false)` 关闭闪烁的缺陷：在 `clients/patch_web_desktop.py` 中重构任务栏与系统托盘提醒控制器，窗口最小化、隐藏在托盘或后台失焦时收到新消息（含当前已打开会话收到新消息）、审批卡片或语音/视频来电时，自动触发 Windows 任务栏 `flashFrame(true)` 橙色高亮闪烁、任务栏红点角标（`setOverlayIcon`）及 550ms 托盘图标交替闪烁，macOS 同步触发 `app.dock.bounce` 与未读角标。
- 完善止闪与托盘交互：主窗口获焦/恢复、单击或双击托盘图标置顶唤起、或多端已读归零时自动停止闪烁；补齐 `resources/logo.png` 与 `resources/tray/` 全套恩普图标及 `tray_unread.png`/`taskbar_badge.png`，对齐 `app.setAppUserModelId("com.enpu.im")` 保障 Windows 10/11 原生横幅稳定弹出。
- 升级 `clients/web_rtc/EnpuRtc.tsx`：来电自动触发桌面端 `enpu-attention-notify` 强闪烁及原生通知；新增 `/v1/rtc/health` 能力自动探测，确保连接未开 LiveKit 的过渡服务器时不露出未上线群会议入口。
- 新增 `clients/tests/test_desktop_flash_patch.py` 自动化验证套件（校验补丁幂等性、全套托盘图标像素及 `tsc --strict` 零错误编译），同步更新《04 - 管理员与全端软件安装使用手册》与全部单文件离线 HTML 手册。

## v1.5.3 (2026-12-19) · 开启企业组织架构免加好友直发单聊（解决新账号直聊提示禁言问题）
- 开启企业内部通讯录免加好友直聊：将 `server/.env.example` 与 `server/install.sh` 中的 `WK_WHITELISTOFFOFPERSON` 默认值由 `false` 调整为 `true`，关闭 WuKongIM 个人单聊频道的好友白名单限制（保留黑名单拦截），解决新开通账号在「组织架构 / 企业通讯录」未加好友直接发起单聊时触发 `ReasonNotInWhitelist` 并被客户端提示「你已被禁言或全员禁言」的问题。
- 同步更新《04 - 管理员与全端软件安装使用手册》FAQ 与《05 - IT 运维部署、迁移与排障手册》环境变量及故障排查表，重新生成单文件离线 HTML 手册，并在 `server/tests/test_debian13_physical_rehearsal.py` 补充渲染回归断言。

## v1.5.2 (2026-12-19) · 修复管理后台用户列表与注册统计偶发加载转圈问题
- 修复 `enpu-oa` 初始化「审批通知」系统号（`u_enpu_approval`）写入同库 `user` 表时未填充非空 `zone`/`phone` 字段，导致底层 `tangsengdaodaoserver` 查询 `/v1/manager/user/list` 与 `/v1/statistics/registeruser` 触发 Go SQL Scan `NULL` 报错（HTTP 400）并使管理后台表格一直转圈的问题。
- 在 `server/oa/enpu_oa/im_notifier.py` 增加启动期幂等自愈清理（`COALESCE` 补全历史 `NULL` 的 `zone`/`phone` 字段），并补充回归测试 `server/oa/tests/test_im_notifier_bot_init.py`。

## v1.5.1 (2026-12-18) · 本地物理服务器（Debian 13）部署演练加固、防攻击体系与硬件监控告警
- 完整适配企业本地物理服务器（浪潮 NF5280M5 + Debian 13 Trixie）：从 `server/install.sh` 移除 Debian 13 已废弃的 `lsb-release` 并引入 `chrony` 时钟同步，新增企业机房 NAT 双 IP（`--lan-ip` + 自动探测本机内网 IP 生成 `external-ip=<公网IP>/<内网IP>`）、国内机房 LiveKit 离线二进制/加速代理兜底（`--livekit-bin` / `--github-proxy`）及免 root 演练模式（`--dry-run-render`）；新增上线前一键体检脚本 `server/scripts/preflight-check.sh`。
- 五层纵深网络安全与防攻击加固：OA 管理后台 `POST /v1/oa/auth/admin-login` 新增防暴力破解滑动窗口限流（校验受信代理防伪造 `X-Forwarded-For`，5 分钟错密 5 次锁定 15 分钟返回 `HTTP 429` + `Retry-After` 并输出 `[SECURITY][ADMIN_LOGIN_FAIL]`）；`enpu-rtc` 新增无效 Token 限流与单 UID 最大 12 并发连接限制；`Caddyfile.template` 隐藏 `Server` 指纹、拦截 `/.env*`/`/.git*`/`/*.php` 等扫描探针并返回 `403`、限制 100MB 请求体且严格保护主站五端 `<iframe>` 兼容；新增 `server/scripts/optimize-and-harden-debian13.sh` 一键完成 25MB UDP 音视频缓冲、BBR、65535 文件句柄、`journald` 1GB 封顶、`fstrim.timer`、`DOCKER-USER` 防绕过与 `fail2ban` 联动封禁。
- 数据防丢与物理机硬件告警巡检闭环：升级 `server/backup.sh` 为 `tar -czhf` 修复冷热分离 `/data` RAID1 软链空壳备份隐患，增加剩余空间预检、`.sha256` 校验及 `.env` 级 `BACKUP_NAS_DIR` / `BACKUP_REMOTE_SYNC_CMD` 3-2-1 异机同步；升级 `server/healthcheck.sh` 先 `--resolve` 验证本机 Caddy 再识别 Hairpin NAT 内网回流避免误报；新增 5 分钟硬件巡检守护脚本 `server/scripts/ops-watchdog.sh`，发现 RAID 降级、磁盘 ≥85%、UPS 切电池、核心服务宕机或证书临期时自动推送告警至管理员恩普聊天窗口。
- 文档与构建闭环升级：新增《06 - 物理服务器（Debian 13）上线演练与网络安全方案》并更新《05 - IT 运维部署、迁移与排障手册》，升级 `server/scripts/build_html_manuals.py` 自动从 `RELEASE.json` 读取版本号并将三份手册全部编译为内嵌矢量 SVG 的单文件离线 HTML。

## v1.5.0 (2026-12-18) · 企业微信风多人语音视频会议与桌面屏幕共享（自建 LiveKit SFU · 待高配服务器上线）
- 全面上线全平台私有化多人语音与视频会议（自建开源 LiveKit SFU 零转码转发架构），音视频流与屏幕共享画面全程留存企业自有服务器，支持最高 25 人同时参会并完整保留单聊 1v1 加密直连。
- 对标企业微信群通话交互：群聊内可勾选同事发起群语音/群视频，支持全端来电振铃、多端一处接听自动止铃，以及群聊顶部「🔊 正在通话中 · 点击加入」实时状态横幅随时中途加入。
- 内置跨端统一会议室引擎：支持 1~9 宫格自适应与分页、发言人声波高亮、桌面/网页端屏幕共享（覆盖 Win10/11、Win7 与 macOS，移动端支持清晰放大观看）、桌面端悬浮迷你胶囊、会中继续拉人、主持人全员静音及群通话记录自动归档。
- 升级 `server/install.sh` 与容器编排：自动安装并配置 `enpu-livekit` SFU 服务、扩容 `coturn` 端口段至 `49160-49600`，并支持按服务器物理内存（2G / 4G / 8G / 16G~32G+）自动放宽数据库、消息引擎与 `enpu-oa` 多进程并发配额。
- 全栈性能优化落地：消除员工列表 `7N+2` N+1 SQL 查询风暴、引入 20 秒 RBAC 上下文短缓存（写操作 0 秒失效）与超轻量 `/v1/oa/auth/badges` 红点接口、异步化 WuKongIM 审批卡片推送、静态指纹资源启用 `immutable` 强缓存、`oa_web`/`rtc_web` 按需分包懒加载、Web/桌面端保活 iframe 0ms 瞬切与后台休眠降频、多人视频跨页停拉不可见摄像头流及 Android/iOS 空闲 WebView 预热。

## v1.4.5 (2026-12-19) · 双后台冲突修复、IM 管控收编进 OA 统一管理中心与底层后台样式统一
1. 修复双后台超管密码分裂隐患：OA 管理后台超级管理员登录改为以底层 IM 鉴权为单一权威源并自动同步运行态凭据，修改底层密码不再导致 OA 开号或同步异常。
2. OA 管理后台新增「IM 管控与安全」统一模块（仅限超级管理员或授权安全管理员）：采用与 OA 完全一致的雾光淡蓝流式自适应 UI，一站式管理全公司群组（查看群成员、全员禁言、群封禁与解封）、聊天违禁词词库、IM 通用安全策略、全员系统公告推送及用户举报记录。
3. 统一原生底层后台（`admin.`）视觉样式与菜单治理：全量对齐 OA 雾光淡蓝配色与字体规范，自动隐藏「新增用户、APP 升级、红包、工作台」4 个冲突/冗余菜单并配置路由防误操作引导，顶部新增一键返回 OA 统一管理中心与使用手册快捷栏。

## v1.4.4 (2026-12-18) · 后台集成在线使用手册直达入口与版本记录优化
1. 后台集成在线图文手册直达入口：在 OA 管理后台全局顶栏及「版本与更新」中心新增「使用手册」按钮，一键打开完整图文版《管理员与全端软件安装使用手册》。
2. 精简版本管理界面并统一有序列表：移除页面微信文案按钮，将后台与下载中心的版本更新记录统一升级为清晰易读的数字有序列表。

## v1.4.3 (2026-12-18) · 管理后台与工作台全屏流式响应式自适应 UI 升级
- 全屏流式自适应布局升级：解放宽屏显示空间（最高自适应至 `1760px`），左侧企业部门架构树支持一键收起/展开，彻底告别大屏左右大面积留白与表格拥挤问题。
- 零断字清爽排版与多端适配：全局消除表头与状态/角色胶囊断行，新增姓名圆角首字头像、在职与聊天状态单行并排、单行粘性操作栏；笔记本窄屏自动固定操作列，手机端自动切换为员工管理卡片流。
- 下载中心集成完整图文版在线手册（`/download/manual.html`），内嵌全部实景高清截图、矢量流程图与放大灯箱，下载页顶部新增「📖 图文手册 ↗」直达入口并安全隔离 IT 运维文档。

## v1.4.2 (2026-12-18) · 支持自定义审批分类管理
- 审批分类自由定制：在「流程设计与台账 → 审批模板库」以及新建/编辑审批模板的「所属审批分类」处新增分类管理，支持随时新建自定义审批分类（如法务合同、项目管理、仓储物流等）、重命名现有分类、调整展示顺序及安全删除空分类，员工端审批中心同步按新分类自动分组展示。

## v1.4.1 (2026-12-18) · 员工聊天账号与企业组织架构一屏通管
- 员工账号与部门架构一屏通管：升级 OA 后台「用户与组织权限 → 用户账号与部门架构」，人事与管理员在同一页面即可完成新员工开通聊天登录账号、设置初始密码、分配多级部门与角色权限，并支持一键复制登录凭据卡片发送给新员工。
- 账号全生命周期安全闭环：支持同页一键重置员工聊天登录密码、手动封禁或解封账号；员工办理离职时自动卸任部门主管职务，并同步封禁聊天登录、强制将在线手机与电脑端踢下线。

## v1.4.0 (2026-12-17) · 全平台版本号管理与客户端在线检查更新
- 上线全平台统一版本号管理与在线检查更新机制：Android、iOS、Windows、macOS 与网页端登录启动时自动检测新版本并弹出升级提醒，支持一键下载最新安装包与强制更新策略。
- 管理后台新增「版本与更新管理」中心：实时监控五端安装包在线状态、体积与 SHA-256 校验值，支持在线发布新版本、编辑更新日志、自动同步刷新下载中心页面，并内置一键生成微信群升级通知文案。
- 统一五端构建版本源（`RELEASE.json`），修复网页与桌面端左下角版本号显示为 `v0.0.0` 的问题，实现应用内随时查阅历史版本更新记录。

## v1.3.0 (2026-12-17) · 企业微信风审批中心、12 套内置模板与组织权限系统
- 正式上线对标企业微信的企业审批中心：聊天列表实时接收「审批通知」状态卡片并一键直达详情，支持同意、驳回、退回修改、转交、前后加签会审、手写电子签名、评论沟通与一键催办；提交前自动核算请假/加班时长、报销明细总额与财务人民币大写，并实时预览完整审批流程。
- 开箱内置 12 套公司高频审批模板（请假、加班、补卡、外出公干、出差申请、费用报销、采购申请、付款/借款、公章用印、物品领用、转正/离职交接、通用审批），预置按天数与金额自动升级上级领导加审及抄送人事/财务规则。
- 完善企业多级组织架构与分级角色数据权限：企业通讯录支持无限层级部门树、一人多部门兼职、部门主管标识、高管手机号隐藏保护、离职一键停用及点击同事直发消息；支持 5 级数据范围隔离与一键导出 Excel 审批报表。
- 配备零代码可视化表单与树形流程设计器：人事与行政可在后台自主新建审批表、配置审批人策略与分支条件，发布后全员手机与电脑端即时生效。

## v1.2.0 (2026-12-17) · 五端自建 1v1 加密语音与视频通话
- 全平台自建开源 WebRTC（`coturn` + `enpu-rtc` 动态鉴权）1v1 加密语音与视频通话，音视频流全程留存私有节点。
- 支持来电振铃与锁屏提醒、静音、扬声器/听筒切换、前后镜头切换、多端同步止铃及自动通话记录归档。
- 全新改版下载中心与技术手册（雾光/深海双视觉主题、SHA-256 校验、离线二维码与 5 章节手册）。

## v1.1.0 (2026-12-17) · Android 后台常驻保活与高优横幅推送
- 新增 Android 前台消息守护服务（`EnpuKeepAliveService`，适配 Android 14+ `dataSync`）与断网自动重连机制。
- 通知渠道升级为 `enpu_msg_high_v2` 高优先级锁屏横幅与震动提醒，修复后台断连与首次来信漏弹问题。

## v1.0.0 (2026-12-16) · 恩普内部通信全栈私有化首发上线
- 恩普内部通信（方案B · 雾光淡蓝）全栈私有化首发上线，完成五端与管理后台定制及离线二维码下载页。
