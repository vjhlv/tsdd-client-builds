#!/usr/bin/env bash
# ==============================================================================
# 恩普内部通信（方案B · 雾光淡蓝）服务端一键幂等安装与配置脚本
# 适用系统：Debian 11/12/13、Ubuntu 20.04/22.04/24.04（推荐 2C2G+）
#
# 使用示例：
#   1) 零域名自动 HTTPS 模式（自动使用 sslip.io 免费签发 Let's Encrypt 证书）：
#      sudo bash server/install.sh
#
#   2) 自定义企业域名模式（需先将 im / api.im / admin.im / minio.im 解析到本机公网 IP）：
#      sudo bash server/install.sh --domain im.enpu.com --email ops@enpu.com
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

INSTALL_DIR="/opt/tsdd"
DOWNLOAD_DIR="/var/www/tsdd-download"
PUBLIC_IP=""
BASE_DOMAIN=""
ACME_EMAIL="ops@enpu.local"
SMS_CODE="886699"
ADMIN_PWD=""
SKIP_SWAP=0
FORCE_REINIT_ENV=0

log()  { printf "\033[1;34m[EnpuIM]\033[0m %s\n" "$*"; }
ok()   { printf "\033[1;32m[  OK  ]\033[0m %s\n" "$*"; }
warn() { printf "\033[1;33m[ WARN ]\033[0m %s\n" "$*"; }
err()  { printf "\033[1;31m[ FAIL ]\033[0m %s\n" "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
用法: sudo bash server/install.sh [选项]

选项:
  --ip <IPv4>            指定服务器公网 IPv4（不传则自动探测）
  --domain <DOMAIN>      指定主域名，如 im.enpu.com（不传则自动使用 <ip>.sslip.io）
  --email <EMAIL>        Let's Encrypt 证书通知邮箱（默认 ops@enpu.local）
  --install-dir <DIR>    服务端运行目录（默认 /opt/tsdd）
  --sms-code <CODE>      注册测试万能验证码（默认 886699）
  --admin-pwd <PWD>      指定管理后台 superAdmin 密码（默认自动随机生成）
  --skip-swap            跳过 2GB Swap 自动创建
  --force-reinit-env     强制重新生成 .env（警告：会重置数据库/MinIO 密码！）
  -h, --help             显示帮助信息
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ip)               PUBLIC_IP="${2:-}"; shift 2 ;;
    --domain)           BASE_DOMAIN="${2:-}"; shift 2 ;;
    --email)            ACME_EMAIL="${2:-}"; shift 2 ;;
    --install-dir)      INSTALL_DIR="${2:-}"; shift 2 ;;
    --sms-code)         SMS_CODE="${2:-}"; shift 2 ;;
    --admin-pwd)        ADMIN_PWD="${2:-}"; shift 2 ;;
    --skip-swap)        SKIP_SWAP=1; shift ;;
    --force-reinit-env) FORCE_REINIT_ENV=1; shift ;;
    -h|--help)          usage; exit 0 ;;
    *)                  err "未知参数: $1（使用 --help 查看用法）" ;;
  esac
done

[[ "${EUID}" -eq 0 ]] || err "请使用 root 权限或 sudo 运行本脚本！"

