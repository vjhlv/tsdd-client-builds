# 恩普内部通信（EnpuIM）版本发布与更新日志强制规范

每次对本仓库进行功能迭代、体验改进、问题修复或发版部署时，**必须严格执行以下 4 项闭环流程**：

1. **更新单一权威版本源**：更新根目录 `RELEASE.json`（递增 `current_version` 与 `version_code`，在 `releases` 首位新增本版本中文更新说明）并同步更新 `CHANGELOG.md`。五端补丁（`clients/patch_*.py`）、服务端（`server/oa/`）与下载页（`server/scripts/render-download-page.py`）均自动以此文件为准。
2. **同步在线更新与下载中心**：上线后确认服务端 `enpu-oa` 已同步更新 `enpu_sys_release` 与原生 `app_version` 表，并重新生成下载中心页面使 `#changelog` 更新记录实时一致。
3. **推送至内网 GitLab**：每次变更必须提交并推送至 `gitlab` remote（`ssh://git@192.168.1.18:2222/root/enpu-im.git`）；需要五端重打包时同步推送 `origin` 触发云构建。
4. **输出微信群更新说明文案**：完成后向用户提供一份适合发微信群、通俗直观、突出业务价值的更新通知文案。
