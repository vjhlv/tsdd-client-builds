#!/usr/bin/env bash
# ==============================================================================
# 命令行快速注册恩普内部通信初始员工账号
# 用法：sudo bash server/scripts/create-user.sh <11位手机号> <登录密码> [昵称]
# 示例：sudo bash server/scripts/create-user.sh 13800000001 Enpu2026! 测试员工A
# ==============================================================================
set -euo pipefail

PHONE="${1:-}"
PASSWORD="${2:-}"
NICKNAME="${3:-}"
INSTALL_DIR="${ENPU_INSTALL_DIR:-/opt/tsdd}"
ENV_FILE="${INSTALL_DIR}/.env"

if [[ -z "${PHONE}" || -z "${PASSWORD}" ]]; then
  echo "用法: sudo bash server/scripts/create-user.sh <11位手机号> <登录密码> [昵称]"
  exit 1
fi

[[ -f "${ENV_FILE}" ]] || { echo "未找到 ${ENV_FILE}，请先运行 server/install.sh"; exit 1; }

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

SMS_CODE="${TS_SMSCODE:-886699}"
NAME_VAL="${NICKNAME:-员工${PHONE: -4}}"

# 调用本地业务 API 注册用户（TangSengDaoDao /v1/user/register 接口）
PAYLOAD="$(python3 -c 'import json,sys; print(json.dumps({
  "zone": "0086",
  "phone": sys.argv[1],
  "code": sys.argv[2],
  "password": sys.argv[3],
  "name": sys.argv[4],
  "flag": 0,
  "device": {"device_id": "init-cli-" + sys.argv[1], "device_name": "CLI", "device_model": "Server"}
}, ensure_ascii=False))' "${PHONE}" "${SMS_CODE}" "${PASSWORD}" "${NAME_VAL}")"

RESP="$(curl -sS -X POST "http://127.0.0.1:8090/v1/user/register" \
  -H "Content-Type: application/json" \
  -d "${PAYLOAD}")"

echo "注册响应: ${RESP}"
