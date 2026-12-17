"""自定义动态表单 Schema 与 SimpleFlow 树形流程模型发布前静态校验器"""

from __future__ import annotations

from typing import Any

SUPPORTED_WIDGET_TYPES = {
    "text",
    "textarea",
    "number",
    "money",
    "radio",
    "checkbox",
    "select",
    "date",
    "date_range",
    "table",
    "member",
    "dept",
    "related_instance",
    "image",
    "file",
    "notice",
    "signature",
}

SUPPORTED_NODE_TYPES = {
    "START",
    "APPROVAL",
    "CC",
    "EXCLUSIVE_BRANCH",
    "PARALLEL_BRANCH",
    "CONDITION",
    "PARALLEL_PATH",
}

SUPPORTED_ASSIGNEE_TYPES = {
    "USERS",
    "DEPT_LEADER",
    "CONTINUOUS_LEADERS",
    "ROLE",
    "POST",
    "INITIATOR_SELECT",
    "INITIATOR_SELF",
    "FORM_MEMBER",
    "FORM_DEPT_LEADER",
}


def validate_template_definition(
    form_schema: list[dict[str, Any]],
    process_model: dict[str, Any],
) -> list[str]:
    errors: list[str] = []

    if not isinstance(form_schema, list) or len(form_schema) == 0:
        errors.append("表单设计至少需要包含 1 个有效控件")
    else:
        seen_keys: set[str] = set()
        for idx, w in enumerate(form_schema):
            if not isinstance(w, dict):
                errors.append(f"第 {idx + 1} 个表单控件格式非法")
                continue
            key = str(w.get("key") or "").strip()
            wtype = str(w.get("type") or "").strip()
            label = str(w.get("label") or "").strip()
            if not key:
                errors.append(f"第 {idx + 1} 个表单控件缺少字段标识 key")
            elif key in seen_keys:
                errors.append(f"表单字段标识「{key}」重复")
            else:
                seen_keys.add(key)
            if not label and wtype != "notice":
                errors.append(f"表单字段「{key}」缺少控件标题")
            if wtype not in SUPPORTED_WIDGET_TYPES:
                errors.append(f"表单字段「{label or key}」使用了不支持的控件类型: {wtype}")

    if not isinstance(process_model, dict) or str(process_model.get("type") or "").upper() != "START":
        errors.append("流程模型根节点必须为 START（发起人节点）")
        return errors

    seen_node_ids: set[str] = set()
    has_approval_node = False

    def _walk(node: dict[str, Any] | None) -> None:
        nonlocal has_approval_node
        if not node:
            return
        nid = str(node.get("id") or "").strip()
        ntype = str(node.get("type") or "").upper()
        nname = str(node.get("name") or nid)
        props = node.get("props") or {}

        if not nid:
            errors.append(f"流程节点「{nname}」缺少唯一 ID")
        elif nid in seen_node_ids:
            errors.append(f"流程节点 ID「{nid}」重复")
        else:
            seen_node_ids.add(nid)

        if ntype not in SUPPORTED_NODE_TYPES:
            errors.append(f"流程节点「{nname}」类型不支持: {ntype}")
            return

        if ntype == "APPROVAL":
            has_approval_node = True
            atype = str(props.get("assigneeType") or "").upper()
            if atype not in SUPPORTED_ASSIGNEE_TYPES:
                errors.append(f"审批节点「{nname}」未配置有效的审批人策略")
            elif atype == "USERS" and not (props.get("userIds") or props.get("assigneeValue")):
                errors.append(f"审批节点「{nname}」选择了“指定成员”，但未选择任何具体成员")
            elif atype == "ROLE" and not (props.get("roleCodes") or props.get("roleIds")):
                errors.append(f"审批节点「{nname}」选择了“指定角色”，但未选择任何角色")
            elif atype == "POST" and not props.get("postCodes"):
                errors.append(f"审批节点「{nname}」选择了“指定岗位”，但未选择任何岗位")
            elif atype in ("FORM_MEMBER", "FORM_DEPT_LEADER") and not props.get("formField"):
                errors.append(f"审批节点「{nname}」未绑定表单内的成员/部门字段")

        elif ntype == "EXCLUSIVE_BRANCH":
            conds = node.get("conditionNodes") or []
            if len(conds) < 2:
                errors.append(f"条件分支「{nname}」至少需要 2 条分支路径")
            default_cnt = sum(1 for c in conds if (c.get("props") or {}).get("isDefault"))
            if default_cnt == 0:
                errors.append(f"条件分支「{nname}」必须包含一条“默认其他情况”兜底分支，防止流程死路")
            for idx_c, cnode in enumerate(conds):
                cprops = cnode.get("props") or {}
                cname = str(cnode.get("name") or f"条件{idx_c + 1}")
                if not cprops.get("isDefault"):
                    groups = cprops.get("groups") or []
                    rules = cprops.get("rules") or []
                    has_rule = any((g.get("rules") or []) for g in groups) or len(rules) > 0
                    if not has_rule:
                        errors.append(f"条件节点「{cname}」未配置任何判断条件")
                _walk(cnode)

        elif ntype == "PARALLEL_BRANCH":
            branches = node.get("parallelNodes") or node.get("conditionNodes") or []
            if len(branches) < 2:
                errors.append(f"并行分支「{nname}」至少需要 2 条并行子路径")
            for bnode in branches:
                _walk(bnode)

        _walk(node.get("childNode"))

    _walk(process_model)
    if not has_approval_node:
        errors.append("流程设计中至少需要包含 1 个「审批人」节点")

    return errors
