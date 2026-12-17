#!/usr/bin/env bash
# ==============================================================================
# 恩普内部通信 服务端安全卸载与清理脚本
# 仅清理 /opt/tsdd 容器、数据目录与 /var/www/tsdd-download，绝不触碰同机其他无关服务
# ==============================================================================
set -euo pipefail

[[ "${EUID}" -eq 0 ]] || { echo "请使用 root 或 sudo 运行本脚本"; exit 1; }

INSTALL_DIR="${1:-/opt/tsdd}"
DOWNLOAD_DIR="/var/www/tsdd-download"

echo "警告：本操作将停止并删除恩普内部通信所有容器（tsdd-*），"
echo "并删除 ${INSTALL_DIR} 下的所有数据库、聊天记录、附件与下载站文件！"
read -r -p "确认彻底卸载请输入 YES 并回车: " CONFIRM
if [[ "${CONFIRM}" != "YES" ]]; then
  echo "已取消卸载。"
  exit 0
fi

if [[ -f "${INSTALL_DIR}/docker-compose.yaml" ]]; then
  echo "[1/4] 停止并移除 Docker 容器..."
  (cd "${INSTALL_DIR}" && docker compose down --remove-orphans || true)
fi

echo "[2/4] 停止并移除 enpu-oa / enpu-rtc / enpu-livekit 系统服务..."
for svc in enpu-oa enpu-rtc enpu-livekit; do
  if systemctl list-unit-files "${svc}.service" >/dev/null 2>&1 || [[ -f "/etc/systemd/system/${svc}.service" ]]; then
    systemctl disable --now "${svc}" 2>/dev/null || true
    rm -f "/etc/systemd/system/${svc}.service"
  fi
done
systemctl daemon-reload 2>/dev/null || true

echo "[3/4] 清理目录 ${INSTALL_DIR} 与 ${DOWNLOAD_DIR}..."
rm -rf "${INSTALL_DIR}" "${DOWNLOAD_DIR}"

echo "[4/4] 清理 Caddy 配置提示..."
if [[ -f /etc/caddy/Caddyfile ]] && grep -q "Managed by enpu-im" /etc/caddy/Caddyfile; then
  mv /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.removed.$(date +%Y%m%d%H%M%S)"
  systemctl stop caddy 2>/dev/null || true
  echo "已归档由 enpu-im 管理的 Caddyfile 并停止 caddy。"
else
  echo "检测到自定义 Caddyfile，未自动改动，请按需手动清理对应域名块。"
fi

echo "恩普内部通信服务端已安全清理完成。"
