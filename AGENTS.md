# 恩普内部通信（EnpuIM）版本发布与更新日志强制规范

每次对本仓库进行功能迭代、体验改进、问题修复或发版部署时，**必须严格执行以下 5 项闭环流程**：

1. **更新单一权威版本源**：更新根目录 `RELEASE.json`（递增 `current_version` 与 `version_code`，在 `releases` 首位新增本版本中文更新说明）并同步更新 `CHANGELOG.md`。五端补丁（`clients/patch_*.py`）、服务端（`server/oa/`）与下载页（`server/scripts/render-download-page.py`）均自动以此文件为准。
2. **同步在线更新与下载中心**：上线后确认服务端 `enpu-oa` 已同步更新 `enpu_sys_release` 与原生 `app_version` 表，并重新生成下载中心页面使 `#changelog` 更新记录实时一致。
3. **同步更新配套图文手册与离线/在线 HTML**：新增或调整业务功能、后台界面交互或客户端安装流程时，同步更新 `docs/04-管理员与全端软件安装使用手册.md`（界面变动时同步刷新 `docs/assets/manual/` 截图）；涉及服务端部署、端口或运维脚本变更时同步更新 `docs/05-IT运维部署迁移与排障手册.md`；随后运行 `python server/scripts/build_html_manuals.py` 重新生成单文件离线带图 `.html` 手册（上线时随 `render-download-page.py` 自动刷新 `/var/www/tsdd-download/manual.html`）。
4. **推送至内网 GitLab**：每次变更必须提交并推送至 `gitlab` remote（`ssh://git@192.168.1.18:2222/root/enpu-im.git`）；需要五端重打包时同步推送 `origin` 触发云构建。
5. **输出微信群极简可复制版更新文案（强制格式）**：完成后主动附上一份去技术黑话、极简直奔重点的微信群更新文案，必须同时满足：**① 首行带版本号**（如 `恩普内部通信更新（vX.Y.Z）：`）；**② 零客套废话**（严禁“各位同事好 / 已正式发布 / 现已上线可立即升级”等寒暄套话，只写核心变化与下载/升级入口）；**③ 必须用 ` ```text ` 纯文本代码块包裹输出**（确保一键复制后 `1.`、`2.` 序号完整保留不丢失）。
