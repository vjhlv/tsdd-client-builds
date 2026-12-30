# 恩普内部通信（Enpu Internal IM · 方案B 雾光淡蓝）

企业级私有化部署即时通讯与数字化协同办公系统（基于开源 **WuKongIM v2 + TangSengDaoDao v1.5 + EnpuOA** 全栈架构），已完成 **Android / iOS / Windows / macOS / 网页端 / 管理后台 / 扫码下载中心** 全端品牌定制、**五端自建 1v1 WebRTC 实时语音/视频通话** 与 **企业微信风组织架构、RBAC 权限及自定义审批工作流引擎（`enpu-oa`）**，并提供 **1 分钟一键服务端部署脚本** 与 **GitHub Actions 免费五端云打包流水线**。

---

## 系统架构

```mermaid
flowchart LR
    C1["Android / iOS 原生客户端"] -->|TCP :5100| WK["WuKongIM v2\n消息路由引擎"]
    C1 -->|HTTPS :443| CD["Caddy 网关\n自动 Let's Encrypt HTTPS"]
    C2["Windows / macOS / 网页端"] -->|WSS /ws & HTTPS :443| CD

    CD -->|/ws*| WK
    CD -->|网页端 :18082| WEB["tsdd-web\n方案B 网页聊天端"]
    CD -->|/download/*| DL["离线二维码下载中心\n/var/www/tsdd-download"]
    CD -->|admin.* :18083| MGR["tsdd-manager\n方案B 管理后台"]
    CD -->|api.* :8090| API["tsdd-server\n业务 API 服务"]
    CD -->|/v1/oa/* & /oa-web* :8096| OA["enpu-oa\n组织架构 / RBAC / 审批工作流引擎"]
    CD -->|api.* /v1/rtc/* :8095| RTC["enpu-rtc\n1v1 WebRTC 信令与 ICE 签发"]
    CD -->|minio.* :9000| MINIO["MinIO\n图片/文件/语音存储"]
    C1 -.->|STUN/TURN :3478 & UDP 49160-49600| TURN["coturn\nNAT 穿透与媒体中继"]
    C2 -.->|STUN/TURN :3478 & UDP 49160-49600| TURN
    CD -->|/livekit :7880| LK["enpu-livekit SFU\n25人多人会议与屏幕共享\nTCP :7881 / UDP 50000-50200"]

    API --> MYSQL["MySQL 8.0\n用户/群组/组织/审批台账"]
    API --> REDIS["Redis 7.2\n缓存/会话"]
    API --> MINIO
    API --> WK
    OA --> MYSQL
    OA -->|u_enpu_approval 审批卡片推送| WK
```

---

## 新服务器 3 步极速部署

> 适用系统：Debian 11/12/13、Ubuntu 20.04/22.04/24.04（最低配置 **2 核 2G 内存 + 20GB 硬盘**）。
> 部署前请在云厂商防火墙 / 安全组放行入站端口：**`80/tcp`、`443/tcp`、`443/udp`（若运营商封禁 `80/443`，可改用 `--https-port 8443` 放行 `8443/tcp+udp` 搭配 DNS-01 证书）、`5100/tcp`、`3478/tcp+udp`（STUN/TURN）、`7881/tcp`（LiveKit RTC over TCP）、`49160-49600/udp`（WebRTC TURN 媒体中继）、`50000-50200/udp`（LiveKit 多人音视频媒体直连）**。

### 五端 1v1 与多人自建 WebRTC / LiveKit 音视频会议

- **零第三方云依赖**：服务端自带轻量 `enpu-rtc`（WebSocket 信令 + 动态 HMAC-SHA1 TURN 临时凭证签发）、`enpu-livekit`（开源 LiveKit SFU 零转码转发，最高支持 25 人同时参会与桌面屏幕共享）与本地 `coturn` 中继，全链路私有化部署。
- **全端互通**：Android、iOS、Windows 10/11、Windows 7 兼容版、macOS（arm64/x64）、网页端均已内置单聊 1v1 与群聊多人实时语音/视频通话（含来电振铃、多端同步取消 `call.handled`、静音/扬声器/前后镜头切换及自动通话摘要记录）。

