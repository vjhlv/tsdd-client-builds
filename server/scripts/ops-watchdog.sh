#!/usr/bin/env bash
# ==============================================================================
# 恩普内部通信（EnpuIM）物理机 5 分钟硬件/服务巡检与告警守护脚本
# 适用场景：浪潮 NF5280M5（EP400 RAID1 / 800W 单电源 UPS / Debian 13）本地机房运维
#
# 巡检项目：
#   1. / 与 /data 磁盘占用率（>=85% 告警）
#   2. EP400 / 硬件 RAID1 与硬盘健康（兼容 storcli64/storcli/megacli/mdadm/smartctl）
#   3. 800W 单电源 UPS 供电状态（兼容 upsc / apcaccess 检测 OB / LOWBATT）
#   4. 核心 Docker 容器与 systemd 音视频/OA/网关服务存活
#   5. TLS 证书剩余有效期（<14 天预警）
#
# 告警能力：
#   - 冷却去重（同一 fault_key 在 cooldown 秒内不重复推送，避免刷屏）
#   - 通过本机 WuKongIM POST ${WUKONG_URL}/message/send 实时推送到管理员恩普聊天窗口
#   - 支持可选 ALERT_WEBHOOK_URL 外部 Webhook 同步告警
# ==============================================================================

set -euo pipefail

DRY_RUN=0
SIMULATE_FAULT=""
WUKONG_URL="${WUKONG_URL:-http://127.0.0.1:5001}"
STATE_DIR="${STATE_DIR:-/var/tmp/enpu-watchdog}"
COOLDOWN="${COOLDOWN:-3600}"
ADMIN_UIDS="${ADMIN_UIDS:-oa_super_admin}"
DISK_THRESHOLD="${DISK_THRESHOLD:-85}"
CERT_WARN_DAYS="${CERT_WARN_DAYS:-14}"
WEBHOOK_URL="${ALERT_WEBHOOK_URL:-}"
TLS_CERT_DIR="${TLS_CERT_DIR:-/var/lib/caddy/.local/share/caddy/certificates}"

