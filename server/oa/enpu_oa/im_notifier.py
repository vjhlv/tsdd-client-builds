"""
WuKongIM v2「审批通知」系统号实时消息卡片推送服务
- 自动在同库 TangSengDaoDao user 表注册官方系统号 u_enpu_approval（审批通知）
- 调用内网 http://127.0.0.1:5001/message/send 推送结构化审批卡片消息，五端秒级弹窗触达
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import OaSettings

logger = logging.getLogger("enpu-oa.im")

# 记录最近发送的通知（便于单元测试断言与运行期审计）
RECENT_NOTIFICATIONS: list[dict[str, Any]] = []


def ensure_approval_bot_in_tsdd(db: Session, settings: OaSettings) -> None:
    """若连接的是 TangSengDaoDao MySQL 库，确保 u_enpu_approval 官方通知号存在于 user 表中"""
    bind = db.get_bind()
    if bind.dialect.name != "mysql":
        return
    try:
        exists = db.execute(
            text("SELECT uid FROM `user` WHERE uid = :uid LIMIT 1"),
            {"uid": settings.approval_bot_uid},
        ).fetchone()
        if not exists:
            db.execute(
                text(
                    "INSERT INTO `user` (uid, name, short_no, sex, category, role, status, is_destroy) "
                    "VALUES (:uid, :name, :short_no, 1, 'system', 'system', 1, 0)"
                ),
                {
                    "uid": settings.approval_bot_uid,
                    "name": settings.approval_bot_name,
                    "short_no": "enpu_oa",
                },
            )
            db.commit()
            logger.info("已在 TangSengDaoDao 初始化系统通知账号: %s (%s)", settings.approval_bot_uid, settings.approval_bot_name)
    except Exception as exc:
        db.rollback()
        logger.debug("跳过写入 TangSengDaoDao 系统通知账号: %s", exc)


def format_approval_card_text(
    badge: str,
    title: str,
    serial_no: str,
    instance_id: int,
    status_label: str,
    summary_items: list[dict[str, str]] | None = None,
    extra_note: str = "",
) -> str:
    """
    构造五端全兼容的企业微信风审批通知文本（Web/Desktop 会将其识别并渲染为富交互审批状态卡片，
    Android / iOS 原生锁屏横幅与会话内亦清晰可读并支持一键深链打开对应审批单）
    """
    lines = [
        f"【审批通知 · {badge}】{title}",
        f"单据编号：{serial_no}",
    ]
    for item in (summary_items or [])[:3]:
        lbl = str(item.get("label") or "").strip()
        val = str(item.get("value") or "").strip()
        if lbl and val:
            lines.append(f"{lbl}：{val}")
    lines.append(f"当前状态：{status_label}")
    if extra_note:
        lines.append(f"备注说明：{extra_note}")
    lines.append(f"点击查看详情 👉 #OA_INST:{instance_id}#")
    return "\n".join(lines)


def send_approval_notification(
    settings: OaSettings,
    to_uids: list[str],
    badge: str,
    title: str,
    serial_no: str,
    instance_id: int,
    status_label: str,
    summary_items: list[dict[str, str]] | None = None,
    extra_note: str = "",
) -> None:
    targets = [u for u in dict.fromkeys(to_uids) if u and u != settings.approval_bot_uid]
    if not targets:
        return

    content_text = format_approval_card_text(
        badge=badge,
        title=title,
        serial_no=serial_no,
        instance_id=instance_id,
        status_label=status_label,
        summary_items=summary_items,
        extra_note=extra_note,
    )

    # type=1 为 WuKongIM / TangSengDaoDao 标准文本消息结构，附带 oa_card 扩展元数据供前端美化渲染
    msg_payload_obj = {
        "type": 1,
        "content": content_text,
        "oa_card": {
            "instance_id": instance_id,
            "serial_no": serial_no,
            "badge": badge,
            "title": title,
            "status_label": status_label,
            "summary_items": (summary_items or [])[:3],
            "extra_note": extra_note,
        },
    }
    b64_payload = base64.b64encode(json.dumps(msg_payload_obj, ensure_ascii=False).encode("utf-8")).decode("ascii")

    record = {
        "to_uids": targets,
        "instance_id": instance_id,
        "serial_no": serial_no,
        "badge": badge,
        "title": title,
        "status_label": status_label,
        "content": content_text,
    }
    RECENT_NOTIFICATIONS.append(record)
    if len(RECENT_NOTIFICATIONS) > 200:
        del RECENT_NOTIFICATIONS[:-200]

    if not settings.wukongim_api_url or settings.wukongim_api_url == "disabled":
        return

    endpoint = f"{settings.wukongim_api_url}/message/send"
    try:
        with httpx.Client(timeout=3.0) as client:
            for uid in targets:
                body = {
                    "header": {"no_persist": 0, "red_dot": 1, "sync_once": 0},
                    "from_uid": settings.approval_bot_uid,
                    "channel_id": uid,
                    "channel_type": 1,
                    "payload": b64_payload,
                }
                client.post(endpoint, json=body)
    except Exception as exc:
        logger.debug("WuKongIM 消息推送暂不可达（本地/离线模式可忽略）: %s", exc)
