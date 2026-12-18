#!/usr/bin/env bash
# ==============================================================================
# 恩普内部通信 服务端一键热备份脚本（支持 RAID1 软链解引用、空间检查、SHA256 校验与 3-2-1 异机同步）
# 备份内容：MySQL 全库 SQL（含 IM 与 OA 组织审批表）、.env 配置、MinIO 聊天文件、WuKongIM 消息存储、oa/uploads 审批附件与手写签名
# 用法：
#   sudo bash server/backup.sh [/opt/tsdd] [/opt/tsdd-backups]
# 可选环境变量：
#   INSTALL_DIR             覆盖服务端运行目录（默认 /opt/tsdd，低于位置参数 1）
#   BACKUP_ROOT             覆盖备份输出目录（默认 /opt/tsdd-backups，低于位置参数 2）
#   BACKUP_MIN_FREE_MB      备份前目标目录最低剩余空间阈值（MB，默认 2048）
#   BACKUP_SKIP_DB=1        跳过 MySQL Docker 导出并允许免 root 离线纯文件演练
#   BACKUP_NAS_DIR          可选：挂载的异机 NAS 目录（也可在 .env 中配置）
#   BACKUP_REMOTE_SYNC_CMD  可选：3-2-1 异机同步命令（也可在 .env 中配置，执行时注入 BACKUP_ARCHIVE 与 BACKUP_SHA256）
# ==============================================================================
set -euo pipefail

normalize_path() {
  local p="${1:-}"
  if [[ -n "${p}" && "${p}" =~ ^[A-Za-z]:[\\/] ]] && command -v cygpath >/dev/null 2>&1; then
    cygpath -u "${p}"
  else
    printf "%s" "${p}"
  fi
}

BACKUP_SKIP_DB="${BACKUP_SKIP_DB:-0}"
BACKUP_MIN_FREE_MB="${BACKUP_MIN_FREE_MB:-2048}"

if [[ "${BACKUP_SKIP_DB}" != "1" ]]; then
  [[ "${EUID}" -eq 0 ]] || { echo "请使用 root 或 sudo 运行本脚本（离线纯文件演练可设置 BACKUP_SKIP_DB=1）" >&2; exit 1; }
fi

INSTALL_DIR="$(normalize_path "${1:-${INSTALL_DIR:-/opt/tsdd}}")"
BACKUP_ROOT="$(normalize_path "${2:-${BACKUP_ROOT:-/opt/tsdd-backups}}")"
TS="$(date +%Y%m%d-%H%M%S)"
STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGE_DIR}"' EXIT

ENV_FILE="${INSTALL_DIR}/.env"
[[ -f "${ENV_FILE}" ]] || { echo "未找到 ${ENV_FILE}" >&2; exit 1; }

# 保留调用方显式传入的外部覆盖值（高于 .env 中同名配置）
OVERRIDE_NAS_DIR="${BACKUP_NAS_DIR-}"
OVERRIDE_REMOTE_SYNC_CMD="${BACKUP_REMOTE_SYNC_CMD-}"
OVERRIDE_MIN_FREE_MB="${BACKUP_MIN_FREE_MB}"

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

BACKUP_NAS_DIR="${OVERRIDE_NAS_DIR:-${BACKUP_NAS_DIR:-}}"
BACKUP_REMOTE_SYNC_CMD="${OVERRIDE_REMOTE_SYNC_CMD:-${BACKUP_REMOTE_SYNC_CMD:-}}"
BACKUP_MIN_FREE_MB="${OVERRIDE_MIN_FREE_MB:-${BACKUP_MIN_FREE_MB:-2048}}"

mkdir -p "${BACKUP_ROOT}"

# 备份前目标目录剩余空间检查
FREE_MB="$(df -Pm "${BACKUP_ROOT}" | awk 'NR==2 {print $4}')"
if [[ -z "${FREE_MB}" || ! "${FREE_MB}" =~ ^[0-9]+$ ]]; then
  echo "无法检测备份目录 ${BACKUP_ROOT} 的剩余磁盘空间" >&2
  exit 1
fi
if [[ "${FREE_MB}" -lt "${BACKUP_MIN_FREE_MB}" ]]; then
  echo "备份目录 ${BACKUP_ROOT} 剩余空间不足：当前 ${FREE_MB} MB < 最低阈值 ${BACKUP_MIN_FREE_MB} MB，已终止备份！" >&2
  exit 1
fi
echo "[0/4] 空间检查通过：${BACKUP_ROOT} 可用 ${FREE_MB} MB（阈值 ${BACKUP_MIN_FREE_MB} MB）"

if [[ "${BACKUP_SKIP_DB}" == "1" ]]; then
  echo "[1/4] BACKUP_SKIP_DB=1，跳过 MySQL 数据库导出（离线纯文件演练模式）"
else
  echo "[1/4] 导出 MySQL 数据库 (${MYSQL_DATABASE})..."
  docker exec tsdd-mysql mysqldump -uroot -p"${MYSQL_ROOT_PASSWORD}" \
    --single-transaction --routines --triggers --hex-blob \
    "${MYSQL_DATABASE}" > "${STAGE_DIR}/mysql-${MYSQL_DATABASE}.sql"