usage() {
  cat <<'EOF'
用法:
  bash server/scripts/ops-watchdog.sh [选项]

选项:
  --dry-run                         演练模式：仅输出巡检结果与拟发送告警，不执行真实推送
  --simulate-fault <类型>           注入模拟故障（raid|disk|ups|service，支持逗号分隔多个）
  --wukong-url <URL>                本机 WuKongIM API 地址（默认: http://127.0.0.1:5001）
  --state-dir <目录>                冷却去重状态文件目录（默认: /var/tmp/enpu-watchdog）
  --cooldown <秒>                   同类故障冷却去重秒数（默认: 3600）
  --admin-uids <UID列表>            接收告警的管理员 UID，逗号分隔（默认: oa_super_admin）
  --disk-threshold <百分比>         磁盘使用率告警阈值（默认: 85）
  --cert-warn-days <天数>           TLS 证书到期预警天数（默认: 14）
  --webhook-url <URL>               可选外部 Webhook URL（亦可通过环境变量 ALERT_WEBHOOK_URL 指定）
  -h, --help                        显示本帮助信息
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --simulate-fault)
      [[ $# -ge 2 ]] || { echo "[ERROR] --simulate-fault 缺少故障类型参数" >&2; exit 2; }
      SIMULATE_FAULT="$2"
      shift 2
      ;;
    --simulate-fault=*)
      SIMULATE_FAULT="${1#*=}"
      shift
      ;;
    --wukong-url)
      [[ $# -ge 2 ]] || { echo "[ERROR] --wukong-url 缺少地址参数" >&2; exit 2; }
      WUKONG_URL="$2"
      shift 2
      ;;
    --wukong-url=*)
      WUKONG_URL="${1#*=}"
      shift
      ;;
    --state-dir)
      [[ $# -ge 2 ]] || { echo "[ERROR] --state-dir 缺少目录参数" >&2; exit 2; }
      STATE_DIR="$2"
      shift 2
      ;;
    --state-dir=*)
      STATE_DIR="${1#*=}"
      shift
      ;;
    --cooldown)
      [[ $# -ge 2 ]] || { echo "[ERROR] --cooldown 缺少秒数参数" >&2; exit 2; }
      COOLDOWN="$2"
      shift 2
      ;;
    --cooldown=*)
      COOLDOWN="${1#*=}"
      shift
      ;;
    --admin-uids)
      [[ $# -ge 2 ]] || { echo "[ERROR] --admin-uids 缺少 UID 列表参数" >&2; exit 2; }
      ADMIN_UIDS="$2"
      shift 2
      ;;
    --admin-uids=*)
      ADMIN_UIDS="${1#*=}"
      shift
      ;;
    --disk-threshold)
      [[ $# -ge 2 ]] || { echo "[ERROR] --disk-threshold 缺少阈值参数" >&2; exit 2; }
      DISK_THRESHOLD="$2"
      shift 2
      ;;
    --disk-threshold=*)
      DISK_THRESHOLD="${1#*=}"
      shift
      ;;
    --cert-warn-days)
      [[ $# -ge 2 ]] || { echo "[ERROR] --cert-warn-days 缺少天数参数" >&2; exit 2; }
      CERT_WARN_DAYS="$2"
      shift 2
      ;;
    --cert-warn-days=*)
      CERT_WARN_DAYS="${1#*=}"
      shift
      ;;
    --webhook-url)
      [[ $# -ge 2 ]] || { echo "[ERROR] --webhook-url 缺少 URL 参数" >&2; exit 2; }
      WEBHOOK_URL="$2"
      shift 2
      ;;
    --webhook-url=*)
      WEBHOOK_URL="${1#*=}"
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

WUKONG_URL="${WUKONG_URL%/}"
HOST_NAME="$(hostname 2>/dev/null || echo 'enpu-server')"
NOW_HUMAN="$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null || echo 'unknown-time')"

if ! [[ "$COOLDOWN" =~ ^[0-9]+$ ]]; then
  echo "[ERROR] 非法 --cooldown 值: ${COOLDOWN}" >&2
  exit 2
fi

mkdir -p "$STATE_DIR"

# 定位可用 Python 解释器（跳过 Windows Store 无效 python3 存根）
PYTHON_BIN=""
for cand in "${ENPU_PYTHON_BIN:-}" python3 python; do
  [[ -n "$cand" ]] || continue
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c "import base64, json, sys, urllib.request" >/dev/null 2>&1; then
      PYTHON_BIN="$cand"
      break
    fi
  fi
done

# ------------------------------------------------------------------------------
# 冷却去重与告警发送
# ------------------------------------------------------------------------------
is_in_cooldown() {
  local fault_key="$1"
  local safe_key state_file now_ts last_ts elapsed
  safe_key="$(printf '%s' "$fault_key" | tr -c 'A-Za-z0-9._-' '_')"
  state_file="${STATE_DIR}/${safe_key}.last"
  if [[ ! -f "$state_file" ]]; then
    return 1
  fi
  last_ts="$(cat "$state_file" 2>/dev/null || echo 0)"
  if ! [[ "$last_ts" =~ ^[0-9]+$ ]]; then
    return 1
  fi
  now_ts="$(date +%s)"
  elapsed=$(( now_ts - last_ts ))
  if (( elapsed < COOLDOWN )); then
    return 0
  fi
  return 1
}

mark_alert_sent() {
  local fault_key="$1"
  local safe_key state_file
  safe_key="$(printf '%s' "$fault_key" | tr -c 'A-Za-z0-9._-' '_')"
  state_file="${STATE_DIR}/${safe_key}.last"
  date +%s > "$state_file"
}

send_alert_via_python() {
  local fault_key="$1"
  local alert_text="$2"
  local alert_b64
  alert_b64="$(printf '%s' "$alert_text" | base64 | tr -d '\r\n')"

  PYTHONUTF8=1 \
  PYTHONIOENCODING=utf-8 \
  ENPU_WUKONG_URL="$WUKONG_URL" \
  ENPU_ADMIN_UIDS="$ADMIN_UIDS" \
  ENPU_WEBHOOK_URL="$WEBHOOK_URL" \
  ENPU_FAULT_KEY="$fault_key" \
  ENPU_ALERT_TEXT_B64="$alert_b64" \
  "$PYTHON_BIN" - <<'PY'
import base64
import json
import os
import sys
import urllib.error
import urllib.request

content = base64.b64decode(os.environ.get("ENPU_ALERT_TEXT_B64", "")).decode("utf-8")
wukong_url = os.environ.get("ENPU_WUKONG_URL", "").strip().rstrip("/")
admin_uids = [u.strip() for u in os.environ.get("ENPU_ADMIN_UIDS", "").split(",") if u.strip()]
webhook_url = os.environ.get("ENPU_WEBHOOK_URL", "").strip()
fault_key = os.environ.get("ENPU_FAULT_KEY", "unknown")

sent_ok = 0

if wukong_url and wukong_url.lower() != "disabled" and admin_uids:
    msg_obj = {"type": 1, "content": content}
    b64_payload = base64.b64encode(
        json.dumps(msg_obj, ensure_ascii=False).encode("utf-8")
    ).decode("ascii")
    endpoint = f"{wukong_url}/message/send"
    for uid in admin_uids:
        body = {
            "header": {"no_persist": 0, "red_dot": 1, "sync_once": 0},
            "from_uid": "u_enpu_approval",
            "channel_id": uid,
            "channel_type": 1,
            "payload": b64_payload,
        }
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                if 200 <= resp.status < 300:
                    sent_ok += 1
                else:
                    sys.stderr.write(f"[WARN] WuKongIM 返回状态码 {resp.status} (uid={uid})\n")
        except Exception as exc:
            sys.stderr.write(f"[WARN] WuKongIM 推送失败 (uid={uid}): {exc}\n")

if webhook_url:
    wh_body = {
        "msg_type": "text",
        "content": {"text": content},
        "fault_key": fault_key,
        "message": content,
    }
    req = urllib.request.Request(
        webhook_url,
        data=json.dumps(wh_body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            if 200 <= resp.status < 300:
                sent_ok += 1
            else:
                sys.stderr.write(f"[WARN] Webhook 返回状态码 {resp.status}\n")
    except Exception as exc:
        sys.stderr.write(f"[WARN] Webhook 推送失败: {exc}\n")

if sent_ok <= 0:
    sys.exit(1)
PY
}

send_alert_via_curl() {
  local fault_key="$1"
  local alert_text="$2"
  local escaped_text payload_json b64_payload uid ok_count=0

  escaped_text="$(printf '%s' "$alert_text" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e ':a;N;$!ba;s/\n/\\n/g')"
  payload_json="{\"type\":1,\"content\":\"${escaped_text}\"}"
  b64_payload="$(printf '%s' "$payload_json" | base64 | tr -d '\r\n')"

  if [[ -n "$WUKONG_URL" && "${WUKONG_URL,,}" != "disabled" ]]; then
    IFS=',' read -r -a uid_arr <<< "$ADMIN_UIDS"
    for uid in "${uid_arr[@]}"; do
      uid="${uid//[[:space:]]/}"
      [[ -n "$uid" ]] || continue
      if curl -fsS --max-time 5 -X POST "${WUKONG_URL}/message/send" \
        -H "Content-Type: application/json; charset=utf-8" \
        -d "{\"header\":{\"no_persist\":0,\"red_dot\":1,\"sync_once\":0},\"from_uid\":\"u_enpu_approval\",\"channel_id\":\"${uid}\",\"channel_type\":1,\"payload\":\"${b64_payload}\"}" \
        >/dev/null; then
        ok_count=$((ok_count + 1))
      fi
    done
  fi

  if [[ -n "$WEBHOOK_URL" ]]; then
    if curl -fsS --max-time 5 -X POST "$WEBHOOK_URL" \
      -H "Content-Type: application/json; charset=utf-8" \
      -d "{\"msg_type\":\"text\",\"content\":{\"text\":\"${escaped_text}\"},\"fault_key\":\"${fault_key}\",\"message\":\"${escaped_text}\"}" \
      >/dev/null; then
      ok_count=$((ok_count + 1))
    fi
  fi

  (( ok_count > 0 ))
}

emit_fault() {
  local fault_key="$1"
  local summary="$2"
  local detail="$3"
  local full_text

  full_text="【IM 物理机监控告警】${summary}
主机：${HOST_NAME}
时间：${NOW_HUMAN}
故障标识：${fault_key}
详情：${detail}"

  echo "[ALERT] fault_key=${fault_key} summary=${summary}"

  if is_in_cooldown "$fault_key"; then
    echo "[COOLDOWN] fault_key=${fault_key} 处于 ${COOLDOWN}s 冷却期内，跳过重复推送"
    return 0
  fi

  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[DRY-RUN] 拟推送告警至 WuKongIM(${WUKONG_URL}) -> [${ADMIN_UIDS}]:"
    echo "$full_text"
    return 0
  fi

  if [[ -n "$PYTHON_BIN" ]]; then
    if send_alert_via_python "$fault_key" "$full_text"; then
      mark_alert_sent "$fault_key"
      echo "[SENT] fault_key=${fault_key} 告警已推送至管理员 [${ADMIN_UIDS}]"
      return 0
    fi
  elif command -v curl >/dev/null 2>&1; then
    if send_alert_via_curl "$fault_key" "$full_text"; then
      mark_alert_sent "$fault_key"
      echo "[SENT] fault_key=${fault_key} 告警已通过 curl 推送至管理员 [${ADMIN_UIDS}]"
      return 0
    fi
  else
    echo "[ERROR] 未找到 python3/python 或 curl，无法发送告警请求" >&2
    return 1
  fi

  echo "[WARN] fault_key=${fault_key} 告警发送未成功，下次巡检将自动重试" >&2
  return 0
}

# ==============================================================================
# 模拟故障注入模式（专供部署演练与告警通道自测）
# ==============================================================================
run_simulated_faults() {
  local raw="$1"
  local item
  IFS=',' read -r -a fault_arr <<< "$raw"
  for item in "${fault_arr[@]}"; do
    item="${item//[[:space:]]/}"
    item="${item,,}"
    case "$item" in
      raid)
        emit_fault "raid" "[RAID 阵列降级]" "检测到 EP400 硬件 RAID1 阵列处于 Degraded 降级状态（模拟演练），请立即检查 4TB SAS 硬盘指示灯并准备热备盘更换。"
        ;;
      disk)
        emit_fault "disk" "[磁盘空间告警]" "检测到 /data 分区使用率已达 92%（阈值 ${DISK_THRESHOLD}%，模拟演练），请及时清理过期归档或扩容存储。"
        ;;
      ups)
        emit_fault "ups" "[UPS 市电中断/电池供电]" "检测到 800W 单电源 UPS 状态切换为 OB LOWBATT（模拟演练），请立即核查机房市电并准备安全关机。"
        ;;
      service)
        emit_fault "service" "[核心服务异常]" "检测到核心服务 enpu-rtc / tsdd-server 离线（模拟演练），请执行 server/healthcheck.sh 排查日志。"
        ;;
      "")
        ;;
      *)
        echo "[ERROR] 不支持的 --simulate-fault 类型: ${item}（仅支持 raid|disk|ups|service）" >&2
        exit 2
        ;;
    esac
  done
}

