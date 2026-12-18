#!/usr/bin/env bash
# ==============================================================================
# 恩普内部通信 浪潮物理机（Debian 12/13）到货上线前一键体检脚本
# 用法：
#   实机检查：sudo bash server/scripts/preflight-check.sh --domain im.enpu.com --public-ip 203.0.113.88 --lan-ip 192.168.10.50
#   演练模式：MOCK_OS_ID=debian MOCK_OS_VERSION=13 MOCK_MEM_MB=32768 MOCK_CPU_CORES=20 \
#             MOCK_DATA_DIR=/tmp/mock-data MOCK_RMEM_MAX=26214400 \
#             bash server/scripts/preflight-check.sh --dry-run --domain im.enpu.test --public-ip 203.0.113.88 --lan-ip 192.168.10.50
# ==============================================================================
set -euo pipefail

DRY_RUN=0
DOMAIN=""
PUBLIC_IP=""
LAN_IP=""
DATA_DIR="${MOCK_DATA_DIR:-/data}"

PASS_COUNT=0
WARN_COUNT=0
FAIL_COUNT=0

pass() { printf "\033[1;32m[PASS]\033[0m %s\n" "$*"; PASS_COUNT=$((PASS_COUNT + 1)); }
warn() { printf "\033[1;33m[WARN]\033[0m %s\n" "$*"; WARN_COUNT=$((WARN_COUNT + 1)); }
fail() { printf "\033[1;31m[FAIL]\033[0m %s\n" "$*"; FAIL_COUNT=$((FAIL_COUNT + 1)); }

normalize_path() {
  local p="${1:-}"
  if [[ -n "${p}" && "${p}" =~ ^[A-Za-z]:[\\/] ]] && command -v cygpath >/dev/null 2>&1; then
    cygpath -u "${p}"
  else
    printf "%s" "${p}"
  fi
}

usage() {
  cat <<'EOF'
用法: bash server/scripts/preflight-check.sh [选项]

选项:
  --dry-run              免 root 演练模式（支持 MOCK_* 环境变量模拟物理机规格）
  --domain <DOMAIN>      企业主域名（如 im.enpu.com），用于 DNS 与 NAT 回流体检
  --public-ip <IPv4>     企业机房出口公网 IPv4
  --lan-ip <IPv4>        物理机内网 IPv4（如 192.168.10.50）
  --data-dir <DIR>       RAID1 数据盘挂载路径（默认 /data，可由 MOCK_DATA_DIR 覆盖）
  -h, --help             显示帮助信息

支持的演练环境变量（--dry-run 模式）:
  MOCK_OS_ID             模拟发行版 ID（如 debian）
  MOCK_OS_VERSION        模拟主版本号（如 13）
  MOCK_MEM_MB            模拟物理内存 MB（如 32768）
  MOCK_CPU_CORES         模拟逻辑 CPU 核数（如 20）
  MOCK_DATA_DIR          模拟 /data 挂载目录路径
  MOCK_RMEM_MAX          模拟内核 net.core.rmem_max 字节数（如 26214400）
  MOCK_FSTRIM_ACTIVE     模拟 SSD TRIM 状态（1=已启用，0=未启用，默认 1）
  MOCK_NTP_SYNCED        模拟 NTP 时钟同步状态（1=已同步，0=未同步，默认 1）
  MOCK_PORTS_CLEAR       模拟核心端口占用状态（1=空闲，0=冲突，默认 1）
  MOCK_NET_OK            模拟外网/软件源可达性（1=可达，0=离线，默认 1）
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)    DRY_RUN=1; shift ;;
    --domain)     DOMAIN="${2:-}"; shift 2 ;;
    --public-ip)  PUBLIC_IP="${2:-}"; shift 2 ;;
    --lan-ip)     LAN_IP="${2:-}"; shift 2 ;;
    --data-dir)   DATA_DIR="${2:-}"; shift 2 ;;
    -h|--help)    usage; exit 0 ;;
    *)            echo "未知参数: $1（使用 --help 查看用法）" >&2; exit 2 ;;
  esac
done

DATA_DIR="$(normalize_path "${DATA_DIR}")"

echo "================================================================================"
echo "  恩普内部通信（EnpuIM）物理机上线前体检报告"
if [[ "${DRY_RUN}" -eq 1 ]]; then
  echo "  运行模式: --dry-run 免 root 演练模式"
else
  echo "  运行模式: 实机巡检模式"
fi
echo "================================================================================"