### 企业微信风审批工作流、组织架构与 RBAC 权限管理（`enpu-oa`）

- **12 套开箱即用内置审批**：覆盖请假、加班、出差、外出、补卡、费用报销（明细子表自动求和与人民币大写）、采购申请、用印申请、合同审批、付款申请、通用请示与物品领用，支持提交前实时路径推演（`/preview`）。
- **四步可视化表单与流程设计器**：内置 16 类动态表单控件（含明细子表、日期区间自动折算时长、手写电子签名、关联审批单与图片/附件上传）及卡片式树形流程编排（条件分支 `EXCLUSIVE_BRANCH`、并行会审汇聚 `PARALLEL_BRANCH`、8 种审批人路由策略、`AND` 会签 / `OR` 或签 / `SEQ` 依次审批、节点级表单字段只读/可写/隐藏权限矩阵 `formPerms` 与在途多版本快照隔离）。
- **全流程高级审批动作与 IM 秒级触达**：支持同意（可选手写签名）、驳回、前加签（`BEFORE`）、后加签（`AFTER`）、转交、管理员异常卡点强制干预、退回发起人原地重提或退回指定历史节点、催办限频、评论与撤回；每次流转由官方系统号 `u_enpu_approval`（「审批通知」）向五端推送 `#OA_INST:<id>#` 审批卡片，点击消息即可免登直达审批单详情并实时同步待办红点。
- **企业组织架构与 RBAC + 5 级 DataScope 数据隔离**：支持多级部门树（自动维护 `ancestors` 物化路径与防环校验）、一人多部门（主部门 + 兼职部门）与多级主管、高管号码自动脱敏、离职一键冻结与主管位自动卸任、一键从 IM 同步存量账号；内置三级菜单按钮级 RBAC 权限矩阵与 **5 级 DataScope 数据范围**（全公司 / 自定义部门 / 仅本部门 / 本部门及子孙部门 / 仅本人）驱动的数据驾驶舱与 CSV 台账导出。

### 方式一：零域名模式（自动通过 `sslip.io` 签发免费 HTTPS 证书，最快 1 分钟上线）

```bash
git clone https://github.com/vjhlv/tsdd-client-builds.git /opt/enpu-im
cd /opt/enpu-im
sudo bash server/install.sh
```

### 方式二：自有企业域名模式（推荐正式环境使用）

先在 DNS 服务商添加 4 条 A 记录指向服务器公网 IP：`im.enpu.com`、`api.im.enpu.com`、`admin.im.enpu.com`、`minio.im.enpu.com`，然后执行：

```bash
git clone https://github.com/vjhlv/tsdd-client-builds.git /opt/enpu-im
cd /opt/enpu-im
sudo bash server/install.sh --domain im.enpu.com --email ops@enpu.com
```

### 方式三：运营商封禁 80/443 或纯内网场景（v1.5.9+）

- **固定公网 IP 封禁 `80/443`（非标端口 `:8443` + DNS-01 通配符证书直连）**：
  ```bash
  sudo bash server/install.sh --domain im.enpu.com --https-port 8443 \
    --tls-cert /etc/caddy/certs/im.enpu.com.crt \
    --tls-key /etc/caddy/certs/im.enpu.com.key --email ops@enpu.com
  ```
- **纯内网单 IP 免域名 HTTPS 部署**（自动启用 Caddy Local CA 并导出 `enpu-internal-ca.crt`）：
  ```bash
  sudo bash server/install.sh --ip 192.168.10.50 --lan-ip 192.168.10.50
  ```

### 部署完成后验证与创建首批账号

```bash
# 1. 全链路巡检（容器、数据库、API、TCP 5100、WSS 101、HTTPS 200）
sudo bash /opt/enpu-im/server/healthcheck.sh

# 2. 快速创建员工账号（手机号 密码 昵称）
sudo bash /opt/enpu-im/server/scripts/create-user.sh 13800000001 Enpu2026! 测试员工A
sudo bash /opt/enpu-im/server/scripts/create-user.sh 13800000002 Enpu2026! 测试员工B
```

---