# ==============================================================================
# 真实物理机巡检逻辑
# ==============================================================================
check_disk_usage() {
  local mount_pt pct fault_key
  for mount_pt in "/" "/data"; do
    [[ -d "$mount_pt" ]] || continue
    pct="$(df -P "$mount_pt" 2>/dev/null | awk 'NR==2 {gsub("%","",$5); print $5}' || true)"
    if [[ "$pct" =~ ^[0-9]+$ ]]; then
      if (( pct >= DISK_THRESHOLD )); then
        fault_key="disk_${mount_pt//\//_}"
        [[ "$mount_pt" == "/" ]] && fault_key="disk_root"
        [[ "$mount_pt" == "/data" ]] && fault_key="disk_data"
        emit_fault "$fault_key" "[磁盘空间告警 ${mount_pt}]" "挂载点 ${mount_pt} 当前占用率 ${pct}%（阈值 >=${DISK_THRESHOLD}%），请尽快清理日志或扩容。"
      else
        echo "[OK] 磁盘 ${mount_pt} 使用率: ${pct}% (<${DISK_THRESHOLD}%)"
      fi
    fi
  done
}

check_raid_and_smart() {
  local raid_out bad_detail=""

  if command -v storcli64 >/dev/null 2>&1; then
    raid_out="$(storcli64 /call/vall show 2>/dev/null || true)"
    if printf '%s\n' "$raid_out" | grep -Eqi '(Dgrd|Degraded|Offln|Offline|Failed|Missing)'; then
      bad_detail="storcli64 检测到 RAID 阵列异常（Degraded/Offline/Failed）"
    fi
  elif command -v storcli >/dev/null 2>&1; then
    raid_out="$(storcli /call/vall show 2>/dev/null || true)"
    if printf '%s\n' "$raid_out" | grep -Eqi '(Dgrd|Degraded|Offln|Offline|Failed|Missing)'; then
      bad_detail="storcli 检测到 RAID 阵列异常（Degraded/Offline/Failed）"
    fi
  elif command -v megacli >/dev/null 2>&1; then
    raid_out="$(megacli -LDInfo -Lall -aALL 2>/dev/null || true)"
    if printf '%s\n' "$raid_out" | grep -Eqi 'State\s*:\s*(Degraded|Offline|Partially Degraded)'; then
      bad_detail="megacli 检测到虚拟磁盘非 Optimal 状态"
    fi
  elif command -v MegaCli64 >/dev/null 2>&1; then
    raid_out="$(MegaCli64 -LDInfo -Lall -aALL 2>/dev/null || true)"
    if printf '%s\n' "$raid_out" | grep -Eqi 'State\s*:\s*(Degraded|Offline|Partially Degraded)'; then
      bad_detail="MegaCli64 检测到虚拟磁盘非 Optimal 状态"
    fi
  fi

  if [[ -z "$bad_detail" && -r /proc/mdstat ]]; then
    if grep -Eq '\[[U_]*_[U_]*\]' /proc/mdstat 2>/dev/null; then
      bad_detail="mdadm (/proc/mdstat) 检测到软 RAID 降级阵列"
    fi
  fi

  if [[ -n "$bad_detail" ]]; then
    emit_fault "raid" "[RAID 阵列健康告警]" "${bad_detail}，请立即登录物理机检查 EP400 RAID1 硬盘状态。"
  else
    echo "[OK] RAID 巡检未发现降级异常"
  fi

  if command -v smartctl >/dev/null 2>&1; then
    local dev smart_out failed_devs=""
    for dev in /dev/sd[a-z] /dev/nvme[0-9]n1; do
      [[ -b "$dev" ]] || continue
      smart_out="$(smartctl -H "$dev" 2>/dev/null || true)"
      if printf '%s\n' "$smart_out" | grep -qi 'overall-health' && ! printf '%s\n' "$smart_out" | grep -Eqi '(PASSED|OK)'; then
        failed_devs="${failed_devs} ${dev}"
      fi
    done
    if [[ -n "$failed_devs" ]]; then
      emit_fault "smart_health" "[硬盘 SMART 健康告警]" "以下磁盘 SMART 健康检测异常:${failed_devs}，请及时备份并更换硬盘。"
    fi
  fi
}

