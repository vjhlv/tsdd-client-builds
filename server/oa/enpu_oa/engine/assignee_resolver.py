"""
组织架构驱动的审批候选人寻址解析器（对标 ruoyi-vue-pro BpmTaskCandidateService & 企业微信 8 种选人策略）
支持策略：
1. USERS              - 指定固定成员
2. DEPT_LEADER        - 发起人第 N 级主管（第 1 级优先直属上级 direct_leader_uid 或部门 leader_uid，向上递归父部门）
3. CONTINUOUS_LEADERS - 从第 1 级主管起连续多级主管（直到达到 stopRankLevel 职级或 maxLevel 层级）
4. ROLE               - 指定 RBAC 角色（如 finance_auditor / org_admin）
5. POST               - 指定岗位（如 ceo / hrbp / legal）
6. INITIATOR_SELECT   - 发起人提交时自选的审批人/抄送人
7. INITIATOR_SELF     - 发起人自己
8. FORM_MEMBER        - 读取表单内的“成员选择器”字段值
9. FORM_DEPT_LEADER   - 读取表单内的“部门选择器”字段所选部门的负责人
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    OrgDept,
    OrgMember,
    OrgMemberDept,
    OrgMemberPost,
    OrgPost,
    RbacRole,
    RbacUserRole,
)


def _filter_active_members(db: Session, uids: list[str]) -> list[OrgMember]:
    clean_uids = [str(u).strip() for u in dict.fromkeys(uids) if str(u).strip()]
    if not clean_uids:
        return []
    members = db.scalars(
        select(OrgMember).where(OrgMember.uid.in_(clean_uids), OrgMember.employment_status != 3)
    ).all()
    m_map = {m.uid: m for m in members}
    return [m_map[u] for u in clean_uids if u in m_map]


def _resolve_dept_chain_leaders(
    db: Session,
    initiator: OrgMember,
    initiator_dept_id: int,
) -> list[str]:
    """
    沿发起人所属部门树自底向上提取每一级负责人链条（去重保序）：
    - 若发起人配置了单独的 direct_leader_uid（且非本人），作为第 1 级主管；
    - 随后从 initiator_dept_id 沿 parent_id 逐级向上提取各部门 leader_uid（若该部门负责人恰好是发起人本人，
      说明发起人本身就是本部门主管，自动跳过本人继续向上找上级部门主管！这正是企业微信的核心寻址规则）。
    """
    chain: list[str] = []

    if initiator.direct_leader_uid and initiator.direct_leader_uid != initiator.uid:
        chain.append(initiator.direct_leader_uid)

    cur_dept_id = initiator_dept_id
    visited_depts: set[int] = set()
    while cur_dept_id and cur_dept_id > 0 and cur_dept_id not in visited_depts:
        visited_depts.add(cur_dept_id)
        dept = db.get(OrgDept, cur_dept_id)
        if not dept:
            break
        if dept.leader_uid and dept.leader_uid != initiator.uid and dept.leader_uid not in chain:
            chain.append(dept.leader_uid)
        cur_dept_id = dept.parent_id

    return chain


def resolve_node_assignees(
    db: Session,
    node: dict[str, Any],
    initiator_uid: str,
    initiator_dept_id: int,
    form_data: dict[str, Any],
    applicant_selected: dict[str, list[str]] | None = None,
    apply_empty_fallback: bool = True,
) -> tuple[list[OrgMember], str]:
    """
    返回 (解析出的在职成员列表, 解析说明/兜底标记: "NORMAL" | "AUTO_PASS" | "FALLBACK_ADMIN" | "FALLBACK_USERS" | "EMPTY")
    """
    node_id = str(node.get("id") or "")
    node_type = str(node.get("type") or "APPROVAL").upper()
    props = node.get("props") or {}
    strategy = str(props.get("assigneeType") or "DEPT_LEADER").upper()

    initiator = db.get(OrgMember, initiator_uid)
    if not initiator:
        return [], "EMPTY"

    if not initiator_dept_id:
        link = db.scalars(
            select(OrgMemberDept)
            .where(OrgMemberDept.uid == initiator_uid)
            .order_by(OrgMemberDept.is_primary.desc(), OrgMemberDept.id.asc())
        ).first()
        initiator_dept_id = link.dept_id if link else 0

    candidate_uids: list[str] = []

    if strategy == "USERS":
        candidate_uids = [str(x) for x in (props.get("userIds") or props.get("assigneeValue") or [])]

    elif strategy == "DEPT_LEADER":
        level = max(1, int(props.get("leaderLevel") or 1))
        leaders = _resolve_dept_chain_leaders(db, initiator, initiator_dept_id)
        if len(leaders) >= level:
            candidate_uids = [leaders[level - 1]]
        elif leaders and props.get("fallbackTopLeader", True):
            # 若公司层级不足第 N 级（如小团队只有一级总经理），默认取最高级负责人而非直接轮空
            if level > 1:
                candidate_uids = [leaders[-1]]

    elif strategy == "CONTINUOUS_LEADERS":
        max_level = max(1, int(props.get("maxLevel") or 5))
        stop_rank = int(props.get("stopRankLevel") or 0)
        leaders = _resolve_dept_chain_leaders(db, initiator, initiator_dept_id)
        for idx, l_uid in enumerate(leaders):
            if idx >= max_level:
                break
            m = db.get(OrgMember, l_uid)
            if not m or m.employment_status == 3:
                continue
            candidate_uids.append(l_uid)
            if stop_rank > 0 and m.rank_level >= stop_rank:
                break

    elif strategy == "ROLE":
        role_codes = [str(x) for x in (props.get("roleCodes") or []) if str(x)]
        role_ids = [int(x) for x in (props.get("roleIds") or []) if str(x).isdigit()]
        stmt = select(RbacRole).where(RbacRole.status == 1)
        roles: list[RbacRole] = []
        if role_codes:
            roles.extend(db.scalars(stmt.where(RbacRole.code.in_(role_codes))).all())
        if role_ids:
            roles.extend(db.scalars(stmt.where(RbacRole.id.in_(role_ids))).all())
        r_ids = {r.id for r in roles}
        if r_ids:
            ur_rows = db.scalars(select(RbacUserRole).where(RbacUserRole.role_id.in_(r_ids))).all()
            candidate_uids = [r.uid for r in ur_rows]

    elif strategy == "POST":
        post_codes = [str(x) for x in (props.get("postCodes") or []) if str(x)]
        if post_codes:
            posts = db.scalars(select(OrgPost).where(OrgPost.code.in_(post_codes), OrgPost.status == 1)).all()
            p_ids = {p.id for p in posts}
            if p_ids:
                mp_rows = db.scalars(select(OrgMemberPost).where(OrgMemberPost.post_id.in_(p_ids))).all()
                candidate_uids = [r.uid for r in mp_rows]

    elif strategy == "INITIATOR_SELECT":
        sel_map = applicant_selected or {}
        candidate_uids = [str(x) for x in (sel_map.get(node_id) or [])]

    elif strategy == "INITIATOR_SELF":
        candidate_uids = [initiator_uid]

    elif strategy == "FORM_MEMBER":
        field_key = str(props.get("formField") or "").strip()
        fval = form_data.get(field_key)
        if isinstance(fval, list):
            candidate_uids = [str(x) for x in fval]
        elif isinstance(fval, str) and fval.strip():
            candidate_uids = [x.strip() for x in fval.split(",") if x.strip()]

    elif strategy == "FORM_DEPT_LEADER":
        field_key = str(props.get("formField") or "").strip()
        fval = form_data.get(field_key)
        d_ids = fval if isinstance(fval, list) else ([fval] if fval else [])
        for raw_d in d_ids:
            if str(raw_d).isdigit():
                dept = db.get(OrgDept, int(raw_d))
                if dept and dept.leader_uid:
                    candidate_uids.append(dept.leader_uid)

    # CC 节点同时支持发起人额外自选追加抄送人
    if node_type == "CC" and props.get("allowInitiatorAdd") and applicant_selected:
        extra_cc = applicant_selected.get(node_id) or applicant_selected.get("__extra_cc__") or []
        candidate_uids.extend(str(x) for x in extra_cc)

    members = _filter_active_members(db, candidate_uids)
    if members:
        return members, "NORMAL"

    if node_type == "CC" or not apply_empty_fallback:
        return [], "EMPTY"

    # 审批人为空时的企业级兜底处理
    empty_action = str(props.get("emptyAction") or "TO_ADMIN").upper()
    if empty_action == "AUTO_PASS":
        return [], "AUTO_PASS"

    if empty_action == "TO_USERS":
        fb_users = _filter_active_members(db, [str(x) for x in (props.get("fallbackUserIds") or [])])
        if fb_users:
            return fb_users, "FALLBACK_USERS"

    # 默认兜底转交给审批流程管理员 wf_admin 或超级管理员 super_admin
    admin_roles = db.scalars(
        select(RbacRole).where(RbacRole.code.in_(["wf_admin", "super_admin"]), RbacRole.status == 1)
    ).all()
    if admin_roles:
        ar_ids = {r.id for r in admin_roles}
        admin_uids = [
            ur.uid for ur in db.scalars(select(RbacUserRole).where(RbacUserRole.role_id.in_(ar_ids))).all()
        ]
        admin_members = _filter_active_members(db, admin_uids)
        if admin_members:
            return [admin_members[0]], "FALLBACK_ADMIN"

    return [], "AUTO_PASS"
