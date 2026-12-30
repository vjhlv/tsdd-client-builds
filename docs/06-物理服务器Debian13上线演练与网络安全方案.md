# 06 - 恩普内部通信（EnpuIM v1.5.9）物理服务器（Debian 13）上线演练与网络安全方案

> **适用对象**：企业 IT 运维工程师、网络与安全管理员、机房交付负责人  
> **目标硬件基线**：**浪潮 NF5280M5**（2U 机架式 / Intel Xeon Silver 4210 10核20线程 / 32GB ECC / 480GB SSD + 4TB SAS × 2 + EP400 阵列卡 / 800W 单电源）  
> **目标操作系统**：**Debian 13 (Trixie) 64-bit Server**（无桌面最小化安装）  
> **示例约定（零真实生产泄密）**：本文统一采用示例域名 `im.enpu.com`、RFC 5737 示例公网 IP `203.0.113.88` 与示例机房内网 IP `192.168.10.50`，实际交付时按贵司网络规划替换。  
> **配套手册**：业务后台与全端安装请查阅 [**《04 - 管理员与全端软件安装使用手册》**](./04-管理员与全端软件安装使用手册.md)；日常运维与迁移排障速查请查阅 [**《05 - IT 运维部署、迁移与排障手册》**](./05-IT运维部署迁移与排障手册.md)。

---

## 目录

