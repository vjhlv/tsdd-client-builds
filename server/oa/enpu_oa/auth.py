"""
单点鉴权（TangSengDaoDao IM Token SSO + 独立管理后台 HMAC Token）、
RBAC 功能权限拦截与 5 级 DataScope 数据范围解析器
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass, field

import httpx
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import OaSettings, build_settings
from .db import get_db
from .models import (
    OrgMember,
    OrgMemberDept,
    RbacMenu,
    RbacRole,
    RbacRoleMenu,
    RbacUserRole,
    loads_json,
)
from .org_service import ensure_member_registered, get_descendant_dept_ids

# (uid, token) -> (expires_at, user_name, phone)
_TSDD_AUTH_CACHE: dict[tuple[str, str], tuple[float, str, str]] = {}
_CACHE_TTL_SEC = 60.0
_MAX_CACHE_ENTRIES = 2048

# uid -> (expires_at, CurrentUser) 短时 RBAC 与 DataScope 安全上下文缓存
_SECURITY_CTX_CACHE: dict[str, tuple[float, "CurrentUser"]] = {}
_SECURITY_CTX_TTL_SEC = 20.0

# 进程级复用长连接 HTTP 客户端（避免每次 Token 校验新建/销毁 TCP 连接）
_SHARED_HTTP_CLIENT = httpx.Client(
    timeout=5.0,
    limits=httpx.Limits(max_keepalive_connections=20, max_connections=64),
)


def _prune_bounded_cache(cache: dict, now: float) -> None:
    if len(cache) <= _MAX_CACHE_ENTRIES:
        return
    expired = [k for k, v in list(cache.items()) if v[0] <= now]
    for k in expired:
        cache.pop(k, None)
    if len(cache) > _MAX_CACHE_ENTRIES:
        # 仍超上限时淘汰最早写入的 25% 缓存项
        drop_n = max(1, len(cache) // 4)
        for k in list(cache.keys())[:drop_n]:
            cache.pop(k, None)


def invalidate_security_cache(uid: str | None = None) -> None:
    """在部门、员工、角色权限发生变更时立即失效安全上下文缓存，保证变更 0 延迟生效"""
    if uid is None:
        _SECURITY_CTX_CACHE.clear()
    else:
        _SECURITY_CTX_CACHE.pop(uid, None)


def invalidate_tsdd_auth_cache(uid: str | None = None, token: str | None = None) -> None:
    """在员工昵称变更时立即失效 Token 鉴权缓存，防止 60s 内旧昵称回退覆盖"""
    if uid is None and token is None:
        _TSDD_AUTH_CACHE.clear()
        return
    for k in list(_TSDD_AUTH_CACHE.keys()):
        if (uid is not None and k[0] == uid) or (token is not None and k[1] == token):
            _TSDD_AUTH_CACHE.pop(k, None)


def find_cached_uid_by_tsdd_token(token: str) -> str:
    """从现有鉴权缓存中按 Token 反查未过期的 UID，避免重复请求本地 TSDD"""
    if not token:
        return ""
    now = time.time()
    for (uid, tok), (exp, _name, _phone) in list(_TSDD_AUTH_CACHE.items()):
        if tok == token and exp > now:
            return uid
    return ""


@dataclass
class CurrentUser:
    uid: str
    real_name: str
    job_title: str
    rank_level: int
    primary_dept_id: int
    dept_ids: set[int] = field(default_factory=set)
    role_ids: set[int] = field(default_factory=set)
    role_codes: set[str] = field(default_factory=set)
    perm_codes: set[str] = field(default_factory=set)
    is_super_admin: bool = False
    allow_all_data: bool = False
    best_data_scope: int = 5
    accessible_dept_ids: set[int] = field(default_factory=set)

    def has_perm(self, perm_code: str) -> bool:
        if self.is_super_admin or "*" in self.perm_codes:
            return True
        return perm_code in self.perm_codes


def issue_oa_session_token(uid: str, name: str, secret: str, ttl_sec: int = 86400 * 7) -> str:
    payload = {
        "uid": uid,
        "name": name,
        "exp": int(time.time()) + ttl_sec,
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"oa1.{raw}.{sig}"


def verify_oa_session_token(token: str, secret: str) -> tuple[bool, str, str]:
    if not token.startswith("oa1."):
        return False, "", ""
    parts = token.split(".")
    if len(parts) != 3:
        return False, "", ""
    _, raw, sig = parts
    expected = hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False, "", ""
    pad = "=" * (-len(raw) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(raw + pad).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return False, "", ""
        return True, str(data.get("uid") or ""), str(data.get("name") or "")
    except Exception:
        return False, "", ""


def verify_tsdd_token_sync(settings: OaSettings, uid: str, token: str) -> tuple[bool, str, str]:
    """向本地 TangSengDaoDao API 校验 IM 客户端登录 Token 真实性"""
    if not uid or not token or len(token) < 6:
        return False, "", ""

    # 测试环境快速信任开关（仅在显式设置 OA_TEST_TRUST_TOKEN=1 时启用）
    if os.environ.get("OA_TEST_TRUST_TOKEN", "").strip() == "1" and token.startswith("test-token-"):
        return True, "", ""

    cache_key = (uid, token)
    now = time.time()
    cached = _TSDD_AUTH_CACHE.get(cache_key)
    if cached and cached[0] > now:
        return True, cached[1], cached[2]

    url = f"{settings.tsdd_internal_api}/v1/users/{uid}"
    try:
        resp = _SHARED_HTTP_CLIENT.get(url, headers={"token": token})
        if resp.status_code != 200:
            return False, "", ""
        data = resp.json()
        if not isinstance(data, dict) or str(data.get("uid") or "") != uid:
            return False, "", ""
        name = str(data.get("name") or "")
        phone = str(data.get("phone") or "")
        _prune_bounded_cache(_TSDD_AUTH_CACHE, now)
        _TSDD_AUTH_CACHE[cache_key] = (now + _CACHE_TTL_SEC, name, phone)
        return True, name, phone
    except Exception:
        return False, "", ""


def build_user_security_context(db: Session, member: OrgMember) -> CurrentUser:
    """加载用户的多部门归属、RBAC 角色集合、菜单按钮权限码及 5 级 DataScope 可见部门集合（带 20s 内存短缓存）"""
    if member.employment_status == 3:
        invalidate_security_cache(member.uid)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该账号已办理离职停用，无权访问企业工作台")

    now = time.time()
    cached = _SECURITY_CTX_CACHE.get(member.uid)
    if cached and cached[0] > now:
        return cached[1]

    dept_links = db.scalars(select(OrgMemberDept).where(OrgMemberDept.uid == member.uid)).all()
    dept_ids = {lk.dept_id for lk in dept_links}
    primary_dept_id = 0
    for lk in dept_links:
        if lk.is_primary == 1 or primary_dept_id == 0:
            primary_dept_id = lk.dept_id

    user_roles = db.scalars(select(RbacUserRole).where(RbacUserRole.uid == member.uid)).all()
    role_ids = {ur.role_id for ur in user_roles}
    roles: list[RbacRole] = (
        list(db.scalars(select(RbacRole).where(RbacRole.id.in_(role_ids), RbacRole.status == 1)).all())
        if role_ids
        else []
    )

    role_codes = {r.code for r in roles}
    is_super = "super_admin" in role_codes

    perm_codes: set[str] = set()
    if is_super:
        perm_codes.add("*")
        all_menus = db.scalars(select(RbacMenu)).all()
        perm_codes.update(m.perm_code for m in all_menus)
    elif role_ids:
        rm_links = db.scalars(select(RbacRoleMenu).where(RbacRoleMenu.role_id.in_({r.id for r in roles}))).all()
        menu_ids = {rm.menu_id for rm in rm_links}
        if menu_ids:
            menus = db.scalars(select(RbacMenu).where(RbacMenu.id.in_(menu_ids))).all()
            perm_codes.update(m.perm_code for m in menus)

    # 计算 5 级 DataScope 并集（1=全部, 2=自定义部门, 3=本部门, 4=本部门及子部门, 5=仅本人）
    allow_all = is_super
    best_scope = 1 if is_super else 5
    accessible_depts: set[int] = set()

    for r in roles:
        if r.data_scope < best_scope:
            best_scope = r.data_scope
        if r.data_scope == 1:
            allow_all = True
        elif r.data_scope == 2:
            cids = loads_json(r.custom_dept_ids_json, [])
            accessible_depts.update(int(x) for x in cids if str(x).isdigit())
        elif r.data_scope == 3:
            accessible_depts.update(dept_ids)
        elif r.data_scope == 4:
            accessible_depts.update(get_descendant_dept_ids(db, dept_ids))

    # 若员工同时担任某些部门的 leader_uid 或 is_leader=1，默认自动享有其所管辖部门及子部门审批台账查阅范围
    leader_dept_ids = {lk.dept_id for lk in dept_links if lk.is_leader == 1}
    if leader_dept_ids and "dept_manager" in role_codes:
        accessible_depts.update(get_descendant_dept_ids(db, leader_dept_ids))

    ctx = CurrentUser(
        uid=member.uid,
        real_name=member.real_name,
        job_title=member.job_title,
        rank_level=member.rank_level,
        primary_dept_id=primary_dept_id,
        dept_ids=dept_ids,
        role_ids={r.id for r in roles},
        role_codes=role_codes,
        perm_codes=perm_codes,
        is_super_admin=is_super,
        allow_all_data=allow_all,
        best_data_scope=best_scope,
        accessible_dept_ids=accessible_depts,
    )
    _prune_bounded_cache(_SECURITY_CTX_CACHE, now)
    _SECURITY_CTX_CACHE[member.uid] = (now + _SECURITY_CTX_TTL_SEC, ctx)
    return ctx


def get_current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()

    auth_header = request.headers.get("Authorization", "").strip()
    token = request.headers.get("token", "").strip() or request.headers.get("X-OA-Token", "").strip()
    if not token and auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
    if not token:
        token = request.query_params.get("token", "").strip()

    uid = (
        request.headers.get("X-OA-UID", "").strip()
        or request.headers.get("uid", "").strip()
        or request.query_params.get("uid", "").strip()
    )

    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未提供登录凭证 Token")

    # 1. 优先校验 enpu-oa 自签发的会话 Token
    ok_oa, oa_uid, oa_name = verify_oa_session_token(token, settings.jwt_secret)
    if ok_oa and oa_uid:
        member = ensure_member_registered(db, uid=oa_uid, name=oa_name)
        return build_user_security_context(db, member)

    # 2. 校验 TangSengDaoDao IM 客户端 Token
    if not uid:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="缺少用户标识 X-OA-UID")

    ok_tsdd, tsdd_name, tsdd_phone = verify_tsdd_token_sync(settings, uid=uid, token=token)
    if not ok_tsdd:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录状态已失效，请重新登录")

    member = ensure_member_registered(db, uid=uid, name=tsdd_name, mobile=tsdd_phone, sync_existing_name=True)
    return build_user_security_context(db, member)


def require_perm(perm_code: str):
    """FastAPI 路由级 RBAC 权限依赖装饰器"""

    def _checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.has_perm(perm_code):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"权限不足：当前角色缺少 [{perm_code}] 操作授权",
            )
        return user

    return _checker
