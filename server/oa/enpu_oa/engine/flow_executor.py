"""
企业微信风格 SimpleFlow 树形审批流核心执行器
完整支持：
1. 提交前实时动态流程路径预览（preview_process_timeline）
2. 发起申请、版本快照绑定、排他条件分支、并行会审分支汇聚
3. 多人审批策略：会签(AND)、或签(OR)、依次审批(SEQ)
4. 同人去重策略：发起人即审批人自动通过、相邻节点同审批人自动通过
5. 全套企业微信审批动作：同意（支持节点级表单写回与手写签名）、驳回终结、退回（发起人重填或退回指定历史节点）、
   转交、前加签（审完回归原审批人）、后加签（审完再推进下一节点）、撤回、催办、评论
6. 全程触发 WuKongIM u_enpu_approval 实时审批通知卡片
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import OaSettings
from ..im_notifier import send_approval_notification
from ..models import (
    OrgDept,
    OrgMember,
    OrgMemberDept,
    RbacRole,
    RbacUserRole,
    WfCc,
    WfInstance,
    WfTask,
    WfTemplate,
    WfTemplateVersion,
    WfTimeline,
    dumps_json,
    loads_json,
    utc_now,
)
from .assignee_resolver import resolve_node_assignees
from .condition_eval import (
    enrich_and_validate_form_data,
    evaluate_condition_node,
    extract_summary_items,
)

STATUS_LABELS = {
    "RUNNING": "审批中",
    "RETURNED": "已退回待修改",
    "APPROVED": "已通过",
    "REJECTED": "已驳回",
    "CANCELED": "已撤回",
}


def build_eval_variables(
    db: Session,
    initiator_uid: str,
    initiator_dept_id: int,
    form_data: dict[str, Any],
) -> dict[str, Any]:
    """合并表单字段与发起人组织/角色上下文变量，供条件分支求值使用"""
    vars_dict = dict(form_data or {})
    member = db.get(OrgMember, initiator_uid)
    dept_links = db.scalars(select(OrgMemberDept).where(OrgMemberDept.uid == initiator_uid)).all()
    user_roles = db.scalars(select(RbacUserRole).where(RbacUserRole.uid == initiator_uid)).all()
    role_ids = {ur.role_id for ur in user_roles}
    roles = (
        db.scalars(select(RbacRole).where(RbacRole.id.in_(role_ids), RbacRole.status == 1)).all()
        if role_ids
        else []
    )
    vars_dict["$initiator.uid"] = initiator_uid
    vars_dict["$initiator.dept_id"] = initiator_dept_id
    vars_dict["$initiator.dept_ids"] = [lk.dept_id for lk in dept_links]
    vars_dict["$initiator.rank_level"] = member.rank_level if member else 5
    vars_dict["$initiator.role_codes"] = [r.code for r in roles]
    return vars_dict


def flatten_execution_plan(
    db: Session,
    root_node: dict[str, Any],
    variables: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    根据当前表单与发起人变量，将嵌套的 SimpleFlowNode 树求值展开为确定性的执行步骤序列（DAG 拓扑分层）：
    - 普通串行节点返回 `{"kind": "NODE", "node": node}`
    - 排他条件分支 EXCLUSIVE_BRANCH 自动命中最高优先级满足条件的子分支并递归展开，随后接父分支的 childNode
    - 并行分支 PARALLEL_BRANCH 展开为 `{"kind": "PARALLEL", "node": node, "branches": [[step, ...], ...]}`，
      所有并行子路径全部完成后汇聚继续执行父分支的 childNode
    """
    steps: list[dict[str, Any]] = []

    def _walk(node: dict[str, Any] | None) -> list[dict[str, Any]]:
        local_steps: list[dict[str, Any]] = []
        cur = node
        while cur:
            ntype = str(cur.get("type") or "").upper()
            if ntype == "START":
                local_steps.append({"kind": "START", "node": cur})

            elif ntype in ("APPROVAL", "CC"):
                local_steps.append({"kind": "NODE", "node": cur})

            elif ntype == "EXCLUSIVE_BRANCH":
                conds = sorted(
                    cur.get("conditionNodes") or [],
                    key=lambda c: (
                        1 if (c.get("props") or {}).get("isDefault") else 0,
                        int(c.get("priority") or 50),
                    ),
                )
                matched_branch = None
                for cnode in conds:
                    if evaluate_condition_node(cnode.get("props") or {}, variables):
                        matched_branch = cnode
                        break
                if matched_branch:
                    local_steps.extend(_walk(matched_branch.get("childNode")))

            elif ntype == "PARALLEL_BRANCH":
                p_branches = cur.get("parallelNodes") or cur.get("conditionNodes") or []
                compiled_branches: list[list[dict[str, Any]]] = []
                for pb in p_branches:
                    pb_type = str(pb.get("type") or "").upper()
                    b_steps = (
                        _walk(pb)
                        if pb_type in ("APPROVAL", "CC", "EXCLUSIVE_BRANCH", "PARALLEL_BRANCH")
                        else _walk(pb.get("childNode"))
                    )
                    if b_steps:
                        compiled_branches.append(b_steps)
                if compiled_branches:
                    local_steps.append(
                        {
                            "kind": "PARALLEL",
                            "id": str(cur.get("id") or ""),
                            "name": str(cur.get("name") or "并行会审"),
                            "branches": compiled_branches,
                        }
                    )

            cur = cur.get("childNode")
        return local_steps

    steps = _walk(root_node)
    return steps


def find_node_by_id(root_node: dict[str, Any] | None, target_id: str) -> dict[str, Any] | None:
    if not root_node:
        return None
    if str(root_node.get("id") or "") == target_id:
        return root_node
    for c in (root_node.get("conditionNodes") or []) + (root_node.get("parallelNodes") or []):
        hit = find_node_by_id(c, target_id)
        if hit:
            return hit
    return find_node_by_id(root_node.get("childNode"), target_id)