rand_alnum() {
  local len="${1:-20}"
  python3 -c "import secrets, string, sys; a = string.ascii_letters + string.digits; print(''.join(secrets.choice(a) for _ in range(int(sys.argv[1]))))" "${len}"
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

ensure_swap() {
  if [[ "${SKIP_SWAP}" -eq 1 ]]; then
    return 0
  fi
  local mem_mb swap_active
  mem_mb="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)"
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
  log "检查基础系统工具、Docker、Docker Compose v2 与 Caddy..."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq ca-certificates curl gnupg lsb-release openssl python3 python3-venv python3-pip python3-aiohttp coturn tar >/dev/null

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
  ok "Docker、Compose v2、Caddy、coturn 与 python3-aiohttp 就绪"
}

# 1. 检测公网 IP 与域名规划
if [[ -z "${PUBLIC_IP}" ]]; then
  PUBLIC_IP="$(detect_public_ip)" || err "无法自动探测公网 IPv4，请通过 --ip <公网IP> 显式指定"
fi
if [[ -z "${BASE_DOMAIN}" ]]; then
  BASE_DOMAIN="${PUBLIC_IP//./-}.sslip.io"
  log "未指定自定义域名，启用零域名自动 HTTPS 模式：${BASE_DOMAIN}"
fi

WEB_DOMAIN="${BASE_DOMAIN}"
ADMIN_DOMAIN="admin.${BASE_DOMAIN}"
API_DOMAIN="api.${BASE_DOMAIN}"
MINIO_DOMAIN="minio.${BASE_DOMAIN}"

log "目标部署规划："
log "  公网 IP   : ${PUBLIC_IP}"
log "  网页端    : https://${WEB_DOMAIN}"
log "  审批工作台: https://${WEB_DOMAIN}/oa-web/"
log "  下载中心  : https://${WEB_DOMAIN}/download/"
log "  管理后台  : https://${ADMIN_DOMAIN}"
log "  业务 API  : https://${API_DOMAIN}"
log "  对象存储  : https://${MINIO_DOMAIN}"
log "  TCP 通道  : ${PUBLIC_IP}:5100"

ensure_swap
install_dependencies

# 2. 初始化目录与 .env
mkdir -p "${INSTALL_DIR}" "${INSTALL_DIR}/web-dist" "${INSTALL_DIR}/manager-dist" "${INSTALL_DIR}/tsdd/configs" "${DOWNLOAD_DIR}"
ENV_FILE="${INSTALL_DIR}/.env"

MYSQL_ROOT_PASSWORD=""
MYSQL_DATABASE="im"
MINIO_ROOT_USER="enpuminio"
MINIO_ROOT_PASSWORD=""
WK_JWT_SECRET=""
TURN_SECRET=""
TURN_PORT="3478"
RTC_LISTEN_PORT="8095"
OA_LISTEN_PORT="8096"
OA_BOT_UID="u_enpu_approval"
OA_BOT_NAME="审批通知"

if [[ -f "${ENV_FILE}" && "${FORCE_REINIT_ENV}" -eq 0 ]]; then
  log "检测到已有 ${ENV_FILE}，保留现有数据库、MinIO、JWT 与管理员凭据并更新域名配置..."
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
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
OA_LISTEN_PORT="${OA_LISTEN_PORT:-8096}"
OA_BOT_UID="${OA_BOT_UID:-u_enpu_approval}"
OA_BOT_NAME="${OA_BOT_NAME:-审批通知}"

cat > "${ENV_FILE}" <<EOF
EXTERNAL_IP=${PUBLIC_IP}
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
WK_WHITELISTOFFOFPERSON=false
WK_JWT_SECRET=${WK_JWT_SECRET}
WK_EXTERNAL_IP=${PUBLIC_IP}
WK_EXTERNAL_TCPADDR=${PUBLIC_IP}:5100
WK_EXTERNAL_WSADDR=wss://${WEB_DOMAIN}/ws
WK_EXTERNAL_WSSADDR=wss://${WEB_DOMAIN}/ws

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

# WebRTC 音视频通话配置（coturn + enpu-rtc）
TURN_HOST=${PUBLIC_IP}
TURN_PORT=${TURN_PORT}
TURN_SECRET=${TURN_SECRET}
RTC_LISTEN_PORT=${RTC_LISTEN_PORT}

# 组织架构、RBAC 权限与自定义审批工作流配置（enpu-oa）
OA_LISTEN_HOST=127.0.0.1
OA_LISTEN_PORT=${OA_LISTEN_PORT}
OA_BOT_UID=${OA_BOT_UID}
OA_BOT_NAME=${OA_BOT_NAME}
EOF
chmod 600 "${ENV_FILE}"
ok "已生成 ${ENV_FILE}（权限 600）"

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

# 6. 配置并启动自建 WebRTC coturn + enpu-rtc 信令微服务
if [[ -f "${SCRIPT_DIR}/rtc/enpu_rtc_server.py" ]]; then
  log "配置自建 coturn STUN/TURN 媒体中继与 enpu-rtc 信令微服务..."
  mkdir -p "${INSTALL_DIR}/rtc"
  cp "${SCRIPT_DIR}/rtc/enpu_rtc_server.py" "${INSTALL_DIR}/rtc/enpu_rtc_server.py"
  chmod 755 "${INSTALL_DIR}/rtc/enpu_rtc_server.py"

  if [[ -f /etc/default/coturn ]]; then
    sed -i 's/^#\?TURNSERVER_ENABLED=.*/TURNSERVER_ENABLED=1/' /etc/default/coturn
  fi
  sed \
    -e "s|__TURN_PORT__|${TURN_PORT}|g" \
    -e "s|__EXTERNAL_IP__|${PUBLIC_IP}|g" \
    -e "s|__TURN_SECRET__|${TURN_SECRET}|g" \
    -e "s|__TURN_REALM__|${BASE_DOMAIN}|g" \
    "${SCRIPT_DIR}/rtc/turnserver.conf.template" > /etc/turnserver.conf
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
    ok "coturn (:${TURN_PORT}) 与 enpu-rtc (:${RTC_LISTEN_PORT}) 运行就绪"
  else
    warn "enpu-rtc 未在 15 秒内响应，请检查 journalctl -u enpu-rtc -n 50"
  fi
fi

# 6b. 配置并启动企业组织架构、RBAC 与自定义审批流微服务 (enpu-oa)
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

  # 初始化独立 Python 虚拟环境并安装 FastAPI / SQLAlchemy / PyMySQL 等依赖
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

sed \
  -e "s|__ACME_EMAIL__|${ACME_EMAIL}|g" \
  -e "s|__WEB_DOMAIN__|${WEB_DOMAIN}|g" \
  -e "s|__ADMIN_DOMAIN__|${ADMIN_DOMAIN}|g" \
  -e "s|__API_DOMAIN__|${API_DOMAIN}|g" \
  -e "s|__MINIO_DOMAIN__|${MINIO_DOMAIN}|g" \
  "${SCRIPT_DIR}/caddy/Caddyfile.template" > "${CADDY_FILE}"

caddy validate --config "${CADDY_FILE}" >/dev/null
systemctl reload caddy 2>/dev/null || systemctl restart caddy
ok "Caddy 自动 HTTPS 网关已校验并生效"

# 7. 打印交付摘要
cat <<EOF

================================================================================
  恩普内部通信（方案B · 雾光淡蓝）服务端部署完成！
================================================================================
  网页聊天端   : https://${WEB_DOMAIN}/
  审批与组织中心: https://${WEB_DOMAIN}/oa-web/
  扫码下载中心 : https://${WEB_DOMAIN}/download/
  管理后台     : https://${ADMIN_DOMAIN}/
    ├─ 管理员账号 : superAdmin
    └─ 管理员密码 : ${ADMIN_PWD}
  业务 API     : https://${API_DOMAIN}/v1/
  对象存储     : https://${MINIO_DOMAIN}/
  原生 TCP通道 : ${PUBLIC_IP}:5100
  注册测试码   : ${SMS_CODE}
  配置文件位置 : ${ENV_FILE}（权限 600，请妥善保管）
--------------------------------------------------------------------------------
  请在云厂商安全组 / 防火墙放行以下入站端口：
    - 80/tcp          (HTTPS 证书自动签发与 HTTP 跳转)
    - 443/tcp         (HTTPS 网页端 / API / WSS / RTC信令 / 管理后台 / 下载站)
    - 443/udp         (HTTP/3 QUIC，可选推荐)
    - 5100/tcp        (Android / iOS 原生客户端长连接消息通道)
    - 3478/tcp+udp    (WebRTC STUN/TURN 语音与视频通话打洞与中继)
    - 49160-49200/udp (WebRTC TURN 媒体中继端口段)
--------------------------------------------------------------------------------
  推荐后续操作：
    1. 全链路巡检 : sudo bash ${SCRIPT_DIR}/healthcheck.sh
    2. 创建账号   : sudo bash ${SCRIPT_DIR}/scripts/create-user.sh 13800000001 Enpu2026! 测试员工A
    3. 打包客户端 : 在 GitHub Actions 运行 build.yml，api_url 填写 https://${API_DOMAIN}
================================================================================
EOF
