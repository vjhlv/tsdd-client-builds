"""
IM 底层群组监管、违禁词风控、全局安全策略、全员系统通知与举报管理路由（im_admin_router）
- 将原本散落在原生 tsdd-manager 的高频企业管控能力收编进 OA 统一管理中心
- 严格受 RBAC `sys:im:manage`（默认仅 super_admin 拥有）权限保护，普通员工与人事无法越权访问
- 内置离线 / 单元测试内存模拟态，确保无 MySQL/TSDD 环境下仍可 100% 端到端自动化验证
"""

from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..auth import CurrentUser, require_perm
from ..config import OaSettings, build_settings
from ..im_account_service import call_tsdd_manager_api

router = APIRouter(prefix="/im-admin", tags=["im-admin"])

# ==============================================================================
# 离线 / 单元测试内存 Mock 数据（仅在 settings.enable_tsdd_sync == False 时生效）
# ==============================================================================
_MOCK_GROUPS: list[dict[str, Any]] = [
    {
        "group_no": "grp_all_company",
        "name": "恩普科技全员大群",
        "status": 1,
        "forbidden": 0,
        "member_count": 28,
        "creator": "admin",
        "create_name": "超级管理员",
        "create_at": "2026-12-16 09:00:00",
    },
    {
        "group_no": "grp_rd_core",
        "name": "研发中心技术攻坚群",
        "status": 1,
        "forbidden": 0,
        "member_count": 12,
        "creator": "u_rd_lead",
        "create_name": "赵明辉",
        "create_at": "2026-12-17 10:30:00",
    },
]

_MOCK_PROHIBIT_WORDS: list[dict[str, Any]] = [
    {"id": 1, "content": "刷单返现", "is_deleted": 0, "created_at": "2026-12-17 10:00:00"},
    {"id": 2, "content": "内部机密外泄", "is_deleted": 0, "created_at": "2026-12-17 10:05:00"},
]

_MOCK_APP_CONFIG: dict[str, Any] = {
    "welcome_message": "欢迎使用恩普内部通信，请遵守公司信息安全规范。",
    "revoke_second": 120,
    "new_user_join_system_group": 1,
    "search_by_phone": 1,
    "send_welcome_message_on": 1,
    "register_invite_on": 0,
    "invite_system_account_join_group_on": 1,
    "register_user_must_complete_info_on": 0,
}

_MOCK_NOTICES: list[dict[str, Any]] = [
    {
        "id": 1,
        "sender": "system",
        "sender_name": "系统通知",
        "receiver": "all",
        "receiver_name": "全体员工",
        "receiver_channel_type": 1,
        "handler_name": "超级管理员",
        "content": "恩普内部通信已完成全面升级，欢迎使用企业审批与组织架构工作台。",
        "created_at": "2026-12-18 09:00:00",
    }
]

_MOCK_REPORTS: list[dict[str, Any]] = []


def _now_cn() -> str:
    tz = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


class GroupStatusPayload(BaseModel):
    status: int = Field(..., ge=0, le=1)  # 1:正常 0:封禁


class GroupForbiddenPayload(BaseModel):
    forbidden: int = Field(..., ge=0, le=1)  # 1:全员禁言 0:解除禁言


class ProhibitWordCreatePayload(BaseModel):
    content: str


class ProhibitWordTogglePayload(BaseModel):
    is_deleted: int = Field(..., ge=0, le=1)  # 1:停用删除 0:恢复启用


class AppConfigPayload(BaseModel):
    welcome_message: str = "欢迎使用恩普内部通信。"
    revoke_second: int = Field(default=120, ge=0, le=86400)
    new_user_join_system_group: int = Field(default=1, ge=0, le=1)
    search_by_phone: int = Field(default=1, ge=0, le=1)
    send_welcome_message_on: int = Field(default=1, ge=0, le=1)
    register_invite_on: int = Field(default=0, ge=0, le=1)
    invite_system_account_join_group_on: int = Field(default=1, ge=0, le=1)
    register_user_must_complete_info_on: int = Field(default=0, ge=0, le=1)


class BroadcastNoticePayload(BaseModel):
    content: str