# 1. 操作系统版本检查（Debian 12/13 或 Ubuntu 22.04/24.04）
OS_ID="${MOCK_OS_ID:-}"
OS_VERSION="${MOCK_OS_VERSION:-}"
if [[ -z "${OS_ID}" && -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  OS_ID="$(. /etc/os-release && printf '%s' "${ID:-unknown}")"
  OS_VERSION="$(. /etc/os-release && printf '%s' "${VERSION_ID:-0}")"
fi
OS_ID="${OS_ID:-unknown}"
OS_VERSION="${OS_VERSION:-0}"
OS_MAJOR="${OS_VERSION%%.*}"

if [[ "${OS_ID}" == "debian" && ( "${OS_MAJOR}" == "12" || "${OS_MAJOR}" == "13" ) ]]; then
  pass "操作系统检查：Debian ${OS_VERSION}（完全兼容 EnpuIM Debian 12/13 部署方案）"
elif [[ "${OS_ID}" == "ubuntu" && ( "${OS_MAJOR}" == "22" || "${OS_MAJOR}" == "24" ) ]]; then
  pass "操作系统检查：Ubuntu ${OS_VERSION}（兼容支持）"
elif [[ "${OS_ID}" == "debian" && "${OS_MAJOR}" == "11" ]]; then
  warn "操作系统检查：Debian 11 较旧，建议升级至 Debian 12 或 Debian 13 (Trixie)"
else
  fail "操作系统检查：未受支持或未识别的系统 (${OS_ID} ${OS_VERSION})，推荐使用 Debian 12/13"
fi

# 2. CPU 与内存规格检查
CPU_CORES="${MOCK_CPU_CORES:-}"
if [[ -z "${CPU_CORES}" ]]; then
  CPU_CORES="$(nproc 2>/dev/null || echo 2)"
fi

MEM_MB="${MOCK_MEM_MB:-}"
if [[ -z "${MEM_MB}" ]]; then
  if [[ -r /proc/meminfo ]]; then
    MEM_MB="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 0)"
  else
    MEM_MB=0
  fi
fi

if [[ "${CPU_CORES}" -ge 8 ]]; then
  pass "CPU 规格检查：${CPU_CORES} 逻辑核心（满足企业物理机高并发 IM + 音视频 SFU 负载）"
elif [[ "${CPU_CORES}" -ge 4 ]]; then
  pass "CPU 规格检查：${CPU_CORES} 逻辑核心（满足中小型团队生产部署）"
else
  warn "CPU 规格检查：${CPU_CORES} 逻辑核心（低于推荐 4 核，多人视频会议并发能力受限）"
fi

if [[ "${MEM_MB}" -gt 14000 ]]; then
  pass "内存规格检查：${MEM_MB} MB（将自动匹配 32G/16G 物理机高配档：MYSQL_INNODB_POOL=4096M, OA_WORKERS=3）"
elif [[ "${MEM_MB}" -ge 4000 ]]; then
  pass "内存规格检查：${MEM_MB} MB（满足标准生产部署要求）"
elif [[ "${MEM_MB}" -ge 1800 ]]; then
  warn "内存规格检查：${MEM_MB} MB（仅满足最低运行门槛，建议至少 4GB+ 并启用 Swap）"
else
  fail "内存规格检查：${MEM_MB} MB（低于最低 2GB 运行要求）"
fi

# 3. /data RAID1 挂载盘与可写性检查
if [[ -d "${DATA_DIR}" ]]; then
  PROBE_FILE="${DATA_DIR}/.enpu_preflight_probe_$$"
  if ( : > "${PROBE_FILE}" ) 2>/dev/null && rm -f "${PROBE_FILE}" 2>/dev/null; then
    DATA_FREE_MB="$(df -Pm "${DATA_DIR}" 2>/dev/null | awk 'NR==2 {print $4}' || echo 0)"
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      pass "数据盘检查：${DATA_DIR} 目录存在且读写探针通过（可用约 ${DATA_FREE_MB} MB，演练模式跳过 mountpoint 校验）"
    else
      if command -v mountpoint >/dev/null 2>&1 && mountpoint -q "${DATA_DIR}"; then
        pass "数据盘检查：${DATA_DIR} 已作为独立挂载点挂载且读写正常（可用 ${DATA_FREE_MB} MB）"
      else
        warn "数据盘检查：${DATA_DIR} 可写（可用 ${DATA_FREE_MB} MB），但非独立挂载点；请确认 4TB SAS RAID1 已挂载至 /data 并写入 /etc/fstab"
      fi
    fi
  else
    fail "数据盘检查：${DATA_DIR} 不可写，请检查挂载选项与目录权限"
  fi
else
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    warn "数据盘检查：演练目录 ${DATA_DIR} 不存在（可设置 MOCK_DATA_DIR=<临时目录> 验证读写探针）"
  else
    fail "数据盘检查：未找到 ${DATA_DIR} 目录，请先格式化并挂载 EP400 RAID1 数据盘至 /data"
  fi
fi

# 4. 系统盘 SSD TRIM (fstrim.timer) 检查
if [[ "${DRY_RUN}" -eq 1 ]]; then
  FSTRIM_OK="${MOCK_FSTRIM_ACTIVE:-1}"
  if [[ "${FSTRIM_OK}" == "1" ]]; then
    pass "SSD TRIM 检查：fstrim.timer 已启用（演练模拟）"
  else
    warn "SSD TRIM 检查：fstrim.timer 未启用，建议运行 optimize-and-harden-debian13.sh 自动开启"
  fi
else
  if command -v systemctl >/dev/null 2>&1 && (systemctl is-enabled --quiet fstrim.timer 2>/dev/null || systemctl is-active --quiet fstrim.timer 2>/dev/null); then
    pass "SSD TRIM 检查：fstrim.timer 已启用（保护 480G 系统盘 SSD 寿命与写入性能）"
  else
    warn "SSD TRIM 检查：fstrim.timer 未启用，建议执行 sudo systemctl enable --now fstrim.timer 或运行 optimize-and-harden-debian13.sh"
  fi
fi

# 5. NTP 时钟同步检查（chrony / timedatectl）
if [[ "${DRY_RUN}" -eq 1 ]]; then
  NTP_OK="${MOCK_NTP_SYNCED:-1}"
  if [[ "${NTP_OK}" == "1" ]]; then
    pass "NTP 时钟同步检查：chrony/NTP 已同步（演练模拟）"
  else
    warn "NTP 时钟同步检查：系统时钟未同步，可能导致 JWT/TLS 证书校验异常"
  fi
else
  if (command -v chronyc >/dev/null 2>&1 && chronyc tracking 2>/dev/null | grep -qi 'Leap status.*Normal') \
    || (command -v timedatectl >/dev/null 2>&1 && timedatectl show -p NTPSynchronized --value 2>/dev/null | grep -qx 'yes'); then
    pass "NTP 时钟同步检查：系统时钟已与 NTP 源保持精确同步"
  else
    warn "NTP 时钟同步检查：未检测到 chrony/NTP 正常同步，请安装并启动 chrony 服务"
  fi
fi

# 6. 核心服务端口占用检查
CORE_PORTS=(80 443 3478 5100 7880 7881 8090 8095 8096 9000)
if [[ "${DRY_RUN}" -eq 1 ]]; then
  PORTS_OK="${MOCK_PORTS_CLEAR:-1}"
  if [[ "${PORTS_OK}" == "1" ]]; then
    pass "核心端口检查：${CORE_PORTS[*]} 无冲突占用（演练模拟）"
  else
    fail "核心端口检查：检测到核心端口被其他进程占用（演练模拟）"
  fi
else
  CONFLICT_PORTS=()
  if command -v ss >/dev/null 2>&1; then
    LISTEN_DUMP="$(ss -tuln 2>/dev/null || true)"
    for p in "${CORE_PORTS[@]}"; do
      if printf '%s\n' "${LISTEN_DUMP}" | grep -Eq "[:.]${p}[[:space:]]"; then
        CONFLICT_PORTS+=("${p}")
      fi
    done
    if [[ "${#CONFLICT_PORTS[@]}" -eq 0 ]]; then
      pass "核心端口检查：${CORE_PORTS[*]} 全部空闲，可直接安装"
    else
      warn "核心端口检查：以下端口已有监听进程 (${CONFLICT_PORTS[*]})；若为重装/升级 EnpuIM 属正常现象，新机请排查占用进程"
    fi
  else
    warn "核心端口检查：缺少 ss 命令，跳过端口占用探测"
  fi
fi

# 7. 内核 UDP 缓冲区 net.core.rmem_max 检查
RMEM_MAX="${MOCK_RMEM_MAX:-}"
if [[ -z "${RMEM_MAX}" ]]; then
  if [[ -r /proc/sys/net/core/rmem_max ]]; then
    RMEM_MAX="$(cat /proc/sys/net/core/rmem_max 2>/dev/null || echo 0)"
  else
    RMEM_MAX=0
  fi
fi

if [[ "${RMEM_MAX}" =~ ^[0-9]+$ && "${RMEM_MAX}" -ge 26214400 ]]; then
  pass "内核网络缓冲检查：net.core.rmem_max=${RMEM_MAX}（>= 25MB，满足 LiveKit SFU 与 HTTP/3 QUIC 高吞吐要求）"
else
  warn "内核网络缓冲检查：net.core.rmem_max=${RMEM_MAX}（低于推荐 26214400），建议上线后执行 server/scripts/optimize-and-harden-debian13.sh"
fi

# 8. DNS 解析与企业机房 NAT 双 IP 回流检查
if [[ -n "${PUBLIC_IP}" && -n "${LAN_IP}" ]]; then
  if [[ "${PUBLIC_IP}" != "${LAN_IP}" ]]; then
    pass "NAT 双 IP 架构识别：公网=${PUBLIC_IP} / 内网=${LAN_IP}（install.sh 将自动配置 coturn external-ip=${PUBLIC_IP}/${LAN_IP}；请确认路由器开启 Hairpin NAT 或内网 Split-DNS）"
  else
    pass "网络 IP 架构识别：公网直连 IP=${PUBLIC_IP}"
  fi
else
  warn "网络 IP 检查：未同时指定 --public-ip 与 --lan-ip，跳过 NAT 双 IP 规划核对"
fi

if [[ -n "${DOMAIN}" ]]; then
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    pass "DNS 解析检查：目标主域名 ${DOMAIN}（预期指向 ${PUBLIC_IP:-待指定}，演练模式跳过外网 DNS 查询）"
  else
    RESOLVED_IP=""
    if command -v getent >/dev/null 2>&1; then
      RESOLVED_IP="$(getent ahostsv4 "${DOMAIN}" 2>/dev/null | awk 'NR==1 {print $1}' || true)"
    fi
    if [[ -n "${RESOLVED_IP}" ]]; then
      if [[ -n "${PUBLIC_IP}" && "${RESOLVED_IP}" != "${PUBLIC_IP}" ]]; then
        warn "DNS 解析检查：${DOMAIN} 当前解析为 ${RESOLVED_IP}，与预期公网 IP ${PUBLIC_IP} 不一致（如内网已做 Split-DNS 指向 ${LAN_IP:-内网IP} 则属正常）"
      else
        pass "DNS 解析检查：${DOMAIN} -> ${RESOLVED_IP}"
      fi
    else
      warn "DNS 解析检查：暂未解析到 ${DOMAIN} 的 A 记录，签发 Let's Encrypt 证书前请先配置公网 DNS"
    fi
  fi
else
  warn "DNS 解析检查：未传入 --domain，跳过域名解析核对"
fi

# 9. 外网软件源 / Docker / ACME / GitHub 镜像可达性检查
if [[ "${DRY_RUN}" -eq 1 ]]; then
  NET_OK="${MOCK_NET_OK:-1}"
  if [[ "${NET_OK}" == "1" ]]; then
    pass "外网与镜像可达性检查：Debian 软件源 / ACME / 镜像通道就绪（演练模拟）"
  else
    warn "外网与镜像可达性检查：离线环境模拟，请准备 --livekit-bin 离线包与本地镜像源"
  fi
else
  NET_FAILS=0
  for probe in \
    "https://deb.debian.org" \
    "https://acme-v02.api.letsencrypt.org/directory"; do
    if ! curl -fsSI --connect-timeout 5 --max-time 8 "${probe}" >/dev/null 2>&1; then
      warn "外网可达性探测超时：${probe}"
      NET_FAILS=$((NET_FAILS + 1))
    fi
  done
  if [[ "${NET_FAILS}" -eq 0 ]]; then
    pass "外网与软件源可达性检查：Debian 官方源与 Let's Encrypt ACME 通道畅通"
  fi
  if curl -fsSI --connect-timeout 4 --max-time 6 "https://github.com" >/dev/null 2>&1; then
    pass "GitHub 可达性检查：直连畅通（可直接拉取 LiveKit SFU 发布包）"
  else
    warn "GitHub 直连较慢或不可达，安装时建议使用 --github-proxy <前缀> 或提前放置离线包 server/dist/livekit-server"
  fi
fi

echo "--------------------------------------------------------------------------------"
printf "  体检汇总：PASS=%d | WARN=%d | FAIL=%d\n" "${PASS_COUNT}" "${WARN_COUNT}" "${FAIL_COUNT}"
echo "================================================================================"

if [[ "${FAIL_COUNT}" -gt 0 ]]; then
  echo "结论：存在 ${FAIL_COUNT} 项关键阻断问题（[FAIL]），请先修复后再执行 server/install.sh。"
  exit 1
fi

echo "结论：核心前置条件通过（允许存在非阻断 WARN 优化项），可执行 server/install.sh 进行部署。"
exit 0