check_ups_status() {
  local ups_out="" bad_ups=""

  if command -v upsc >/dev/null 2>&1; then
    local ups_name
    ups_name="$(upsc -l 2>/dev/null | head -n 1 || true)"
    if [[ -n "$ups_name" ]]; then
      ups_out="$(upsc "$ups_name" ups.status 2>/dev/null || true)"
      if printf '%s\n' "$ups_out" | grep -Eqi '(^|[[:space:]])(OB|LB|LOWBATT|FSD)([[:space:]]|$)'; then
        bad_ups="NUT upsc(${ups_name}) 状态异常: ${ups_out}"
      fi
    fi
  elif command -v apcaccess >/dev/null 2>&1; then
    ups_out="$(apcaccess status 2>/dev/null | grep -i '^STATUS' || true)"
    if printf '%s\n' "$ups_out" | grep -Eqi '(ONBATT|LOWBATT|COMMLOST|SHUTTING DOWN)'; then
      bad_ups="apcaccess 状态异常: ${ups_out}"
    fi
  fi

  if [[ -n "$bad_ups" ]]; then
    emit_fault "ups" "[UPS 电源告警]" "800W 单电源物理机检测到 UPS 异常：${bad_ups}，请立即核查市电。"
  else
    echo "[OK] UPS 巡检正常（或未接入 UPS 监控守护）"
  fi
}

