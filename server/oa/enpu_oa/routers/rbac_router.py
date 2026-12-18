"""RBAC 角色、三级菜单按钮权限树与 5 级 DataScope 数据范围配置路由"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..auth import CurrentUser, get_current_user, invalidate_security_cache, require_perm
from ..db import get_db
from ..models import (
    OrgMember,
    RbacMenu,
    RbacRole,
    RbacRoleMenu,
    RbacUserRole,
    dumps_json,
    loads_json,
)

router = APIRouter(prefix="/rbac", tags=["rbac"])

DATA_SCOPE_LABELS = {
    1: "全部数据权限（全公司）",
    2: "指定自定义部门数据权限",
    3: "本部门数据权限",
    4: "本部门及以下子部门数据权限",
    5: "仅本人数据权限",
}


class RolePayload(BaseModel):
    code: str
    name: str
    data_scope: int = 5
    custom_dept_ids: list[int] = Field(default_factory=list)
    perm_codes: list[str] = Field(default_factory=list)
    sort_order: int = 10
    status: int = 1
    remark: str = ""


class RoleMembersPayload(BaseModel):
    uids: list[str] = Field(default_factory=list)


@router.get("/menus")
def list_permission_menus(
    _user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    menus = db.scalars(select(RbacMenu).order_by(RbacMenu.sort_order.asc(), RbacMenu.id.asc())).all()
    nodes: dict[int, dict[str, Any]] = {}
    for m in menus:
        nodes[m.id] = {
            "id": m.id,
            "parent_id": m.parent_id,
            "name": m.name,
            "perm_code": m.perm_code,
            "menu_type": m.menu_type,
            "children": [],
        }
    roots: list[dict[str, Any]] = []
    for m in menus:
        node = nodes[m.id]
        if m.parent_id and m.parent_id in nodes:
            nodes[m.parent_id]["children"].append(node)
        else:
            roots.append(node)
    return {
        "tree": roots,
        "flat": [
            {"id": m.id, "parent_id": m.parent_id, "name": m.name, "perm_code": m.perm_code, "menu_type": m.menu_type}
            for m in menus
        ],
    }


@router.get("/roles")
def list_roles(
    _user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    roles = db.scalars(select(RbacRole).order_by(RbacRole.sort_order.asc(), RbacRole.id.asc())).all()
    menus_map = {m.id: m.perm_code for m in db.scalars(select(RbacMenu)).all()}
    rm_rows = db.scalars(select(RbacRoleMenu)).all()
    perms_by_role: dict[int, list[str]] = {}
    for rm in rm_rows:
        pc = menus_map.get(rm.menu_id)
        if pc:
            perms_by_role.setdefault(rm.role_id, []).append(pc)

    ur_rows = db.scalars(select(RbacUserRole)).all()
    active_members = {
        m.uid: m.real_name
        for m in db.scalars(select(OrgMember).where(OrgMember.employment_status != 3)).all()
    }
    members_by_role: dict[int, list[dict[str, str]]] = {}
    for ur in ur_rows:
        if ur.uid in active_members:
            members_by_role.setdefault(ur.role_id, []).append({"uid": ur.uid, "name": active_members[ur.uid]})

    items = []
    for r in roles:
        p_list = sorted(menus_map.values()) if r.code == "super_admin" else sorted(perms_by_role.get(r.id, []))
        r_members = members_by_role.get(r.id, [])
        items.append(
            {
                "id": r.id,
                "code": r.code,
                "name": r.name,
                "data_scope": r.data_scope,
                "data_scope_label": DATA_SCOPE_LABELS.get(r.data_scope, "仅本人数据权限"),
                "custom_dept_ids": loads_json(r.custom_dept_ids_json, []),
                "perm_codes": p_list,
                "is_builtin": r.is_builtin,
                "sort_order": r.sort_order,
                "status": r.status,
                "remark": r.remark,
                "member_count": len(r_members),
                "members": r_members,
            }
        )
    return {"items": items, "data_scopes": DATA_SCOPE_LABELS}


def _bind_role_menus(db: Session, role_id: int, perm_codes: list[str]) -> None:
    db.execute(delete(RbacRoleMenu).where(RbacRoleMenu.role_id == role_id))
    if not perm_codes:
        return
    menus = db.scalars(select(RbacMenu).where(RbacMenu.perm_code.in_(set(perm_codes)))).all()
    for m in menus:
        db.add(RbacRoleMenu(role_id=role_id, menu_id=m.id))


@router.post("/roles")
def create_role(
    body: RolePayload,
    _user: CurrentUser = Depends(require_perm("rbac:role:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    code = body.code.strip()
    name = body.name.strip()
    if not code or not name:
        raise HTTPException(status_code=400, detail="角色标识与角色名称不能为空")
    if body.data_scope not in (1, 2, 3, 4, 5):
        raise HTTPException(status_code=400, detail="data_scope 取值必须在 1~5 之间")
    if db.scalars(select(RbacRole).where(RbacRole.code == code)).first():
        raise HTTPException(status_code=400, detail=f"角色标识 {code} 已存在")

    role = RbacRole(
        code=code,
        name=name,
        data_scope=body.data_scope,
        custom_dept_ids_json=dumps_json(body.custom_dept_ids if body.data_scope == 2 else []),
        is_builtin=0,
        sort_order=body.sort_order,
        status=body.status,
        remark=body.remark.strip(),
    )
    db.add(role)
    db.flush()
    _bind_role_menus(db, role.id, body.perm_codes)
    db.commit()
    invalidate_security_cache()
    return {"id": role.id, "code": role.code, "name": role.name}


@router.put("/roles/{role_id}")
def update_role(
    role_id: int,
    body: RolePayload,
    _user: CurrentUser = Depends(require_perm("rbac:role:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    role = db.get(RbacRole, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role.code == "super_admin":
        raise HTTPException(status_code=400, detail="系统超级管理员角色为最高权限基准，不可降权或停用")
    if body.data_scope not in (1, 2, 3, 4, 5):
        raise HTTPException(status_code=400, detail="data_scope 取值必须在 1~5 之间")

    role.name = body.name.strip() or role.name
    role.data_scope = body.data_scope
    role.custom_dept_ids_json = dumps_json(body.custom_dept_ids if body.data_scope == 2 else [])
    role.sort_order = body.sort_order
    role.status = body.status
    role.remark = body.remark.strip()

    _bind_role_menus(db, role.id, body.perm_codes)
    db.commit()
    invalidate_security_cache()
    return {"id": role.id, "code": role.code, "name": role.name}


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: int,
    _user: CurrentUser = Depends(require_perm("rbac:role:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    role = db.get(RbacRole, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role.is_builtin == 1:
        raise HTTPException(status_code=400, detail="系统预置基础角色不可删除")

    bound_cnt = db.scalar(select(func.count(RbacUserRole.id)).where(RbacUserRole.role_id == role_id)) or 0
    if bound_cnt > 0:
        raise HTTPException(status_code=400, detail="该角色下仍有关联员工，请先解除授权")

    db.execute(delete(RbacRoleMenu).where(RbacRoleMenu.role_id == role_id))
    db.delete(role)
    db.commit()
    invalidate_security_cache()
    return {"deleted": role_id}


@router.put("/roles/{role_id}/members")
def assign_role_members(
    role_id: int,
    body: RoleMembersPayload,
    user: CurrentUser = Depends(require_perm("rbac:assign:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    role = db.get(RbacRole, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role.code == "super_admin" and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="只有超级管理员本人可以变更 super_admin 成员名单")
    if role.code == "super_admin" and not body.uids:
        raise HTTPException(status_code=400, detail="系统中至少需要保留 1 名超级管理员")

    db.execute(delete(RbacUserRole).where(RbacUserRole.role_id == role_id))
    valid_members = (
        db.scalars(select(OrgMember.uid).where(OrgMember.uid.in_(set(body.uids)))).all()
        if body.uids
        else []
    )
    for u in valid_members:
        db.add(RbacUserRole(uid=u, role_id=role_id))
    db.commit()
    invalidate_security_cache()
    return {"role_id": role_id, "member_count": len(valid_members)}
