"""
WuKongIM v2「审批通知」系统号实时消息卡片推送服务
- 自动在同库 TangSengDaoDao user 表注册官方系统号 u_enpu_approval（审批通知）
- 调用内网 http://127.0.0.1:5001/message/send 推送结构化审批卡片消息，五端秒级弹窗触达
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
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

# 复用 HTTP Keep-Alive 连接池 + 后台异步线程池推送 WuKongIM 卡片，避免阻塞审批提交与同意主请求
_NOTIFY_HTTP_CLIENT = httpx.Client(
    timeout=3.0,
    limits=httpx.Limits(max_keepalive_connections=16, max_connections=32),
)
_NOTIFY_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="enpu-oa-im")


def _dispatch_wukongim_batch(endpoint: str, bot_uid: str, targets: list[str], b64_payload: str) -> None:
    try:
        for uid in targets:
            body = {
                "header": {"no_persist": 0, "red_dot": 1, "sync_once": 0},
                "from_uid": bot_uid,
                "channel_id": uid,
                "channel_type": 1,
                "payload": b64_payload,
            }
            _NOTIFY_HTTP_CLIENT.post(endpoint, json=body)
    except Exception as exc:
        logger.debug("WuKongIM 消息推送暂不可达（本地/离线模式可忽略）: %s", exc)


def _ensure_approval_bot_sql(db: Session, settings: OaSettings) -> None:
    """在 TangSengDaoDao user 表中插入系统通知账号并自愈任何 zone/phone 为 NULL 的历史脏数据"""
    exists = db.execute(
        text("SELECT uid FROM `user` WHERE uid = :uid LIMIT 1"),
        {"uid": settings.approval_bot_uid},
    ).fetchone()
    if not exists:
        db.execute(
            text(
                "INSERT INTO `user` (uid, name, short_no, zone, phone, robot, search_by_phone, search_by_short, sex, category, role, status, is_destroy) "
                "VALUES (:uid, :name, :short_no, '0086', '', 1, 0, 0, 1, 'system', 'system', 1, 0)"
            ),
            {
                "uid": settings.approval_bot_uid,
                "name": settings.approval_bot_name,
                "short_no": "enpu_oa",
            },
        )
        db.commit()
        logger.info("已在 TangSengDaoDao 初始化系统通知账号: %s (%s)", settings.approval_bot_uid, settings.approval_bot_name)

    # 幂等自愈：TangSengDaoDao Go 后端将 zone/phone 扫描为 string，若出现 NULL 会导致管理后台用户列表/统计报 400
    res = db.execute(
        text(
            "UPDATE `user` "
            "SET zone = COALESCE(zone, '0086'), "
            "    phone = COALESCE(phone, '') "
            "WHERE zone IS NULL OR phone IS NULL"
        )
    )
    if res.rowcount:
        db.commit()
        logger.info("已自动修复 TangSengDaoDao user 表中 %d 条 zone/phone 为 NULL 的记录", res.rowcount)


def ensure_approval_bot_in_tsdd(db: Session, settings: OaSettings) -> None:
    """若连接的是 TangSengDaoDao MySQL 库，确保 u_enpu_approval 官方通知号存在于 user 表中且无 NULL 字段"""
    bind = db.get_bind()
    if bind.dialect.name != "mysql":
        return
    try:
        _ensure_approval_bot_sql(db, settings)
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
    _NOTIFY_EXECUTOR.submit(_dispatch_wukongim_batch, endpoint, settings.approval_bot_uid, targets, b64_payload)
