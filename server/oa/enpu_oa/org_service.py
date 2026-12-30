"""组织架构树维护、部门物化路径（ancestors）重算与 TangSengDaoDao 用户同步服务"""

from __future__ import annotations

import logging
import time
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import im_account_service
from .im_account_service import batch_query_im_accounts
from .models import (
    OrgDept,
    OrgMember,
    OrgMemberDept,
    OrgMemberPost,
    OrgPost,
    RbacRole,
    RbacUserRole,
)

logger = logging.getLogger("enpu-oa.org")

_LAST_IM_RECONCILE_AT: float = 0.0


def compute_ancestors(db: Session, parent_id: int) -> str:
    if parent_id <= 0:
        return "0"
    parent = db.get(OrgDept, parent_id)
    if not parent:
        return "0"
    base = (parent.ancestors or "0").strip(",")
    return f"{base},{parent.id}"


def refresh_subtree_ancestors(db: Session, dept: OrgDept) -> None:
    """当部门移动父节点时，递归更新所有子孙部门的物化路径 ancestors"""
    children = db.scalars(select(OrgDept).where(OrgDept.parent_id == dept.id)).all()
    next_anc = f"{(dept.ancestors or '0').strip(',')},{dept.id}"
    for child in children:
        child.ancestors = next_anc
        refresh_subtree_ancestors(db, child)


def get_descendant_dept_ids(db: Session, root_dept_ids: set[int]) -> set[int]:
    """根据给定部门 ID 集合，利用物化路径一次性返回包含自身及所有子孙部门的 ID 集合"""
    if not root_dept_ids:
        return set()
    all_depts = db.scalars(select(OrgDept).where(OrgDept.status == 1)).all()
    result = set(root_dept_ids)
    for d in all_depts:
        if d.id in result:
            continue
        anc_parts = {int(x) for x in (d.ancestors or "0").split(",") if x.strip().isdigit()}
        if anc_parts & root_dept_ids:
            result.add(d.id)
    return result


def get_root_dept(db: Session) -> OrgDept:
    dept = db.scalars(
        select(OrgDept).where(OrgDept.parent_id == 0).order_by(OrgDept.sort_order.asc(), OrgDept.id.asc())
    ).first()
    if dept:
        return dept
    dept = OrgDept(parent_id=0, ancestors="0", name="恩普科技", code="root", sort_order=1, status=1)
    db.add(dept)
    db.flush()
    return dept


def ensure_member_registered(
    db: Session,
    uid: str,
    name: str = "",
    mobile: str = "",
    avatar: str = "",
    sync_existing_name: bool = False,
) -> OrgMember:
    """确保已通过 IM 鉴权的用户在企业组织架构中建档并拥有基础角色"""
    member = db.get(OrgMember, uid)
    if member:
        changed = False
        if name and ((sync_existing_name and member.real_name != name) or member.real_name in ("", member.uid)):
            member.real_name = name
            changed = True
        if mobile and not member.mobile:
            member.mobile = mobile
            changed = True
        if avatar and not member.avatar:
            member.avatar = avatar
            changed = True
        if changed:
            db.commit()
        return member

    root_dept = get_root_dept(db)
    existing_count = db.query(OrgMember).count()
    member = OrgMember(
        uid=uid,
        emp_no=f"EP{10001 + existing_count}",
        real_name=name or mobile or f"员工_{uid[:6]}",
        mobile=mobile,
        avatar=avatar,
        job_title="系统管理员" if existing_count == 0 else "员工",
        rank_level=18 if existing_count == 0 else 5,
        employment_status=1,
    )
    db.add(member)
    db.flush()

    db.add(
        OrgMemberDept(
            uid=uid,
            dept_id=root_dept.id,
            is_primary=1,
            is_leader=1 if existing_count == 0 else 0,
        )
    )
    if existing_count == 0 and not root_dept.leader_uid:
        root_dept.leader_uid = uid

    # 分配默认员工角色；若当前系统尚无任何超级管理员成员，则自动将首位真实员工引导为 super_admin
    emp_role = db.scalars(select(RbacRole).where(RbacRole.code == "employee")).first()
    if emp_role:
        db.add(RbacUserRole(uid=uid, role_id=emp_role.id))

    sup_role = db.scalars(select(RbacRole).where(RbacRole.code == "super_admin")).first()
    if sup_role:
        has_any_super = db.scalars(
            select(RbacUserRole).where(RbacUserRole.role_id == sup_role.id)
        ).first()
        if not has_any_super:
            db.add(RbacUserRole(uid=uid, role_id=sup_role.id))

    db.commit()
    return member