1. [本次物理机上线模拟演练总结（揪出并已修复的 7 大真实隐患对照表）](#一本次物理机上线模拟演练总结揪出并已修复的-7-大真实隐患对照表)
2. [浪潮 NF5280M5 硬件初始化与 Debian 13 (Trixie) 装机分区规范](#二浪潮-nf5280m5-硬件初始化与-debian-13-trixie-装机分区规范)
3. [Debian 13 后系统调优与加固（optimize-and-harden-debian13.sh）](#三debian-13-后系统调优与加固serverscriptsoptimize-and-harden-debian13sh)
4. [企业本地机房三大网络架构方案（含架构图与端口映射表）](#四企业本地机房三大网络架构方案含架构图与端口映射表)
5. [五层纵深安全与防攻击体系](#五五层纵深安全与防攻击体系)
6. [最容易忽视的 6 大物理机实战盲区与到货 30 分钟极速割接 SOP](#六最容易忽视的-6-大物理机实战盲区与到货-30-分钟极速割接-sop)

---

> **运营商封禁 80/443 实战方案（v1.5.9 已内置支持）**：若机房运营商默认封禁入站 `80/443` 且不予放开，可使用 Cloudflare DNS-01 签发 Let's Encrypt 通配符证书（`im.<域名>` + `*.im.<域名>`），保持 `im` / `api.im` / `admin.im` / `minio.im` 4 条解析为 **DNS Only（灰色云朵）** 以确保国内直连低延迟，并执行：
> `sudo bash server/install.sh --ip <公网IP> --lan-ip <内网IP> --domain im.<域名> --https-port 8443 --tls-cert /etc/caddy/certs/im.<域名>.crt --tls-key /etc/caddy/certs/im.<域名>.key --email ops@<域名>`
> 可在独立跳转域名 `chat.<域名>` 上开启 Cloudflare 代理并配置 302 跳转至 `https://im.<域名>:8443`，兼顾免端口访问入口与直连性能。

## 一、本次物理机上线模拟演练总结（揪出并已修复的 7 大真实隐患对照表）

在物理机到货前，我们对浪潮 NF5280M5（32GB 内存 + 480G SSD + 4TB SAS×2 RAID1 + Debian 13）进行了端到端全链路自动化部署、NAT 双 IP 穿透、软链热备、防攻击压测与硬件故障混沌演练，提前揪出并根治了以下 **7 大真实生产隐患**：

| 序号 | 隐患领域 | 演练暴露的真实问题 | 业务影响（不修的后果） | 已落地的工程级修复方案 |
| :--- | :--- | :--- | :--- | :--- |
| **1** | **Debian 13 软件源兼容** | Debian 13 (Trixie) 已正式移除旧包 `lsb-release`；`install.sh` 原先在 `apt-get install` 中硬依赖 `lsb-release` | 到货执行一键安装脚本第 1 分钟即报 `Package 'lsb-release' has no installation candidate` 直接中止 | 从 `server/install.sh` 彻底移除 `lsb-release`，补充 `chrony` 时钟同步与容错安装 `python3-segno \|\| true`；`server/oa/requirements.txt` 保持 Python 3.11~3.13 兼容 `>=` 区间并补齐 `segno>=1.6.0` |
| **2** | **RAID1 软链漏备份空壳** | 物理机冷热分离时 `/opt/tsdd/miniodata` 软链指向 `/data/enpu-miniodata`，`backup.sh` 原 `tar -czf` 仅打包了软链指针而非真实附件 | 看似每天凌晨备份成功，实则备份包只有几 KB，一旦 SSD 故障还原时所有聊天图片与审批附件全部丢失 | 升级 `server/backup.sh` 为 `tar -czhf`（`-h` 解引用真实文件），新增备份前剩余空间检查、自动生成 `.sha256` 校验文件，以及 `.env` 级 `BACKUP_NAS_DIR` / `BACKUP_REMOTE_SYNC_CMD` 3-2-1 异机同步钩子 |
| **3** | **企业 NAT 双 IP 音视频穿透** | 本地物理机位于企业出口防火墙 NAT 后（网卡只有内网 IP `192.168.10.50`），原 `coturn` 仅配置单公网 IP | 外网 4G/5G 同事与公司内网同事发起 1v1 音视频或弱网中继时黑屏、无声或接通秒断 | `server/install.sh` 新增 `--lan-ip` 与自动主网卡内网 IP 探测，当 `PUBLIC_IP != LAN_IP` 时自动生成 `COTURN_EXTERNAL_IP=<公网IP>/<内网IP>` 并写入 `turnserver.conf` |
| **4** | **内网回流（Hairpin NAT）巡检误报** | 部分企业路由器未开 Hairpin NAT，物理机在机房内直接 `curl https://im.enpu.com` 会被路由器丢弃 | 业务其实完全正常，但 `healthcheck.sh` 误判 HTTPS 服务宕机，误导值班运维反复重启服务 | 升级 `server/healthcheck.sh`：先用 `curl --resolve "${DOMAIN}:443:127.0.0.1"` 精确核验本机 Caddy 与证书链路，再附带探测公网回流；若仅回流不通则报 `[WARN]` 并明确指引开启 Hairpin NAT / 内网 Split-DNS |
| **5** | **OA 后台爆破与 RTC Token 防刷** | `POST /v1/oa/auth/admin-login` 原先无错密锁定；`enpu-rtc` 对恶意高频无效 Token 每次都穿透查询底层 `TSDD_INTERNAL_API` | 暴露在公网的管理后台易遭字典暴力撞库；恶意脚本遍历 RTC Token 会放大拖垮内部业务 API | ① OA 管理登录新增线程安全滑动窗口限流：严格校验受信代理防伪造 `X-Forwarded-For`，5 分钟错密 5 次锁定 15 分钟返回 `HTTP 429` + `Retry-After` 并输出 `[SECURITY][ADMIN_LOGIN_FAIL]`；② RTC 新增无效 Token 按 IP 限流（60 秒 15 次锁定 300 秒）与单 UID 最大 12 条并发 WebSocket 限制，输出 `[SECURITY][RTC_AUTH_FAIL]` |
| **6** | **Caddy 安全头与五端 iframe 兼容坑** | 网关默认暴露 `Server: Caddy` 指纹、未阻断 `/.env*` `/.git*` `/*.php` 扫描；同时若运维盲目全局加 `X-Frame-Options: DENY` 会炸毁五端内嵌页面 | 扫描器持续探测敏感路径；若误在主站加 `X-Frame-Options`，桌面端 Electron (`file://`) 与手机端 WebView 嵌入的 `/oa-web/` 与 `/rtc-web/` 会**直接白屏** | 在 `Caddyfile.template` 统一引入 `(enpu_security)`：隐藏 `Server`、拦截扫描探针返回 `403`、限制请求体 `100MB`、补齐 `nosniff` / `Referrer-Policy` / `Permissions-Policy`；**明文红线禁止在主站（`im.enpu.com` 对应站点块）设置 `X-Frame-Options`**，仅在 API 站（`api.im.enpu.com` 对应站点块）加 `X-Frame-Options "DENY"` |
| **7** | **UDP 25MB 调优与硬件 RAID/UPS 静默故障** | Linux 默认 UDP 缓冲区仅 `212KB`；物理机 800W 单电源断电或 4TB RAID1 坏掉 1 块盘时，操作系统不会主动通知管理员 | 25 人高清会议与屏幕共享出现花屏卡顿；RAID1 静默降级数月无人知晓，直到第二块盘损坏造成毁灭性丢数 | 新增 `server/scripts/optimize-and-harden-debian13.sh`（25MB UDP 缓冲/BBR/65535 文件句柄/`DOCKER-USER` 防绕过/`fail2ban`）与 `server/scripts/ops-watchdog.sh`（每 5 分钟巡检 RAID/磁盘/UPS/服务/证书，故障直接推送至管理员恩普聊天窗口） |

---

## 二、浪潮 NF5280M5 硬件初始化与 Debian 13 (Trixie) 装机分区规范

### 2.1 BIOS 电源策略与虚拟化检查

服务器上架通电后，按 **`Del`** 或 **`F2`** 进入浪潮 NF5280M5 BIOS，核对以下 4 项关键配置：

1. **来电自启（配合 UPS 必配）**：
   - 路径：`Power Management` / `Server Management` → **`Restore AC Power Loss`** 设为 **`Power On`**（或 `Last State`）。
   - **作用**：当机房停电由 UPS 触发服务器优雅关机后，来电恢复供电时服务器自动开机并拉起全部 Docker 容器与 `systemd` 服务，无需人工半夜跑机房按电源键。
2. **CPU 性能与虚拟化**：
   - `Intel VT-x` / `VT-d` 保持 **`Enabled`**；
   - `Power Policy` 建议设为 **`Performance`** 或 `Balanced Performance`，避免会议高峰期 CPU 降频抖动。
3. **引导模式**：
   - 推荐统一使用 **UEFI** 引导（原生支持 >2TB GPT 磁盘分区，规避 Legacy MBR 的 2TB 限制）。
4. **风扇策略**：
   - 独立弱电间/机房保持默认 `Standard` 或 `Optimal` 自动温控，切勿强行降速导致 RAID 卡芯片过热。

### 2.2 iBMC / IPMI 带外管理口安全隔离规范

浪潮 NF5280M5 机身背面带有独立的 **iBMC（IPMI）专用网口**，可远程开关机、查看硬盘告警灯和挂载 ISO 装机。必须严格遵守以下安全红线：

- **严禁将 iBMC 网口映射到公网或暴露在公网 IP 上**（带外管理口历来是勒索攻击首要目标）。
- 接入公司独立运维管理 VLAN（例如 `192.168.10.250/24`，网关不放通外网出入口），仅允许 IT 运维工作站或内网跳板机访问。
- 首次开机立即修改 iBMC 默认密码（至少 14 位大小写+数字+符号），并在 iBMC 内开启硬盘/电源/风扇 SNMP 或邮件告警。

### 2.3 EP400 阵列卡硬盘规划（冷热分离 + 镜像冗余）

开机自检出现 RAID 卡提示时按 **`Ctrl+R`** 或在 BIOS `Device Manager` 进入 **EP400 阵列卡管理界面**，按如下方案划分逻辑卷：

| 逻辑卷 | 物理磁盘 | RAID 级别 | 实际可用容量 | 文件系统与挂载点 | 承载业务数据与设计理由 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **VD0（系统与热数据盘）** | `480GB SSD × 1` | **Single Disk / JBOD**（或单盘 RAID0） | 约 `447 GB` | `ext4` → `/`（含 `/var/lib/docker`、`/opt/tsdd/mysqldata`） | 承接 Debian 13 系统、Docker 镜像、MySQL 8.0、Redis 7.2、WuKongIM 高频随机 IOPS 读写；**因单块 SSD 无硬件冗余，务必依赖每日凌晨热备落盘至下方 RAID1 阵列**（后续预算允许时建议再加 1 块 480GB SSD 组 RAID1） |
| **VD1（大容量安全盘）** | `4TB SAS × 2` | **硬件 RAID 1（镜像）** | 约 `3.63 TB` | **`XFS`** → `/data` | 承接 MinIO 聊天图片/语音/大文件附件（`/data/enpu-miniodata`）与每日全量热备（`/data/enpu-backups`）；任意损坏 1 块 4TB 硬盘业务零中断、数据零丢失；写入策略若有 BBU/超级电容开 `Write Back`，无电容务必设 `Write Through` 防断电丢缓存 |

### 2.4 Debian 13 (Trixie) 装机规范与分区命令

1. **下载官方镜像**：使用 `debian-13.x.x-amd64-netinst.iso`（或 DVD-1 ISO）通过 iBMC 虚拟光驱或 U 盘引导。
2. **网络配置**：装机阶段直接配置机房固定内网静态 IP（如 `192.168.10.50/24`，网关 `192.168.10.1`，DNS `223.5.5.5 119.29.29.29`）。
3. **系统盘分区（480GB SSD）**：
   - `/boot/efi`：`512 MB`（EFI System Partition）
   - `swap`：`4 GB`（32GB 内存配 4GB 应急交换空间即可）
   - `/`：剩余全部空间（约 `442 GB`，格式 `ext4`，不单独拆小 `/var` 避免 Docker 镜像撑爆）
4. **软件包选择（Software selection）**：
   - **仅勾选**：`[x] SSH server` 与 `[x] standard system utilities`；
   - **取消勾选**：所有桌面环境（GNOME/Xfce/KDE）和 Web/Print Server（防止抢占 80/443 端口）。
5. **装机后初始化 4TB RAID1 并建立冷热分离软链**（在首次执行 `install.sh` **之前**执行）：

```bash
# 1. 确认 4TB RAID1 块设备名称（示例为 /dev/sdb，请以 lsblk 实测结果为准，切勿格式化系统盘！）
lsblk -o NAME,SIZE,MODEL,FSTYPE,MOUNTPOINT

# 2. 创建 GPT 分区表并格式化为 XFS（适合海量 MinIO 附件与大备份包）
sudo apt-get update && sudo apt-get install -y xfsprogs parted
sudo parted -s /dev/sdb mklabel gpt
sudo parted -s /dev/sdb mkpart primary xfs 0% 100%
sudo mkfs.xfs -f -L enpu_data /dev/sdb1

# 3. 通过 UUID 永久写入 /etc/fstab（禁用 atime 提升磁盘性能，nofail 避免极端情况卡死开机）
sudo mkdir -p /data
DATA_UUID=$(sudo blkid -s UUID -o value /dev/sdb1)
echo "UUID=${DATA_UUID} /data xfs defaults,noatime,nofail 0 2" | sudo tee -a /etc/fstab
sudo mount -a
df -h / /data

# 4. 建立冷热分离软链（MinIO 附件与每日备份自动落盘至 4TB SAS RAID1）
sudo mkdir -p /data/enpu-miniodata /data/enpu-backups /opt/tsdd
sudo ln -sfn /data/enpu-miniodata /opt/tsdd/miniodata
sudo ln -sfn /data/enpu-backups /opt/tsdd-backups
ls -la /opt/tsdd/miniodata /opt/tsdd-backups
```

### 2.5 到货一键预检（`server/scripts/preflight-check.sh`）

拉取仓库代码后，在正式安装前先跑一次体检脚本，确认系统版本、内存、`/data` 挂载、时钟、端口占用、内核 UDP 缓冲区与 DNS 解析全部就绪：

```bash
git clone https://github.com/vjhlv/tsdd-client-builds.git /opt/enpu-im
cd /opt/enpu-im

# 实机上线前体检（替换为贵司真实域名、公网 IP 与内网 IP）
sudo bash server/scripts/preflight-check.sh \
  --domain im.enpu.com \
  --public-ip 203.0.113.88 \
  --lan-ip 192.168.10.50
```

> **离线预演提示**：在未拿到实体机前，也可以带 `--dry-run` 与 `MOCK_OS_ID=debian MOCK_OS_VERSION=13 MOCK_MEM_MB=32768 MOCK_CPU_CORES=20` 在任意终端提前验证检查逻辑。

---

## 三、Debian 13 后系统调优与加固（`server/scripts/optimize-and-harden-debian13.sh`）

装好系统并完成基础验证后，执行仓库自带的一键调优与加固脚本 `server/scripts/optimize-and-harden-debian13.sh`。该脚本专门针对 **Debian 13 + 32GB ECC 物理机 + 25 人 LiveKit 多人视频会议**做了内核与服务级深度优化：

### 3.1 逐项优化说明与核心参数字典

| 优化模块 | 落盘配置文件 / 服务 | 关键参数值 | 为什么要改（不改的风险） |
| :--- | :--- | :--- | :--- |
| **25MB UDP 音视频缓冲区** | `/etc/sysctl.d/99-enpu-im.conf` | `net.core.rmem_max = 26214400`<br>`net.core.wmem_max = 26214400`<br>`net.core.rmem_default = 1048576`<br>`net.core.wmem_default = 1048576`<br>`net.ipv4.udp_rmem_min = 16384`<br>`net.ipv4.udp_wmem_min = 16384` | Linux 默认 `rmem_max` 仅 `212KB`，25 人视频会议叠加 1080p 桌面屏幕共享瞬间爆发海量 UDP RTP 包，默认缓冲会直接丢包导致画面马赛克与声音断续；调至 **25MB** 对齐 LiveKit 官方生产建议 |
| **TCP BBR 与网络抗洪** | `/etc/sysctl.d/99-enpu-im.conf` | `net.core.default_qdisc = fq`<br>`net.ipv4.tcp_congestion_control = bbr`<br>`net.ipv4.tcp_syncookies = 1`<br>`net.core.somaxconn = 8192`<br>`net.ipv4.tcp_max_syn_backlog = 8192`<br>`net.ipv4.conf.all.rp_filter = 1`<br>`net.ipv4.conf.all.accept_redirects = 0` | 启用 Google **BBR** 显著提升外地出差 4G/5G 弱网下下载大文件与聊天连接稳定性；开启 `tcp_syncookies` 与反向路径校验 `rp_filter` 抵御 SYN Flood 与 IP 欺骗攻击 |
| **内存与句柄扩容** | `/etc/sysctl.d/99-enpu-im.conf`<br>`/etc/security/limits.d/99-enpu-im.conf` | `vm.swappiness = 10`<br>`fs.file-max = 2097152`<br>`fs.inotify.max_user_watches = 524288`<br>`* soft/hard nofile 65535` | `swappiness=10` 让 32GB ECC 内存优先驻留 MySQL InnoDB 缓冲池和 WuKongIM 索引，减少磁盘换页抖动；`nofile=65535` 支撑千级并发长连接与 RTC/LiveKit 媒体套接字（同步写入 `enpu-rtc.service` / `enpu-livekit.service` 的 `LimitNOFILE=65535`） |
| **系统日志容量封顶** | `/etc/systemd/journald.conf.d/99-enpu-im.conf` | `SystemMaxUse=1G`<br>`MaxRetentionSec=30day` | 防止高频访问或异常报错日志无限膨胀，长期运行后把 480GB SSD 根分区写满导致 MySQL 锁死 |
| **SSD 寿命与性能** | `fstrim.timer` (`systemd`) | 每周自动对 SSD 执行 `fstrim` | 保持 480GB 系统盘 SSD 持续高写入 IOPS，延长闪存颗粒寿命 |
| **精确时钟同步** | `chrony` (`systemd`) | 毫秒级 NTP 对时 | 防止服务器时钟漂移导致 `coturn` 临时 HMAC 凭证失效（音视频秒断）、LiveKit JWT 验签失败或 TLS 证书报未生效 |
| **防火墙与防爆破联动** | UFW / `DOCKER-USER` + `/etc/fail2ban/jail.d/99-enpu-im.local` | 封死内部数据库/业务端口被 Docker 绕过；联动拦截 SSH、OA 后台与 RTC 恶意源 IP | 详见 [第 5 章 五层纵深安全与防攻击体系](#五五层纵深安全与防攻击体系) |

### 3.2 执行方式（支持先 `--dry-run` 预演再实机落地）

```bash
cd /opt/enpu-im

# 1. 先演练审查即将生成的全部配置文件（免 root，不改宿主机任何配置）
bash server/scripts/optimize-and-harden-debian13.sh \
  --dry-run /tmp/enpu-harden-preview \
  --ssh-port 22 \
  --ssh-allow-cidr 192.168.10.0/24

# 2. 确认无误后在物理机实机应用（--apply-firewall 将同步落盘 UFW 与 DOCKER-USER 规则）
sudo bash server/scripts/optimize-and-harden-debian13.sh \
  --apply-firewall \
  --ssh-port 22 \
  --ssh-allow-cidr 192.168.10.0/24

# 3. 验收生效结果
sysctl net.core.rmem_max net.ipv4.tcp_congestion_control vm.swappiness
systemctl is-active chrony fstrim.timer fail2ban
```

---

## 四、企业本地机房三大网络架构方案（含架构图与端口映射表）

企业本地机房的网络出口条件各不相同，下面提供 **3 套经过验证的标准架构方案**。请根据贵司宽带/专线是否拥有**固定公网 IP** 及**是否开放 80/443 入站端口**选择对应方案。

```mermaid
flowchart TB
    subgraph PLAN_A["方案 A（首选）：固定公网 IP + 出口防火墙端口映射 + Hairpin NAT/Split-DNS"]
        A_EXT["外网出差员工 (4G/5G)"] -->|"im.enpu.com -> 203.0.113.88"| A_FW["企业出口防火墙/路由器\nNAT 端口映射 + Hairpin NAT"]
        A_LAN["公司内网办公电脑/Wi-Fi"] -->|"Split-DNS 直接解析 192.168.10.50\n或经路由器 Hairpin NAT 回流"| A_FW
        A_FW -->|"80/443/5100/3478/7881 + UDP 媒体段"| A_SRV["浪潮 NF5280M5 (192.168.10.50)\n双 IP NAT: 203.0.113.88/192.168.10.50"]
    end

    subgraph PLAN_B["方案 B（兜底）：运营商封 80/443 或无固定公网 IP（轻量云入口 + WireGuard 隧道）"]
        B_USR["全体公网/外网员工"] -->|"HTTPS 443 / TCP 5100"| B_ECS["现有轻量云主机 2C2G\n公网入口（隐藏机房真实 IP）"]
        B_ECS <==>|"WireGuard 加密隧道\n10.88.0.1 <-> 10.88.0.2"| B_SRV["浪潮 NF5280M5 本地机房\n全量计算 + 4TB SAS RAID1 存储"]
    end

    subgraph PLAN_C["方案 C（专网隔离）：纯内网 / 政企 VPN 专网"]
        C_USR["办公内网 / SSL VPN 客户端"] -->|"内网 DNS -> 192.168.10.50"| C_SRV["浪潮 NF5280M5\nDNS-01 泛域名证书 / 内网 CA"]
    end
```

### 4.1 方案 A（首选 · 企业固定公网 IP + 出口防火墙端口映射 / DMZ）

**适用条件**：企业已办理运营商固定公网 IP 专线（且 `80/443` 端口未被运营商封禁），推荐上行带宽 **≥ 30~50 Mbps**（支撑 25 人高清会议与屏幕共享）。

#### （1）企业出口防火墙 / 路由器端口映射清单

在企业防火墙（华为 USG / 深信服 / 飞塔 / 爱快 / RouterOS）配置以下精确的 **目的地址转换（DNAT / 虚拟服务器）**，目标内网主机固定为 `192.168.10.50`（**严禁把整机所有端口裸奔 DMZ 暴露，更严禁映射 22/3306/6379/5001/7880/8090/8095/8096/9000**）：

| 公网端口 | 协议 | 内网目标地址:端口 | 对应服务 | 是否必需 | 说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `80` | TCP | `192.168.10.50:80` | Caddy ACME | **必须** | Let's Encrypt HTTP-01 自动签发/续期证书及自动跳转 HTTPS |
| `443` | TCP + UDP | `192.168.10.50:443` | Caddy 统一入口 | **必须** | 网页端、OA 后台、下载站、API、MinIO、WSS 聊天与 HTTP/3 |
| `5100` | TCP | `192.168.10.50:5100` | WuKongIM v2 | **必须** | Android / iOS 原生手机端长连接消息通道 |
| `3478` | TCP + UDP | `192.168.10.50:3478` | `coturn` | **音视频必须** | STUN/TURN 1v1 音视频穿透与中继控制端口 |
| `7881` | TCP | `192.168.10.50:7881` | `enpu-livekit` | **多人会议必须** | LiveKit SFU 多人会议 RTC over TCP 弱网兜底端口 |
| `49160-49600` | UDP | `192.168.10.50:49160-49600` | `coturn` 媒体段 | **音视频必须** | WebRTC TURN 媒体中继动态端口段（与 `turnserver.conf` 一致） |
| `50000-50200` | UDP | `192.168.10.50:50000-50200` | `enpu-livekit` 媒体段 | **多人会议必须** | LiveKit SFU 多人语音、视频与屏幕共享直连媒体端口段 |

#### （2）双 IP NAT 自动穿透部署命令

在公网 DNS 添加 4 条 A 记录（`im.enpu.com`、`api.im.enpu.com`、`admin.im.enpu.com`、`minio.im.enpu.com` → `203.0.113.88`）后，执行以下命令一键安装：

```bash
cd /opt/enpu-im
sudo bash server/install.sh \
  --domain im.enpu.com \
  --ip 203.0.113.88 \
  --lan-ip 192.168.10.50 \
  --email ops@enpu.com \
  --skip-swap
```

- 脚本会自动将 `LAN_IP=192.168.10.50` 写入 `/opt/tsdd/.env`，并把 `/etc/turnserver.conf` 中的 `external-ip` 自动配置为 **`203.0.113.88/192.168.10.50`**，确保内外网混合参会时 SDP 候选地址精确穿透。

#### （3）公司内网访问必配：Hairpin NAT（内网回流）或内网 Split-Horizon DNS（极其关键！）

> **常见痛点**：端口映射配好后，用手机 5G 流量测试一切正常，但回到公司连上办公 Wi-Fi 或网线却打不开 `https://im.enpu.com`！这是因为公司内网电脑把 `im.enpu.com` 解析到了公司自己的出口公网 IP `203.0.113.88`，如果路由器不支持或未开回流，数据包会被出口防火墙直接丢弃。

提供 **两种标准解法**（**优先推荐做法 1：Split-Horizon DNS**，内网音视频和传大文件可跑满千兆局域网且不占出口防火墙性能）：

- **做法 1（强烈推荐）：公司内网 DNS 劫持（Split-Horizon DNS）**
  - 在公司内网 DNS 服务器（如 **Windows Server AD DNS**、**爱快/RouterOS 静态 DNS**、**华为/深信服 DNS 代理** 或 **dnsmasq**）添加 4 条内网解析记录：
    - `im.enpu.com` → `192.168.10.50`
    - `api.im.enpu.com` → `192.168.10.50`
    - `admin.im.enpu.com` → `192.168.10.50`
    - `minio.im.enpu.com` → `192.168.10.50`
  - **效果**：员工在公司连办公网时，所有文字、100MB 审批附件和 25 人视频会议全部走千兆局域网直连 `192.168.10.50`，丝滑零延迟；走出公司切 4G/5G 时自动走公网 DNS 访问 `203.0.113.88`，无缝切换且证书域名完全一致！
  - **验证命令**（在办公电脑 CMD / 终端执行）：
    ```bash
    nslookup im.enpu.com
    # 预期返回：Address: 192.168.10.50
    ```
- **做法 2（备选）：在出口防火墙开启 Hairpin NAT（NAT Loopback / 双向 NAT / 域内 NAT）**
  - **爱快 / OpenWrt / 华硕 / TP-Link 企业路由**：在端口映射页面勾选「**开启内网回流（NAT Loopback）**」。
  - **华为 USG / 飞塔防火墙**：除入向 DNAT 外，新增一条针对「源地址=`办公内网段`、目的地址=`192.168.10.50`」的源地址转换（Easy-IP / SNAT），使回包经防火墙正确转发回办公终端。

---

### 4.2 方案 B：运营商封禁 80/443 或无固定公网 IP 的两套实战方案

**适用条件**：企业固定公网 IP 被运营商机房默认封禁 `80/443` 入站端口，或者仅拥有动态公网 IP / 大内网 NAT（无独立固定公网 IP）。

#### （1）方案 B1（有固定公网 IP 但封 `80/443` · 首选公网直连）
无需经过云服务器中转流量，零额外带宽瓶颈，国内直连延迟低于 `20ms`：
1. 在服务器放行 `8443/tcp` 与 `8443/udp`（以及 `5100/tcp`、`3478/tcp+udp`、`7881/tcp`、`49160-49600/udp`、`50000-50200/udp`）；
2. 通过 **DNS-01**（如 Cloudflare DNS API）签发真实受信任的 **Let's Encrypt 通配符证书**（`im.enpu.com` + `*.im.enpu.com`），部署至 `/etc/caddy/certs/`（`root:caddy`，私钥 `0640`）；
3. **DNS 解析防绕行**：在 Cloudflare 中将 `im`、`api.im`、`admin.im`、`minio.im` 4 条 `A` 记录保持为 **仅 DNS（灰色云朵）** 国内直连；如需免端口访问入口，仅在独立跳转域名（如 `chat.enpu.com`）开启橙色云朵代理并配置 `302` 跳转至 `https://im.enpu.com:8443`；
4. 执行 `sudo bash server/install.sh --domain im.enpu.com --ip 203.0.113.88 --lan-ip 203.0.113.88 --https-port 8443 --tls-cert /etc/caddy/certs/im.enpu.com.crt --tls-key /etc/caddy/certs/im.enpu.com.key --email ops@enpu.com --skip-swap`，并使用 `api_url="https://api.im.enpu.com:8443"` 编译全平台六端安装包。

#### （2）方案 B2（无固定公网 IP · 轻量云入口 + WireGuard 四层隧道兜底）

**架构思路**：保留现有 **轻量云主机（2C2G）** 作为纯公网流量入口，在云主机与本地浪潮 NF5280M5 之间建立加密 **WireGuard 四层直通隧道**（或 FRP）：
- **免端口体验**：员工依然访问标准 `https://im.enpu.com`，无需任何非标端口号；
- **隐藏源站抗攻击**：公网 DNS 仅指向云主机 IP，公司机房真实宽带 IP 完全不对外暴露，天然抵御针对企业宽带的直接扫描与攻击；
- **计算与 4TB 存储留在机房**：MySQL、WuKongIM、OA、MinIO 与 4TB RAID1 备份全部运行在公司本地浪潮物理机上，云主机仅做轻量加密转发。

#### WireGuard 隧道核心配置参考

```ini
# ① 轻量云主机（公网入口）：/etc/wireguard/wg0.conf
[Interface]
Address = 10.88.0.1/24
ListenPort = 51820
PrivateKey = <云主机私钥>

[Peer]
# 浪潮物理机（支持动态公网 IP，物理机主动保活连向云主机）
PublicKey = <物理机公钥>
AllowedIPs = 10.88.0.2/32
```

```ini
# ② 浪潮 NF5280M5（本地机房物理机）：/etc/wireguard/wg0.conf
[Interface]
Address = 10.88.0.2/24
PrivateKey = <物理机私钥>

[Peer]
PublicKey = <云主机公钥>
Endpoint = 203.0.113.88:51820
AllowedIPs = 10.88.0.1/32
PersistentKeepalive = 25
```

- **转发分工**：
  - 云主机侧 Caddy（或 `iptables`/`nftables` 四层 DNAT）将 `80/443`、`5100/tcp` 经 `10.88.0.2` 透明转发至浪潮物理机；
  - **音视频带宽说明**：若云主机公网带宽较小（如 3~5Mbps），可将 `im`/`api`/`admin`/`minio` 和 `5100` 经云主机转发，或为云主机按需升配按量计费峰值带宽（20~50Mbps）以流畅承载多人视频会议。

---

### 4.3 方案 C（纯内网隔离 / 政企 VPN 专网模式）

**适用条件**：研发/涉密单位或工厂内网，要求聊天与审批数据**完全物理隔离不开放任何公网入站端口**，出差员工先拨入企业 SSL VPN / WireGuard VPN 再使用恩普内部通信。

1. **HTTPS 证书签发（不开放公网 80 端口）**：
   - **推荐（DNS-01 自动续签真实公网证书）**：为 Caddy 编译集成阿里云/腾讯云/Cloudflare DNS 插件，通过域名的 DNS TXT API 自动申请并续签受全球系统信任的 Let's Encrypt 泛域名证书（`*.im.enpu.com`），手机与电脑端无需手动导入根证书。
   - **备选（完全断外网环境）**：使用 `mkcert` 或企业 AD CS 内网私有 CA 签发内部证书，并在电脑组策略与员工手机端导入企业根证书。
2. **部署命令**：执行 `install.sh --domain im.enpu.com --ip 192.168.10.50 --lan-ip 192.168.10.50 --skip-swap`，将内网 DNS 与 VPN 客户端 DNS 均指向 `192.168.10.50`。

---

## 五、五层纵深安全与防攻击体系

为确保部署在企业机房的浪潮物理机即使接入公网也能抵御扫描、暴力破解、端口绕过与恶意刷接口，我们在演练中构建了 **五层纵深防御架构**：

```mermaid
flowchart LR
    ATK["公网流量 / 扫描器 / 恶意源 IP"] --> L1["第 1 层：L3/L4 防火墙 + DOCKER-USER\n最小端口暴露，封死 3306/6379/5001/7880/8090/8095/8096/9000"]
    L1 --> L2["第 2 层：SSH 运维隔离\n禁用密码登录，仅密钥 + 内网管理段放行"]
    L1 --> L3["第 3 层：Caddy 边缘安全网关\n隐藏 Server / 拦截 .env .git .php (403) / 100MB 限流\n严格保留五端 iframe 兼容"]
    L3 --> L4["第 4 层：应用层防爆破 + fail2ban 联动\nOA 后台 5 次错密锁 15 分钟 (429) / RTC 防刷\nfail2ban 读日志内核态封禁源 IP"]
    L4 --> L5["第 5 层：DDoS 应急与数据兜底\n云入口隐藏源站 / 3-2-1 异机备份 / 实时告警"]
```

### 5.1 第 1 层：L3/L4 最小端口暴露 + Docker `DOCKER-USER` 防绕过

> **最隐蔽的 Linux 安全大坑**：很多运维在宿主机开了 UFW (`ufw default deny incoming`)，却不知道 **Docker 启动容器映射端口时会直接向内核 `iptables PREROUTING/FORWARD` 链写入 `ACCEPT` 规则，从而彻底绕过 UFW**！如果某个容器误映射了 `0.0.0.0:3306` 或 `0.0.0.0:9000`，公网就会直接扫到数据库！

我们的双保险策略：
1. **源头收敛**：`docker-compose.yml` 中除 WuKongIM 手机长连接 `5100/tcp` 外，MySQL(`3306`)、Redis(`6379`)、MinIO(`9000`/`9001`)、WuKongIM API(`5001`/`5200`)、TSServer(`8090`)、Web(`18082`/`18083`) 全部强制绑定 `127.0.0.1`；
2. **内核防绕过**：`optimize-and-harden-debian13.sh --apply-firewall`（支持 `--ext-if <外网网卡名>`，默认自动探测）在宿主机配置 UFW 最小入站规则（放行 `80/tcp`、`443/tcp+udp`、`8443/tcp`、`9443/tcp`、`5100/tcp`、`3478/tcp+udp`、`7881/tcp`、`49160:49600/udp`、`50000:50200/udp`）的同时，落盘 **`/etc/enpu-im/apply-firewall.sh`**、**`/etc/nftables.d/99-enpu-im.nft`** 与开机自启 **`enpu-docker-user-firewall.service`**，通过 `DOCKER-USER` 链明确丢弃任何从外网物理网卡进入容器网络访问 `3306, 6379, 5001, 7880, 8090, 8091, 8095, 9000, 9001` 的数据包。

### 5.2 第 2 层：SSH 密钥登录与内网段隔离

完成物理机装机后，立即执行以下 SSH 加固（务必先验证公钥可登录再关密码，防止把自己锁在外面）：

```bash
# 1. 在运维电脑生成并上传 SSH 公钥到物理机
ssh-copy-id -i ~/.ssh/id_ed25519.pub ops@192.168.10.50

# 2. 在物理机配置仅密钥登录并禁止 root 口令直连
cat <<'EOF' | sudo tee /etc/ssh/sshd_config.d/99-enpu-ssh-harden.conf
PermitRootLogin prohibit-password
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3
LoginGraceTime 30
EOF
sudo sshd -t && sudo systemctl reload ssh

# 3. 防火墙层面仅放行内网运维段访问 22 端口（已在 optimize-and-harden-debian13.sh 中通过 --ssh-allow-cidr 自动化）
```

### 5.3 第 3 层：Caddy 边缘网关防护与「五端 iframe 兼容性铁律」

`server/caddy/Caddyfile.template` 已内置公共安全片段 `(enpu_security)` 并注入三大站点：

- **隐藏指纹**：`header -Server`，不向扫描器泄露服务器类型与版本号；
- **安全响应头**：`X-Content-Type-Options "nosniff"`、`Referrer-Policy "strict-origin-when-cross-origin"`、`Permissions-Policy "camera=(self), microphone=(self), display-capture=(self), autoplay=(self)"`（显式放行本域摄像头、麦克风与桌面屏幕共享权限）；
- **扫描探针即时拦截**：自动匹配 `/.env*`、`/.git*`、`/.svn*`、`/wp-admin*`、`/wp-login*`、`/phpmyadmin*`、`/*.php`、`/*.asp*` 直接返回 `HTTP 403`；
- **请求体大小限制**：`request_body { max_size 100MB }`，既满足日常审批附件与聊天文件上传，又防止超大请求体耗尽内存。

> **极其关键的兼容性铁律（切勿误加！）**：  
> **严禁在主站站点块（如 `im.enpu.com`）设置 `X-Frame-Options: DENY` 或 `SAMEORIGIN`！**  
> 原因：Windows / macOS Electron 桌面端（运行在 `file://` 或本地源）以及 Android / iOS 原生 App 的 WebView 均通过 `<iframe>` 嵌套加载 `https://im.enpu.com/oa-web/`（工作台/审批/通讯录）与 `/rtc-web/`（多人会议室）。一旦主站下发 `X-Frame-Options`，桌面端与手机端工作台将立即白屏。`api.im.enpu.com` 子域也已通过 `@api_non_embed not path /oa-web* /rtc-web*` 精准放行嵌套路径，仅对纯 API 接口附加 `X-Frame-Options "DENY"`。

### 5.4 第 4 层：应用层防爆破 + 宿主机 `fail2ban` 联动封禁

1. **OA 管理后台防暴力破解（`enpu-oa`）**：
   - `POST /v1/oa/auth/admin-login` 内置线程安全滑动窗口限流器：
     - **防 IP 伪造**：仅当直连对端属于受信代理（默认 `127.0.0.1`、`::1`，可通过环境变量 `OA_TRUSTED_PROXIES` 扩展）时，才信任 `X-Forwarded-For` 第一跳 IP，彻底封堵攻击者伪造请求头绕过封禁；
     - **锁定策略**：同一 IP 在 `OA_LOGIN_WINDOW_SECONDS`（默认 `300` 秒）内输错密码达 `OA_LOGIN_MAX_ATTEMPTS`（默认 `5` 次），自动锁定 `OA_LOGIN_LOCKOUT_SECONDS`（默认 `900` 秒 / 15 分钟），返回 **`HTTP 429 Too Many Requests`** 与 `Retry-After` 响应头；正确登录即自动清空该 IP 失败计数；
     - **结构化安全日志**：输出 `[SECURITY][ADMIN_LOGIN_FAIL] ip=<ip> username=<user> locked=<0|1>`。
2. **RTC 音视频信令防刷（`enpu-rtc`）**：
   - 同一 IP 在 `60` 秒内无效 Token 鉴权失败达 `15` 次，本地直接返回 `HTTP 429` 锁定 `300` 秒（不再穿透打向 `tsdd-server`），并打印 `[SECURITY][RTC_AUTH_FAIL] ip=<ip>`；
   - 单账号最大并发信令 WebSocket 连接数限制为 `RTC_MAX_CONNS_PER_UID=12`，防恶意连接耗尽内存。
3. **宿主机 `fail2ban` 自动内核级封禁**：
   - `optimize-and-harden-debian13.sh` 自动部署 `/etc/fail2ban/filter.d/enpu-oa-auth.conf`、`/etc/fail2ban/filter.d/enpu-rtc-auth.conf` 与 `/etc/fail2ban/jail.d/99-enpu-im.local`，实时监控 `systemd journal` 中的 `sshd`、`enpu-oa` 与 `enpu-rtc` 安全告警日志，达到阈值后直接在内核防火墙拉黑攻击者 IP。

### 5.5 第 5 层：大流量 DDoS 应对建议与紧急处置 SOP

若企业固定公网 IP 遭遇异常大流量攻击或 CC 刷接口：

1. **快速定位攻击源（30 秒内）**：
   ```bash
   # 查看当前连接数 Top 15 的来源 IP
   ss -ntu | awk 'NR>1 {print $5}' | cut -d: -f1 | sort | uniq -c | sort -nr | head -n 15
   # 查看 fail2ban 当前已封禁 IP 列表
   sudo fail2ban-client status enpu-oa-auth
   sudo fail2ban-client status sshd
   ```
2. **紧急止血（2 分钟内）**：
   - 在出口防火墙临时对异常境外 IP 段或单源 IP 实施黑洞丢弃；
   - 若仅面向本地员工办公，可在出口防火墙临时启用地域访问控制（仅放行中国大陆 IP 段访问 `443`/`5100`）。
3. **长期隐藏源站架构升级**：
   - 若宽带频繁遭受流量型 DDoS，立即启用 [4.2 节 方案 B](#42-方案-b兜底-运营商封禁-80443-或动态公网-ip)，将公网入口切换至带高防 IP / 清洗能力的轻量云主机，通过 WireGuard 隧道回源，并向运营商申请更换企业宽带公网 IP 以彻底隔离源站。

---

## 六、最容易忽视的 6 大物理机实战盲区与到货 30 分钟极速割接 SOP

云主机用户迁移到自购物理机时，最容易栽在硬件与机房基础设施细节上。以下 **6 大实战盲区** 请务必在上线当天逐项打钩落地：

### 6.1 盲区 1：800W 单电源断电防护（UPS 自动优雅关机）

浪潮 NF5280M5 若配置单块 **800W 电源**，市电闪断或物业跳闸会导致 MySQL InnoDB 脏页未刷盘、文件系统元数据损坏。

- **硬件采购建议**：在机柜内标配一台 **1000VA ~ 2000VA 在线式/后备式 UPS**（如山特 Castle / APC Smart-UPS，带 USB 通信口，成本约 ¥800~¥2,000；条件允许同时增配第二块 800W 冗余电源模块接双路市电）。
- **Linux 自动联动关机配置（以 `apcupsd` 或 `nut` 为例）**：
  ```bash
  # 安装 NUT 或 apcupsd（以 APC USB 为例）
  sudo apt-get install -y apcupsd
  # 在 /etc/apcupsd/apcupsd.conf 设置：UPSCABLE usb、UPSTYPE usb、TIMEOUT 300（市电断开 5 分钟仍未恢复则执行关机）
  # 关机前优先停止 Docker 与业务服务保护 MySQL 事务完整性：
  # 在 /etc/apcupsd/doshutdown 中加入：
  #   cd /opt/tsdd && docker compose stop -t 25
  #   systemctl stop enpu-oa enpu-rtc enpu-livekit
  #   /sbin/poweroff
  ```
- **配合 BIOS `Restore AC Power Loss = Power On`**：断电时 5 分钟优雅落盘关机，来电后 2 分钟全栈自动恢复上线！

### 6.2 盲区 2：RAID1 静默坏盘无感知（5 分钟巡检直推管理员聊天窗口）

硬件 RAID1 坏掉第 1 块 4TB SAS 盘时，业务完全正常不会报错；如果没人看机房告警灯，几个月后第 2 块盘也损坏时数据将全军覆没。

- **自动化解决方案**：利用仓库新增的 **`server/scripts/ops-watchdog.sh`**，通过 `cron` 每 5 分钟自动巡检：
  - `/` 与 `/data` 磁盘占用率（`≥ 85%` 立即告警）；
  - EP400 阵列卡 / 硬件 RAID1 状态与硬盘 SMART 健康度（兼容 `storcli64` / `storcli` / `megacli` / `mdadm` / `smartctl`）；
  - UPS 电池供电状态（兼容 `upsc` / `apcaccess` 捕获 `OB` / `LOWBATT`）；
  - 核心 7 个 Docker 容器及 `caddy` / `enpu-oa` / `enpu-rtc` / `enpu-livekit` / `coturn` 存活状态；
  - HTTPS 证书剩余有效期（`< 14` 天预警）。
- **告警直达**：检测到任何故障立即调用本机 WuKongIM `POST http://127.0.0.1:5001/message/send`，以系统通知号 **`u_enpu_approval`** 直接给管理员的恩普手机/电脑聊天窗口发红字提醒（支持 `--cooldown` 默认 `3600` 秒冷却防刷屏、`--disk-threshold` 默认 `85`、`--cert-warn-days` 默认 `14`，亦支持 `--webhook-url` 或环境变量 `ALERT_WEBHOOK_URL` 双通道通知）。

```bash
# 1. 上线前先手工演练一次 RAID 告警推送，确认管理员恩普客户端秒收消息
sudo bash /opt/enpu-im/server/scripts/ops-watchdog.sh \
  --simulate-fault raid \
  --admin-uids oa_super_admin

# 2. 加入 root crontab 每 5 分钟静默巡检
sudo crontab -e
# 追加以下行：
*/5 * * * * /bin/bash /opt/enpu-im/server/scripts/ops-watchdog.sh --admin-uids oa_super_admin >/var/log/enpu-watchdog.log 2>&1
```

### 6.3 盲区 3：防同机柜火灾/勒索病毒的 3-2-1 异机备份

RAID1 只能防**单盘硬件损坏**，防不了**误删表、勒索病毒加密或机柜进水/起火**。必须落实 **3-2-1 备份原则**（3 份数据、2 种介质、1 份异地/离线）：

1. 在 `/opt/tsdd/.env` 中配置异机 NAS 目录或远程同步钩子（二选一或同时启用）：
   ```env
   # 方式 A：复制到已通过 SMB/NFS 挂载的异机群晖/威联通 NAS 目录
   BACKUP_NAS_DIR=/mnt/nas-enpu-backups

   # 方式 B：通过 rsync/rclone 自动推送到异机备份服务器或对象存储（变量 $BACKUP_ARCHIVE 与 $BACKUP_SHA256 由 backup.sh 注入）
   BACKUP_REMOTE_SYNC_CMD='rsync -az --bwlimit=20000 "$BACKUP_ARCHIVE" "$BACKUP_SHA256" backup@192.168.10.200:/volume1/enpu-offsite/'
   ```
2. 每日凌晨 3:00 自动执行 `server/backup.sh`（自动解引用 `/data` 软链 + 校验空间 ≥2GB + 生成 `.sha256` 校验文件 + 触发异机同步）。
3. **季度恢复演练节奏**：每季度最后一个周五，找一台测试机抽取最近一份 `.tar.gz` 校验 `sha256sum -c` 并跑一遍完整导入验收，确保备份真正可用。

### 6.4 盲区 4：国内机房断网/慢速兜底（LiveKit 离线包与镜像加速）

本地机房访问 GitHub Releases 或 Docker Hub 偶尔会出现下载缓慢甚至超时，建议在到货前提前做好 2 项离线准备：

1. **LiveKit 二进制离线预置**：提前在能顺畅访问网络的机器下载 `livekit-server` Linux amd64 二进制，放入仓库 `server/dist/livekit-server`（或服务器 `/opt/tsdd/dist/livekit-server`），部署时 `install.sh` 会自动零下载秒级复用；亦可显式传参：
   ```bash
   # 方式 A：指定本地预下载的 livekit-server 二进制或 .tar.gz 压缩包
   sudo bash server/install.sh --domain im.enpu.com --ip 203.0.113.88 --lan-ip 192.168.10.50 \
     --livekit-bin /opt/enpu-im/server/dist/livekit-server

   # 方式 B：通过国内 GitHub 加速前缀下载
   sudo bash server/install.sh --domain im.enpu.com --ip 203.0.113.88 --lan-ip 192.168.10.50 \
     --github-proxy https://ghfast.top/
   ```
2. **Docker 国内镜像加速**：若拉取 `mysql:8.0` / `redis:7.2` / `minio` 缓慢，在 `/etc/docker/daemon.json` 配置企业镜像加速源并 `systemctl reload docker`（或提前用 `docker save` / `docker load` 离线导入）。

### 6.5 盲区 5：避开办公时间自动重启 & 机房物理散热

1. **禁止系统在白天办公时间偷偷自动重启**：
   ```bash
   # 确保 unattended-upgrades 绝不自动重启宿主机（若已安装）
   if [ -f /etc/apt/apt.conf.d/50unattended-upgrades ]; then
     echo 'Unattended-Upgrade::Automatic-Reboot "false";' | sudo tee /etc/apt/apt.conf.d/99-enpu-no-autoreboot
   fi
   ```
   - 规定每月一次固定凌晨维护窗口（如每月首个周日 `02:00 ~ 04:00`）人工执行内核安全更新与重启。
2. **机房物理环境与噪音**：
   - 浪潮 NF5280M5 为 2U 高风压机架服务器，开机与高负载风扇噪音约 `55~65 dB`，**切勿直接摆放在开放办公区**，需放置于独立弱电间或 42U 标准机柜，保持前后风道通畅、室温 `18~25℃`、相对湿度 `40%~60%`。

---

### 6.6 到货当日 30 分钟极速平滑割接上线 SOP（照单打钩）

| 阶段 | 时间点 | 核心操作步骤与命令 | 验收标准 / 回滚点 |
| :--- | :--- | :--- | :--- |
| **Step 0 · 降 TTL** | **割接前 24 小时** | 登录域名 DNS 控制台，将 `im` / `api.im` / `admin.im` / `minio.im` 4 条 A 记录的 **TTL 降至 `60 秒`** | 确认新 TTL 已生效（`dig im.enpu.com`），保障次日切服秒级切换与 3 分钟回滚 |
| **Step 1 · 装机与软链** | **T + 0~10 min** | 按 [第 2 章](#二浪潮-nf5280m5-硬件初始化与-debian-13-trixie-装机分区规范) 完成 BIOS/RAID1/Debian 13 装机、挂载 `/data` 与建立 `/opt/tsdd/miniodata` `/opt/tsdd-backups` 软链；克隆 `/opt/enpu-im` | `df -h / /data` 正常，`preflight-check.sh` 关键项全 `[PASS]` |
| **Step 2 · 调优与加固** | **T + 10~13 min** | 执行 `sudo bash server/scripts/optimize-and-harden-debian13.sh --apply-firewall --ssh-port 22 --ssh-allow-cidr 192.168.10.0/24` | `sysctl net.core.rmem_max` 为 `26214400`，`bbr`、`fail2ban` 与 `DOCKER-USER` 已生效 |
| **Step 3 · 新机基线安装** | **T + 13~18 min** | 配好出口防火墙端口映射（[4.1 节](#41-方案-a首选-企业固定公网-ip-出口防火墙端口映射-dmz)），执行：<br>`sudo bash server/install.sh --domain im.enpu.com --ip 203.0.113.88 --lan-ip 192.168.10.50 --email ops@enpu.com --skip-swap` | 7 个 Docker 容器与 5 个 `systemd` 服务全部 `running`；32GB 档位参数 `OA_WORKERS=3`、`MYSQL_INNODB_POOL=4096M` 自动生效 |
| **Step 4 · 旧服停写热备** | **T + 18~22 min** | 在工作群发 10 分钟停服维护通知 → 登录**旧服务器**停写并执行全量热备：<br>`sudo systemctl stop caddy enpu-oa enpu-rtc && sudo bash /opt/enpu-im/server/backup.sh`<br>用 `scp` 将最新 `enpu-im-backup-*.tar.gz` 与 `.sha256` 传至新机 `/tmp/` | 新机执行 `sha256sum -c /tmp/enpu-im-backup-*.sha256` 校验 `OK` |
| **Step 5 · 新机灌库与刷新** | **T + 22~27 min** | 新机停服务解包还原（详见 [《05 手册》4.1 节](./05-IT运维部署迁移与排障手册.md#41-整机平滑迁移步骤旧-2c2g-服务器--新高配服务器)），导入 MySQL 全库 SQL 后**再次运行一遍 `install.sh`** 刷新双 IP / 域名 / 内存配额，并同步拷贝 `/var/www/tsdd-download/` 安装包重新运行 `render-download-page.py` | 历史聊天记录、组织架构、12 套审批台账、图片附件与下载页 100% 无损就位 |
| **Step 6 · 切 DNS 验收与挂监控** | **T + 27~30 min** | ① 切换公网 DNS 4 条 A 记录至 `203.0.113.88`（并配置内网 Split-DNS 至 `192.168.10.50`）；<br>② 执行 `sudo bash /opt/enpu-im/server/healthcheck.sh` 全面验收；<br>③ 实测：手机 5G + 办公 Wi-Fi 文字聊天、发图、OA 审批、**多人视频会议 + 屏幕共享**；<br>④ 挂上每日 `backup.sh` 与每 5 分钟 `ops-watchdog.sh` crontab | **3 分钟回滚预案**：保留旧服务器原样关停 **72 小时** 不销毁；若新机割接出现任何网络异常，只需把公网 DNS 改回旧 IP 并拉起旧服 `caddy`/`enpu-oa`/`enpu-rtc`，3 分钟内全员恢复如初 |
