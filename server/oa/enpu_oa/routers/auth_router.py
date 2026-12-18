"""健康检查、独立管理后台登录与当前登录人企业上下文 & 待办红点统计路由"""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import CurrentUser, build_user_security_context, get_current_user, issue_oa_session_token
from ..config import OaSettings, build_settings
from ..db import get_db
from ..models import OrgMember, RbacRole, RbacUserRole, WfCc, WfInstance, WfTask
from ..org_service import ensure_member_registered, get_member_detail_dict

router = APIRouter(tags=["auth"])


class AdminLoginRequest(BaseModel):
    username: str
    password: str


@router.get("/health")
def health_check(db: Session = Depends(get_db)) -> dict[str, Any]:
    db.execute(select(1))
    return {"status": "up", "service": "enpu-oa"}


@router.post("/auth/admin-login")
def admin_login(body: AdminLoginRequest, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if body.username.strip() != settings.admin_username or not hmac.compare_digest(
        body.password.strip(), settings.admin_password
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="管理员账号或密码错误")

    admin_uid = "oa_super_admin"
    member = ensure_member_registered(db, uid=admin_uid, name="系统超级管理员")
    sup_role = db.scalars(select(RbacRole).where(RbacRole.code == "super_admin")).first()
    if sup_role:
        has_link = db.scalars(
            select(RbacUserRole).where(RbacUserRole.uid == admin_uid, RbacUserRole.role_id == sup_role.id)
        ).first()
        if not has_link:
            db.add(RbacUserRole(uid=admin_uid, role_id=sup_role.id))
            db.commit()

    token = issue_oa_session_token(uid=admin_uid, name=member.real_name, secret=settings.jwt_secret)
    sec_ctx = build_user_security_context(db, member)
    return {
        "uid": admin_uid,
        "token": token,
        "name": member.real_name,
        "is_super_admin": sec_ctx.is_super_admin,
        "perm_codes": sorted(sec_ctx.perm_codes),
    }


def _compute_user_badges(db: Session, uid: str) -> dict[str, int]:
    """基于索引快速统计当前用户的待办、未读抄送与退回重提角标"""
    pending_todo = (
        db.scalar(
            select(func.count(func.distinct(WfTask.instance_id))).where(
                WfTask.assignee_uid == uid,
                WfTask.status == "PENDING",
            )
        )
        or 0
    )
    unread_cc = (
        db.scalar(
            select(func.count(WfCc.id)).where(
                WfCc.cc_uid == uid,
                WfCc.is_read == 0,
            )
        )
        or 0
    )
    my_running = (
        db.scalar(
            select(func.count(WfInstance.id)).where(
                WfInstance.initiator_uid == uid,
                WfInstance.status.in_(["RUNNING", "RETURNED"]),
            )
        )
        or 0
    )
    my_returned = (
        db.scalar(
            select(func.count(WfInstance.id)).where(
                WfInstance.initiator_uid == uid,
                WfInstance.status == "RETURNED",
            )
        )
        or 0
    )
    return {
        "pending_todo": int(pending_todo),
        "unread_cc": int(unread_cc),
        "my_running": int(my_running),
        "my_returned": int(my_returned),
        "total_attention": int(pending_todo) + int(my_returned),
    }


@router.get("/auth/badges")
def get_my_badges(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """超轻量级待办红点轮询接口（供五端后台轮询使用，免去全量员工详情拼装开销）"""
    return {
        "uid": user.uid,
        "badges": _compute_user_badges(db, user.uid),
    }


@router.get("/auth/me")
def get_me(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    member = db.get(OrgMember, user.uid)
    if not member:
        raise HTTPException(status_code=404, detail="成员档案不存在")

    badges = _compute_user_badges(db, user.uid)
    profile = get_member_detail_dict(db, member, mask_mobile_for_viewer=False)
    return {
        "profile": profile,
        "security": {
            "is_super_admin": user.is_super_admin,
            "role_codes": sorted(user.role_codes),
            "perm_codes": sorted(user.perm_codes),
            "best_data_scope": user.best_data_scope,
            "allow_all_data": user.allow_all_data,
            "accessible_dept_ids": sorted(user.accessible_dept_ids),
        },
        "badges": badges,
    }