## 目录结构说明

| 目录 / 文件 | 用途说明 |
| :--- | :--- |
| `brand/` | 恩普内部通信（方案B · 雾光淡蓝）设计规范与 1024×1024 无损矢量 SVG Logo |
| `server/install.sh` | 服务端一键幂等安装脚本（自动装 Docker/Caddy、2GB Swap 保护、随机密码、部署前端与 HTTPS） |
| `server/docker-compose.yaml` | 针对 2GB+ 内存优化的 7 容器编排配置 |
| `server/.env.example` | 环境变量配置模板与逐项中文注释（真实 `.env` 不入库，仅存于服务器 `/opt/tsdd/.env`） |
| `server/caddy/Caddyfile.template` | 自动 HTTPS / WSS / OA 工作台与 API (`/v1/oa/*`, `/oa-web*`) / 下载站 / 头像反代模板 |
| `server/oa/` | 企业组织架构、RBAC + 5 级 DataScope 权限与自定义审批工作流引擎（`enpu-oa` FastAPI 微服务、预编译 `web_dist/` 静态前端与 `tests/` 自动化测试套件） |
| `server/rtc/` | 1v1 WebRTC 信令与临时 ICE/TURN 凭证签发服务（`enpu-rtc`）与 systemd 模板 |
| `server/dist/` | 预编译好的方案B 网页聊天端与管理后台静态包（免服务器编译，开箱即用） |
| `server/healthcheck.sh` | 一键全链路健康巡检脚本（含 `coturn`、`enpu-rtc` 与 `enpu-oa` 巡检） |
| `server/backup.sh` | 一键热备 MySQL（含 IM 与 OA 全表）+ MinIO 附件 + WuKongIM 数据 + `oa/uploads` 审批附件 + `.env` |
| `server/uninstall.sh` | 带二次确认的安全清理脚本（自动停用清理容器与 `enpu-oa`/`enpu-rtc` 服务，不触碰同机其他服务） |
| `server/scripts/render-download-page.py` | 自动扫描 `/var/www/tsdd-download` 安装包并生成离线 SVG 二维码下载页 |
| `server/scripts/create-user.sh` | 命令行快速注册员工账号脚本 |
| `clients/oa_web/` | 企业微信风 OA 审批工作台、四步可视化流程设计器、企业通讯录与组织权限管理前端源码（React + TypeScript + Vite） |
| `clients/` | Android / iOS / Windows / macOS / Web 五端自动化换皮、WebRTC 音视频模块（`*_rtc/`）与免登 OA 原生桥接模块（`web_oa/`、`android_oa/`、`ios_oa/`） |
| `.github/workflows/build.yml` | GitHub Actions 免费全平台客户端一键云打包工作流（含 Android / iOS / Windows 10·11 / Windows 7 32·64位兼容版 / macOS arm64·x64 / Web） |
| `docs/` | 分步安装配置、客户端打包分发与日常运维迁移文档 |

---

## 详细文档导航

1. [01 - 服务端安装与配置完整指南](docs/01-服务端安装与配置完整指南.md)
2. [02 - 客户端定制打包与分发指南](docs/02-客户端定制打包与分发指南.md)
3. [03 - 日常运维、备份迁移与排障手册](docs/03-日常运维备份迁移与排障手册.md)
4. [04 - 管理员与全端软件安装使用手册（业务管理与员工安装图文版）](docs/04-管理员与全端软件安装使用手册.md) · [单文件离线带图 HTML 版](docs/04-管理员与全端软件安装使用手册.html)
5. [05 - IT 运维部署、迁移与排障手册（服务器与网络运维专版）](docs/05-IT运维部署迁移与排障手册.md) · [单文件离线带图 HTML 版](docs/05-IT运维部署迁移与排障手册.html)
6. [06 - 物理服务器（Debian 13）上线演练与网络安全方案](docs/06-物理服务器Debian13上线演练与网络安全方案.md) · [单文件离线带图 HTML 版](docs/06-物理服务器Debian13上线演练与网络安全方案.html)
7. [方案B（雾光淡蓝）品牌视觉规范](brand/DESIGN-SPEC.md)
