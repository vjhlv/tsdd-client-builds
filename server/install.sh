#!/usr/bin/env bash
# ==============================================================================
# 恩普内部通信（方案B · 雾光淡蓝）服务端一键幂等安装与配置脚本
# 适用系统：Debian 12/13 (Bookworm/Trixie)、Ubuntu 22.04/24.04（支持 2C2G 云机至 32G+ 企业机房物理机）
#
# 使用示例：
#   1) 零域名自动 HTTPS 模式（自动使用 sslip.io 免费签发 Let's Encrypt 证书）：
#      sudo bash server/install.sh
#
#   2) 企业机房物理机 NAT 双 IP + 自定义域名模式：
#      sudo bash server/install.sh --ip 203.0.113.88 --lan-ip 192.168.10.50 --domain im.enpu.com --email ops@enpu.com
#
#   3) 免 root 纯配置渲染演练模式（可在开发机/CI 无 Docker 环境下验证全部配置产物）：
#      MOCK_MEM_MB=32768 bash server/install.sh --dry-run-render /tmp/enpu-render \
#        --ip 203.0.113.88 --lan-ip 192.168.10.50 --web-domain im.enpu.test \
#        --api-domain api.im.enpu.test --ws-domain ws.im.enpu.test --email ops@enpu.test
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

INSTALL_DIR="/opt/tsdd"
DOWNLOAD_DIR="/var/www/tsdd-download"
PUBLIC_IP=""
LAN_IP=""
BASE_DOMAIN=""
WEB_DOMAIN_OVERRIDE=""
API_DOMAIN_OVERRIDE=""
WS_DOMAIN_OVERRIDE=""
ADMIN_DOMAIN_OVERRIDE=""
MINIO_DOMAIN_OVERRIDE=""
ACME_EMAIL="ops@enpu.local"
SMS_CODE="886699"
ADMIN_PWD=""
LIVEKIT_BIN_PATH=""
GITHUB_PROXY=""
DRY_RUN_RENDER_DIR=""
SKIP_SWAP=0
FORCE_REINIT_ENV=0
USE_INTERNAL_TLS=0
INTERNAL_TLS_FLAG=0
HTTPS_PORT="443"
TLS_CERT_FILE=""
TLS_KEY_FILE=""

log()  { printf "\033[1;34m[EnpuIM]\033[0m %s\n" "$*"; }
ok()   { printf "\033[1;32m[  OK  ]\033[0m %s\n" "$*"; }
warn() { printf "\033[1;33m[ WARN ]\033[0m %s\n" "$*"; }
err()  { printf "\033[1;31m[ FAIL ]\033[0m %s\n" "$*" >&2; exit 1; }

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
用法: sudo bash server/install.sh [选项]

选项:
  --ip <IPv4>                指定服务器公网 IPv4（不传则自动探测）
  --lan-ip <IPv4>            指定服务器内网 IPv4（机房 NAT 场景，不传则自动探测主网卡 IPv4）
  --domain <DOMAIN>          指定主域名，如 im.enpu.com（不传则自动使用 <ip>.sslip.io）
  --web-domain <DOMAIN>      独立指定网页端主域名（覆盖 --domain 推导值）
  --api-domain <DOMAIN>      独立指定业务 API 域名（覆盖 api.<domain>）
  --ws-domain <DOMAIN>       独立指定 WebSocket 域名（默认同网页端域名）
  --admin-domain <DOMAIN>    独立指定管理后台域名（覆盖 admin.<domain>）
  --minio-domain <DOMAIN>    独立指定对象存储域名（覆盖 minio.<domain>）
  --email <EMAIL>            Let's Encrypt 证书通知邮箱（默认 ops@enpu.local）
  --install-dir <DIR>        服务端运行目录（默认 /opt/tsdd）
  --sms-code <CODE>          注册测试万能验证码（默认 886699）
  --admin-pwd <PWD>          指定管理后台 superAdmin 密码（默认自动随机生成）
  --livekit-bin <PATH>       指定离线 LiveKit 二进制或 .tar.gz 包路径（优先于在线下载）
  --github-proxy <PREFIX>    指定 GitHub 下载加速代理前缀（如 https://gh-proxy.com/）
  --dry-run-render <DIR>     免 root 纯配置渲染演练模式：将渲染结果输出至 <DIR> 后立即退出
  --tls-internal             强制启用 Caddy 内置 Local CA 自签 HTTPS（纯内网单 IP 部署自动启用）
  --https-port <PORT>        指定公网 HTTPS/WSS 监听端口（默认 443；运营商封禁 80/443 时可指定 8443 等）
  --tls-cert <PATH>          指定外部签发的 TLS 证书 fullchain PEM 文件路径（需与 --tls-key 成对传入）
  --tls-key <PATH>           指定外部签发的 TLS 私钥 PEM 文件路径（需与 --tls-cert 成对传入）
  --skip-swap                跳过 2GB Swap 自动创建
  --force-reinit-env         强制重新生成 .env（警告：会重置数据库/MinIO 密码！）
  -h, --help                 显示帮助信息
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ip)               PUBLIC_IP="${2:-}"; shift 2 ;;
    --lan-ip)           LAN_IP="${2:-}"; shift 2 ;;
    --domain)           BASE_DOMAIN="${2:-}"; shift 2 ;;
    --web-domain)       WEB_DOMAIN_OVERRIDE="${2:-}"; shift 2 ;;
    --api-domain)       API_DOMAIN_OVERRIDE="${2:-}"; shift 2 ;;
    --ws-domain)        WS_DOMAIN_OVERRIDE="${2:-}"; shift 2 ;;
    --admin-domain)     ADMIN_DOMAIN_OVERRIDE="${2:-}"; shift 2 ;;
    --minio-domain)     MINIO_DOMAIN_OVERRIDE="${2:-}"; shift 2 ;;
    --email)            ACME_EMAIL="${2:-}"; shift 2 ;;
    --install-dir)      INSTALL_DIR="${2:-}"; shift 2 ;;
    --sms-code)         SMS_CODE="${2:-}"; shift 2 ;;
    --admin-pwd)        ADMIN_PWD="${2:-}"; shift 2 ;;
    --livekit-bin)      LIVEKIT_BIN_PATH="${2:-}"; shift 2 ;;
    --github-proxy)     GITHUB_PROXY="${2:-}"; shift 2 ;;
    --dry-run-render)   DRY_RUN_RENDER_DIR="${2:-}"; shift 2 ;;
    --tls-internal)     INTERNAL_TLS_FLAG=1; shift ;;
    --https-port)       HTTPS_PORT="${2:-}"; shift 2 ;;
    --tls-cert)         TLS_CERT_FILE="${2:-}"; shift 2 ;;
    --tls-key)          TLS_KEY_FILE="${2:-}"; shift 2 ;;
    --skip-swap)        SKIP_SWAP=1; shift ;;
    --force-reinit-env) FORCE_REINIT_ENV=1; shift ;;
    -h|--help)          usage; exit 0 ;;
    *)                  err "未知参数: $1（使用 --help 查看用法）" ;;
  esac
done

IS_DRY_RUN=0
if [[ -n "${DRY_RUN_RENDER_DIR}" ]]; then
  IS_DRY_RUN=1
  DRY_RUN_RENDER_DIR="$(normalize_path "${DRY_RUN_RENDER_DIR}")"
fi

if [[ "${IS_DRY_RUN}" -eq 0 ]]; then
  [[ "${EUID}" -eq 0 ]] || err "请使用 root 权限或 sudo 运行本脚本（配置渲染演练可使用 --dry-run-render <输出目录>）！"
fi

if ! [[ "${HTTPS_PORT}" =~ ^[0-9]+$ ]] || (( HTTPS_PORT < 1 || HTTPS_PORT > 65535 )); then
  err "--https-port 参数无效：${HTTPS_PORT}（需为 1~65535 整数）"
fi

if [[ -n "${TLS_CERT_FILE}" || -n "${TLS_KEY_FILE}" ]]; then
  [[ -n "${TLS_CERT_FILE}" && -n "${TLS_KEY_FILE}" ]] || err "--tls-cert 与 --tls-key 必须成对同时指定！"
  if [[ "${IS_DRY_RUN}" -eq 0 ]]; then
    [[ -r "${TLS_CERT_FILE}" ]] || err "--tls-cert 文件不存在或不可读：${TLS_CERT_FILE}"
    [[ -r "${TLS_KEY_FILE}" ]] || err "--tls-key 文件不存在或不可读：${TLS_KEY_FILE}"
  fi
