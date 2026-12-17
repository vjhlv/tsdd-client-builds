#!/usr/bin/env bash
# ==============================================================================
# 恩普内部通信 服务端一键热备份脚本（支持整机迁移与灾备恢复）
# 备份内容：MySQL 全库 SQL（含 IM 与 OA 组织审批表）、.env 配置、MinIO 聊天文件、WuKongIM 消息存储、oa/uploads 审批附件与手写签名
# 用法：sudo bash server/backup.sh [/opt/tsdd] [/opt/tsdd-backups]
# ==============================================================================
set -euo pipefail

[[ "${EUID}" -eq 0 ]] || { echo "请使用 root 或 sudo 运行本脚本"; exit 1; }

INSTALL_DIR="${1:-/opt/tsdd}"
BACKUP_ROOT="${2:-/opt/tsdd-backups}"
TS="$(date +%Y%m%d-%H%M%S)"
STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGE_DIR}"' EXIT

ENV_FILE="${INSTALL_DIR}/.env"
[[ -f "${ENV_FILE}" ]] || { echo "未找到 ${ENV_FILE}"; exit 1; }

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

mkdir -p "${BACKUP_ROOT}"
echo "[1/4] 导出 MySQL 数据库 (${MYSQL_DATABASE})..."
docker exec tsdd-mysql mysqldump -uroot -p"${MYSQL_ROOT_PASSWORD}" \
  --single-transaction --routines --triggers --hex-blob \
  "${MYSQL_DATABASE}" > "${STAGE_DIR}/mysql-${MYSQL_DATABASE}.sql"

echo "[2/4] 复制 .env 与 docker-compose.yaml..."
cp "${ENV_FILE}" "${STAGE_DIR}/.env"
cp "${INSTALL_DIR}/docker-compose.yaml" "${STAGE_DIR}/docker-compose.yaml"

echo "[3/4] 打包 MinIO 附件、WuKongIM 持久化消息数据与 OA 审批附件 (oa/uploads)..."
mkdir -p "${INSTALL_DIR}/oa/uploads"
BACKUP_PATHS=(miniodata wukongim tsdd oa/uploads)
if [[ -d "${INSTALL_DIR}/oa/oa_data" ]]; then
  BACKUP_PATHS+=(oa/oa_data)
fi
tar -czf "${STAGE_DIR}/data-dirs.tar.gz" -C "${INSTALL_DIR}" "${BACKUP_PATHS[@]}"

ARCHIVE="${BACKUP_ROOT}/enpu-im-backup-${TS}.tar.gz"
echo "[4/4] 生成最终备份归档 -> ${ARCHIVE}"
tar -czf "${ARCHIVE}" -C "${STAGE_DIR}" .
chmod 600 "${ARCHIVE}"

echo "备份完成：${ARCHIVE} ($(du -h "${ARCHIVE}" | awk '{print $1}'))"
echo "请妥善保管此备份文件（内含 .env 密钥与聊天数据库）。"
