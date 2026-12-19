"""健康检查、独立管理后台登录与当前登录人企业上下文 & 待办红点统计路由"""

from __future__ import annotations

import hmac
import ipaddress
import logging
import math
import os
import threading
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import CurrentUser, build_user_security_context, get_current_user, issue_oa_session_token
from ..config import OaSettings, build_settings
from ..db import get_db
from ..im_account_service import verify_tsdd_manager_login
from ..models import OrgMember, RbacRole, RbacUserRole, WfCc, WfInstance, WfTask
from ..org_service import ensure_member_registered, get_member_detail_dict

router = APIRouter(tags=["auth"])
security_logger = logging.getLogger("enpu-oa.security")

_DEFAULT_TRUSTED_PROXIES = ("127.0.0.1", "::1", "testclient")


def _get_int_env(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def _is_trusted_proxy(peer_host: str) -> bool:
    host = (peer_host or "").strip()
    if not host:
        return False

    trusted_items = list(_DEFAULT_TRUSTED_PROXIES)
    extra = os.environ.get("OA_TRUSTED_PROXIES", "").strip()
    if extra:
        trusted_items.extend(part.strip() for part in extra.split(",") if part.strip())

    host_lower = host.lower()
    peer_ip = None
    try:
        peer_ip = ipaddress.ip_address(host)
    except ValueError:
        peer_ip = None

    for item in trusted_items:
        if host_lower == item.lower():
            return True
        if peer_ip is not None and "/" in item:
            try:
                if peer_ip in ipaddress.ip_network(item, strict=False):
                    return True
            except ValueError:
                continue
        elif peer_ip is not None:
            try:
                if peer_ip == ipaddress.ip_address(item):
                    return True
            except ValueError:
                continue
    return False


def _extract_client_ip(request: Request) -> str:
    """提取真实客户端 IP：仅当直连对端属于受信代理时才信任 X-Forwarded-For / X-Real-IP"""
    peer_host = (request.client.host if request.client and request.client.host else "").strip()
    if not peer_host:
        return "unknown"

    if _is_trusted_proxy(peer_host):
        xff = (request.headers.get("x-forwarded-for") or "").strip()
        if xff:
            first_hop = xff.split(",")[0].strip()
            if first_hop:
                return first_hop
        x_real_ip = (request.headers.get("x-real-ip") or "").strip()
        if x_real_ip:
            return x_real_ip
    return peer_host


class _AdminLoginRateLimiter:
    """线程安全的管理员登录滑动窗口防暴力破解限流器"""

    def __init__(self, max_entries: int = 4096) -> None:
        self._lock = threading.Lock()
        self._records: dict[str, dict[str, Any]] = {}
        self._default_max_entries = max_entries

    def _window_seconds(self) -> int:
        return _get_int_env("OA_LOGIN_WINDOW_SECONDS", 300, minimum=1)

    def _max_attempts(self) -> int:
        return _get_int_env("OA_LOGIN_MAX_ATTEMPTS", 5, minimum=1)

    def _lockout_seconds(self) -> int:
        return _get_int_env("OA_LOGIN_LOCKOUT_SECONDS", 900, minimum=1)

    def _max_entries(self) -> int:
        return _get_int_env("OA_LOGIN_MAX_ENTRIES", self._default_max_entries, minimum=16)

    def _prune_locked(self, now: float, window: int) -> None:
        cutoff = now - window
        expired_keys: list[str] = []
        for ip, rec in self._records.items():
            attempts = [ts for ts in rec["attempts"] if ts >= cutoff]
            rec["attempts"] = attempts
            if rec["locked_until"] <= now and not attempts:
                expired_keys.append(ip)
        for ip in expired_keys:
            self._records.pop(ip, None)

        max_entries = self._max_entries()
        if len(self._records) >= max_entries:
            overflow = len(self._records) - max_entries + max(1, max_entries // 8)
            oldest = sorted(self._records.items(), key=lambda kv: kv[1]["last_seen"])
            for ip, _ in oldest[:overflow]:
                self._records.pop(ip, None)

    def check_locked(self, ip: str, now: float | None = None) -> int:
        ts = time.monotonic() if now is None else now
        window = self._window_seconds()
        with self._lock:
            rec = self._records.get(ip)
            if not rec:
                return 0
            if rec["locked_until"] > ts:
                return max(1, int(math.ceil(rec["locked_until"] - ts)))
            cutoff = ts - window
            rec["attempts"] = [t for t in rec["attempts"] if t >= cutoff]
            if not rec["attempts"]:
                self._records.pop(ip, None)
            return 0

    def record_failure(self, ip: str, now: float | None = None) -> tuple[bool, int]:
        ts = time.monotonic() if now is None else now
        window = self._window_seconds()
        max_attempts = self._max_attempts()
        lockout = self._lockout_seconds()
        with self._lock:
            if ip not in self._records and len(self._records) >= self._max_entries():
                self._prune_locked(ts, window)
            rec = self._records.get(ip)
            if rec is None:
                rec = {"attempts": [], "locked_until": 0.0, "last_seen": ts}
                self._records[ip] = rec
            cutoff = ts - window
            attempts = [t for t in rec["attempts"] if t >= cutoff]
            attempts.append(ts)
            rec["attempts"] = attempts
            rec["last_seen"] = ts
            if len(attempts) >= max_attempts:
                rec["locked_until"] = ts + lockout
                return True, lockout
            return False, 0

    def clear_ip(self, ip: str) -> None:
        with self._lock:
            self._records.pop(ip, None)

    def reset(self) -> None:
        with self._lock:
            self._records.clear()


_ADMIN_LOGIN_LIMITER = _AdminLoginRateLimiter(max_entries=4096)


def reset_admin_login_limiter() -> None:
    """清空管理员登录防爆破限流状态（供单元测试及维护重置使用）"""
    _ADMIN_LOGIN_LIMITER.reset()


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
    client_ip = _extract_client_ip(request)
    safe_user = body.username.strip().replace("\r", "").replace("\n", "").replace(" ", "_")[:64] or "-"

    retry_after = _ADMIN_LOGIN_LIMITER.check_locked(client_ip)
    if retry_after > 0:
        security_logger.warning(
            "[SECURITY][ADMIN_LOGIN_FAIL] ip=%s username=%s locked=1",
            client_ip,
            safe_user,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="管理员登录失败次数过多，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )

    req_user = body.username.strip()
    req_pwd = body.password.strip()

    # 优先以 TangSengDaoDao /v1/manager/login 为权威密码源（消灭双后台改密后分裂），
    # 离线/测试环境或 TSDD 暂不可达时安全回退校验 .env 中的 TS_ADMINPWD
    auth_ok = False
    if req_user == settings.admin_username:
        tsdd_ok, checked_by_tsdd = verify_tsdd_manager_login(settings, req_user, req_pwd)
        if checked_by_tsdd:
            auth_ok = tsdd_ok
        else:
            auth_ok = hmac.compare_digest(req_pwd, settings.admin_password)

    if not auth_ok:
        locked, _ = _ADMIN_LOGIN_LIMITER.record_failure(client_ip)
        security_logger.warning(
            "[SECURITY][ADMIN_LOGIN_FAIL] ip=%s username=%s locked=%d",
            client_ip,
            safe_user,
            1 if locked else 0,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="管理员账号或密码错误")

    _ADMIN_LOGIN_LIMITER.clear_ip(client_ip)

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