fi

append_port_if_needed() {
  local host="$1"
  local port="$2"
  if [[ "${port}" != "443" && "${host}" != *:* ]]; then
    printf "%s:%s" "${host}" "${port}"
  else
    printf "%s" "${host}"
  fi
}

rand_alnum() {
  local len="${1:-20}"
  local out=""
  if command -v python3 >/dev/null 2>&1; then
    out="$(python3 -c "import secrets, string, sys; a = string.ascii_letters + string.digits; print(''.join(secrets.choice(a) for _ in range(int(sys.argv[1]))))" "${len}" 2>/dev/null || true)"
  fi
  if [[ "${#out}" -ne "${len}" ]] && command -v python >/dev/null 2>&1; then
    out="$(python -c "import secrets, string, sys; a = string.ascii_letters + string.digits; print(''.join(secrets.choice(a) for _ in range(int(sys.argv[1]))))" "${len}" 2>/dev/null || true)"
  fi
  if [[ "${#out}" -ne "${len}" ]] && command -v openssl >/dev/null 2>&1; then
    out="$(openssl rand -hex "${len}" 2>/dev/null | cut -c1-"${len}" || true)"
  fi
  if [[ "${#out}" -ne "${len}" ]]; then
    out="$(dd if=/dev/urandom bs=64 count=2 2>/dev/null | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-"${len}" || true)"
  fi
  [[ "${#out}" -eq "${len}" ]] || err "无法生成长度为 ${len} 的随机密钥"
  printf "%s" "${out}"
}

is_private_ipv4() {
  local ip="${1:-}"
  if [[ "${ip}" =~ ^10\.([0-9]{1,3}\.){2}[0-9]{1,3}$ ]]; then
    return 0
  fi
  if [[ "${ip}" =~ ^172\.(1[6-9]|2[0-9]|3[0-1])\.[0-9]{1,3}\.[0-9]{1,3}$ ]]; then
    return 0
  fi
  if [[ "${ip}" =~ ^192\.168\.[0-9]{1,3}\.[0-9]{1,3}$ ]]; then
    return 0
  fi
  if [[ "${ip}" =~ ^127\.([0-9]{1,3}\.){2}[0-9]{1,3}$ ]]; then
    return 0
  fi
  return 1
}