check_core_services() {
  local failed_items=""

  if command -v docker >/dev/null 2>&1; then
    local unhealthy_or_stopped
    unhealthy_or_stopped="$(docker ps -a --format '{{.Names}}={{.Status}}' 2>/dev/null | grep -Ei '^(tsdd|enpu|wukong|minio|mysql|redis)' | awk -F= '$2 !~ /^Up / || tolower($2) ~ /unhealthy/ {print $0}' || true)"
    if [[ -n "$unhealthy_or_stopped" ]]; then
      failed_items="Docker 容器异常: $(printf '%s' "$unhealthy_or_stopped" | tr '\n' '; ')"
    fi
  fi

  if command -v systemctl >/dev/null 2>&1; then
    local svc
    for svc in caddy enpu-oa enpu-rtc enpu-livekit coturn; do
      if systemctl list-unit-files "${svc}.service" >/dev/null 2>&1 && systemctl list-unit-files "${svc}.service" 2>/dev/null | grep -q "${svc}.service"; then
        if ! systemctl is-active --quiet "${svc}.service"; then
          failed_items="${failed_items} systemd服务离线:${svc}.service;"
        fi
      fi
    done
  fi

  if [[ -n "$failed_items" ]]; then
    emit_fault "service" "[核心业务服务异常]" "${failed_items}"
  else
    echo "[OK] 核心 Docker 容器与 systemd 服务运行正常"
  fi
}