def sync_users_from_tsdd_mysql(db: Session, bot_uid: str = "u_enpu_approval") -> int:
    """将 TangSengDaoDao user 表（或离线单测 _MOCK_IM_USERS）中的新注册员工与昵称变更批量同步至组织架构"""
    bind = db.get_bind()
    records: list[tuple[str, str, str]] = []
    if bind.dialect.name == "mysql":
        try:
            rows = db.execute(
                text("SELECT uid, name, phone, status FROM `user` WHERE is_destroy = 0 LIMIT 5000")
            ).fetchall()
            records = [(str(r[0] or ""), str(r[1] or ""), str(r[2] or "")) for r in rows]
        except Exception as exc:
            logger.debug("未检测到同库 TangSengDaoDao user 表，跳过自动同步: %s", exc)
            return 0
    else:
        for u, rec in im_account_service._MOCK_IM_USERS.items():
            records.append((str(u or ""), str(rec.get("name") or ""), str(rec.get("phone") or "")))

    if not records:
        return 0

    existing_map: dict[str, OrgMember] = {m.uid: m for m in db.scalars(select(OrgMember)).all()}
    synced = 0
    updated_existing = False
    for raw_uid, raw_name, raw_phone in records:
        uid = raw_uid.strip()
        if not uid or uid in ("system", "fileHelper", bot_uid) or uid.startswith("u_"):
            continue
        phone = raw_phone.strip()
        effective_name = raw_name.strip() or phone or uid
        existing = existing_map.get(uid)
        if existing is not None:
            changed = False
            if effective_name and existing.real_name != effective_name:
                existing.real_name = effective_name
                changed = True
            if phone and not existing.mobile:
                existing.mobile = phone
                changed = True
            if changed:
                synced += 1
                updated_existing = True
            continue
        new_m = ensure_member_registered(db, uid=uid, name=effective_name, mobile=phone, sync_existing_name=True)
        existing_map[uid] = new_m
        synced += 1

    if updated_existing:
        db.commit()
    return synced


def auto_reconcile_im_users_throttled(
    db: Session,
    bot_uid: str = "u_enpu_approval",
    min_interval_sec: float = 2.0,
) -> int:
    """列表查询前轻量节流对账，确保手机端改昵称/自主注册在后台与通讯录自动实时可见"""
    global _LAST_IM_RECONCILE_AT
    is_mysql = db.get_bind().dialect.name == "mysql"
    now = time.monotonic()
    if is_mysql and (now - _LAST_IM_RECONCILE_AT) < min_interval_sec:
        return 0
    _LAST_IM_RECONCILE_AT = now
    changed = sync_users_from_tsdd_mysql(db, bot_uid=bot_uid)
    if changed > 0:
        from .auth import invalidate_security_cache

        invalidate_security_cache()
    return changed


def build_dept_tree(db: Session, include_disabled: bool = False) -> list[dict[str, Any]]:
    stmt = select(OrgDept).order_by(OrgDept.sort_order.asc(), OrgDept.id.asc())
    if not include_disabled:
        stmt = stmt.where(OrgDept.status == 1)
    depts = db.scalars(stmt).all()

    # 统计各部门在职人数与主管姓名
    member_links = db.scalars(select(OrgMemberDept)).all()
    active_members = {
        m.uid: m
        for m in db.scalars(select(OrgMember).where(OrgMember.employment_status != 3)).all()
    }
    dept_counts: dict[int, int] = {}
    for link in member_links:
        if link.uid in active_members:
            dept_counts[link.dept_id] = dept_counts.get(link.dept_id, 0) + 1

    nodes: dict[int, dict[str, Any]] = {}
    for d in depts:
        leader = active_members.get(d.leader_uid)
        nodes[d.id] = {
            "id": d.id,
            "parent_id": d.parent_id,
            "ancestors": d.ancestors,
            "name": d.name,
            "code": d.code,
            "leader_uid": d.leader_uid,
            "leader_name": leader.real_name if leader else "",
            "im_group_no": d.im_group_no,
            "sort_order": d.sort_order,
            "status": d.status,
            "remark": d.remark,
            "member_count": dept_counts.get(d.id, 0),
            "children": [],
        }

    roots: list[dict[str, Any]] = []
    for d in depts:
        node = nodes[d.id]
        if d.parent_id and d.parent_id in nodes:
            nodes[d.parent_id]["children"].append(node)
        else:
            roots.append(node)
    return roots


