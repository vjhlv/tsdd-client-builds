#!/usr/bin/env bash
# ==============================================================================
# 恩普内部通信（EnpuIM）Debian 13 (Trixie) 物理机后系统调优与安全加固脚本
# 适用机型：浪潮 NF5280M5（32GB ECC + 480G SSD + 4TB SAS×2 EP400 RAID1）等物理机/VPS
#
# 功能：
#   1. 内核网络/音视频 UDP 缓冲区、BBR、SYN Cookies、连接队列、内存与句柄调优
#   2. 文件句柄上限（nofile 65535）与 systemd-journald 磁盘配额限制（1G / 30day）
#   3. SSD fstrim.timer 定时修剪与 chrony 高精度时钟同步（实机模式）
#   4. 最小暴露防火墙策略（UFW / nftables）与 Docker DOCKER-USER 防绕过封堵规则
#   5. fail2ban 联动规则（SSH 爆破 + EnpuOA 后台登录爆破 + EnpuRTC 无效 Token 扫描）
#   6. 支持 --dry-run <输出目录> 免 root 生成完整配置文件树，便于自动化演练与审计
# ==============================================================================

set -euo pipefail

DRY_RUN_DIR=""
APPLY_FIREWALL=0
SSH_PORT=22
SSH_ALLOW_CIDR=""
EXT_IF=""

