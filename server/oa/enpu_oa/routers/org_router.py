"""企业组织架构（无限级部门树、员工一人多部门、主管配置、岗位体系、离职冻结与 IM 用户同步）路由"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from ..auth import CurrentUser, get_current_user, require_perm
from ..config import OaSettings, build_settings
from ..db import get_db
from ..models import (
    OrgDept,
    OrgMember,
    OrgMemberDept,
    OrgMemberPost,
    OrgPost,
    RbacRole,
    RbacUserRole,
)
from ..org_service import (
    build_dept_tree,
    compute_ancestors,
    get_descendant_dept_ids,
    get_member_detail_dict,
    get_root_dept,
    refresh_subtree_ancestors,
    sync_users_from_tsdd_mysql,
)

router = APIRouter(prefix="/org", tags=["organization"])


class DeptPayload(BaseModel):
    parent_id: int = 0
    name: str
    code: str = ""
    leader_uid: str = ""
    im_group_no: str = ""
    sort_order: int = 10
    status: int = 1
    remark: str = ""


class DeptAssignItem(BaseModel):
    dept_id: int
    is_primary: int = 0
    is_leader: int = 0


class MemberPayload(BaseModel):
    uid: str = ""
    emp_no: str = ""
    real_name: str
    mobile: str = ""
    email: str = ""
    avatar: str = ""
    job_title: str = "员工"
    rank_level: int = 5
    direct_leader_uid: str = ""
    employment_status: int = 1
    joined_date: str = ""
    hide_mobile: int = 0
    depts: list[DeptAssignItem] = Field(default_factory=list)
    post_ids: list[int] = Field(default_factory=list)
    role_ids: list[int] = Field(default_factory=list)


class PostPayload(BaseModel):
    code: str
    name: str
    sort_order: int = 10
    status: int = 1


@router.get("/depts/tree")
def list_dept_tree(
    include_disabled: bool = Query(False),
    _user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {"tree": build_dept_tree(db, include_disabled=include_disabled)}


@router.post("/depts")
def create_dept(
    body: DeptPayload,
    _user: CurrentUser = Depends(require_perm("org:dept:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="部门名称不能为空")

    if body.parent_id > 0 and not db.get(OrgDept, body.parent_id):
        raise HTTPException(status_code=404, detail="上级部门不存在")

    ancestors = compute_ancestors(db, body.parent_id)
    dept = OrgDept(
        parent_id=body.parent_id,
        ancestors=ancestors,
        name=name,
        code=body.code.strip(),
        leader_uid=body.leader_uid.strip(),
        im_group_no=body.im_group_no.strip(),
        sort_order=body.sort_order,
        status=body.status,
        remark=body.remark.strip(),
    )
    db.add(dept)
    db.flush()

    if dept.leader_uid and db.get(OrgMember, dept.leader_uid):
        link = db.scalars(
            select(OrgMemberDept).where(
                OrgMemberDept.uid == dept.leader_uid,
                OrgMemberDept.dept_id == dept.id,
            )
        ).first()
        if link:
            link.is_leader = 1
        else:
            has_primary = db.scalars(
                select(OrgMemberDept).where(OrgMemberDept.uid == dept.leader_uid, OrgMemberDept.is_primary == 1)
            ).first()
            db.add(
                OrgMemberDept(
                    uid=dept.leader_uid,
                    dept_id=dept.id,
                    is_primary=0 if has_primary else 1,
                    is_leader=1,
                )
            )

    db.commit()
    return {"id": dept.id, "name": dept.name, "ancestors": dept.ancestors}


@router.put("/depts/{dept_id}")
def update_dept(
    dept_id: int,
    body: DeptPayload,
    _user: CurrentUser = Depends(require_perm("org:dept:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dept = db.get(OrgDept, dept_id)
    if not dept:
        raise HTTPException(status_code=404, detail="部门不存在")

    if body.parent_id == dept.id:
        raise HTTPException(status_code=400, detail="不能将部门自身设为上级部门")

    if body.parent_id > 0:
        descendants = get_descendant_dept_ids(db, {dept.id})
        if body.parent_id in descendants:
            raise HTTPException(status_code=400, detail="不能将部门移动到其下级子部门中")
        if not db.get(OrgDept, body.parent_id):
            raise HTTPException(status_code=404, detail="目标上级部门不存在")

    parent_changed = dept.parent_id != body.parent_id
    dept.parent_id = body.parent_id
    dept.name = body.name.strip() or dept.name
    dept.code = body.code.strip()
    dept.leader_uid = body.leader_uid.strip()
    dept.im_group_no = body.im_group_no.strip()
    dept.sort_order = body.sort_order
    dept.status = body.status
    dept.remark = body.remark.strip()

    if parent_changed:
        dept.ancestors = compute_ancestors(db, dept.parent_id)
        refresh_subtree_ancestors(db, dept)

    if dept.leader_uid and db.get(OrgMember, dept.leader_uid):
        link = db.scalars(
            select(OrgMemberDept).where(
                OrgMemberDept.uid == dept.leader_uid,
                OrgMemberDept.dept_id == dept.id,
            )
        ).first()
        if link:
            link.is_leader = 1
        else:
            has_primary = db.scalars(
                select(OrgMemberDept).where(OrgMemberDept.uid == dept.leader_uid, OrgMemberDept.is_primary == 1)
            ).first()
            db.add(
                OrgMemberDept(
                    uid=dept.leader_uid,
                    dept_id=dept.id,
                    is_primary=0 if has_primary else 1,
                    is_leader=1,
                )
            )
        # 自动为部门负责人补充 dept_manager 角色（以便享有本部门及子部门 DataScope=4 台账权限）
        mgr_role = db.scalars(select(RbacRole).where(RbacRole.code == "dept_manager")).first()
        if mgr_role:
            has_mgr = db.scalars(
                select(RbacUserRole).where(
                    RbacUserRole.uid == dept.leader_uid,
                    RbacUserRole.role_id == mgr_role.id,
                )
            ).first()
            if not has_mgr:
                db.add(RbacUserRole(uid=dept.leader_uid, role_id=mgr_role.id))

    db.commit()
    return {"id": dept.id, "name": dept.name, "ancestors": dept.ancestors}


@router.delete("/depts/{dept_id}")
def delete_dept(
    dept_id: int,
    _user: CurrentUser = Depends(require_perm("org:dept:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dept = db.get(OrgDept, dept_id)
    if not dept:
        raise HTTPException(status_code=404, detail="部门不存在")
    if dept.parent_id == 0:
        raise HTTPException(status_code=400, detail="企业根部门不可删除")

    child = db.scalars(select(OrgDept).where(OrgDept.parent_id == dept_id)).first()
    if child:
        raise HTTPException(status_code=400, detail="请先移除或迁移该部门下的子部门")

    member_links = db.scalars(select(OrgMemberDept).where(OrgMemberDept.dept_id == dept_id)).all()
    if member_links:
        uids = [lk.uid for lk in member_links]
        active_m = db.scalars(
            select(OrgMember).where(OrgMember.uid.in_(uids), OrgMember.employment_status != 3)
        ).first()
        if active_m:
            raise HTTPException(status_code=400, detail="该部门下仍有在职成员，请先调整成员部门归属")
        db.execute(delete(OrgMemberDept).where(OrgMemberDept.dept_id == dept_id))

    db.delete(dept)
    db.commit()
    return {"deleted": dept_id}


@router.get("/members")
def list_members(
    dept_id: int = Query(0),
    include_sub: bool = Query(True),
    keyword: str = Query(""),
    status: int = Query(0),  # 0=全部在职(不含离职), -1=包含离职全部, 1/2/3=指定状态
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(OrgMember)
    if status == 0:
        stmt = stmt.where(OrgMember.employment_status != 3)
    elif status > 0:
        stmt = stmt.where(OrgMember.employment_status == status)

    kw = keyword.strip()
    if kw:
        like_pat = f"%{kw}%"
        stmt = stmt.where(
            or_(
                OrgMember.real_name.like(like_pat),
                OrgMember.emp_no.like(like_pat),
                OrgMember.mobile.like(like_pat),
                OrgMember.job_title.like(like_pat),
                OrgMember.uid.like(like_pat),
            )
        )

    if dept_id > 0:
        target_depts = get_descendant_dept_ids(db, {dept_id}) if include_sub else {dept_id}
        uids_in_dept = list(
            db.scalars(select(OrgMemberDept.uid).where(OrgMemberDept.dept_id.in_(target_depts))).all()
        )
        if not uids_in_dept:
            return {"items": [], "total": 0}
        stmt = stmt.where(OrgMember.uid.in_(set(uids_in_dept)))

    members = db.scalars(stmt.order_by(OrgMember.rank_level.desc(), OrgMember.emp_no.asc())).all()
    can_manage_org = user.has_perm("org:member:manage")
    items = [
        get_member_detail_dict(
            db,
            m,
            mask_mobile_for_viewer=(not can_manage_org and m.uid != user.uid),
        )
        for m in members
    ]
    return {"items": items, "total": len(items)}


def _apply_member_relations(db: Session, member: OrgMember, body: MemberPayload) -> None:
    # 1. 更新多部门归属（确保至少有 1 个主部门）
    if body.depts:
        db.execute(delete(OrgMemberDept).where(OrgMemberDept.uid == member.uid))
        has_primary = any(d.is_primary == 1 for d in body.depts)
        seen_depts: set[int] = set()
        for idx, item in enumerate(body.depts):
            if item.dept_id in seen_depts or not db.get(OrgDept, item.dept_id):
                continue
            seen_depts.add(item.dept_id)
            is_prim = 1 if (item.is_primary == 1 or (not has_primary and idx == 0)) else 0
            if is_prim:
                has_primary = True
            eff_leader = 0 if member.employment_status == 3 else (1 if item.is_leader else 0)
            db.add(
                OrgMemberDept(
                    uid=member.uid,
                    dept_id=item.dept_id,
                    is_primary=is_prim,
                    is_leader=eff_leader,
                )
            )
            if eff_leader:
                dept_obj = db.get(OrgDept, item.dept_id)
                if dept_obj and not dept_obj.leader_uid:
                    dept_obj.leader_uid = member.uid
    else:
        existing_dept = db.scalars(select(OrgMemberDept).where(OrgMemberDept.uid == member.uid)).first()
        if not existing_dept:
            root = get_root_dept(db)
            db.add(OrgMemberDept(uid=member.uid, dept_id=root.id, is_primary=1, is_leader=0))

    # 2. 更新岗位
    db.execute(delete(OrgMemberPost).where(OrgMemberPost.uid == member.uid))
    for pid in set(body.post_ids):
        if db.get(OrgPost, pid):
            db.add(OrgMemberPost(uid=member.uid, post_id=pid))

    # 3. 更新角色（保底保留 employee 角色）
    if body.role_ids:
        db.execute(delete(RbacUserRole).where(RbacUserRole.uid == member.uid))
        for rid in set(body.role_ids):
            if db.get(RbacRole, rid):
                db.add(RbacUserRole(uid=member.uid, role_id=rid))
    else:
        has_role = db.scalars(select(RbacUserRole).where(RbacUserRole.uid == member.uid)).first()
        if not has_role:
            emp_role = db.scalars(select(RbacRole).where(RbacRole.code == "employee")).first()
            if emp_role:
                db.add(RbacUserRole(uid=member.uid, role_id=emp_role.id))


@router.post("/members")
def create_member(
    body: MemberPayload,
    _user: CurrentUser = Depends(require_perm("org:member:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    uid = body.uid.strip()
    if not uid:
        cnt = db.query(OrgMember).count() + 1
        uid = f"emp_{cnt:04d}_{body.mobile[-4:] if len(body.mobile) >= 4 else 'user'}"
    if db.get(OrgMember, uid):
        raise HTTPException(status_code=400, detail=f"员工 UID ({uid}) 已存在")

    emp_no = body.emp_no.strip() or f"EP{10001 + db.query(OrgMember).count()}"
    member = OrgMember(
        uid=uid,
        emp_no=emp_no,
        real_name=body.real_name.strip() or uid,
        mobile=body.mobile.strip(),
        email=body.email.strip(),
        avatar=body.avatar.strip(),
        job_title=body.job_title.strip() or "员工",
        rank_level=body.rank_level,
        direct_leader_uid=body.direct_leader_uid.strip(),
        employment_status=body.employment_status,
        joined_date=body.joined_date.strip(),
        hide_mobile=1 if body.hide_mobile else 0,
    )
    db.add(member)
    db.flush()

    _apply_member_relations(db, member, body)
    db.commit()
    return get_member_detail_dict(db, member)


@router.put("/members/{uid}")
def update_member(
    uid: str,
    body: MemberPayload,
    user: CurrentUser = Depends(require_perm("org:member:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    member = db.get(OrgMember, uid)
    if not member:
        raise HTTPException(status_code=404, detail="员工档案不存在")

    if uid == user.uid and body.employment_status == 3:
        raise HTTPException(status_code=400, detail="不能将当前正在操作的管理员本人设为离职停用")

    if body.direct_leader_uid.strip() == uid:
        raise HTTPException(status_code=400, detail="直属上级不能设置为员工本人")

    if body.emp_no.strip():
        member.emp_no = body.emp_no.strip()
    if body.real_name.strip():
        member.real_name = body.real_name.strip()
    member.mobile = body.mobile.strip()
    member.email = body.email.strip()
    if body.avatar.strip():
        member.avatar = body.avatar.strip()
    member.job_title = body.job_title.strip() or "员工"
    member.rank_level = body.rank_level
    member.direct_leader_uid = body.direct_leader_uid.strip()
    member.employment_status = body.employment_status
    member.joined_date = body.joined_date.strip()
    member.hide_mobile = 1 if body.hide_mobile else 0

    _apply_member_relations(db, member, body)

    # 若员工办理离职（status == 3），自动解除其担任的部门主负责人及副主管职务
    if member.employment_status == 3:
        managed_depts = db.scalars(select(OrgDept).where(OrgDept.leader_uid == uid)).all()
        for d in managed_depts:
            d.leader_uid = ""
        leader_links = db.scalars(
            select(OrgMemberDept).where(OrgMemberDept.uid == uid, OrgMemberDept.is_leader == 1)
        ).all()
        for lk in leader_links:
            lk.is_leader = 0

    db.commit()
    return get_member_detail_dict(db, member)


@router.post("/sync-im-users")
def sync_im_users(
    request: Request,
    _user: CurrentUser = Depends(require_perm("org:member:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    synced = sync_users_from_tsdd_mysql(db, bot_uid=settings.approval_bot_uid)
    return {"synced_count": synced}


@router.get("/posts")
def list_posts(
    _user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    posts = db.scalars(select(OrgPost).order_by(OrgPost.sort_order.asc(), OrgPost.id.asc())).all()
    return {
        "items": [
            {"id": p.id, "code": p.code, "name": p.name, "sort_order": p.sort_order, "status": p.status}
            for p in posts
        ]
    }


@router.post("/posts")
def create_post(
    body: PostPayload,
    _user: CurrentUser = Depends(require_perm("org:post:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    code = body.code.strip()
    if not code or not body.name.strip():
        raise HTTPException(status_code=400, detail="岗位编码与岗位名称不能为空")
    if db.scalars(select(OrgPost).where(OrgPost.code == code)).first():
        raise HTTPException(status_code=400, detail=f"岗位编码 {code} 已存在")
    p = OrgPost(code=code, name=body.name.strip(), sort_order=body.sort_order, status=body.status)
    db.add(p)
    db.commit()
    return {"id": p.id, "code": p.code, "name": p.name}


@router.put("/posts/{post_id}")
def update_post(
    post_id: int,
    body: PostPayload,
    _user: CurrentUser = Depends(require_perm("org:post:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    p = db.get(OrgPost, post_id)
    if not p:
        raise HTTPException(status_code=404, detail="岗位不存在")
    p.name = body.name.strip() or p.name
    p.sort_order = body.sort_order
    p.status = body.status
    db.commit()
    return {"id": p.id, "code": p.code, "name": p.name}