check_tls_certs() {
  if ! command -v openssl >/dev/null 2>&1; then
    return 0
  fi
  local cert_dirs=()
  [[ -d "$TLS_CERT_DIR" ]] && cert_dirs+=("$TLS_CERT_DIR")
  [[ -d "/etc/caddy/certs" && "$TLS_CERT_DIR" != "/etc/caddy/certs" ]] && cert_dirs+=("/etc/caddy/certs")
  if (( ${#cert_dirs[@]} == 0 )); then
    return 0
  fi
  local cert end_date end_ts now_ts remain_days expiring=""
  now_ts="$(date +%s)"
  while IFS= read -r cert; do
    [[ -f "$cert" ]] || continue
    end_date="$(openssl x509 -enddate -noout -in "$cert" 2>/dev/null | cut -d= -f2- || true)"
    [[ -n "$end_date" ]] || continue
    end_ts="$(date -d "$end_date" +%s 2>/dev/null || echo 0)"
    if (( end_ts > 0 )); then
      remain_days=$(( (end_ts - now_ts) / 86400 ))
      if (( remain_days < CERT_WARN_DAYS )); then
        expiring="${expiring} $(basename "$cert")(剩余${remain_days}天);"
      fi
    fi
  done < <(find "${cert_dirs[@]}" -type f -name '*.crt' 2>/dev/null || true)

  if [[ -n "$expiring" ]]; then
    emit_fault "tls_cert" "[TLS 证书即将过期预警]" "检测到证书剩余有效期不足 ${CERT_WARN_DAYS} 天:${expiring}，请检查 Caddy ACME 续签日志。"
  else
    echo "[OK] TLS 证书有效期检查正常"
  fi
}

if [[ -n "$SIMULATE_FAULT" ]]; then
  run_simulated_faults "$SIMULATE_FAULT"
  exit 0
fi

check_disk_usage
check_raid_and_smart
check_ups_status
check_core_services
check_tls_certs
echo "[DONE] IM 物理机巡检完成（主机: ${HOST_NAME}）"
