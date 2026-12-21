#!/usr/bin/env bash
# ==============================================================================
# 恩普内部通信 服务端全链路一键健康巡检脚本
# 支持企业机房 NAT 双 IP 环境：优先 --resolve 127.0.0.1 精确校验本机 Caddy+TLS，
# 再附加检测公网域名回流，区分服务宕机与路由器未开 Hairpin NAT / Split-DNS
# ==============================================================================
set -euo pipefail

INSTALL_DIR="${1:-/opt/tsdd}"
ENV_FILE="${INSTALL_DIR}/.env"

ok()   { printf "\033[1;32m[ OK ]\033[0m %s\n" "$*"; }
warn() { printf "\033[1;33m[WARN]\033[0m %s\n" "$*"; WARN_COUNT=$((WARN_COUNT + 1)); }
fail() { printf "\033[1;31m[FAIL]\033[0m %s\n" "$*"; FAIL_COUNT=$((FAIL_COUNT + 1)); }
FAIL_COUNT=0
WARN_COUNT=0
HAIRPIN_WARNED=0

is_ipv4() {
  local host="${1:-}"
  [[ "${host}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]
}

extract_host() {
  local url="$1"
  local rest="${url#*://}"
  local hostport="${rest%%/*}"
  printf "%s" "${hostport%%:*}"
}

extract_port() {
  local url="$1"
  local rest="${url#*://}"
  local hostport="${rest%%/*}"
  if [[ "${hostport}" == *:* ]]; then
    printf "%s" "${hostport##*:}"
  else
    if [[ "${url}" == https://* ]]; then
      printf "443"
    else
      printf "80"
    fi
  fi
}

check_https_endpoint() {
  local url="$1"
  local domain port local_code direct_code
  domain="$(extract_host "${url}")"
  port="$(extract_port "${url}")"

  if [[ "${url}" == https://* && -n "${domain}" ]]; then
    if is_ipv4 "${domain}"; then
      # 纯内网单 IP HTTPS 模式（含 :8443 / :9443 端口）直接请求 IP，跳过 --resolve
      local_code="$(curl -fsS -o /dev/null -w '%{http_code}' --max-time 8 "${url}" 2>/dev/null || echo 000)"
      if [[ "${local_code}" == "200" ]]; then
        ok "HTTPS ${local_code} (纯内网 IP 直连正常) -> ${url}"
      else
        fail "HTTPS ${local_code} (纯内网 IP 直连异常，请确认 Caddy 运行与 CA 证书已信任) -> ${url}"
      fi
      return
    fi

    local_code="$(curl -fsS -o /dev/null -w '%{http_code}' --max-time 8 --resolve "${domain}:${port}:127.0.0.1" "${url}" 2>/dev/null || echo 000)"
    if [[ "${local_code}" == "200" ]]; then
      direct_code="$(curl -fsS -o /dev/null -w '%{http_code}' --max-time 5 "${url}" 2>/dev/null || echo 000)"
      if [[ "${direct_code}" == "200" ]]; then
        ok "HTTPS ${local_code} (本机 Caddy+TLS 与公网回流均正常) -> ${url}"
      else
        ok "HTTPS ${local_code} (本机 --resolve 127.0.0.1:${port} Caddy+TLS 正常) -> ${url}"
        warn "公网域名回流探测返回 HTTP ${direct_code} -> ${url}；服务本身运行正常，请在企业路由器开启 Hairpin NAT（内网回流）或配置内网 Split-DNS 指向本机内网 IP"
        HAIRPIN_WARNED=1
      fi
    else
      fail "HTTPS ${local_code} (本机 --resolve ${domain}:${port}:127.0.0.1 链路异常) -> ${url}"
    fi
  else
    local_code="$(curl -fsS -o /dev/null -w '%{http_code}' --max-time 8 "${url}" 2>/dev/null || echo 000)"
    if [[ "${local_code}" == "200" ]]; then
      ok "HTTP ${local_code} -> ${url}"
    else
      fail "HTTP ${local_code} -> ${url}"
    fi
  fi
}

echo "=== 1. 系统服务与资源概览 ==="
if systemctl is-active --quiet caddy; then ok "caddy 服务运行中"; else fail "caddy 服务未运行"; fi
if systemctl is-active --quiet coturn; then ok "coturn STUN/TURN 服务运行中"; else fail "coturn 服务未运行"; fi
if systemctl is-active --quiet enpu-rtc; then ok "enpu-rtc 音视频信令服务运行中"; else fail "enpu-rtc 服务未运行"; fi
if systemctl is-active --quiet enpu-livekit; then ok "enpu-livekit 多人音视频 SFU 服务运行中"; else fail "enpu-livekit 服务未运行"; fi
if systemctl is-active --quiet enpu-oa; then ok "enpu-oa 组织权限与审批工作流服务运行中"; else fail "enpu-oa 服务未运行"; fi
free -h | awk 'NR<=3{print "  " $0}'
df -h / | awk 'NR==2{print "  根分区磁盘: 已用 " $3 " / 共 " $2 " (" $5 ")"}'
if [[ -d /data ]]; then
  df -h /data | awk 'NR==2{print "  数据盘 /data: 已用 " $3 " / 共 " $2 " (" $5 ")"}'
fi

echo ""
echo "=== 2. Docker 容器运行状态 ==="
docker ps --filter "name=tsdd-" --format "  {{.Names}}\t{{.Status}}"
RUNNING_CNT="$(docker ps --filter "name=tsdd-" --filter "status=running" -q | wc -l)"
if [[ "${RUNNING_CNT}" -ge 7 ]]; then
  ok "7 个核心容器全部运行中"
else
  fail "核心容器运行数量不足 (${RUNNING_CNT}/7)"
fi

echo ""
echo "=== 3. 本机端口与核心接口检查 ==="
HEALTH_JSON="$(curl -fsS --max-time 5 http://127.0.0.1:8090/v1/health 2>/dev/null || echo 'ERROR')"
if echo "${HEALTH_JSON}" | grep -q '"status":"up"'; then
  ok "业务 API /v1/health -> ${HEALTH_JSON}"
else
  fail "业务 API 异常 -> ${HEALTH_JSON}"
fi

if ss -tlnp 2>/dev/null | grep -q ':5100 '; then
  ok "WuKongIM 原生 TCP 端口 5100 监听正常"
else
  fail "WuKongIM 端口 5100 未监听"
fi

if curl -fsS --max-time 5 http://127.0.0.1:9000/minio/health/live >/dev/null 2>&1; then
  ok "MinIO 对象存储健康"
else
  fail "MinIO 健康接口异常"
fi

RTC_HEALTH="$(curl -fsS --max-time 5 http://127.0.0.1:8095/v1/rtc/health 2>/dev/null || echo 'ERROR')"
if echo "${RTC_HEALTH}" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"up"'; then
  ok "RTC 信令服务 /v1/rtc/health -> ${RTC_HEALTH}"
else
  fail "RTC 信令服务异常 -> ${RTC_HEALTH}"
fi

RTC_WEB_CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8095/rtc-web/ || echo 000)"
if [[ "${RTC_WEB_CODE}" == "200" ]]; then
  ok "多人会议室静态页面 /rtc-web/ -> HTTP ${RTC_WEB_CODE}"
else
  fail "多人会议室静态页面异常 /rtc-web/ -> HTTP ${RTC_WEB_CODE}"
fi

LK_CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:7880/ || echo 000)"
if [[ "${LK_CODE}" == "200" ]]; then
  ok "LiveKit SFU 健康接口 :7880 -> HTTP ${LK_CODE}"
else
  fail "LiveKit SFU 健康接口异常 :7880 -> HTTP ${LK_CODE}"
fi

if ss -ulnp 2>/dev/null | grep -q ':3478 '; then
  ok "coturn STUN/TURN UDP 3478 监听正常"
else
  fail "coturn UDP 3478 未监听"
fi

OA_HEALTH="$(curl -fsS --max-time 5 http://127.0.0.1:8096/v1/oa/health 2>/dev/null || echo 'ERROR')"
if echo "${OA_HEALTH}" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"up"'; then
  ok "组织与审批引擎 /v1/oa/health -> ${OA_HEALTH}"
else
  fail "组织与审批引擎异常 -> ${OA_HEALTH}"
fi

OA_WEB_CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8096/oa-web/ || echo 000)"
if [[ "${OA_WEB_CODE}" == "200" ]]; then
  ok "OA 工作台静态页面 /oa-web/ -> HTTP ${OA_WEB_CODE}"
else
  fail "OA 工作台静态页面异常 /oa-web/ -> HTTP ${OA_WEB_CODE}"
fi

echo ""
echo "=== 4. HTTPS 网关与 WSS 连通性检查（先本机 --resolve 验链路，再探公网回流）==="
if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
  for url in \
    "${TS_EXTERNAL_WEBLOGINURL}/" \
    "${TS_EXTERNAL_WEBLOGINURL}/oa-web/" \
    "${TS_EXTERNAL_WEBLOGINURL}/api/v1/oa/health" \
    "${TS_EXTERNAL_WEBLOGINURL}/download/" \
    "${TS_EXTERNAL_BASEURL}/v1/health" \
    "${TS_EXTERNAL_BASEURL}/v1/rtc/health" \
    "${TS_EXTERNAL_BASEURL}/rtc-web/" \
    "${TS_EXTERNAL_BASEURL}/livekit" \
    "${TS_EXTERNAL_BASEURL}/v1/oa/health" \
    "${TS_MINIO_DOWNLOADURL}/minio/health/live"; do
    check_https_endpoint "${url}"
  done

  WSS_HTTP="${TS_EXTERNAL_WEBLOGINURL}/ws"
  WS_DOMAIN="$(extract_host "${WSS_HTTP}")"
  WS_PORT="$(extract_port "${WSS_HTTP}")"
  if is_ipv4 "${WS_DOMAIN}"; then
    ws_local_code="$(curl --http1.1 -s -o /dev/null -w '%{http_code}' --max-time 4 \
      -H "Connection: Upgrade" -H "Upgrade: websocket" \
      -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" -H "Sec-WebSocket-Version: 13" \
      "${WSS_HTTP}" || true)"
    ws_local_code="${ws_local_code:-000}"
    if [[ "${ws_local_code}" == "101" ]]; then
      ok "WSS 握手成功 (HTTP 101，纯内网 IP 直连正常) -> ${WSS_HTTP}"
    else
      fail "WSS 纯内网 IP 握手异常 (HTTP ${ws_local_code}) -> ${WSS_HTTP}"
    fi
  else
    ws_local_code="$(curl --http1.1 -s -o /dev/null -w '%{http_code}' --max-time 4 \
      --resolve "${WS_DOMAIN}:${WS_PORT}:127.0.0.1" \
      -H "Connection: Upgrade" -H "Upgrade: websocket" \
      -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" -H "Sec-WebSocket-Version: 13" \
      "${WSS_HTTP}" || true)"
    ws_local_code="${ws_local_code:-000}"
    if [[ "${ws_local_code}" == "101" ]]; then
      ws_direct_code="$(curl --http1.1 -s -o /dev/null -w '%{http_code}' --max-time 4 \
        -H "Connection: Upgrade" -H "Upgrade: websocket" \
        -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" -H "Sec-WebSocket-Version: 13" \
        "${WSS_HTTP}" || true)"
      ws_direct_code="${ws_direct_code:-000}"
      if [[ "${ws_direct_code}" == "101" ]]; then
        ok "WSS 握手成功 (HTTP 101，本机与公网回流均正常) -> ${WSS_HTTP}"
      else
        ok "WSS 握手成功 (HTTP 101，本机 --resolve 127.0.0.1 正常) -> ${WSS_HTTP}"
        warn "WSS 公网域名回流握手返回 HTTP ${ws_direct_code} -> ${WSS_HTTP}；请开启路由器 Hairpin NAT（内网回流）或配置内网 Split-DNS"
        HAIRPIN_WARNED=1
      fi
    else
      fail "WSS 本机握手异常 (HTTP ${ws_local_code}) -> ${WSS_HTTP}"
    fi
  fi

  if [[ "${HAIRPIN_WARNED}" -eq 1 ]]; then
    echo ""
    warn "汇总提示：本机 Caddy 证书与反代全链路健康，但机房内网直连公网域名未回流。请在边界路由器开启 Hairpin NAT，或在企业内网 DNS 添加 Split-DNS 记录将域名解析至 ${LAN_IP:-本机内网IP}。"
  fi
else
  fail "未找到 ${ENV_FILE}，跳过公网域名检测"
fi

echo ""
if [[ "${FAIL_COUNT}" -eq 0 ]]; then
  if [[ "${WARN_COUNT}" -gt 0 ]]; then
    ok "核心服务全链路巡检通过（存在 ${WARN_COUNT} 条非致命 WARN 提示，请按建议优化网络回流）"
  else
    ok "全链路巡检全部通过！"
  fi
  exit 0
else
  echo "巡检发现 ${FAIL_COUNT} 项异常（另有 ${WARN_COUNT} 条 WARN），请结合 docker logs 与 journalctl 排查。"
  exit 1
fi