def preview_process_timeline(
    db: Session,
    form_schema: list[dict[str, Any]],
    process_model: dict[str, Any],
    initiator_uid: str,
    initiator_dept_id: int,
    raw_form_data: dict[str, Any],
    applicant_selected: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    """供员工在填写表单时实时预览底部企业微信同款审批路径时间轴"""
    enriched_data, _ = enrich_and_validate_form_data(form_schema, raw_form_data, strict_required=False)
    variables = build_eval_variables(db, initiator_uid, initiator_dept_id, enriched_data)
    plan = flatten_execution_plan(db, process_model, variables)
    initiator = db.get(OrgMember, initiator_uid)

    preview_items: list[dict[str, Any]] = []

    def _append_from_steps(step_list: list[dict[str, Any]], parallel_group: str = "") -> None:
        for st in step_list:
            kind = st["kind"]
            if kind == "START":
                preview_items.append(
                    {
                        "node_id": str(st["node"].get("id") or "node_root"),
                        "node_type": "START",
                        "node_name": str(st["node"].get("name") or "发起申请"),
                        "multi_mode": "SINGLE",
                        "assignee_type": "INITIATOR_SELF",
                        "need_initiator_select": False,
                        "parallel_group": parallel_group,
                        "assignees": [
                            {
                                "uid": initiator_uid,
                                "name": initiator.real_name if initiator else initiator_uid,
                                "job_title": initiator.job_title if initiator else "",
                            }
                        ],
                    }
                )
            elif kind == "NODE":
                node = st["node"]
                ntype = str(node.get("type") or "APPROVAL").upper()
                props = node.get("props") or {}
                atype = str(props.get("assigneeType") or "DEPT_LEADER").upper()
                members, resolution = resolve_node_assignees(
                    db=db,
                    node=node,
                    initiator_uid=initiator_uid,
                    initiator_dept_id=initiator_dept_id,
                    form_data=enriched_data,
                    applicant_selected=applicant_selected,
                    apply_empty_fallback=(atype != "INITIATOR_SELECT"),
                )
                preview_items.append(
                    {
                        "node_id": str(node.get("id") or ""),
                        "node_type": ntype,
                        "node_name": str(node.get("name") or ("审批" if ntype == "APPROVAL" else "抄送")),
                        "multi_mode": str(props.get("multiMode") or "AND").upper(),
                        "assignee_type": atype,
                        "need_initiator_select": (
                            atype == "INITIATOR_SELECT"
                            or (ntype == "CC" and bool(props.get("allowInitiatorAdd")))
                        ),
                        "select_multiple": bool(props.get("selectMultiple", True)),
                        "resolution": resolution,
                        "parallel_group": parallel_group,
                        "assignees": [
                            {"uid": m.uid, "name": m.real_name, "job_title": m.job_title}
                            for m in members
                        ],
                    }
                )
            elif kind == "PARALLEL":
                grp_name = st.get("name") or "并行会审"
                for b_idx, branch_steps in enumerate(st["branches"]):
                    _append_from_steps(branch_steps, parallel_group=f"{grp_name} · 分支{b_idx + 1}")

    _append_from_steps(plan)
    return preview_items


def _generate_serial_no(db: Session) -> str:
    today_str = datetime.now().strftime("%Y%m%d")
    prefix = f"AP{today_str}"
    cnt = db.scalar(select(func.count(WfInstance.id)).where(WfInstance.serial_no.like(f"{prefix}%"))) or 0
    seq = cnt + 1
    while True:
        candidate = f"{prefix}{seq:04d}"
        exists = db.scalar(select(WfInstance.id).where(WfInstance.serial_no == candidate))
        if not exists:
            return candidate
        seq += 1


def _refresh_instance_active_summary(db: Session, instance: WfInstance) -> list[WfTask]:
    """同步更新审批单当前的活跃节点 ID、节点名称与当前待办审批人姓名快照"""
    pending_tasks = list(
        db.scalars(
            select(WfTask)
            .where(WfTask.instance_id == instance.id, WfTask.status == "PENDING")
            .order_by(WfTask.id.asc())
        ).all()
    )
    node_ids = list(dict.fromkeys(t.node_id for t in pending_tasks))
    node_names = list(dict.fromkeys(t.node_name for t in pending_tasks))
    assignee_names = list(dict.fromkeys(t.assignee_name for t in pending_tasks))

    instance.current_node_ids_json = dumps_json(node_ids)
    instance.current_node_names = " / ".join(node_names)[:250]
    instance.current_assignee_names = "、".join(assignee_names)[:250]
    instance.updated_at = utc_now()
    return pending_tasks


def _get_completed_node_ids(db: Session, instance_id: int) -> set[str]:
    """统计该审批单在本轮流转中已经通过的节点集合"""
    # 若发生过退回重提，只看最后一次 SUBMIT / RESUBMIT / RETURN 之后完成的节点
    last_reset_tl = db.scalars(
        select(WfTimeline)
        .where(
            WfTimeline.instance_id == instance_id,
            WfTimeline.action.in_(["SUBMIT", "RESUBMIT", "RETURN"]),
        )
        .order_by(WfTimeline.id.desc())
    ).first()
    min_time = last_reset_tl.created_at if last_reset_tl else datetime(2000, 1, 1)

    all_tasks = db.scalars(
        select(WfTask).where(WfTask.instance_id == instance_id, WfTask.created_at >= min_time)
    ).all()
    tasks_by_node: dict[str, list[WfTask]] = {}
    for t in all_tasks:
        tasks_by_node.setdefault(t.node_id, []).append(t)

    done_nodes: set[str] = set()
    for nid, tlist in tasks_by_node.items():
        # 没有处于 PENDING / WAITING / PAUSED 的任务，且至少有一条 APPROVED 或 AUTO_PASSED
        active = [t for t in tlist if t.status in ("PENDING", "WAITING", "PAUSED")]
        approved = [t for t in tlist if t.status in ("APPROVED", "AUTO_PASSED")]
        if not active and approved:
            done_nodes.add(nid)

    # CC 节点一旦创建记录即视为已完成
    ccs = db.scalars(
        select(WfCc).where(WfCc.instance_id == instance_id, WfCc.created_at >= min_time)
    ).all()
    for c in ccs:
        done_nodes.add(c.node_id)

    return done_nodes


def _get_previously_approved_uids(db: Session, instance_id: int) -> set[str]:
    last_reset_tl = db.scalars(
        select(WfTimeline)
        .where(
            WfTimeline.instance_id == instance_id,
            WfTimeline.action.in_(["SUBMIT", "RESUBMIT", "RETURN"]),
        )
        .order_by(WfTimeline.id.desc())
    ).first()
    min_time = last_reset_tl.created_at if last_reset_tl else datetime(2000, 1, 1)
    approved_tasks = db.scalars(
        select(WfTask).where(
            WfTask.instance_id == instance_id,
            WfTask.created_at >= min_time,
            WfTask.status == "APPROVED",
        )
    ).all()
    return {t.assignee_uid for t in approved_tasks}


def _activate_node(
    db: Session,
    settings: OaSettings,
    instance: WfInstance,
    node: dict[str, Any],
    tpl_settings: dict[str, Any],
    notify_uids: list[str],
    cc_notify_uids: list[str],
) -> bool:
    """
    激活单个 APPROVAL 或 CC 节点：
    - 返回 True 表示该节点已瞬间自动完成（如 CC 节点、空审批人 AUTO_PASS、同人自动去重跳过），引擎应立即继续向后推进！
    - 返回 False 表示该节点已生成真实待办 WfTask（阻塞等待人工审批）。
    """
    nid = str(node.get("id") or "")
    ntype = str(node.get("type") or "APPROVAL").upper()
    nname = str(node.get("name") or ("审批" if ntype == "APPROVAL" else "抄送"))
    props = node.get("props") or {}

    form_data = loads_json(instance.form_data_json, {})
    applicant_selected = loads_json(instance.applicant_selected_json, {})

    members, resolution = resolve_node_assignees(
        db=db,
        node=node,
        initiator_uid=instance.initiator_uid,
        initiator_dept_id=instance.initiator_dept_id,
        form_data=form_data,
        applicant_selected=applicant_selected,
        apply_empty_fallback=True,
    )

    if ntype == "CC":
        existing_ccs = {
            c.cc_uid: c
            for c in db.scalars(
                select(WfCc).where(WfCc.instance_id == instance.id, WfCc.node_id == nid)
            ).all()
        }
        added_names: list[str] = []
        now_ts = utc_now()
        for m in members:
            if m.uid in existing_ccs:
                old_cc = existing_ccs[m.uid]
                old_cc.created_at = now_ts
                old_cc.is_read = 0
                old_cc.read_at = None
            else:
                db.add(
                    WfCc(
                        instance_id=instance.id,
                        node_id=nid,
                        node_name=nname,
                        cc_uid=m.uid,
                        cc_name=m.real_name,
                        is_read=0,
                        created_at=now_ts,
                    )
                )
            added_names.append(m.real_name)
            cc_notify_uids.append(m.uid)
        # 即使没有抄送人也要写一条标记防止重复进入，若无人则写入 timeline 备查
        db.add(
            WfTimeline(
                instance_id=instance.id,
                node_id=nid,
                node_name=nname,
                action="CC",
                operator_uid="system",
                operator_name="系统自动抄送",
                target_names="、".join(added_names) if added_names else "无匹配抄送人",
                comment=f"已抄送至：{'、'.join(added_names)}" if added_names else "无匹配抄送对象，自动略过",
            )
        )
        if not members:
            # 写入一条虚拟已读记录标记该 CC 节点已执行过
            if "__system_skip__" in existing_ccs:
                existing_ccs["__system_skip__"].created_at = now_ts
            else:
                db.add(
                    WfCc(
                        instance_id=instance.id,
                        node_id=nid,
                        node_name=nname,
                        cc_uid="__system_skip__",
                        cc_name="系统略过",
                        is_read=1,
                        created_at=now_ts,
                    )
                )
        db.flush()
        return True

    # APPROVAL 节点
    if not members or resolution == "AUTO_PASS":
        auto_task = WfTask(
            instance_id=instance.id,
            node_id=nid,
            node_name=nname,
            assignee_uid="system",
            assignee_name="系统自动通过",
            task_type="APPROVE",
            multi_mode="AND",
            seq_order=1,
            status="AUTO_PASSED",
            comment="未匹配到有效审批人，按节点规则自动通过",
            handled_at=utc_now(),
        )
        db.add(auto_task)
        db.add(
            WfTimeline(
                instance_id=instance.id,
                node_id=nid,
                node_name=nname,
                action="AUTO_PASS",
                operator_uid="system",
                operator_name="系统规则",
                comment="该节点无匹配审批人，系统自动通过",
            )
        )
        db.flush()
        return True

    multi_mode = str(props.get("multiMode") or "AND").upper()
    same_as_init = str(props.get("sameAsInitiator") or ("AUTO_PASS" if tpl_settings.get("initiatorAutoPass") else "NORMAL")).upper()
    auto_dedup = bool(tpl_settings.get("autoDeduplicate", True))
    prev_approved_uids = _get_previously_approved_uids(db, instance.id) if auto_dedup else set()

    created_pending: list[WfTask] = []
    auto_passed_names: list[str] = []

    for idx, m in enumerate(members, start=1):
        should_auto_pass = False
        auto_reason = ""
        if same_as_init == "AUTO_PASS" and m.uid == instance.initiator_uid:
            should_auto_pass = True
            auto_reason = "审批人与发起人为同一人，自动通过"
        elif auto_dedup and m.uid in prev_approved_uids:
            should_auto_pass = True
            auto_reason = "该审批人已在前序节点审批同意，自动去重通过"

        if should_auto_pass:
            db.add(
                WfTask(
                    instance_id=instance.id,
                    node_id=nid,
                    node_name=nname,
                    assignee_uid=m.uid,
                    assignee_name=m.real_name,
                    task_type="APPROVE",
                    multi_mode=multi_mode,
                    seq_order=idx,
                    status="AUTO_PASSED",
                    comment=auto_reason,
                    handled_at=utc_now(),
                )
            )
            auto_passed_names.append(f"{m.real_name}({auto_reason})")
            if multi_mode == "OR":
                # 或签模式下只要有一人自动通过，整个节点立刻通过！
                created_pending.clear()
                break
        else:
            init_status = "PENDING"
            if multi_mode == "SEQ" and len(created_pending) > 0:
                init_status = "WAITING"
            t = WfTask(
                instance_id=instance.id,
                node_id=nid,
                node_name=nname,
                assignee_uid=m.uid,
                assignee_name=m.real_name,
                task_type="APPROVE",
                multi_mode=multi_mode,
                seq_order=idx,
                status=init_status,
            )
            db.add(t)
            created_pending.append(t)

    db.flush()

    for note in auto_passed_names:
        db.add(
            WfTimeline(
                instance_id=instance.id,
                node_id=nid,
                node_name=nname,
                action="AUTO_PASS",
                operator_uid="system",
                operator_name="系统自动去重",
                comment=note,
            )
        )

    if not created_pending:
        db.flush()
        return True

    for pt in created_pending:
        if pt.status == "PENDING":
            notify_uids.append(pt.assignee_uid)

    db.flush()
    return False


def advance_workflow(
    db: Session,
    settings: OaSettings,
    instance: WfInstance,
    tpl_ver: WfTemplateVersion,
    tpl_settings: dict[str, Any],
) -> None:
    """
    核心拓扑推进循环：根据当前最新 form_data 与已完成节点集合，寻找所有可激活的下一批节点（支持并行分支同时激活与汇聚），
    直到遇到需要人工审批的 PENDING 任务，或者整棵流程树全部完成将单据置为 APPROVED！
    """
    process_model = loads_json(tpl_ver.process_model_json, {})
    form_schema = loads_json(tpl_ver.form_schema_json, [])
    summary_fields = loads_json(tpl_ver.summary_fields_json, [])

    pending_notify_uids: list[str] = []
    cc_notify_uids: list[str] = []

    for _guard in range(64):
        form_data = loads_json(instance.form_data_json, {})
        variables = build_eval_variables(db, instance.initiator_uid, instance.initiator_dept_id, form_data)
        plan = flatten_execution_plan(db, process_model, variables)
        done_nodes = _get_completed_node_ids(db, instance.id)

        # 查找当前还在运行中的节点集合
        active_node_ids = set(
            db.scalars(
                select(WfTask.node_id).where(
                    WfTask.instance_id == instance.id,
                    WfTask.status.in_(["PENDING", "WAITING", "PAUSED"]),
                )
            ).all()
        )

        progressed_auto = False
        blocked = False

        def _drive_steps(step_list: list[dict[str, Any]]) -> tuple[bool, bool]:
            """返回 (is_blocked_in_this_chain, any_auto_completed_in_this_pass)"""
            for st in step_list:
                kind = st["kind"]
                if kind == "START":
                    continue
                if kind == "NODE":
                    node = st["node"]
                    nid = str(node.get("id") or "")
                    if nid in done_nodes:
                        continue
                    if nid in active_node_ids:
                        return True, False
                    auto_done = _activate_node(
                        db=db,
                        settings=settings,
                        instance=instance,
                        node=node,
                        tpl_settings=tpl_settings,
                        notify_uids=pending_notify_uids,
                        cc_notify_uids=cc_notify_uids,
                    )
                    if auto_done:
                        done_nodes.add(nid)
                        return False, True
                    else:
                        active_node_ids.add(nid)
                        return True, False

                elif kind == "PARALLEL":
                    any_branch_blocked = False
                    any_branch_auto = False
                    for branch_steps in st["branches"]:
                        b_blocked, b_auto = _drive_steps(branch_steps)
                        if b_blocked:
                            any_branch_blocked = True
                        if b_auto:
                            any_branch_auto = True
                    if any_branch_auto:
                        return any_branch_blocked, True
                    if any_branch_blocked:
                        return True, False
            return False, False

        blocked, progressed_auto = _drive_steps(plan)
        if progressed_auto:
            # 有节点瞬间自动完成，继续下一轮拓扑扫描以激活后续节点
            continue

        if blocked:
            instance.status = "RUNNING"
            _refresh_instance_active_summary(db, instance)
            break
        else:
            # 所有步骤全部完成，流程正式审批通过！
            instance.status = "APPROVED"
            instance.finished_at = utc_now()
            instance.current_node_ids_json = "[]"
            instance.current_node_names = "已办结"
            instance.current_assignee_names = ""
            db.add(
                WfTimeline(
                    instance_id=instance.id,
                    node_id="END",
                    node_name="流程办结",
                    action="FINISH_APPROVED",
                    operator_uid="system",
                    operator_name="审批系统",
                    comment="全部审批节点已通过，审批单正式生效归档",
                )
            )
            break

    summary_items = extract_summary_items(form_schema, loads_json(instance.form_data_json, {}), summary_fields)
    instance.summary_items_json = dumps_json(summary_items)
    db.commit()

    # 发送实时 WuKongIM 通知卡片
    if pending_notify_uids:
        send_approval_notification(
            settings=settings,
            to_uids=pending_notify_uids,
            badge="待您审批",
            title=instance.title,
            serial_no=instance.serial_no,
            instance_id=instance.id,
            status_label=f"待审批（{instance.current_node_names}）",
            summary_items=summary_items,
        )

    if cc_notify_uids:
        send_approval_notification(
            settings=settings,
            to_uids=cc_notify_uids,
            badge="抄送给您",
            title=instance.title,
            serial_no=instance.serial_no,
            instance_id=instance.id,
            status_label=STATUS_LABELS.get(instance.status, instance.status),
            summary_items=summary_items,
        )

    if instance.status == "APPROVED":
        send_approval_notification(
            settings=settings,
            to_uids=[instance.initiator_uid],
            badge="已通过",
            title=instance.title,
            serial_no=instance.serial_no,
            instance_id=instance.id,
            status_label="审批已通过",
            summary_items=summary_items,
        )


def submit_new_instance(
    db: Session,
    settings: OaSettings,
    template: WfTemplate,
    initiator_uid: str,
    initiator_name: str,
    initiator_dept_id: int,
    raw_form_data: dict[str, Any],
    applicant_selected: dict[str, list[str]] | None = None,
) -> WfInstance:
    if template.status != 1:
        raise HTTPException(status_code=400, detail="该审批模板已停用，无法发起新申请")

    tpl_ver = db.scalars(
        select(WfTemplateVersion).where(
            WfTemplateVersion.template_id == template.id,
            WfTemplateVersion.version == template.latest_version,
        )
    ).first()
    if not tpl_ver:
        raise HTTPException(status_code=404, detail="未找到该审批模板的已发布版本快照")

    form_schema = loads_json(tpl_ver.form_schema_json, [])
    summary_fields = loads_json(tpl_ver.summary_fields_json, [])
    tpl_settings = loads_json(template.settings_json, {})

    enriched_data, errors = enrich_and_validate_form_data(form_schema, raw_form_data, strict_required=True)
    if errors:
        raise HTTPException(status_code=400, detail="；".join(errors))

    dept = db.get(OrgDept, initiator_dept_id) if initiator_dept_id else None
    summary_items = extract_summary_items(form_schema, enriched_data, summary_fields)

    instance = WfInstance(
        serial_no=_generate_serial_no(db),
        template_id=template.id,
        template_code=template.code,
        template_version=tpl_ver.version,
        template_name=template.name,
        template_icon=template.icon,
        template_color=template.color,
        category_id=template.category_id,
        title=f"{initiator_name}提交的「{template.name}」",
        initiator_uid=initiator_uid,
        initiator_name=initiator_name,
        initiator_dept_id=initiator_dept_id,
        initiator_dept_name=dept.name if dept else "",
        form_data_json=dumps_json(enriched_data),
        summary_items_json=dumps_json(summary_items),
        applicant_selected_json=dumps_json(applicant_selected or {}),
        status="RUNNING",
    )
    db.add(instance)
    db.flush()

    db.add(
        WfTimeline(
            instance_id=instance.id,
            node_id="START",
            node_name="发起申请",
            action="SUBMIT",
            operator_uid=initiator_uid,
            operator_name=initiator_name,
            comment="提交了审批申请",
        )
    )
    db.flush()

    advance_workflow(db, settings, instance, tpl_ver, tpl_settings)
    return instance


def _load_instance_and_version(db: Session, instance_id: int) -> tuple[WfInstance, WfTemplate, WfTemplateVersion]:
    inst = db.get(WfInstance, instance_id)
    if not inst:
        raise HTTPException(status_code=404, detail="审批单不存在")
    tpl = db.get(WfTemplate, inst.template_id)
    tpl_ver = db.scalars(
        select(WfTemplateVersion).where(
            WfTemplateVersion.template_id == inst.template_id,
            WfTemplateVersion.version == inst.template_version,
        )
    ).first()
    if not tpl or not tpl_ver:
        raise HTTPException(status_code=404, detail="审批单关联的模板版本快照缺失")
    return inst, tpl, tpl_ver


def _find_operator_pending_task(db: Session, instance_id: int, operator_uid: str, task_id: int = 0) -> WfTask:
    stmt = select(WfTask).where(WfTask.instance_id == instance_id, WfTask.status == "PENDING")
    if task_id > 0:
        stmt = stmt.where(WfTask.id == task_id)
    else:
        stmt = stmt.where(WfTask.assignee_uid == operator_uid)
    task = db.scalars(stmt.order_by(WfTask.id.asc())).first()
    if not task:
        raise HTTPException(status_code=403, detail="当前没有需要您处理的待办审批任务，或该任务已被他人处理")
    if task.assignee_uid != operator_uid:
        raise HTTPException(status_code=403, detail="您不是该审批任务的当前处理人")
    return task


def approve_instance_task(
    db: Session,
    settings: OaSettings,
    instance_id: int,
    operator_uid: str,
    operator_name: str,
    comment: str = "",
    signature_data: str = "",
    attachments: list[dict[str, Any]] | None = None,
    editable_form_patch: dict[str, Any] | None = None,
    task_id: int = 0,
) -> WfInstance:
    inst, tpl, tpl_ver = _load_instance_and_version(db, instance_id)
    if inst.status != "RUNNING":
        raise HTTPException(status_code=400, detail=f"审批单当前状态为「{STATUS_LABELS.get(inst.status, inst.status)}」，无法执行同意操作")

    task = _find_operator_pending_task(db, instance_id, operator_uid, task_id)
    tpl_settings = loads_json(tpl.settings_json, {})

    if tpl_settings.get("requireSignature") and not signature_data.strip():
        raise HTTPException(status_code=400, detail="该审批流程要求审批人完成手写电子签名后方可通过")

    # 如果当前节点允许审批人填写/修订部分表单字段（如财务核定报销金额），按节点 formPerms 安全合并写回
    if editable_form_patch:
        process_model = loads_json(tpl_ver.process_model_json, {})
        form_schema = loads_json(tpl_ver.form_schema_json, [])
        cur_node = find_node_by_id(process_model, task.node_id) or {}
        form_perms = (cur_node.get("props") or {}).get("formPerms") or {}
        cur_data = loads_json(inst.form_data_json, {})
        changed = False
        for fkey, fval in editable_form_patch.items():
            if form_perms.get(fkey) == "WRITE":
                cur_data[fkey] = fval
                changed = True
        if changed:
            enriched, _ = enrich_and_validate_form_data(form_schema, cur_data, strict_required=False)
            inst.form_data_json = dumps_json(enriched)

    task.status = "APPROVED"
    task.comment = comment.strip() or "同意"
    task.signature_data = signature_data
    task.attachments_json = dumps_json(attachments or [])
    task.handled_at = utc_now()

    db.add(
        WfTimeline(
            instance_id=inst.id,
            node_id=task.node_id,
            node_name=task.node_name,
            action="APPROVE",
            operator_uid=operator_uid,
            operator_name=operator_name,
            comment=task.comment,
            signature_data=signature_data,
            attachments_json=task.attachments_json,
        )
    )
    db.flush()

    # 1. 处理「前加签」任务审完回归原审批人的闭环
    if task.return_to_task_id > 0:
        sibling_before = db.scalars(
            select(WfTask).where(
                WfTask.instance_id == inst.id,
                WfTask.return_to_task_id == task.return_to_task_id,
                WfTask.status.in_(["PENDING", "WAITING"]),
            )
        ).all()
        if not sibling_before:
            orig_task = db.get(WfTask, task.return_to_task_id)
            if orig_task and orig_task.status == "PAUSED":
                orig_task.status = "PENDING"
                _refresh_instance_active_summary(db, inst)
                db.commit()
                send_approval_notification(
                    settings=settings,
                    to_uids=[orig_task.assignee_uid],
                    badge="加签已完成",
                    title=inst.title,
                    serial_no=inst.serial_no,
                    instance_id=inst.id,
                    status_label=f"前加签人已审毕，请继续审批（{orig_task.node_name}）",
                    summary_items=loads_json(inst.summary_items_json, []),
                )
                return inst

    # 2. 处理同节点多人模式（OR / SEQ / AND）
    node_tasks = list(
        db.scalars(
            select(WfTask)
            .where(WfTask.instance_id == inst.id, WfTask.node_id == task.node_id)
            .order_by(WfTask.seq_order.asc(), WfTask.id.asc())
        ).all()
    )

    if task.multi_mode == "OR":
        # 或签：一人通过，同节点其余待处理任务立即标记为 CANCELED
        for nt in node_tasks:
            if nt.id != task.id and nt.status in ("PENDING", "WAITING"):
                nt.status = "CANCELED"
                nt.comment = f"同节点「{operator_name}」已完成或签通过"
                nt.handled_at = utc_now()
        db.flush()

    elif task.multi_mode == "SEQ":
        # 依次审批：唤醒同节点下一个处于 WAITING 的任务
        next_waiting = next((nt for nt in node_tasks if nt.status == "WAITING"), None)
        if next_waiting:
            next_waiting.status = "PENDING"
            _refresh_instance_active_summary(db, inst)
            db.commit()
            send_approval_notification(
                settings=settings,
                to_uids=[next_waiting.assignee_uid],
                badge="待您审批",
                title=inst.title,
                serial_no=inst.serial_no,
                instance_id=inst.id,
                status_label=f"轮到您依次审批（{next_waiting.node_name}）",
                summary_items=loads_json(inst.summary_items_json, []),
            )
            return inst

    # 会签(AND)或后加签：若本节点仍有未完成的 PENDING/WAITING/PAUSED 任务，继续等待其他人
    still_open = [nt for nt in node_tasks if nt.status in ("PENDING", "WAITING", "PAUSED")]
    if still_open:
        _refresh_instance_active_summary(db, inst)
        db.commit()
        return inst

    # 本节点全部完成，驱动流程进入下一节点（或并行汇聚/办结）
    advance_workflow(db, settings, inst, tpl_ver, tpl_settings)
    return inst


def reject_instance_task(
    db: Session,
    settings: OaSettings,
    instance_id: int,
    operator_uid: str,
    operator_name: str,
    comment: str = "",
    attachments: list[dict[str, Any]] | None = None,
    task_id: int = 0,
) -> WfInstance:
    inst, _, _ = _load_instance_and_version(db, instance_id)
    if inst.status != "RUNNING":
        raise HTTPException(status_code=400, detail="当前审批单不在审批中，无法驳回")

    task = _find_operator_pending_task(db, instance_id, operator_uid, task_id)
    reason = comment.strip() or "不同意，予以驳回"

    task.status = "REJECTED"
    task.comment = reason
    task.attachments_json = dumps_json(attachments or [])
    task.handled_at = utc_now()

    # 关闭该单所有其余未决任务
    other_tasks = db.scalars(
        select(WfTask).where(
            WfTask.instance_id == inst.id,
            WfTask.status.in_(["PENDING", "WAITING", "PAUSED"]),
        )
    ).all()
    for ot in other_tasks:
        if ot.id != task.id:
            ot.status = "CANCELED"
            ot.handled_at = utc_now()

    inst.status = "REJECTED"
    inst.finished_at = utc_now()
    inst.current_node_ids_json = "[]"
    inst.current_node_names = f"在「{task.node_name}」被驳回"
    inst.current_assignee_names = ""

    db.add(
        WfTimeline(
            instance_id=inst.id,
            node_id=task.node_id,
            node_name=task.node_name,
            action="REJECT",
            operator_uid=operator_uid,
            operator_name=operator_name,
            comment=reason,
            attachments_json=task.attachments_json,
        )
    )
    db.commit()

    send_approval_notification(
        settings=settings,
        to_uids=[inst.initiator_uid],
        badge="已驳回",
        title=inst.title,
        serial_no=inst.serial_no,
        instance_id=inst.id,
        status_label=f"已被 {operator_name} 驳回",
        summary_items=loads_json(inst.summary_items_json, []),
        extra_note=reason,
    )
    return inst


def return_instance_task(
    db: Session,
    settings: OaSettings,
    instance_id: int,
    operator_uid: str,
    operator_name: str,
    target_node_id: str = "START",
    comment: str = "",
    task_id: int = 0,
) -> WfInstance:
    """
    退回修改：
    - target_node_id == "START"（默认）：退回给发起人修改表单后重新提交（状态置为 RETURNED）
    - target_node_id == 某历史审批节点 ID：退回到该历史节点重新开始向后流转
    """
    inst, tpl, tpl_ver = _load_instance_and_version(db, instance_id)
    if inst.status != "RUNNING":
        raise HTTPException(status_code=400, detail="当前审批单不在审批中，无法执行退回")

    task = _find_operator_pending_task(db, instance_id, operator_uid, task_id)
    reason = comment.strip() or "请补充修改后重新提交"

    task.status = "RETURNED"
    task.comment = reason
    task.handled_at = utc_now()

    open_tasks = db.scalars(
        select(WfTask).where(
            WfTask.instance_id == inst.id,
            WfTask.status.in_(["PENDING", "WAITING", "PAUSED"]),
        )
    ).all()
    for ot in open_tasks:
        if ot.id != task.id:
            ot.status = "CANCELED"
            ot.handled_at = utc_now()

    target = (target_node_id or "START").strip()
    if target == "START" or target == "node_root":
        inst.status = "RETURNED"
        inst.current_node_ids_json = '["START"]'
        inst.current_node_names = "退回发起人修改"
        inst.current_assignee_names = inst.initiator_name
        db.add(
            WfTimeline(
                instance_id=inst.id,
                node_id=task.node_id,
                node_name=task.node_name,
                action="RETURN",
                operator_uid=operator_uid,
                operator_name=operator_name,
                target_names=inst.initiator_name,
                comment=f"退回给发起人：{reason}",
            )
        )
        db.commit()
        send_approval_notification(
            settings=settings,
            to_uids=[inst.initiator_uid],
            badge="退回修改",
            title=inst.title,
            serial_no=inst.serial_no,
            instance_id=inst.id,
            status_label=f"被 {operator_name} 退回补充修改",
            summary_items=loads_json(inst.summary_items_json, []),
            extra_note=reason,
        )
        return inst

    # 退回到指定的历史审批节点
    process_model = loads_json(tpl_ver.process_model_json, {})
    target_node = find_node_by_id(process_model, target)
    if not target_node or str(target_node.get("type") or "").upper() != "APPROVAL":
        raise HTTPException(status_code=400, detail="指定的退回目标节点不存在或不是有效的审批节点")

    # 通过写入 RETURN 时间轴切分新一轮流转，但保留 target_node 之前已通过的节点快照：
    # 简便且严谨做法：直接激活 target_node，并把 plan 中排在 target_node 之前的节点写入 AUTO_PASSED 占位
    db.add(
        WfTimeline(
            instance_id=inst.id,
            node_id=task.node_id,
            node_name=task.node_name,
            action="RETURN",
            operator_uid=operator_uid,
            operator_name=operator_name,
            target_names=str(target_node.get("name") or target),
            comment=f"退回至节点「{target_node.get('name') or target}」：{reason}",
        )
    )
    db.flush()

    form_data = loads_json(inst.form_data_json, {})
    variables = build_eval_variables(db, inst.initiator_uid, inst.initiator_dept_id, form_data)
    plan = flatten_execution_plan(db, process_model, variables)

    def _mark_nodes_before_target(step_list: list[dict[str, Any]]) -> bool:
        """递归遍历步骤列表，遇到 target 返回 True 终止，此前遇到的节点写入 AUTO_PASSED 保留"""
        for st in step_list:
            if st["kind"] == "NODE":
                nid = str(st["node"].get("id") or "")
                if nid == target:
                    return True
                db.add(
                    WfTask(
                        instance_id=inst.id,
                        node_id=nid,
                        node_name=str(st["node"].get("name") or nid),
                        assignee_uid="system",
                        assignee_name="历史已审保留",
                        status="AUTO_PASSED",
                        comment="退回至后续节点，保留前序已审状态",
                        handled_at=utc_now(),
                    )
                )
            elif st["kind"] == "PARALLEL":
                for branch_steps in st["branches"]:
                    if _mark_nodes_before_target(branch_steps):
                        return True
        return False

    _mark_nodes_before_target(plan)
    db.flush()
    advance_workflow(db, settings, inst, tpl_ver, loads_json(tpl.settings_json, {}))
    return inst


def resubmit_returned_instance(
    db: Session,
    settings: OaSettings,
    instance_id: int,
    operator_uid: str,
    raw_form_data: dict[str, Any],
    applicant_selected: dict[str, list[str]] | None = None,
    comment: str = "",
) -> WfInstance:
    inst, tpl, tpl_ver = _load_instance_and_version(db, instance_id)
    if inst.initiator_uid != operator_uid:
        raise HTTPException(status_code=403, detail="只有原发起人可以修改并重新提交该审批单")
    if inst.status != "RETURNED":
        raise HTTPException(status_code=400, detail="只有处于「已退回待修改」状态的审批单才能重新提交")

    form_schema = loads_json(tpl_ver.form_schema_json, [])
    summary_fields = loads_json(tpl_ver.summary_fields_json, [])
    enriched_data, errors = enrich_and_validate_form_data(form_schema, raw_form_data, strict_required=True)
    if errors:
        raise HTTPException(status_code=400, detail="；".join(errors))

    inst.form_data_json = dumps_json(enriched_data)
    inst.summary_items_json = dumps_json(extract_summary_items(form_schema, enriched_data, summary_fields))
    if applicant_selected is not None:
        inst.applicant_selected_json = dumps_json(applicant_selected)
    inst.status = "RUNNING"

    db.add(
        WfTimeline(
            instance_id=inst.id,
            node_id="START",
            node_name="修改重提",
            action="RESUBMIT",
            operator_uid=operator_uid,
            operator_name=inst.initiator_name,
            comment=comment.strip() or "修改了申请内容并重新提交",
        )
    )
    db.flush()

    advance_workflow(db, settings, inst, tpl_ver, loads_json(tpl.settings_json, {}))
    return inst


def transfer_instance_task(
    db: Session,
    settings: OaSettings,
    instance_id: int,
    operator_uid: str,
    operator_name: str,
    target_uid: str,
    comment: str = "",
    is_admin_intervene: bool = False,
    task_id: int = 0,
) -> WfInstance:
    inst, _, _ = _load_instance_and_version(db, instance_id)
    if inst.status != "RUNNING":
        raise HTTPException(status_code=400, detail="当前审批单不在审批中，无法转交")

    target_member = db.get(OrgMember, target_uid)
    if not target_member or target_member.employment_status == 3:
        raise HTTPException(status_code=400, detail="转交目标成员不存在或已离职")

    if is_admin_intervene and task_id > 0:
        task = db.get(WfTask, task_id)
        if not task or task.instance_id != instance_id or task.status != "PENDING":
            raise HTTPException(status_code=400, detail="指定的待干预任务不存在或已处理")
    else:
        task = _find_operator_pending_task(db, instance_id, operator_uid, task_id)

    if task.assignee_uid == target_uid:
        raise HTTPException(status_code=400, detail="不能转交给当前同一处理人")

    task.status = "TRANSFERRED"
    task.comment = comment.strip() or f"已转交给 {target_member.real_name}"
    task.handled_at = utc_now()

    new_task = WfTask(
        instance_id=inst.id,
        node_id=task.node_id,
        node_name=task.node_name,
        assignee_uid=target_member.uid,
        assignee_name=target_member.real_name,
        task_type="TRANSFER",
        multi_mode=task.multi_mode,
        seq_order=task.seq_order,
        parent_task_id=task.id,
        return_to_task_id=task.return_to_task_id,
        status="PENDING",
    )
    db.add(new_task)
    db.flush()

    _refresh_instance_active_summary(db, inst)
    db.add(
        WfTimeline(
            instance_id=inst.id,
            node_id=task.node_id,
            node_name=task.node_name,
            action="TRANSFER",
            operator_uid=operator_uid,
            operator_name=operator_name,
            target_names=target_member.real_name,
            comment=f"{'管理员干预' if is_admin_intervene else ''}转交给 {target_member.real_name}：{comment.strip() or '请协助审批'}",
        )
    )
    db.commit()

    send_approval_notification(
        settings=settings,
        to_uids=[target_member.uid],
        badge="转交待审",
        title=inst.title,
        serial_no=inst.serial_no,
        instance_id=inst.id,
        status_label=f"{operator_name} 转交给您审批（{task.node_name}）",
        summary_items=loads_json(inst.summary_items_json, []),
        extra_note=comment.strip(),
    )
    return inst


def add_sign_instance_task(
    db: Session,
    settings: OaSettings,
    instance_id: int,
    operator_uid: str,
    operator_name: str,
    add_uids: list[str],
    position: str = "BEFORE",  # BEFORE (前加签) | AFTER (后加签)
    multi_mode: str = "AND",
    comment: str = "",
    task_id: int = 0,
) -> WfInstance:
    inst, _, _ = _load_instance_and_version(db, instance_id)
    if inst.status != "RUNNING":
        raise HTTPException(status_code=400, detail="当前审批单不在审批中，无法加签")

    task = _find_operator_pending_task(db, instance_id, operator_uid, task_id)
    clean_uids = [u for u in dict.fromkeys(add_uids) if u and u != operator_uid]
    if not clean_uids:
        raise HTTPException(status_code=400, detail="请至少选择 1 位非本人的加签审批人")

    members = db.scalars(
        select(OrgMember).where(OrgMember.uid.in_(clean_uids), OrgMember.employment_status != 3)
    ).all()
    if not members:
        raise HTTPException(status_code=400, detail="所选加签成员均无效或已离职")

    pos = position.strip().upper()
    mm = multi_mode.strip().upper() if multi_mode.strip().upper() in ("AND", "OR", "SEQ") else "AND"
    target_names = "、".join(m.real_name for m in members)

    notify_targets: list[str] = []

    if pos == "BEFORE":
        # 前加签：原任务挂起为 PAUSED，加签人全部审完后自动恢复原任务为 PENDING
        task.status = "PAUSED"
        for idx, m in enumerate(members, start=1):
            st = "WAITING" if (mm == "SEQ" and idx > 1) else "PENDING"
            db.add(
                WfTask(
                    instance_id=inst.id,
                    node_id=task.node_id,
                    node_name=f"{task.node_name}(前加签)",
                    assignee_uid=m.uid,
                    assignee_name=m.real_name,
                    task_type="ADD_SIGN_BEFORE",
                    multi_mode=mm,
                    seq_order=idx,
                    parent_task_id=task.id,
                    return_to_task_id=task.id,
                    status=st,
                )
            )
            if st == "PENDING":
                notify_targets.append(m.uid)
        action_code = "ADD_SIGN_BEFORE"
        action_label = f"在自己审批前加签了 {target_names}"
    else:
        # 后加签：当前审批人本人视为已同意，动态在同节点插入后加签任务，全部完成后自动进入下一节点
        task.status = "APPROVED"
        task.comment = comment.strip() or f"同意，并后加签 {target_names}"
        task.handled_at = utc_now()
        base_seq = task.seq_order + 100
        for idx, m in enumerate(members, start=1):
            st = "WAITING" if (mm == "SEQ" and idx > 1) else "PENDING"
            db.add(
                WfTask(
                    instance_id=inst.id,
                    node_id=task.node_id,
                    node_name=f"{task.node_name}(后加签)",
                    assignee_uid=m.uid,
                    assignee_name=m.real_name,
                    task_type="ADD_SIGN_AFTER",
                    multi_mode=mm,
                    seq_order=base_seq + idx,
                    parent_task_id=task.id,
                    status=st,
                )
            )
            if st == "PENDING":
                notify_targets.append(m.uid)
        action_code = "ADD_SIGN_AFTER"
        action_label = f"审批同意并后加签了 {target_names}"

    db.flush()
    _refresh_instance_active_summary(db, inst)
    db.add(
        WfTimeline(
            instance_id=inst.id,
            node_id=task.node_id,
            node_name=task.node_name,
            action=action_code,
            operator_uid=operator_uid,
            operator_name=operator_name,
            target_names=target_names,
            comment=f"{action_label}：{comment.strip()}".rstrip("："),
        )
    )
    db.commit()

    send_approval_notification(
        settings=settings,
        to_uids=notify_targets,
        badge="加签待审",
        title=inst.title,
        serial_no=inst.serial_no,
        instance_id=inst.id,
        status_label=f"{operator_name} 邀请您加签会审",
        summary_items=loads_json(inst.summary_items_json, []),
        extra_note=comment.strip(),
    )
    return inst


def cancel_instance_by_initiator(
    db: Session,
    settings: OaSettings,
    instance_id: int,
    operator_uid: str,
    operator_name: str,
    reason: str = "",
) -> WfInstance:
    inst, tpl, _ = _load_instance_and_version(db, instance_id)
    if inst.initiator_uid != operator_uid:
        raise HTTPException(status_code=403, detail="只有申请人本人可以撤回审批单")
    if inst.status not in ("RUNNING", "RETURNED"):
        raise HTTPException(status_code=400, detail="已办结或已撤回的审批单不能撤回")

    tpl_settings = loads_json(tpl.settings_json, {})
    if not tpl_settings.get("allowWithdraw", True):
        raise HTTPException(status_code=400, detail="该审批模板不允许发起人中途撤回")

    open_tasks = db.scalars(
        select(WfTask).where(
            WfTask.instance_id == inst.id,
            WfTask.status.in_(["PENDING", "WAITING", "PAUSED"]),
        )
    ).all()
    prev_pending_uids = [t.assignee_uid for t in open_tasks if t.status == "PENDING"]
    for ot in open_tasks:
        ot.status = "CANCELED"
        ot.handled_at = utc_now()

    inst.status = "CANCELED"
    inst.finished_at = utc_now()
    inst.current_node_ids_json = "[]"
    inst.current_node_names = "申请人已撤回"
    inst.current_assignee_names = ""

    db.add(
        WfTimeline(
            instance_id=inst.id,
            node_id="START",
            node_name="撤回申请",
            action="CANCEL",
            operator_uid=operator_uid,
            operator_name=operator_name,
            comment=reason.strip() or "申请人主动撤回了该审批单",
        )
    )
    db.commit()

    if prev_pending_uids:
        send_approval_notification(
            settings=settings,
            to_uids=prev_pending_uids,
            badge="已撤回",
            title=inst.title,
            serial_no=inst.serial_no,
            instance_id=inst.id,
            status_label="申请人已撤回，无需继续审批",
            summary_items=loads_json(inst.summary_items_json, []),
        )
    return inst


def urge_running_instance(
    db: Session,
    settings: OaSettings,
    instance_id: int,
    operator_uid: str,
    operator_name: str,
    note: str = "",
) -> WfInstance:
    inst, _, _ = _load_instance_and_version(db, instance_id)
    if inst.initiator_uid != operator_uid:
        raise HTTPException(status_code=403, detail="只有申请人本人可以发起催办")
    if inst.status != "RUNNING":
        raise HTTPException(status_code=400, detail="只有审批中的单据可以催办")

    now = utc_now()
    if inst.last_urge_at and (now - inst.last_urge_at) < timedelta(minutes=5):
        raise HTTPException(status_code=429, detail="您刚刚已催办过，请 5 分钟后再试")

    pending_tasks = db.scalars(
        select(WfTask).where(WfTask.instance_id == inst.id, WfTask.status == "PENDING")
    ).all()
    target_uids = [t.assignee_uid for t in pending_tasks]
    target_names = "、".join(dict.fromkeys(t.assignee_name for t in pending_tasks))

    inst.last_urge_at = now
    db.add(
        WfTimeline(
            instance_id=inst.id,
            node_id="",
            node_name="催办提醒",
            action="URGE",
            operator_uid=operator_uid,
            operator_name=operator_name,
            target_names=target_names,
            comment=note.strip() or f"催请 {target_names} 尽快处理审批",
        )
    )
    db.commit()

    send_approval_notification(
        settings=settings,
        to_uids=target_uids,
        badge="紧急催办",
        title=inst.title,
        serial_no=inst.serial_no,
        instance_id=inst.id,
        status_label=f"{operator_name} 正在催办，请尽快审批",
        summary_items=loads_json(inst.summary_items_json, []),
        extra_note=note.strip() or "申请人加急催办",
    )
    return inst


def add_instance_comment(
    db: Session,
    settings: OaSettings,
    instance_id: int,
    operator_uid: str,
    operator_name: str,
    comment: str,
    attachments: list[dict[str, Any]] | None = None,
) -> WfTimeline:
    inst, _, _ = _load_instance_and_version(db, instance_id)
    text_val = comment.strip()
    if not text_val and not attachments:
        raise HTTPException(status_code=400, detail="评论内容与附件不能同时为空")

    tl = WfTimeline(
        instance_id=inst.id,
        node_id="",
        node_name="评论备注",
        action="COMMENT",
        operator_uid=operator_uid,
        operator_name=operator_name,
        comment=text_val,
        attachments_json=dumps_json(attachments or []),
    )
    db.add(tl)
    db.commit()

    # 通知发起人及当前待办审批人（排除评论者本人）
    pending_uids = list(
        db.scalars(
            select(WfTask.assignee_uid).where(WfTask.instance_id == inst.id, WfTask.status == "PENDING")
        ).all()
    )
    notify_uids = [u for u in ([inst.initiator_uid] + pending_uids) if u != operator_uid]
    if notify_uids:
        send_approval_notification(
            settings=settings,
            to_uids=notify_uids,
            badge="新评论",
            title=inst.title,
            serial_no=inst.serial_no,
            instance_id=inst.id,
            status_label=f"{operator_name} 发表了审批评论",
            summary_items=loads_json(inst.summary_items_json, []),
            extra_note=text_val[:80],
        )
    return tl