fi

echo "[2/4] 复制 .env 与 docker-compose.yaml..."
cp "${ENV_FILE}" "${STAGE_DIR}/.env"
if [[ -f "${INSTALL_DIR}/docker-compose.yaml" ]]; then
  cp "${INSTALL_DIR}/docker-compose.yaml" "${STAGE_DIR}/docker-compose.yaml"
elif [[ "${BACKUP_SKIP_DB}" == "1" ]]; then
  echo "      提示：演练目录未包含 docker-compose.yaml，已跳过"
else
  echo "未找到 ${INSTALL_DIR}/docker-compose.yaml" >&2
  exit 1
fi

echo "[3/4] 打包 MinIO 附件、WuKongIM 持久化消息数据与 OA 审批附件 (启用 -h 解引用 /data 软链接)..."
mkdir -p "${INSTALL_DIR}/oa/uploads"

CANDIDATE_PATHS=(miniodata wukongim tsdd oa/uploads)
if [[ -e "${INSTALL_DIR}/oa/oa_data" || -L "${INSTALL_DIR}/oa/oa_data" ]]; then
  CANDIDATE_PATHS+=(oa/oa_data)
fi

BACKUP_PATHS=()
for rel in "${CANDIDATE_PATHS[@]}"; do
  full_path="${INSTALL_DIR}/${rel}"
  if [[ -L "${full_path}" && ! -e "${full_path}" ]]; then
    echo "错误：检测到失效软链接 ${full_path}（请检查 /data RAID1 挂载状态），终止备份以防生成空壳归档！" >&2
    exit 1
  fi
  if [[ -e "${full_path}" ]]; then
    BACKUP_PATHS+=("${rel}")
  fi
done

if [[ "${#BACKUP_PATHS[@]}" -eq 0 ]]; then
  echo "错误：${INSTALL_DIR} 下未找到任何待备份数据目录" >&2
  exit 1
fi

tar -czhf "${STAGE_DIR}/data-dirs.tar.gz" -C "${INSTALL_DIR}" "${BACKUP_PATHS[@]}"

ARCHIVE="${BACKUP_ROOT}/enpu-im-backup-${TS}.tar.gz"
SHA_FILE="${ARCHIVE}.sha256"
echo "[4/4] 生成最终备份归档与 SHA256 校验文件 -> ${ARCHIVE}"
tar -czf "${ARCHIVE}" -C "${STAGE_DIR}" .
chmod 600 "${ARCHIVE}"

ARCHIVE_BASE="$(basename "${ARCHIVE}")"
if command -v sha256sum >/dev/null 2>&1; then
  (cd "${BACKUP_ROOT}" && sha256sum "${ARCHIVE_BASE}" > "${SHA_FILE}")
elif command -v shasum >/dev/null 2>&1; then
  (cd "${BACKUP_ROOT}" && shasum -a 256 "${ARCHIVE_BASE}" > "${SHA_FILE}")
elif command -v openssl >/dev/null 2>&1; then
  HASH_VAL="$(openssl dgst -sha256 "${ARCHIVE}" | awk '{print $NF}')"
  printf "%s  %s\n" "${HASH_VAL}" "${ARCHIVE_BASE}" > "${SHA_FILE}"
else
  echo "错误：未找到 sha256sum / shasum / openssl，无法生成校验文件" >&2
  exit 1
fi
chmod 600 "${SHA_FILE}"

echo "备份完成：${ARCHIVE} ($(du -h "${ARCHIVE}" | awk '{print $1}'))"
echo "校验文件：${SHA_FILE}"

# 可选 3-2-1 异机同步（挂载 NAS 目录）
if [[ -n "${BACKUP_NAS_DIR}" ]]; then
  BACKUP_NAS_DIR="$(normalize_path "${BACKUP_NAS_DIR}")"
  mkdir -p "${BACKUP_NAS_DIR}"
  cp -f "${ARCHIVE}" "${BACKUP_NAS_DIR}/${ARCHIVE_BASE}"
  cp -f "${SHA_FILE}" "${BACKUP_NAS_DIR}/${ARCHIVE_BASE}.sha256"
  echo "已同步副本至异机 NAS 目录：${BACKUP_NAS_DIR}/${ARCHIVE_BASE}"
fi

# 可选 3-2-1 异机同步（自定义远端同步命令，如 rsync / rclone / scp）
if [[ -n "${BACKUP_REMOTE_SYNC_CMD}" ]]; then
  echo "执行 3-2-1 异机同步钩子 (BACKUP_REMOTE_SYNC_CMD)..."
  export BACKUP_ARCHIVE="${ARCHIVE}"
  export BACKUP_SHA256="${SHA_FILE}"
  eval "${BACKUP_REMOTE_SYNC_CMD}"
  echo "3-2-1 异机同步钩子执行完成"
fi

echo "请妥善保管此备份文件与 .sha256 校验文件（内含 .env 密钥与聊天数据库）。"