def batch_get_member_details(
    db: Session,
    members: list[OrgMember],
    viewer_uid: str = "",
    can_manage_org: bool = False,
    im_info_map: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """批量预取员工多部门、岗位、RBAC 角色、直属上级与 IM 账号信息（固定 O(1) 条 SQL 彻底消除 N+1 风暴）"""
    if not members:
        return []

    uids = [m.uid for m in members]
    member_by_uid = {m.uid: m for m in members}

    # 1. 批量加载部门关联与部门表
    dept_links = db.scalars(select(OrgMemberDept).where(OrgMemberDept.uid.in_(uids))).all()
    dept_ids = {lk.dept_id for lk in dept_links}
    depts_map = (
        {d.id: d for d in db.scalars(select(OrgDept).where(OrgDept.id.in_(dept_ids))).all()}
        if dept_ids
        else {}
    )
    dept_links_by_uid: dict[str, list[OrgMemberDept]] = {}
    for lk in dept_links:
        dept_links_by_uid.setdefault(lk.uid, []).append(lk)

    # 2. 批量加载岗位关联与岗位表
    post_links = db.scalars(select(OrgMemberPost).where(OrgMemberPost.uid.in_(uids))).all()
    post_ids = {lk.post_id for lk in post_links}
    posts_map = (
        {p.id: p for p in db.scalars(select(OrgPost).where(OrgPost.id.in_(post_ids))).all()}
        if post_ids
        else {}
    )
    post_ids_by_uid: dict[str, list[int]] = {}
    for lk in post_links:
        post_ids_by_uid.setdefault(lk.uid, []).append(lk.post_id)

    # 3. 批量加载角色关联与启用角色表
    role_links = db.scalars(select(RbacUserRole).where(RbacUserRole.uid.in_(uids))).all()
    role_ids = {lk.role_id for lk in role_links}
    roles_map = (
        {
            r.id: r
            for r in db.scalars(select(RbacRole).where(RbacRole.id.in_(role_ids), RbacRole.status == 1)).all()
        }
        if role_ids
        else {}
    )
    role_ids_by_uid: dict[str, list[int]] = {}
    for lk in role_links:
        role_ids_by_uid.setdefault(lk.uid, []).append(lk.role_id)

    # 4. 批量加载直属上级姓名（已在本批次中的直接复用）
    missing_leader_uids = {
        m.direct_leader_uid
        for m in members
        if m.direct_leader_uid and m.direct_leader_uid not in member_by_uid
    }
    extra_leaders: dict[str, str] = {}
    if missing_leader_uids:
        for lid, lname in db.execute(
            select(OrgMember.uid, OrgMember.real_name).where(OrgMember.uid.in_(missing_leader_uids))
        ).all():
            extra_leaders[str(lid)] = str(lname or "")

    # 5. 批量加载 IM 账号绑定信息
    resolved_im_map = im_info_map if im_info_map is not None else batch_query_im_accounts(db, uids)

    results: list[dict[str, Any]] = []
    for member in members:
        primary_dept_id = 0
        primary_dept_name = ""
        dept_items: list[dict[str, Any]] = []
        for lk in dept_links_by_uid.get(member.uid, []):
            d = depts_map.get(lk.dept_id)
            if not d:
                continue
            if lk.is_primary == 1 or primary_dept_id == 0:
                primary_dept_id = d.id
                primary_dept_name = d.name
            dept_items.append(
                {
                    "dept_id": d.id,
                    "dept_name": d.name,
                    "is_primary": lk.is_primary,
                    "is_leader": lk.is_leader,
                }
            )

        posts = [posts_map[pid] for pid in post_ids_by_uid.get(member.uid, []) if pid in posts_map]
        roles = [roles_map[rid] for rid in role_ids_by_uid.get(member.uid, []) if rid in roles_map]

        mask_mobile = (not can_manage_org) and (member.uid != viewer_uid)
        mobile_val = member.mobile
        if mask_mobile and member.hide_mobile == 1 and len(mobile_val) >= 7:
            mobile_val = f"{mobile_val[:3]}****{mobile_val[-4:]}"

        direct_leader_name = ""
        if member.direct_leader_uid:
            if member.direct_leader_uid in member_by_uid:
                direct_leader_name = member_by_uid[member.direct_leader_uid].real_name
            else:
                direct_leader_name = extra_leaders.get(member.direct_leader_uid, "")

        im_info = resolved_im_map.get(member.uid)
        results.append(
            {
                "uid": member.uid,
                "emp_no": member.emp_no,
                "real_name": member.real_name,
                "mobile": mobile_val,
                "email": member.email,
                "avatar": member.avatar,
                "job_title": member.job_title,
                "rank_level": member.rank_level,
                "direct_leader_uid": member.direct_leader_uid,
                "direct_leader_name": direct_leader_name,
                "employment_status": member.employment_status,
                "joined_date": member.joined_date,
                "hide_mobile": member.hide_mobile,
                "im_bound": bool(im_info),
                "im_short_no": str(im_info.get("im_short_no") or "") if im_info else "",
                "im_status": int(im_info.get("im_status", 1)) if im_info else -1,
                "sex": int(im_info.get("sex", 1)) if im_info else 1,
                "primary_dept_id": primary_dept_id,
                "primary_dept_name": primary_dept_name,
                "depts": dept_items,
                "posts": [{"id": p.id, "code": p.code, "name": p.name} for p in posts],
                "roles": [{"id": r.id, "code": r.code, "name": r.name, "data_scope": r.data_scope} for r in roles],
            }
        )
    return results


def get_member_detail_dict(
    db: Session,
    member: OrgMember,
    mask_mobile_for_viewer: bool = False,
    im_info_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return batch_get_member_details(
        db=db,
        members=[member],
        viewer_uid="" if mask_mobile_for_viewer else member.uid,
        can_manage_org=not mask_mobile_for_viewer,
        im_info_map=im_info_map,
    )[0]