usage() {
  cat <<'EOF'
用法:
  bash server/scripts/optimize-and-harden-debian13.sh [选项]

选项:
  --dry-run <目录>         免 root 演练模式：在指定目录下生成完整目标配置文件树，不修改真实系统
  --apply-firewall         实机模式下自动应用 UFW 最小暴露策略与 Docker DOCKER-USER 防绕过规则
  --ssh-port <端口>        SSH 服务监听端口（默认: 22）
  --ssh-allow-cidr <CIDR>  限制仅允许指定网段访问 SSH（例如: 192.168.0.0/16；默认不限源）
  --ext-if <网卡名>        外网/业务入站网卡名（默认自动探测默认路由网卡，回退 eth0）
  -h, --help               显示本帮助信息
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      [[ $# -ge 2 ]] || { echo "[ERROR] --dry-run 缺少输出目录参数" >&2; exit 2; }
      DRY_RUN_DIR="$2"
      shift 2
      ;;
    --dry-run=*)
      DRY_RUN_DIR="${1#*=}"
      shift
      ;;
    --apply-firewall)
      APPLY_FIREWALL=1
      shift
      ;;
    --ssh-port)
      [[ $# -ge 2 ]] || { echo "[ERROR] --ssh-port 缺少端口参数" >&2; exit 2; }
      SSH_PORT="$2"
      shift 2
      ;;
    --ssh-port=*)
      SSH_PORT="${1#*=}"
      shift
      ;;
    --ssh-allow-cidr)
      [[ $# -ge 2 ]] || { echo "[ERROR] --ssh-allow-cidr 缺少网段参数" >&2; exit 2; }
      SSH_ALLOW_CIDR="$2"
      shift 2
      ;;
    --ssh-allow-cidr=*)
      SSH_ALLOW_CIDR="${1#*=}"
      shift
      ;;
    --ext-if)
      [[ $# -ge 2 ]] || { echo "[ERROR] --ext-if 缺少网卡参数" >&2; exit 2; }
      EXT_IF="$2"
      shift 2
      ;;
    --ext-if=*)
      EXT_IF="${1#*=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[ERROR] 未知参数: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! [[ "$SSH_PORT" =~ ^[0-9]+$ ]] || (( SSH_PORT < 1 || SSH_PORT > 65535 )); then
  echo "[ERROR] 非法 SSH 端口: ${SSH_PORT}" >&2
  exit 2
fi

if [[ -z "$EXT_IF" ]]; then
  if command -v ip >/dev/null 2>&1; then
    EXT_IF="$(ip -4 route show default 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="dev") {print $(i+1); exit}}' || true)"
  fi
  EXT_IF="${EXT_IF:-eth0}"
fi

IS_DRY_RUN=0
TARGET_ROOT=""
if [[ -n "$DRY_RUN_DIR" ]]; then
  IS_DRY_RUN=1
  TARGET_ROOT="${DRY_RUN_DIR%/}"
  mkdir -p "$TARGET_ROOT"
else
  if [[ "$(id -u)" -ne 0 ]]; then
    echo "[ERROR] 实机加固模式需要 root 权限（请使用 sudo 运行，或传入 --dry-run <目录> 进行免 root 演练）" >&2
    exit 1
  fi
fi

log_info() {
  echo "[INFO] $*"
}

log_warn() {
  echo "[WARN] $*"
}

target_path() {
  local rel="$1"
  rel="${rel#/}"
  if [[ "$IS_DRY_RUN" -eq 1 ]]; then
    printf '%s/%s' "$TARGET_ROOT" "$rel"
  else
    printf '/%s' "$rel"
  fi
}

write_file() {
  local rel="$1"
  local mode="$2"
  local dest
  dest="$(target_path "$rel")"
  mkdir -p "$(dirname "$dest")"
  cat > "$dest"
  chmod "$mode" "$dest" 2>/dev/null || true
  log_info "已生成: ${dest}"
}

# ==============================================================================
# 1. 内核参数调优（WebRTC/LiveKit UDP 缓冲 + BBR + 抗 SYN Flood + 文件句柄）
# ==============================================================================
write_file "etc/sysctl.d/99-enpu-im.conf" 0644 <<'EOF'
# Managed by enpu-im optimize-and-harden-debian13.sh
# 音视频 UDP 读写缓冲区（支撑 LiveKit SFU / coturn 高并发音视频流无丢包）
net.core.rmem_max = 26214400
net.core.wmem_max = 26214400
net.core.rmem_default = 1048576
net.core.wmem_default = 1048576
net.ipv4.udp_rmem_min = 16384
net.ipv4.udp_wmem_min = 16384

# BBR 拥塞控制与 FQ 队列调度
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr

# 连接队列与抗 SYN Flood / 路由欺骗安全加固
net.ipv4.tcp_syncookies = 1
net.core.somaxconn = 8192
net.ipv4.tcp_max_syn_backlog = 8192
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0

# 内存回收策略与高并发文件句柄/inotify 上限
vm.swappiness = 10
fs.file-max = 2097152
fs.inotify.max_user_watches = 524288
EOF

# ==============================================================================
# 2. 文件句柄上限（nofile 65535）
# ==============================================================================
write_file "etc/security/limits.d/99-enpu-im.conf" 0644 <<'EOF'
# Managed by enpu-im optimize-and-harden-debian13.sh
* soft nofile 65535
* hard nofile 65535
root soft nofile 65535
root hard nofile 65535
EOF

# ==============================================================================
# 3. systemd-journald 日志容量与留存上限（防止 480G 系统盘被日志撑爆）
# ==============================================================================
write_file "etc/systemd/journald.conf.d/99-enpu-im.conf" 0644 <<'EOF'
# Managed by enpu-im optimize-and-harden-debian13.sh
[Journal]
SystemMaxUse=1G
MaxRetentionSec=30day
Compress=yes
EOF

# ==============================================================================
# 4. fail2ban 过滤器与 jail 联动配置（SSH + EnpuOA 管理后台 + EnpuRTC 鉴权）
# ==============================================================================
write_file "etc/fail2ban/filter.d/enpu-oa-auth.conf" 0644 <<'EOF'
# Managed by enpu-im optimize-and-harden-debian13.sh
# 匹配 EnpuOA 管理员登录防爆破日志: [SECURITY][ADMIN_LOGIN_FAIL] ip=<ip> username=<user> locked=<0|1>
[Definition]
failregex = \[SECURITY\]\[ADMIN_LOGIN_FAIL\] ip=<HOST> username=\S+ locked=[01]\s*$
ignoreregex =
EOF

write_file "etc/fail2ban/filter.d/enpu-rtc-auth.conf" 0644 <<'EOF'
# Managed by enpu-im optimize-and-harden-debian13.sh
# 匹配 EnpuRTC 无效 Token 鉴权失败日志: [SECURITY][RTC_AUTH_FAIL] ip=<ip>
[Definition]
failregex = \[SECURITY\]\[RTC_AUTH_FAIL\] ip=<HOST>(?:\s+.*)?$
ignoreregex =
EOF

write_file "etc/fail2ban/jail.d/99-enpu-im.local" 0644 <<EOF
# Managed by enpu-im optimize-and-harden-debian13.sh
[DEFAULT]
ignoreip = 127.0.0.1/8 ::1
bantime = 3600
findtime = 600
maxretry = 5
backend = systemd

[sshd]
enabled = true
port = ${SSH_PORT}
backend = systemd
maxretry = 5
findtime = 600
bantime = 3600

[enpu-oa-auth]
enabled = true
filter = enpu-oa-auth
backend = systemd
journalmatch = _SYSTEMD_UNIT=enpu-oa.service
port = http,https
maxretry = 5
findtime = 300
bantime = 3600

[enpu-rtc-auth]
enabled = true
filter = enpu-rtc-auth
backend = systemd
journalmatch = _SYSTEMD_UNIT=enpu-rtc.service
port = http,https
maxretry = 15
findtime = 60
bantime = 1800
EOF

# ==============================================================================
# 5. 最小暴露防火墙策略（UFW + Docker DOCKER-USER 防绕过 + nftables 模板）
# ==============================================================================
write_file "etc/enpu-im/apply-firewall.sh" 0755 <<EOF
#!/usr/bin/env bash
# Managed by enpu-im optimize-and-harden-debian13.sh
# 说明：
#   1. 宿主机入站采用 UFW 默认拒绝，仅放行恩普全端业务必要端口
#   2. Docker 会绕过 UFW 直接插入 PREROUTING/FORWARD 规则，因此必须在 iptables DOCKER-USER 链
#      显式拦截从外网网卡进入的内部数据库/缓存/中间件敏感端口（3306,6379,5001,7880,8090,8091,8095,9000,9001）
set -euo pipefail

EXT_IF="\${ENPU_EXT_IF:-${EXT_IF}}"
SSH_PORT="${SSH_PORT}"
SSH_ALLOW_CIDR="${SSH_ALLOW_CIDR}"
INTERNAL_BLOCKED_TCP_PORTS="3306,6379,5001,7880,8090,8091,8095,9000,9001"

apply_ufw() {
  if ! command -v ufw >/dev/null 2>&1; then
    echo "[WARN] 未检测到 ufw，跳过 UFW 规则下发（可参考 /etc/nftables.d/99-enpu-im.nft）"
    return 0
  fi

  ufw default deny incoming
  ufw default allow outgoing

  if [[ -n "\$SSH_ALLOW_CIDR" ]]; then
    ufw allow from "\$SSH_ALLOW_CIDR" to any port "\$SSH_PORT" proto tcp comment 'EnpuIM SSH restricted'
  else
    ufw allow "\${SSH_PORT}/tcp" comment 'EnpuIM SSH'
  fi

  # 仅暴露必要的公网/业务入口端口
  ufw allow 80/tcp comment 'EnpuIM HTTP ACME/Redirect'
  ufw allow 443/tcp comment 'EnpuIM HTTPS Caddy'
  ufw allow 443/udp comment 'EnpuIM HTTP3/QUIC'
  ufw allow 8443/tcp comment 'EnpuIM Admin HTTPS (single-IP mode)'
  ufw allow 9443/tcp comment 'EnpuIM MinIO HTTPS (single-IP mode)'
  ufw allow 5100/tcp comment 'EnpuIM WuKongIM TCP'
  ufw allow 3478/tcp comment 'EnpuIM coturn TURN TCP'
  ufw allow 3478/udp comment 'EnpuIM coturn STUN/TURN UDP'
  ufw allow 7881/tcp comment 'EnpuIM LiveKit ICE/TCP'
  ufw allow 50000:50200/udp comment 'EnpuIM LiveKit WebRTC Media UDP'
  ufw allow 49160:49600/udp comment 'EnpuIM coturn Relay UDP'

  ufw --force enable
}

apply_docker_user_guard() {
  if ! command -v iptables >/dev/null 2>&1; then
    echo "[WARN] 未检测到 iptables，跳过 DOCKER-USER 防绕过规则"
    return 0
  fi

  # 确保 DOCKER-USER 链存在（Docker 启动前也可预建）
  iptables -N DOCKER-USER 2>/dev/null || true

  # 幂等刷新自定义子链 ENPU-DOCKER-GUARD，避免重复追加规则
  iptables -N ENPU-DOCKER-GUARD 2>/dev/null || true
  iptables -F ENPU-DOCKER-GUARD

  # 放行已建立连接与本地回环
  iptables -A ENPU-DOCKER-GUARD -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
  iptables -A ENPU-DOCKER-GUARD -i lo -j RETURN

  # 严禁外网网卡直接访问 Docker 暴露的内部数据库、缓存、内部 API 与存储端口
  iptables -A ENPU-DOCKER-GUARD -i "\$EXT_IF" -p tcp -m multiport --dports "\$INTERNAL_BLOCKED_TCP_PORTS" -j DROP
  iptables -A ENPU-DOCKER-GUARD -j RETURN

  if ! iptables -C DOCKER-USER -j ENPU-DOCKER-GUARD 2>/dev/null; then
    iptables -I DOCKER-USER 1 -j ENPU-DOCKER-GUARD
  fi
}

apply_ufw
apply_docker_user_guard
echo "[INFO] 防火墙最小暴露策略与 DOCKER-USER 防绕过规则已应用（外网网卡: \${EXT_IF}）"
EOF

write_file "etc/systemd/system/enpu-docker-user-firewall.service" 0644 <<'EOF'
[Unit]
Description=EnpuIM Docker DOCKER-USER Firewall Guard
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/etc/enpu-im/apply-firewall.sh
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF

SSH_NFT_RULE="tcp dport ${SSH_PORT} accept"
if [[ -n "$SSH_ALLOW_CIDR" ]]; then
  SSH_NFT_RULE="ip saddr ${SSH_ALLOW_CIDR} tcp dport ${SSH_PORT} accept"
fi

write_file "etc/nftables.d/99-enpu-im.nft" 0644 <<EOF
# Managed by enpu-im optimize-and-harden-debian13.sh
# Debian 13 nftables 最小暴露参考配置（与 UFW 二选一使用）
table inet enpu_filter {
    chain input {
        type filter hook input priority 0; policy drop;
        iifname "lo" accept
        ct state established,related accept
        ip protocol icmp accept
        ip6 nexthdr icmpv6 accept

        # SSH 与恩普业务最小暴露端口
        ${SSH_NFT_RULE}
        tcp dport { 80, 443, 8443, 9443, 5100, 3478, 7881 } accept
        udp dport { 443, 3478 } accept
        udp dport 50000-50200 accept
        udp dport 49160-49600 accept

        # 显式拒绝内部敏感服务端口从外网入站
        iifname "${EXT_IF}" tcp dport { 3306, 6379, 5001, 7880, 8090, 8091, 8095, 9000, 9001 } drop
    }
}
EOF

# ==============================================================================
# 6. 实机模式生效（--dry-run 下直接汇总退出）
# ==============================================================================
if [[ "$IS_DRY_RUN" -eq 1 ]]; then
  log_info "[DRY-RUN] 演练模式完成，所有 Debian 13 调优与安全加固配置已生成至: ${TARGET_ROOT}"
  log_info "[DRY-RUN] 未修改宿主机任何系统文件、防火墙或 systemd 服务状态。"
  exit 0
fi

log_info "正在应用内核参数（sysctl --system）..."
sysctl --system >/dev/null 2>&1 || log_warn "sysctl --system 返回非零，请检查内核是否支持 bbr/fq 模块"

if command -v systemctl >/dev/null 2>&1; then
  log_info "正在重启 systemd-journald 应用 1G/30day 日志配额..."
  systemctl restart systemd-journald || log_warn "systemd-journald 重启失败，请手动检查"

  log_info "正在启用 SSD 定期 TRIM（fstrim.timer）..."
  systemctl enable --now fstrim.timer || log_warn "未检测到 fstrim.timer，跳过 SSD TRIM 启用"

  log_info "正在启用高精度时间同步（chrony）..."
  systemctl enable --now chrony 2>/dev/null || systemctl enable --now chronyd 2>/dev/null || log_warn "未安装 chrony，请执行 apt-get install -y chrony"

  if command -v fail2ban-client >/dev/null 2>&1; then
    log_info "正在启用并重载 fail2ban..."
    systemctl enable --now fail2ban || true
    systemctl reload-or-restart fail2ban || log_warn "fail2ban 重载失败，请执行 fail2ban-client -t 排查"
  else
    log_warn "系统尚未安装 fail2ban（配置文件已就位），可执行 apt-get install -y fail2ban 后自动生效"
  fi
fi

if [[ "$APPLY_FIREWALL" -eq 1 ]]; then
  log_info "正在应用防火墙最小暴露策略与 DOCKER-USER 防绕过规则..."
  bash /etc/enpu-im/apply-firewall.sh
  if command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload || true
    systemctl enable enpu-docker-user-firewall.service || true
  fi
else
  log_info "提示：防火墙规则脚本已生成于 /etc/enpu-im/apply-firewall.sh，确认 SSH 端口（${SSH_PORT}）无误后可追加 --apply-firewall 自动启用。"
fi

log_info "Debian 13 物理机系统调优与安全加固全部完成！"
