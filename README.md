# 恩普内部通信（Enpu Internal IM · 方案B 雾光淡蓝）

企业级私有化部署即时通讯系统（基于开源 **WuKongIM v2 + TangSengDaoDao v1.5** 全栈架构），已完成 **Android / iOS / Windows / macOS / 网页端 / 管理后台 / 扫码下载中心** 全端品牌定制与 **五端自建 1v1 WebRTC 实时语音/视频通话**，并提供 **1 分钟一键服务端部署脚本** 与 **GitHub Actions 免费五端云打包流水线**。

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
    CD -->|api.* /v1/rtc/* :18095| RTC["enpu-rtc\n1v1 WebRTC 信令与 ICE 签发"]
    CD -->|minio.* :9000| MINIO["MinIO\n图片/文件/语音存储"]
    C1 -.->|STUN/TURN :3478 & UDP 49160-49200| TURN["coturn\nNAT 穿透与媒体中继"]
    C2 -.->|STUN/TURN :3478 & UDP 49160-49200| TURN

    API --> MYSQL["MySQL 8.0\n用户/群组/关系"]
    API --> REDIS["Redis 7.2\n缓存/会话"]
    API --> MINIO
    API --> WK
```

---

## 新服务器 3 步极速部署

> 适用系统：Debian 11/12/13、Ubuntu 20.04/22.04/24.04（最低配置 **2 核 2G 内存 + 20GB 硬盘**）。
> 部署前请在云厂商防火墙 / 安全组放行入站端口：**`80/tcp`、`443/tcp`、`443/udp`、`5100/tcp`、`3478/tcp+udp`（STUN/TURN）、`49160-49200/udp`（WebRTC 媒体中继）**。

### 五端 1v1 自建 WebRTC 音视频通话

- **零第三方云依赖**：服务端自带轻量 `enpu-rtc`（WebSocket 信令 + 动态 HMAC-SHA1 TURN 临时凭证签发）与本地 `coturn` 中继，全链路私有化部署。
- **五端互通**：Android、iOS、Windows、macOS、网页端均已内置单聊 1v1 实时语音与视频通话（含来电振铃、多端同步取消 `call.handled`、静音/扬声器/前后镜头切换及自动通话摘要记录）。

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
| `server/caddy/Caddyfile.template` | 自动 HTTPS / WSS / 下载站 / 头像反代模板 |
| `server/rtc/` | 1v1 WebRTC 信令与临时 ICE/TURN 凭证签发服务（`enpu-rtc`）与 systemd 模板 |
| `server/dist/` | 预编译好的方案B 网页聊天端与管理后台静态包（免服务器编译，开箱即用） |
| `server/healthcheck.sh` | 一键全链路健康巡检脚本（含 `coturn` 与 `enpu-rtc` 巡检） |
| `server/backup.sh` | 一键热备 MySQL + MinIO 附件 + WuKongIM 数据 + `.env` |
| `server/uninstall.sh` | 带二次确认的安全清理脚本（不触碰同机其他服务） |
| `server/scripts/render-download-page.py` | 自动扫描 `/var/www/tsdd-download` 安装包并生成离线 SVG 二维码下载页 |
| `server/scripts/create-user.sh` | 命令行快速注册员工账号脚本 |
| `clients/` | Android / iOS / Windows / macOS / Web 五端自动化换皮与 WebRTC 音视频模块（`web_rtc/`、`android_rtc/`、`ios_rtc/`） |
| `.github/workflows/build.yml` | GitHub Actions 免费五端客户端一键云打包工作流 |
| `docs/` | 分步安装配置、客户端打包分发与日常运维迁移文档 |

---

## 详细文档导航

1. [01 - 服务端安装与配置完整指南](docs/01-服务端安装与配置完整指南.md)
2. [02 - 客户端定制打包与分发指南](docs/02-客户端定制打包与分发指南.md)
3. [03 - 日常运维、备份迁移与排障手册](docs/03-日常运维备份迁移与排障手册.md)
4. [方案B（雾光淡蓝）品牌视觉规范](brand/DESIGN-SPEC.md)