is_ipv4_literal() {
  local ip="${1:-}"
  [[ "${ip}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]
}

detect_public_ip() {
  local ip=""
  for url in "https://api.ipify.org" "https://ifconfig.me/ip" "https://ip.sb"; do
    ip="$(curl -4 -fsSL --max-time 6 "${url}" 2>/dev/null | tr -d '[:space:]' || true)"
    if [[ "${ip}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
      echo "${ip}"
      return 0
    fi
  done
  return 1
}

detect_lan_ip() {
  local ip=""
  if command -v ip >/dev/null 2>&1; then
    ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") {print $(i+1); exit}}' || true)"
    if [[ "${ip}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] && [[ ! "${ip}" =~ ^127\. ]] && [[ ! "${ip}" =~ ^172\.17\. ]]; then
      echo "${ip}"
      return 0
    fi
  fi
  if command -v hostname >/dev/null 2>&1; then
    local cand
    for cand in $(hostname -I 2>/dev/null || true); do
      if [[ "${cand}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] && [[ ! "${cand}" =~ ^127\. ]] && [[ ! "${cand}" =~ ^172\.17\. ]]; then
        echo "${cand}"
        return 0
      fi
    done
  fi
  return 1
}

detect_host_mem_mb() {
  if [[ -n "${MOCK_MEM_MB:-}" && "${MOCK_MEM_MB}" =~ ^[0-9]+$ ]]; then
    echo "${MOCK_MEM_MB}"
    return 0
  fi
  if [[ -r /proc/meminfo ]]; then
    awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 2048
    return 0
  fi
  echo 2048
}

ensure_swap() {
  if [[ "${SKIP_SWAP}" -eq 1 ]]; then
    return 0
  fi
  local mem_mb swap_active
  mem_mb="$(detect_host_mem_mb)"
  swap_active="$(swapon --show --noheadings 2>/dev/null | wc -l || echo 0)"
  if [[ "${mem_mb}" -le 2600 && "${swap_active}" -eq 0 ]]; then
    log "检测到物理内存 ${mem_mb}MB 且未启用 Swap，自动创建 2GB /swapfile 防止高负载 OOM..."
    fallocate -l 2G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
    chmod 600 /swapfile
    mkswap /swapfile >/dev/null
    swapon /swapfile
    grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    ok "2GB Swap 已启用"
  fi
}

install_dependencies() {
  log "检查基础系统工具、Docker、Docker Compose v2、chrony 与 Caddy..."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  # Debian 13 (Trixie) 兼容包集：使用 /etc/os-release 替代旧版发行版查询包，内置 chrony 时钟同步
  apt-get install -y -qq ca-certificates curl gnupg chrony openssl python3 python3-venv python3-pip python3-aiohttp coturn tar >/dev/null
  # 尝试安装系统级二维码库 python3-segno（部分镜像源无此包时不中断，由 OA venv 自动安装）
  apt-get install -y -qq python3-segno >/dev/null 2>&1 || true

  if ! command -v docker >/dev/null 2>&1; then
    log "安装 Docker 引擎..."
    apt-get install -y -qq docker.io >/dev/null
    systemctl enable --now docker
  fi

  if ! docker compose version >/dev/null 2>&1; then
    log "安装 Docker Compose v2..."
    if ! apt-get install -y -qq docker-compose-plugin >/dev/null 2>&1; then
      # 兼容 Debian 13 (trixie) 直接由 docker-compose 提供 v2 插件
      apt-get install -y -qq docker-compose >/dev/null
    fi
  fi
  docker compose version >/dev/null 2>&1 || err "Docker Compose v2 安装失败，请检查系统软件源"

  if ! command -v caddy >/dev/null 2>&1; then
    log "安装 Caddy（自动 HTTPS 证书与反向代理）..."
    if ! apt-get install -y -qq caddy >/dev/null 2>&1; then
      apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https >/dev/null
      curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
      curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
      apt-get update -qq
      apt-get install -y -qq caddy >/dev/null
    fi
  fi
  systemctl enable caddy >/dev/null 2>&1 || true
  systemctl enable --now chrony >/dev/null 2>&1 || true
  ok "Docker、Compose v2、Caddy、coturn、chrony 与 python3-aiohttp 就绪"
}

extract_or_copy_livekit() {
  local src="$1"
  local dst="/usr/local/bin/livekit-server"
  if [[ "${src}" == *.tar.gz || "${src}" == *.tgz ]]; then
    tar -xzf "${src}" -C /usr/local/bin livekit-server
  else
    cp -f "${src}" "${dst}"
  fi
  chmod 755 "${dst}"
}

install_livekit_binary() {
  local lk_version="1.8.4"
  local dst="/usr/local/bin/livekit-server"

  # 1) 优先使用 --livekit-bin 指定的离线二进制或压缩包
  if [[ -n "${LIVEKIT_BIN_PATH}" ]]; then
    local resolved_bin
    resolved_bin="$(normalize_path "${LIVEKIT_BIN_PATH}")"
    [[ -f "${resolved_bin}" ]] || err "--livekit-bin 指定的文件不存在：${resolved_bin}"
    log "使用 --livekit-bin 离线安装 LiveKit SFU：${resolved_bin}"
    extract_or_copy_livekit "${resolved_bin}"
    ok "LiveKit SFU 二进制已安装至 ${dst}"
    return 0
  fi

  # 2) 宿主机已安装则直接复用
  if [[ -x "${dst}" ]]; then
    return 0
  fi

  # 3) 自动检索国内机房预置离线二进制/归档
  local cand
  for cand in \
    "${SCRIPT_DIR}/dist/livekit-server" \
    "${SCRIPT_DIR}/dist/livekit-server.tar.gz" \
    "${INSTALL_DIR}/dist/livekit-server" \
    "${INSTALL_DIR}/dist/livekit-server.tar.gz" \
    "/opt/tsdd/dist/livekit-server" \
    "/opt/tsdd/dist/livekit-server.tar.gz"; do
    if [[ -f "${cand}" ]]; then
      log "命中本地离线预置包，直接安装 LiveKit SFU：${cand}"
      extract_or_copy_livekit "${cand}"
      ok "LiveKit SFU 二进制已安装至 ${dst}"
      return 0
    fi
  done

  # 4) 在线下载（支持 --github-proxy 代理加速与超时回退提示）
  local arch_raw lk_arch lk_url lk_tmp download_ok=0
  arch_raw="$(uname -m)"
  case "${arch_raw}" in
    x86_64|amd64) lk_arch="amd64" ;;
    aarch64|arm64) lk_arch="arm64" ;;
    *) warn "未知 CPU 架构 ${arch_raw}，默认尝试 amd64 下载 livekit-server"; lk_arch="amd64" ;;
  esac
  lk_url="https://github.com/livekit/livekit/releases/download/v${lk_version}/livekit_${lk_version}_linux_${lk_arch}.tar.gz"
  lk_tmp="/var/tmp/livekit_${lk_version}.tar.gz"

  if [[ -n "${GITHUB_PROXY}" ]]; then
    local proxy_prefix="${GITHUB_PROXY%/}/"
    local proxy_url="${proxy_prefix}${lk_url}"
    log "通过代理下载 LiveKit SFU v${lk_version} (${lk_arch}): ${proxy_url}"
    if curl -fsSL --connect-timeout 15 --max-time 90 -o "${lk_tmp}" "${proxy_url}"; then
      download_ok=1
    else
      warn "代理下载 LiveKit 失败，回退尝试直连 GitHub..."
    fi
  fi

  if [[ "${download_ok}" -eq 0 ]]; then
    log "直连下载 LiveKit SFU v${lk_version} (${lk_arch})..."
    if curl -fsSL --connect-timeout 15 --max-time 90 -o "${lk_tmp}" "${lk_url}"; then
      download_ok=1
    fi
  fi

  if [[ "${download_ok}" -eq 1 ]]; then
    tar -xzf "${lk_tmp}" -C /usr/local/bin livekit-server
    chmod 755 "${dst}"
    rm -f "${lk_tmp}"
    ok "LiveKit SFU 二进制已安装至 ${dst}"
  else
    rm -f "${lk_tmp}"
    warn "自动下载 LiveKit SFU 失败（国内机房访问 GitHub 可能超时）。可使用 --github-proxy <前缀> 重试，或将离线二进制放置于 ${SCRIPT_DIR}/dist/livekit-server（或通过 --livekit-bin <路径> 指定）后重新执行。"
  fi
}

render_caddyfile() {
  local target_file="$1"
  local use_internal="${USE_INTERNAL_TLS}"
  local tls_directive=""
  local web_addr="${WEB_DOMAIN}"
  local admin_addr="${ADMIN_DOMAIN}"
  local api_addr="${API_DOMAIN}"
  local minio_addr="${MINIO_DOMAIN}"

  # 仅在纯 IP 或显式 --tls-internal 时启用 tls internal（不得因多域名带 :8443 等非标端口误切为自签证书）
  if [[ "${use_internal}" -eq 1 ]] || is_ipv4_literal "${WEB_DOMAIN%%:*}"; then
    use_internal=1
    tls_directive=$'\ttls internal'
    [[ "${web_addr}" != https://* && "${web_addr}" != http://* ]] && web_addr="https://${web_addr}"
    [[ "${admin_addr}" != https://* && "${admin_addr}" != http://* ]] && admin_addr="https://${admin_addr}"
    [[ "${api_addr}" != https://* && "${api_addr}" != http://* ]] && api_addr="https://${api_addr}"
    [[ "${minio_addr}" != https://* && "${minio_addr}" != http://* ]] && minio_addr="https://${minio_addr}"
  elif [[ -n "${TLS_CERT_FILE}" && -n "${TLS_KEY_FILE}" ]]; then
    tls_directive=$'\ttls '"${TLS_CERT_FILE} ${TLS_KEY_FILE}"
  fi

  local global_tls_opts=""
  if [[ "${HTTPS_PORT}" != "443" || -n "${TLS_CERT_FILE}" || "${WEB_DOMAIN}" == *:* ]]; then
    global_tls_opts=$'\tauto_https disable_redirects'
    [[ "${web_addr}" != https://* && "${web_addr}" != http://* ]] && web_addr="https://${web_addr}"
    [[ "${admin_addr}" != https://* && "${admin_addr}" != http://* ]] && admin_addr="https://${admin_addr}"
    [[ "${api_addr}" != https://* && "${api_addr}" != http://* ]] && api_addr="https://${api_addr}"
    [[ "${minio_addr}" != https://* && "${minio_addr}" != http://* ]] && minio_addr="https://${minio_addr}"
  fi

  if [[ "${WEB_DOMAIN}" == "${API_DOMAIN}" ]]; then
    # 单域名 / 单 IP 合并模式：仅生成一个统一主站点块，严禁重复站点块，且绝不加 X-Frame-Options（保护五端 iframe）
    cat > "${target_file}" <<EOF
# Managed by enpu-im server/install.sh (single-host unified mode)
{
	email ${ACME_EMAIL}
}

(enpu_security) {
	header -Server
	header X-Content-Type-Options "nosniff"
	header Referrer-Policy "strict-origin-when-cross-origin"
	header Permissions-Policy "camera=(self), microphone=(self), display-capture=(self), autoplay=(self)"

	@blocked_probes path /.env* /.git* /.svn* /wp-admin* /wp-login* /phpmyadmin* /*.php /*.asp*
	handle @blocked_probes {
		respond 403
	}

	request_body {
		max_size 100MB
	}
}
EOF
    if [[ "${use_internal}" -eq 1 ]]; then
      cat >> "${target_file}" <<EOF

http://${WEB_DOMAIN}:80 {
	redir https://${WEB_DOMAIN}{uri} 308
}
EOF
    fi

    cat >> "${target_file}" <<EOF

${web_addr} {
${tls_directive}
	import enpu_security
	encode zstd gzip

	redir /download /download/ 308
	handle_path /download/* {
		root * ${DOWNLOAD_DIR}
		file_server
	}

	handle /v1/rtc/* {
		reverse_proxy 127.0.0.1:8095
	}

	handle /api/v1/rtc/* {
		reverse_proxy 127.0.0.1:8095
	}

	redir /rtc-web /rtc-web/ 308
	handle /rtc-web* {
		reverse_proxy 127.0.0.1:8095
	}

	handle_path /livekit* {
		reverse_proxy 127.0.0.1:7880
	}

	handle /v1/common/pcupdater/* {
		reverse_proxy 127.0.0.1:8096
	}

	handle /api/v1/common/pcupdater/* {
		reverse_proxy 127.0.0.1:8096
	}

	handle /v1/common/appversion/*/* {
		reverse_proxy 127.0.0.1:8096
	}

	handle /api/v1/common/appversion/*/* {
		reverse_proxy 127.0.0.1:8096
	}

	handle /v1/common/updater/*/* {
		reverse_proxy 127.0.0.1:8096
	}

	handle /api/v1/common/updater/*/* {
		reverse_proxy 127.0.0.1:8096
	}

	handle /v1/user/register {
		reverse_proxy 127.0.0.1:8096
	}

	handle /api/v1/user/register {
		reverse_proxy 127.0.0.1:8096
	}

	handle /v1/user/current {
		reverse_proxy 127.0.0.1:8096
	}

	handle /api/v1/user/current {
		reverse_proxy 127.0.0.1:8096
	}

	handle /v1/oa/* {
		reverse_proxy 127.0.0.1:8096
	}

	handle /api/v1/oa/* {
		reverse_proxy 127.0.0.1:8096
	}

	redir /oa-web /oa-web/ 308
	handle /oa-web* {
		reverse_proxy 127.0.0.1:8096
	}

	handle_path /_dicebear/* {
		reverse_proxy https://api.dicebear.com {
			header_up Host api.dicebear.com
		}
	}

	handle /v1/* {
		reverse_proxy 127.0.0.1:8090
	}

	handle_path /ws* {
		reverse_proxy 127.0.0.1:5200
	}

	handle {
		reverse_proxy 127.0.0.1:18082
	}
}

${admin_addr} {
${tls_directive}
	import enpu_security
	encode zstd gzip

	handle /v1/oa/* {
		reverse_proxy 127.0.0.1:8096
	}

	handle /api/v1/oa/* {
		reverse_proxy 127.0.0.1:8096
	}

	redir /oa-web /oa-web/ 308
	handle /oa-web* {
		reverse_proxy 127.0.0.1:8096
	}

	handle {
		reverse_proxy 127.0.0.1:18083
	}
}

${minio_addr} {
${tls_directive}
	header -Server
	header X-Content-Type-Options "nosniff"
	reverse_proxy 127.0.0.1:9000
}
EOF
    return 0
  fi

  sed \
    -e "s|__ACME_EMAIL__|${ACME_EMAIL}|g" \
    -e "s|__GLOBAL_TLS_OPTS__|${global_tls_opts}|g" \
    -e "s|__SITE_TLS_DIRECTIVE__|${tls_directive}|g" \
    -e "s|__WEB_DOMAIN__|${web_addr}|g" \
    -e "s|__ADMIN_DOMAIN__|${admin_addr}|g" \
    -e "s|__API_DOMAIN__|${api_addr}|g" \
    -e "s|__MINIO_DOMAIN__|${minio_addr}|g" \
    "${SCRIPT_DIR}/caddy/Caddyfile.template" > "${target_file}"
}

render_turnserver_conf() {
  local target_file="$1"
  sed \
    -e "s|__TURN_PORT__|${TURN_PORT}|g" \
    -e "s|__COTURN_EXTERNAL_IP__|${COTURN_EXTERNAL_IP}|g" \
    -e "s|__EXTERNAL_IP__|${COTURN_EXTERNAL_IP}|g" \
    -e "s|__TURN_SECRET__|${TURN_SECRET}|g" \
    -e "s|__TURN_REALM__|${BASE_DOMAIN}|g" \
    "${SCRIPT_DIR}/rtc/turnserver.conf.template" > "${target_file}"

  # 纯内网模式（PUBLIC_IP 为私有 IPv4）移除私有网段 denied-peer-ip 限制，仅保留防本机回环/链路本地 SSRF
  if is_private_ipv4 "${PUBLIC_IP}"; then
    sed -i \
      -e '/^denied-peer-ip=10\.0\.0\.0-10\.255\.255\.255$/d' \
      -e '/^denied-peer-ip=172\.16\.0\.0-172\.31\.255\.255$/d' \
      -e '/^denied-peer-ip=192\.168\.0\.0-192\.168\.255\.255$/d' \
      "${target_file}"
  fi
}

render_livekit_yaml() {
  local target_file="$1"
  sed \
    -e "s|__LIVEKIT_PORT__|${LIVEKIT_PORT}|g" \
    -e "s|__LIVEKIT_TCP_PORT__|${LIVEKIT_TCP_PORT}|g" \
    -e "s|__LIVEKIT_UDP_START__|${LIVEKIT_UDP_START}|g" \
    -e "s|__LIVEKIT_UDP_END__|${LIVEKIT_UDP_END}|g" \
    -e "s|__EXTERNAL_IP__|${PUBLIC_IP}|g" \
    -e "s|__RTC_MAX_PARTICIPANTS__|${RTC_MAX_PARTICIPANTS}|g" \
    -e "s|__LIVEKIT_API_KEY__|${LIVEKIT_API_KEY}|g" \
    -e "s|__LIVEKIT_API_SECRET__|${LIVEKIT_API_SECRET}|g" \
    "${SCRIPT_DIR}/rtc/livekit.yaml.template" > "${target_file}"
}

# 1. 检测公网 IP、机房内网 LAN_IP 与域名规划
if [[ -z "${PUBLIC_IP}" ]]; then
  if [[ "${IS_DRY_RUN}" -eq 1 ]]; then
    err "--dry-run-render 模式请显式传入 --ip <公网IP>"
  fi
  PUBLIC_IP="$(detect_public_ip)" || err "无法自动探测公网 IPv4，请通过 --ip <公网IP> 显式指定"
fi

if [[ -z "${LAN_IP}" ]]; then
  LAN_IP="$(detect_lan_ip || true)"
  if [[ -z "${LAN_IP}" ]]; then
    LAN_IP="${PUBLIC_IP}"
  fi
fi

if [[ "${PUBLIC_IP}" != "${LAN_IP}" ]]; then
  COTURN_EXTERNAL_IP="${PUBLIC_IP}/${LAN_IP}"
else
  COTURN_EXTERNAL_IP="${PUBLIC_IP}"
fi

if [[ -z "${BASE_DOMAIN}" ]]; then
  if [[ -n "${WEB_DOMAIN_OVERRIDE}" ]]; then
    BASE_DOMAIN="${WEB_DOMAIN_OVERRIDE}"
  elif is_private_ipv4 "${PUBLIC_IP}"; then
    # 纯内网单 IP HTTPS 模式：不拼 sslip.io，直接使用内网 IP + Caddy Local CA
    BASE_DOMAIN="${PUBLIC_IP}"
    USE_INTERNAL_TLS=1
    log "检测到私有内网 IP (${PUBLIC_IP}) 且未指定域名，自动启用纯内网单 IP HTTPS 模式（Caddy Local CA）"
  else
    BASE_DOMAIN="${PUBLIC_IP//./-}.sslip.io"
    log "未指定自定义域名，启用零域名自动 HTTPS 模式：${BASE_DOMAIN}"
  fi
fi

if [[ "${INTERNAL_TLS_FLAG}" -eq 1 ]]; then
  USE_INTERNAL_TLS=1
fi

if [[ "${USE_INTERNAL_TLS}" -eq 1 && -z "${API_DOMAIN_OVERRIDE}" && "${BASE_DOMAIN}" == "${PUBLIC_IP}" ]]; then
  WEB_DOMAIN="${WEB_DOMAIN_OVERRIDE:-${PUBLIC_IP}}"
  API_DOMAIN="${API_DOMAIN_OVERRIDE:-${PUBLIC_IP}}"
  WS_DOMAIN="${WS_DOMAIN_OVERRIDE:-${WEB_DOMAIN}}"
  ADMIN_DOMAIN="${ADMIN_DOMAIN_OVERRIDE:-${PUBLIC_IP}:8443}"
  MINIO_DOMAIN="${MINIO_DOMAIN_OVERRIDE:-${PUBLIC_IP}:9443}"
else
  WEB_DOMAIN="$(append_port_if_needed "${WEB_DOMAIN_OVERRIDE:-${BASE_DOMAIN}}" "${HTTPS_PORT}")"
  ADMIN_DOMAIN="$(append_port_if_needed "${ADMIN_DOMAIN_OVERRIDE:-admin.${BASE_DOMAIN}}" "${HTTPS_PORT}")"
  API_DOMAIN="$(append_port_if_needed "${API_DOMAIN_OVERRIDE:-api.${BASE_DOMAIN}}" "${HTTPS_PORT}")"
  MINIO_DOMAIN="$(append_port_if_needed "${MINIO_DOMAIN_OVERRIDE:-minio.${BASE_DOMAIN}}" "${HTTPS_PORT}")"
  WS_DOMAIN="$(append_port_if_needed "${WS_DOMAIN_OVERRIDE:-${WEB_DOMAIN_OVERRIDE:-${BASE_DOMAIN}}}" "${HTTPS_PORT}")"
fi

log "目标部署规划："
log "  公网 IP   : ${PUBLIC_IP}"
log "  内网 IP   : ${LAN_IP}（coturn external-ip: ${COTURN_EXTERNAL_IP}）"
log "  网页端    : https://${WEB_DOMAIN}"
log "  审批工作台: https://${WEB_DOMAIN}/oa-web/"
log "  下载中心  : https://${WEB_DOMAIN}/download/"
log "  管理后台  : https://${ADMIN_DOMAIN}"
log "  业务 API  : https://${API_DOMAIN}"
log "  WSS 通道  : wss://${WS_DOMAIN}/ws"
log "  对象存储  : https://${MINIO_DOMAIN}"
log "  TCP 通道  : ${PUBLIC_IP}:5100"

if [[ "${IS_DRY_RUN}" -eq 0 ]]; then
  ensure_swap
  install_dependencies
fi

# 2. 初始化目录与 .env 变量计算
if [[ "${IS_DRY_RUN}" -eq 1 ]]; then
  mkdir -p "${DRY_RUN_RENDER_DIR}" "${DRY_RUN_RENDER_DIR}/caddy" "${DRY_RUN_RENDER_DIR}/rtc" "${DRY_RUN_RENDER_DIR}/oa"
  ENV_FILE="${DRY_RUN_RENDER_DIR}/.env"
else
  mkdir -p "${INSTALL_DIR}" "${INSTALL_DIR}/web-dist" "${INSTALL_DIR}/manager-dist" "${INSTALL_DIR}/tsdd/configs" "${DOWNLOAD_DIR}"
  ENV_FILE="${INSTALL_DIR}/.env"
fi

MYSQL_ROOT_PASSWORD=""
MYSQL_DATABASE="im"
MINIO_ROOT_USER="enpuminio"
MINIO_ROOT_PASSWORD=""
WK_JWT_SECRET=""
TURN_SECRET=""
TURN_PORT="3478"
RTC_LISTEN_PORT="8095"
LIVEKIT_PORT="7880"
LIVEKIT_TCP_PORT="7881"
LIVEKIT_UDP_START="50000"
LIVEKIT_UDP_END="50200"
LIVEKIT_API_KEY=""
LIVEKIT_API_SECRET=""
RTC_MAX_PARTICIPANTS="25"
OA_LISTEN_PORT="8096"
OA_BOT_UID="u_enpu_approval"
OA_BOT_NAME="审批通知"

# 按宿主机物理内存自动计算容器资源配额与并发进程数（兼容 2C2G、4G/8G 云机及 16G/32G 物理机）
HOST_MEM_MB="$(detect_host_mem_mb)"
if [[ "${HOST_MEM_MB}" -gt 14000 ]]; then
  MYSQL_INNODB_POOL="4096M"
  MYSQL_MAX_CONN="1000"
  REDIS_MAXMEM="1024mb"
  MINIO_GOMEMLIMIT="1536MiB"
  WK_GOMEMLIMIT="3072MiB"
  TS_GOMEMLIMIT="2048MiB"
  OA_WORKERS="3"
elif [[ "${HOST_MEM_MB}" -gt 6000 ]]; then
  MYSQL_INNODB_POOL="1024M"
  MYSQL_MAX_CONN="400"
  REDIS_MAXMEM="512mb"
  MINIO_GOMEMLIMIT="512MiB"
  WK_GOMEMLIMIT="1024MiB"
  TS_GOMEMLIMIT="1024MiB"
  OA_WORKERS="2"
elif [[ "${HOST_MEM_MB}" -gt 2600 ]]; then
  MYSQL_INNODB_POOL="512M"
  MYSQL_MAX_CONN="250"
  REDIS_MAXMEM="256mb"
  MINIO_GOMEMLIMIT="384MiB"
  WK_GOMEMLIMIT="512MiB"
  TS_GOMEMLIMIT="512MiB"
  OA_WORKERS="1"
else
  MYSQL_INNODB_POOL="128M"
  MYSQL_MAX_CONN="150"
  REDIS_MAXMEM="128mb"
  MINIO_GOMEMLIMIT="200MiB"
  WK_GOMEMLIMIT="256MiB"
  TS_GOMEMLIMIT="256MiB"
  OA_WORKERS="1"
fi

if [[ "${IS_DRY_RUN}" -eq 0 && -f "${ENV_FILE}" && "${FORCE_REINIT_ENV}" -eq 0 ]]; then
  log "检测到已有 ${ENV_FILE}，保留现有数据库、MinIO、JWT 与管理员凭据并更新域名配置..."
  SAVED_LAN_IP="${LAN_IP}"
  SAVED_COTURN_EXTERNAL_IP="${COTURN_EXTERNAL_IP}"
  SAVED_USE_INTERNAL_TLS="${USE_INTERNAL_TLS}"
  SAVED_ADMIN_DOMAIN="${ADMIN_DOMAIN}"
  SAVED_HTTPS_PORT="${HTTPS_PORT}"
  SAVED_TLS_CERT_FILE="${TLS_CERT_FILE}"
  SAVED_TLS_KEY_FILE="${TLS_KEY_FILE}"
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
  LAN_IP="${SAVED_LAN_IP}"
  COTURN_EXTERNAL_IP="${SAVED_COTURN_EXTERNAL_IP}"
  USE_INTERNAL_TLS="${SAVED_USE_INTERNAL_TLS}"
  ADMIN_DOMAIN="${SAVED_ADMIN_DOMAIN}"
  HTTPS_PORT="${SAVED_HTTPS_PORT}"
  TLS_CERT_FILE="${SAVED_TLS_CERT_FILE}"
  TLS_KEY_FILE="${SAVED_TLS_KEY_FILE}"
  ADMIN_PWD="${ADMIN_PWD:-${TS_ADMINPWD:-}}"
  SMS_CODE="${TS_SMSCODE:-${SMS_CODE}}"
fi

MYSQL_ROOT_PASSWORD="${MYSQL_ROOT_PASSWORD:-$(rand_alnum 20)}"
MINIO_ROOT_PASSWORD="${MINIO_ROOT_PASSWORD:-$(rand_alnum 20)}"
WK_JWT_SECRET="${WK_JWT_SECRET:-$(rand_alnum 32)}"
ADMIN_PWD="${ADMIN_PWD:-$(rand_alnum 14)}"
TURN_SECRET="${TURN_SECRET:-$(rand_alnum 32)}"
TURN_PORT="${TURN_PORT:-3478}"
RTC_LISTEN_PORT="${RTC_LISTEN_PORT:-8095}"
LIVEKIT_PORT="${LIVEKIT_PORT:-7880}"
LIVEKIT_TCP_PORT="${LIVEKIT_TCP_PORT:-7881}"
LIVEKIT_UDP_START="${LIVEKIT_UDP_START:-50000}"
LIVEKIT_UDP_END="${LIVEKIT_UDP_END:-50200}"
LIVEKIT_API_KEY="${LIVEKIT_API_KEY:-ALK$(rand_alnum 12)}"
LIVEKIT_API_SECRET="${LIVEKIT_API_SECRET:-$(rand_alnum 36)}"
RTC_MAX_PARTICIPANTS="${RTC_MAX_PARTICIPANTS:-25}"
OA_LISTEN_PORT="${OA_LISTEN_PORT:-8096}"
OA_BOT_UID="${OA_BOT_UID:-u_enpu_approval}"
OA_BOT_NAME="${OA_BOT_NAME:-审批通知}"

cat > "${ENV_FILE}" <<EOF
EXTERNAL_IP=${PUBLIC_IP}
LAN_IP=${LAN_IP}
COTURN_EXTERNAL_IP=${COTURN_EXTERNAL_IP}
USE_INTERNAL_TLS=${USE_INTERNAL_TLS}
HTTPS_PORT=${HTTPS_PORT}
TLS_CERT_FILE=${TLS_CERT_FILE}
TLS_KEY_FILE=${TLS_KEY_FILE}
ADMIN_DOMAIN=${ADMIN_DOMAIN}
MYSQL_ROOT_PASSWORD=${MYSQL_ROOT_PASSWORD}
MYSQL_DATABASE=${MYSQL_DATABASE}
MINIO_ROOT_USER=${MINIO_ROOT_USER}
MINIO_ROOT_PASSWORD=${MINIO_ROOT_PASSWORD}

# WuKongIM 配置
WK_MODE=release
WK_CONVERSATION_ON=true
WK_WEBHOOK_GRPCADDR=tangsengdaodaoserver:6979
WK_DATASOURCE_ADDR=http://tangsengdaodaoserver:8090/v1/datasource
WK_DATASOURCE_CHANNELINFOON=true
WK_TOKENAUTHON=true
WK_WHITELISTOFFOFPERSON=true
WK_JWT_SECRET=${WK_JWT_SECRET}
WK_EXTERNAL_IP=${PUBLIC_IP}
WK_EXTERNAL_TCPADDR=${PUBLIC_IP}:5100
WK_EXTERNAL_WSADDR=wss://${WS_DOMAIN}/ws
WK_EXTERNAL_WSSADDR=wss://${WS_DOMAIN}/ws

# TangSengDaoDao 业务配置
TS_MODE=release
TS_WUKONGIM_APIURL=http://wukongim:5001
TS_DB_REDISADDR=redis:6379
TS_SMSCODE=${SMS_CODE}
TS_FILESERVICE=minio
TS_MINIO_URL=http://minio:9000
TS_MINIO_UPLOADURL=http://minio:9000
TS_MINIO_DOWNLOADURL=https://${MINIO_DOMAIN}
TS_EXTERNAL_IP=${PUBLIC_IP}
TS_EXTERNAL_BASEURL=https://${API_DOMAIN}
TS_EXTERNAL_WEBLOGINURL=https://${WEB_DOMAIN}
TS_AVATAR_DEFAULTBASEURL=https://${API_DOMAIN}/_dicebear/8.x/avataaars/png?seed={avatar}&size=180
TS_ADMINPWD=${ADMIN_PWD}

# WebRTC 音视频通话与多人会议（coturn + LiveKit SFU + enpu-rtc）
TURN_HOST=${PUBLIC_IP}
TURN_PORT=${TURN_PORT}
TURN_SECRET=${TURN_SECRET}
RTC_LISTEN_PORT=${RTC_LISTEN_PORT}
WUKONGIM_API_URL=http://127.0.0.1:5001
LIVEKIT_PORT=${LIVEKIT_PORT}
LIVEKIT_TCP_PORT=${LIVEKIT_TCP_PORT}
LIVEKIT_UDP_START=${LIVEKIT_UDP_START}
LIVEKIT_UDP_END=${LIVEKIT_UDP_END}
LIVEKIT_API_KEY=${LIVEKIT_API_KEY}
LIVEKIT_API_SECRET=${LIVEKIT_API_SECRET}
LIVEKIT_WS_URL=wss://${API_DOMAIN}/livekit
RTC_MAX_PARTICIPANTS=${RTC_MAX_PARTICIPANTS}

# 容器内存与并发按服务器规格自适应（本机 ${HOST_MEM_MB}MB）
MYSQL_INNODB_POOL=${MYSQL_INNODB_POOL}
MYSQL_MAX_CONN=${MYSQL_MAX_CONN}
REDIS_MAXMEM=${REDIS_MAXMEM}
MINIO_GOMEMLIMIT=${MINIO_GOMEMLIMIT}
WK_GOMEMLIMIT=${WK_GOMEMLIMIT}
TS_GOMEMLIMIT=${TS_GOMEMLIMIT}
OA_WORKERS=${OA_WORKERS}

# 组织架构、RBAC 权限与自定义审批工作流配置（enpu-oa）
OA_LISTEN_HOST=127.0.0.1
OA_LISTEN_PORT=${OA_LISTEN_PORT}
OA_BOT_UID=${OA_BOT_UID}
OA_BOT_NAME=${OA_BOT_NAME}
OA_HOTFIX_CLIENT_BASE=${OA_HOTFIX_CLIENT_BASE:-}
EOF
chmod 600 "${ENV_FILE}" 2>/dev/null || true
ok "已生成 ${ENV_FILE}（内存档位 ${HOST_MEM_MB}MB -> OA_WORKERS=${OA_WORKERS}, MYSQL_INNODB_POOL=${MYSQL_INNODB_POOL}）"

# 免 root 纯配置渲染演练模式：输出全部核心配置模板并安全退出
if [[ "${IS_DRY_RUN}" -eq 1 ]]; then
  render_caddyfile "${DRY_RUN_RENDER_DIR}/caddy/Caddyfile"
  render_turnserver_conf "${DRY_RUN_RENDER_DIR}/rtc/turnserver.conf"
  render_livekit_yaml "${DRY_RUN_RENDER_DIR}/rtc/livekit.yaml"
  sed "s|/opt/tsdd|${INSTALL_DIR}|g" "${SCRIPT_DIR}/rtc/enpu-rtc.service" > "${DRY_RUN_RENDER_DIR}/rtc/enpu-rtc.service"
  sed "s|/opt/tsdd|${INSTALL_DIR}|g" "${SCRIPT_DIR}/rtc/enpu-livekit.service" > "${DRY_RUN_RENDER_DIR}/rtc/enpu-livekit.service"
  if [[ -f "${SCRIPT_DIR}/oa/enpu-oa.service" ]]; then
    sed \
      -e "s|__INSTALL_DIR__|${INSTALL_DIR}|g" \
      -e "s|__OA_LISTEN_PORT__|${OA_LISTEN_PORT}|g" \
      "${SCRIPT_DIR}/oa/enpu-oa.service" > "${DRY_RUN_RENDER_DIR}/oa/enpu-oa.service"
  fi
  ok "纯渲染演练完成，全部配置文件已写入：${DRY_RUN_RENDER_DIR}"
  exit 0
fi

# 3. 部署恩普方案B（雾光淡蓝）预编译网页端与管理后台
if [[ -f "${SCRIPT_DIR}/dist/enpu-web-dist.tar.gz" ]]; then
  log "部署恩普方案B 网页聊天端 -> ${INSTALL_DIR}/web-dist ..."
  rm -rf "${INSTALL_DIR}/web-dist/"*
  tar -xzf "${SCRIPT_DIR}/dist/enpu-web-dist.tar.gz" -C "${INSTALL_DIR}/web-dist/"
  chmod -R a+rX "${INSTALL_DIR}/web-dist"
  ok "网页聊天端已就绪"
else
  warn "未找到 ${SCRIPT_DIR}/dist/enpu-web-dist.tar.gz，将跳过覆盖 web-dist"
fi

if [[ -f "${SCRIPT_DIR}/dist/enpu-manager-dist.tar.gz" ]]; then
  log "部署恩普方案B 管理后台 -> ${INSTALL_DIR}/manager-dist ..."
  rm -rf "${INSTALL_DIR}/manager-dist/"*
  tar -xzf "${SCRIPT_DIR}/dist/enpu-manager-dist.tar.gz" -C "${INSTALL_DIR}/manager-dist/"
  if [[ -f "${INSTALL_DIR}/manager-dist/tsdd-config.js" ]]; then
    sed -i "s|__ENPU_API_DOMAIN__|${API_DOMAIN}|g" "${INSTALL_DIR}/manager-dist/tsdd-config.js"
  fi
  chmod -R a+rX "${INSTALL_DIR}/manager-dist"
  ok "管理后台已就绪"
else
  warn "未找到 ${SCRIPT_DIR}/dist/enpu-manager-dist.tar.gz，将跳过覆盖 manager-dist"
fi

# 4. 复制 docker-compose.yaml 并启动容器组
cp "${SCRIPT_DIR}/docker-compose.yaml" "${INSTALL_DIR}/docker-compose.yaml"
log "拉取镜像并启动 7 个服务端容器（首次拉取约 1~3 分钟）..."
(cd "${INSTALL_DIR}" && docker compose up -d)

log "等待业务 API 服务健康就绪 (http://127.0.0.1:8090/v1/health)..."
READY=0
for _ in $(seq 1 45); do
  if curl -fsS --max-time 3 http://127.0.0.1:8090/v1/health 2>/dev/null | grep -q '"status":"up"'; then
    READY=1
    break
  fi
  sleep 2
done
if [[ "${READY}" -eq 1 ]]; then
  ok "业务 API、MySQL、Redis 与 MinIO 健康检查全部通过"
else
  warn "业务 API 尚未在 90 秒内返回 up，请运行 bash server/healthcheck.sh 或 docker logs tsdd-server 排查"
fi

# 5. 生成下载导航页（自动识别 /var/www/tsdd-download 下的客户端安装包）
if [[ -f "${SCRIPT_DIR}/scripts/render-download-page.py" ]]; then
  log "生成恩普方案B 扫码下载导航页 -> ${DOWNLOAD_DIR}/index.html ..."
  python3 "${SCRIPT_DIR}/scripts/render-download-page.py" \
    --web-url "https://${WEB_DOMAIN}" \
    --download-dir "${DOWNLOAD_DIR}" \
    --logo "${REPO_ROOT}/brand/enpu-logo-rounded.svg" || warn "下载页生成警告，可后续手动运行 render-download-page.py"
fi

# 6. 配置并启动自建 WebRTC coturn + LiveKit SFU + enpu-rtc 信令微服务
if [[ -f "${SCRIPT_DIR}/rtc/enpu_rtc_server.py" ]]; then
  log "配置自建 coturn STUN/TURN、LiveKit SFU 媒体网关与 enpu-rtc 信令微服务..."
  mkdir -p "${INSTALL_DIR}/rtc" "${INSTALL_DIR}/rtc/web_dist"
  cp "${SCRIPT_DIR}/rtc/enpu_rtc_server.py" "${INSTALL_DIR}/rtc/enpu_rtc_server.py"
  chmod 755 "${INSTALL_DIR}/rtc/enpu_rtc_server.py"

  # 6a. 部署多人会议室统一前端静态包 -> ${INSTALL_DIR}/rtc/web_dist
  if [[ -f "${SCRIPT_DIR}/rtc/web_dist/index.html" ]]; then
    log "复制预编译多人会议室前端 -> ${INSTALL_DIR}/rtc/web_dist ..."
    rm -rf "${INSTALL_DIR}/rtc/web_dist/"*
    cp -R "${SCRIPT_DIR}/rtc/web_dist/"* "${INSTALL_DIR}/rtc/web_dist/"
    chmod -R a+rX "${INSTALL_DIR}/rtc/web_dist"
    ok "多人会议室前端静态产物已就绪"
  elif [[ -f "${SCRIPT_DIR}/dist/enpu-rtc-web-dist.tar.gz" ]]; then
    log "解压预编译多人会议室前端归档 -> ${INSTALL_DIR}/rtc/web_dist ..."
    rm -rf "${INSTALL_DIR}/rtc/web_dist/"*
    tar -xzf "${SCRIPT_DIR}/dist/enpu-rtc-web-dist.tar.gz" -C "${INSTALL_DIR}/rtc/web_dist/"
    chmod -R a+rX "${INSTALL_DIR}/rtc/web_dist"
    ok "多人会议室前端静态产物已就绪"
  else
    warn "未检测到预编译多人会议室前端产物 (${SCRIPT_DIR}/rtc/web_dist/index.html)"
  fi

  # 6b. 安装并启动开源 LiveKit SFU 服务器 (Go 单二进制，支持离线与代理兜底)
  install_livekit_binary

  if [[ -f "${SCRIPT_DIR}/rtc/livekit.yaml.template" ]]; then
    render_livekit_yaml "${INSTALL_DIR}/rtc/livekit.yaml"
    chmod 600 "${INSTALL_DIR}/rtc/livekit.yaml"
  fi

  if [[ -x /usr/local/bin/livekit-server && -f "${SCRIPT_DIR}/rtc/enpu-livekit.service" ]]; then
    sed "s|/opt/tsdd|${INSTALL_DIR}|g" "${SCRIPT_DIR}/rtc/enpu-livekit.service" > /etc/systemd/system/enpu-livekit.service
    systemctl daemon-reload
    systemctl enable enpu-livekit >/dev/null 2>&1 || true
    systemctl restart enpu-livekit
    LK_READY=0
    for _ in $(seq 1 15); do
      if curl -fsS --max-time 2 "http://127.0.0.1:${LIVEKIT_PORT}/" >/dev/null 2>&1; then
        LK_READY=1
        break
      fi
      sleep 1
    done
    if [[ "${LK_READY}" -eq 1 ]]; then
      ok "LiveKit SFU (:${LIVEKIT_PORT}, TCP:${LIVEKIT_TCP_PORT}, UDP:${LIVEKIT_UDP_START}-${LIVEKIT_UDP_END}) 运行就绪"
    else
      warn "enpu-livekit 未在 15 秒内响应，请检查 journalctl -u enpu-livekit -n 50"
    fi
  fi

  if [[ -f /etc/default/coturn ]]; then
    sed -i 's/^#\?TURNSERVER_ENABLED=.*/TURNSERVER_ENABLED=1/' /etc/default/coturn
  fi
  render_turnserver_conf /etc/turnserver.conf
  chmod 640 /etc/turnserver.conf
  chown root:turnserver /etc/turnserver.conf 2>/dev/null || true
  systemctl enable coturn >/dev/null 2>&1 || true
  systemctl restart coturn

  sed "s|/opt/tsdd|${INSTALL_DIR}|g" "${SCRIPT_DIR}/rtc/enpu-rtc.service" > /etc/systemd/system/enpu-rtc.service
  systemctl daemon-reload
  systemctl enable enpu-rtc >/dev/null 2>&1 || true
  systemctl restart enpu-rtc

  RTC_READY=0
  for _ in $(seq 1 15); do
    if curl -fsS --max-time 2 "http://127.0.0.1:${RTC_LISTEN_PORT}/v1/rtc/health" 2>/dev/null | grep -Eq '"status"[[:space:]]*:[[:space:]]*"up"'; then
      RTC_READY=1
      break
    fi
    sleep 1
  done
  if [[ "${RTC_READY}" -eq 1 ]]; then
    ok "coturn (:${TURN_PORT}, external-ip=${COTURN_EXTERNAL_IP}) 与 enpu-rtc (:${RTC_LISTEN_PORT}) 运行就绪"
  else
    warn "enpu-rtc 未在 15 秒内响应，请检查 journalctl -u enpu-rtc -n 50"
  fi
fi

# 6c. 配置并启动企业组织架构、RBAC 与自定义审批流微服务 (enpu-oa)
if [[ -f "${SCRIPT_DIR}/oa/main.py" ]]; then
  log "部署企业组织架构、RBAC 权限与审批工作流引擎 (enpu-oa) -> ${INSTALL_DIR}/oa ..."
  mkdir -p "${INSTALL_DIR}/oa" "${INSTALL_DIR}/oa/uploads" "${INSTALL_DIR}/oa/web_dist"
  cp "${SCRIPT_DIR}/oa/main.py" "${INSTALL_DIR}/oa/main.py"
  cp "${SCRIPT_DIR}/oa/requirements.txt" "${INSTALL_DIR}/oa/requirements.txt"
  if [[ -f "${REPO_ROOT}/RELEASE.json" ]]; then
    cp "${REPO_ROOT}/RELEASE.json" "${INSTALL_DIR}/oa/RELEASE.json"
  fi
  rm -rf "${INSTALL_DIR}/oa/enpu_oa"
  cp -R "${SCRIPT_DIR}/oa/enpu_oa" "${INSTALL_DIR}/oa/enpu_oa"

  # 部署 OA 工作台前端静态包 -> ${INSTALL_DIR}/oa/web_dist
  if [[ -f "${SCRIPT_DIR}/oa/web_dist/index.html" ]]; then
    log "复制预编译 OA 工作台静态前端 -> ${INSTALL_DIR}/oa/web_dist ..."
    rm -rf "${INSTALL_DIR}/oa/web_dist/"*
    cp -R "${SCRIPT_DIR}/oa/web_dist/"* "${INSTALL_DIR}/oa/web_dist/"
    chmod -R a+rX "${INSTALL_DIR}/oa/web_dist"
    ok "OA 工作台前端静态产物已就绪"
  elif [[ -f "${SCRIPT_DIR}/dist/enpu-oa-web-dist.tar.gz" ]]; then
    log "解压预编译 OA 工作台静态归档 -> ${INSTALL_DIR}/oa/web_dist ..."
    rm -rf "${INSTALL_DIR}/oa/web_dist/"*
    tar -xzf "${SCRIPT_DIR}/dist/enpu-oa-web-dist.tar.gz" -C "${INSTALL_DIR}/oa/web_dist/"
    chmod -R a+rX "${INSTALL_DIR}/oa/web_dist"
    ok "OA 工作台前端静态产物已就绪"
  elif command -v npm >/dev/null 2>&1 && [[ -f "${REPO_ROOT}/clients/oa_web/package.json" ]]; then
    log "使用本机 npm 构建 OA 工作台前端 -> ${INSTALL_DIR}/oa/web_dist ..."
    (cd "${REPO_ROOT}/clients/oa_web" && npm install --no-audit --no-fund && npm run build)
    if [[ -f "${SCRIPT_DIR}/oa/web_dist/index.html" ]]; then
      rm -rf "${INSTALL_DIR}/oa/web_dist/"*
      cp -R "${SCRIPT_DIR}/oa/web_dist/"* "${INSTALL_DIR}/oa/web_dist/"
      chmod -R a+rX "${INSTALL_DIR}/oa/web_dist"
      ok "OA 工作台前端现场构建并部署完成"
    fi
  else
    warn "未检测到预编译 OA 前端产物 (${SCRIPT_DIR}/oa/web_dist/index.html)，请先构建 clients/oa_web"
  fi

  # 初始化独立 Python 虚拟环境并安装 FastAPI / SQLAlchemy / PyMySQL / segno 等依赖
  if [[ ! -x "${INSTALL_DIR}/oa/.venv/bin/python" ]]; then
    log "创建 enpu-oa Python 虚拟环境 (${INSTALL_DIR}/oa/.venv)..."
    python3 -m venv "${INSTALL_DIR}/oa/.venv"
  fi
  log "安装/更新 enpu-oa Python 运行依赖..."
  "${INSTALL_DIR}/oa/.venv/bin/pip" install --quiet --upgrade pip
  "${INSTALL_DIR}/oa/.venv/bin/pip" install --quiet -r "${INSTALL_DIR}/oa/requirements.txt"

  sed \
    -e "s|__INSTALL_DIR__|${INSTALL_DIR}|g" \
    -e "s|__OA_LISTEN_PORT__|${OA_LISTEN_PORT}|g" \
    "${SCRIPT_DIR}/oa/enpu-oa.service" > /etc/systemd/system/enpu-oa.service
  systemctl daemon-reload
  systemctl enable enpu-oa >/dev/null 2>&1 || true
  systemctl restart enpu-oa

  OA_READY=0
  for _ in $(seq 1 25); do
    if curl -fsS --max-time 2 "http://127.0.0.1:${OA_LISTEN_PORT}/v1/oa/health" 2>/dev/null | grep -Eq '"status"[[:space:]]*:[[:space:]]*"up"'; then
      OA_READY=1
      break
    fi
    sleep 1
  done
  if [[ "${OA_READY}" -eq 1 ]]; then
    ok "enpu-oa 组织权限与审批工作流引擎 (:${OA_LISTEN_PORT}) 运行就绪"
  else
    warn "enpu-oa 未在 25 秒内响应，请检查 journalctl -u enpu-oa -n 50"
  fi
fi

# 7. 配置并重载 Caddyfile（如已有非本脚本管理的 Caddyfile 先自动备份）
CADDY_FILE="/etc/caddy/Caddyfile"
if [[ -f "${CADDY_FILE}" ]] && ! grep -q "Managed by enpu-im" "${CADDY_FILE}"; then
  BACKUP_CADDY="${CADDY_FILE}.bak.$(date +%Y%m%d%H%M%S)"
  cp "${CADDY_FILE}" "${BACKUP_CADDY}"
  warn "已将原 Caddyfile 备份至 ${BACKUP_CADDY}"
fi

render_caddyfile "${CADDY_FILE}"

caddy validate --config "${CADDY_FILE}" >/dev/null
systemctl reload caddy 2>/dev/null || systemctl restart caddy
ok "Caddy 自动 HTTPS 网关已校验并生效"

# 纯内网单 IP HTTPS 模式：触发本机握手以生成 Caddy Local CA，并幂等安装到系统信任根及下载目录
if [[ "${USE_INTERNAL_TLS}" -eq 1 ]]; then
  curl -ksS --max-time 5 -o /dev/null "https://${WEB_DOMAIN}/" 2>/dev/null || true
  CADDY_LOCAL_CA="/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt"
  if [[ -f "${CADDY_LOCAL_CA}" ]]; then
    if [[ ! -f /usr/local/share/ca-certificates/enpu-caddy-local-ca.crt ]] || ! cmp -s "${CADDY_LOCAL_CA}" /usr/local/share/ca-certificates/enpu-caddy-local-ca.crt; then
      cp -f "${CADDY_LOCAL_CA}" /usr/local/share/ca-certificates/enpu-caddy-local-ca.crt
      chmod 644 /usr/local/share/ca-certificates/enpu-caddy-local-ca.crt
      update-ca-certificates >/dev/null 2>&1 || warn "update-ca-certificates 执行警告，请手动检查"
      ok "已将 Caddy Local CA 根证书安装到宿主机系统信任根"
    fi
    mkdir -p "${DOWNLOAD_DIR}"
    cp -f "${CADDY_LOCAL_CA}" "${DOWNLOAD_DIR}/enpu-internal-ca.crt"
    chmod 644 "${DOWNLOAD_DIR}/enpu-internal-ca.crt"
    ok "已导出内网根证书至 ${DOWNLOAD_DIR}/enpu-internal-ca.crt"
  else
    warn "未在 ${CADDY_LOCAL_CA} 检测到 Caddy Local CA，请稍后重试握手并导出"
  fi
fi

# 8. 打印交付摘要
cat <<EOF

================================================================================
  恩普内部通信（方案B · 雾光淡蓝）服务端部署完成！
================================================================================
  网页聊天端   : https://${WEB_DOMAIN}/
  审批与组织中心: https://${WEB_DOMAIN}/oa-web/
  多人会议引擎 : https://${WEB_DOMAIN}/rtc-web/
  扫码下载中心 : https://${WEB_DOMAIN}/download/
  管理后台     : https://${ADMIN_DOMAIN}/
    ├─ 管理员账号 : superAdmin
    └─ 管理员密码 : ${ADMIN_PWD}
  业务 API     : https://${API_DOMAIN}/v1/
  WSS 通道     : wss://${WS_DOMAIN}/ws
  对象存储     : https://${MINIO_DOMAIN}/
  原生 TCP通道 : ${PUBLIC_IP}:5100
  机房内网 IP  : ${LAN_IP} (coturn external-ip=${COTURN_EXTERNAL_IP})
  LiveKit SFU  : wss://${API_DOMAIN}/livekit (TCP ${LIVEKIT_TCP_PORT} / UDP ${LIVEKIT_UDP_START}-${LIVEKIT_UDP_END})
  注册测试码   : ${SMS_CODE}
  配置文件位置 : ${ENV_FILE}（权限 600，请妥善保管）
--------------------------------------------------------------------------------
  请在路由器端口映射 / 防火墙放行以下入站端口：
    - 80/tcp                (标准 443 模式 HTTPS 证书自动签发与 HTTP 跳转；非标端口 DNS-01 模式可不放行)
    - ${HTTPS_PORT}/tcp               (HTTPS 网页端 / API / WSS / RTC信令 / LiveKit WSS / 下载站)
    - ${HTTPS_PORT}/udp               (HTTP/3 QUIC，可选推荐)
    - 8443/tcp              (单 IP 模式底层管理后台 HTTPS 或自定义非标 HTTPS 端口)
    - 9443/tcp              (单 IP 模式 MinIO 对象存储 HTTPS)
    - 5100/tcp              (Android / iOS 原生客户端长连接消息通道)
    - 3478/tcp+udp          (WebRTC STUN/TURN 语音与视频通话打洞与中继)
    - 7881/tcp              (LiveKit SFU RTC over TCP 弱网穿透媒体端口)
    - 49160-49600/udp       (WebRTC TURN 媒体中继端口段)
    - 50000-50200/udp       (LiveKit SFU 多人音视频与屏幕共享 UDP 媒体端口段)
--------------------------------------------------------------------------------
  推荐后续操作（物理机上线必做）：
    1. 系统调优与防攻击加固 : sudo bash ${SCRIPT_DIR}/scripts/optimize-and-harden-debian13.sh
    2. 全链路健康巡检       : sudo bash ${SCRIPT_DIR}/healthcheck.sh
    3. 创建测试账号         : sudo bash ${SCRIPT_DIR}/scripts/create-user.sh 13800000001 Enpu2026! 测试员工A
    4. 打包客户端           : 在 GitHub Actions 运行 build.yml，api_url 填写 https://${API_DOMAIN}
================================================================================
EOF