# ==============================================================================
# 1. 群组监管
# ==============================================================================
@router.get("/groups")
def list_im_groups(
    request: Request,
    keyword: str = Query(""),
    tab: str = Query("all"),  # all | disabled
    page_index: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        items = list(_MOCK_GROUPS)
        if tab == "disabled":
            items = [g for g in items if int(g.get("status", 1)) == 0]
        if keyword.strip():
            kw = keyword.strip().lower()
            items = [
                g for g in items
                if kw in str(g.get("name", "")).lower()
                or kw in str(g.get("group_no", "")).lower()
                or kw in str(g.get("create_name", "")).lower()
            ]
        return {"list": items, "count": len(items)}

    api_path = "/v1/manager/group/disablelist" if tab == "disabled" else "/v1/manager/group/list"
    data = call_tsdd_manager_api(
        settings,
        "GET",
        api_path,
        params={"keyword": keyword.strip(), "page_index": page_index, "page_size": page_size},
    )
    items = data.get("list") or [] if isinstance(data, dict) else []
    count = int(data.get("count", len(items))) if isinstance(data, dict) else len(items)
    return {"list": items, "count": count}


@router.get("/groups/{group_no}/members")
def list_im_group_members(
    group_no: str,
    request: Request,
    keyword: str = Query(""),
    page_index: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        return {
            "list": [
                {"uid": "admin", "name": "超级管理员", "role": 1, "remark": "", "created_at": "2026-12-16 09:00:00"},
                {"uid": "u_rd_lead", "name": "赵明辉", "role": 2, "remark": "技术总监", "created_at": "2026-12-16 09:10:00"},
            ],
            "count": 2,
        }

    data = call_tsdd_manager_api(
        settings,
        "GET",
        f"/v1/manager/groups/{group_no}/members",
        params={"keyword": keyword.strip(), "page_index": page_index, "page_size": page_size},
    )
    items = data.get("list") or [] if isinstance(data, dict) else []
    count = int(data.get("count", len(items))) if isinstance(data, dict) else len(items)
    return {"list": items, "count": count}


@router.put("/groups/{group_no}/status")
def set_im_group_status(
    group_no: str,
    body: GroupStatusPayload,
    request: Request,
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    """封禁 (0) 或解封 (1) 指定群组"""
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        for g in _MOCK_GROUPS:
            if g["group_no"] == group_no:
                g["status"] = body.status
                return {"ok": True, "group_no": group_no, "status": body.status}
        raise HTTPException(status_code=404, detail="群组不存在")

    call_tsdd_manager_api(settings, "PUT", f"/v1/manager/group/liftban/{group_no}/{body.status}")
    return {"ok": True, "group_no": group_no, "status": body.status}


@router.put("/groups/{group_no}/forbidden")
def set_im_group_forbidden(
    group_no: str,
    body: GroupForbiddenPayload,
    request: Request,
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    """开启 (1) 或关闭 (0) 群组全员禁言"""
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        for g in _MOCK_GROUPS:
            if g["group_no"] == group_no:
                g["forbidden"] = body.forbidden
                return {"ok": True, "group_no": group_no, "forbidden": body.forbidden}
        raise HTTPException(status_code=404, detail="群组不存在")

    call_tsdd_manager_api(settings, "PUT", f"/v1/manager/groups/{group_no}/forbidden/{body.forbidden}")
    return {"ok": True, "group_no": group_no, "forbidden": body.forbidden}


# ==============================================================================
# 2. 违禁词管理
# ==============================================================================
@router.get("/prohibit-words")
def list_prohibit_words(
    request: Request,
    search_key: str = Query(""),
    page_index: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=200),
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        items = list(_MOCK_PROHIBIT_WORDS)
        if search_key.strip():
            kw = search_key.strip().lower()
            items = [w for w in items if kw in str(w.get("content", "")).lower()]
        return {"list": items, "count": len(items)}

    data = call_tsdd_manager_api(
        settings,
        "GET",
        "/v1/manager/message/prohibit_words",
        params={"search_key": search_key.strip(), "page_index": page_index, "page_size": page_size},
    )
    items = data.get("list") or [] if isinstance(data, dict) else []
    count = int(data.get("count", len(items))) if isinstance(data, dict) else len(items)
    return {"list": items, "count": count}


@router.post("/prohibit-words")
def add_prohibit_word(
    body: ProhibitWordCreatePayload,
    request: Request,
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    content = body.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="违禁词内容不能为空")

    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        next_id = max((int(w["id"]) for w in _MOCK_PROHIBIT_WORDS), default=0) + 1
        rec = {"id": next_id, "content": content, "is_deleted": 0, "created_at": _now_cn()}
        _MOCK_PROHIBIT_WORDS.insert(0, rec)
        return {"ok": True, "item": rec}

    call_tsdd_manager_api(settings, "POST", "/v1/manager/message/prohibit_words", json_body={"content": content})
    return {"ok": True, "content": content}


@router.put("/prohibit-words/{word_id}/toggle")
def toggle_prohibit_word(
    word_id: int,
    body: ProhibitWordTogglePayload,
    request: Request,
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        for w in _MOCK_PROHIBIT_WORDS:
            if int(w["id"]) == word_id:
                w["is_deleted"] = body.is_deleted
                return {"ok": True, "id": word_id, "is_deleted": body.is_deleted}
        raise HTTPException(status_code=404, detail="违禁词不存在")

    call_tsdd_manager_api(
        settings,
        "DELETE",
        "/v1/manager/message/prohibit_words",
        json_body={"id": word_id, "is_deleted": body.is_deleted},
    )
    return {"ok": True, "id": word_id, "is_deleted": body.is_deleted}


# ==============================================================================
# 3. IM 通用安全策略配置
# ==============================================================================
@router.get("/app-config")
def get_im_app_config(
    request: Request,
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        return dict(_MOCK_APP_CONFIG)

    data = call_tsdd_manager_api(settings, "GET", "/v1/manager/common/appconfig")
    return data if isinstance(data, dict) else {}


@router.put("/app-config")
def update_im_app_config(
    body: AppConfigPayload,
    request: Request,
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    payload = body.model_dump()
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        _MOCK_APP_CONFIG.update(payload)
        return {"ok": True, "config": dict(_MOCK_APP_CONFIG)}

    call_tsdd_manager_api(settings, "POST", "/v1/manager/common/appconfig", json_body=payload)
    return {"ok": True, "config": payload}


# ==============================================================================
# 4. 全员系统通知与举报记录
# ==============================================================================
@router.get("/notices")
def list_system_notices(
    request: Request,
    page_index: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        return {"list": list(_MOCK_NOTICES), "count": len(_MOCK_NOTICES)}

    data = call_tsdd_manager_api(
        settings,
        "GET",
        "/v1/manager/message",
        params={"page_index": page_index, "page_size": page_size},
    )
    items = data.get("list") or [] if isinstance(data, dict) else []
    count = int(data.get("count", len(items))) if isinstance(data, dict) else len(items)
    return {"list": items, "count": count}


@router.post("/notices/broadcast")
def broadcast_system_notice(
    body: BroadcastNoticePayload,
    request: Request,
    user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    content = body.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="系统通知内容不能为空")

    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        rec = {
            "id": len(_MOCK_NOTICES) + 1,
            "sender": "system",
            "sender_name": "系统通知",
            "receiver": "all",
            "receiver_name": "全体员工",
            "receiver_channel_type": 1,
            "handler_name": user.real_name,
            "content": content,
            "created_at": _now_cn(),
        }
        _MOCK_NOTICES.insert(0, rec)
        return {"ok": True, "item": rec}

    call_tsdd_manager_api(settings, "POST", "/v1/manager/message/sendall", json_body={"content": content})
    return {"ok": True}


@router.get("/reports")
def list_reports(
    request: Request,
    channel_type: int = Query(1, ge=1, le=2),  # 1:举报用户 2:举报群聊
    page_index: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _user: CurrentUser = Depends(require_perm("sys:im:manage")),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not settings.enable_tsdd_sync:
        items = [r for r in _MOCK_REPORTS if int(r.get("channel_type", 1)) == channel_type]
        return {"list": items, "count": len(items)}

    data = call_tsdd_manager_api(
        settings,
        "GET",
        "/v1/manager/report/list",
        params={"channel_type": str(channel_type), "page_index": page_index, "page_size": page_size},
    )
    items = data.get("list") or [] if isinstance(data, dict) else []
    count = int(data.get("count", len(items))) if isinstance(data, dict) else len(items)
    return {"list": items, "count": count}
