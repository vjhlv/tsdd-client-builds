"""
审批模板管理、自定义表单/树形流程设计器发布、实时流程预览、
全生命周期审批操作（发起/同意/驳回/退回/重提/转交/前后加签/撤回/催办/评论）、
5 级 DataScope 台账过滤导出与附件上传路由
"""

from __future__ import annotations

import csv
import io
import json
import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from ..auth import CurrentUser, get_current_user, require_perm
from ..config import OaSettings, build_settings
from ..db import get_db
from ..dingtalk_importer import (
    build_dingtalk_import_preview,
    commit_dingtalk_templates,
    extract_raw_dingtalk_templates,
    fetch_dingtalk_templates_via_openapi,
)
from ..engine.condition_eval import enrich_and_validate_form_data
from ..engine.flow_executor import (
    STATUS_LABELS,
    add_instance_comment,
    add_sign_instance_task,
    approve_instance_task,
    cancel_instance_by_initiator,
    find_node_by_id,
    preview_process_timeline,
    reject_instance_task,
    resubmit_returned_instance,
    return_instance_task,
    submit_new_instance,
    transfer_instance_task,
    urge_running_instance,
)
from ..engine.flow_validator import validate_template_definition
from ..models import (
    WfCategory,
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

router = APIRouter(tags=["workflow"])

ALLOWED_UPLOAD_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".csv",
    ".txt",
    ".zip",
}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20MB


class CategoryPayload(BaseModel):
    name: str
    code: str = ""
    icon: str = "folder"
    sort_order: int = 0


class TemplateDesignPayload(BaseModel):
    code: str = ""
    name: str
    icon: str = "file-check"
    color: str = "#4A90E2"
    category_id: int
    description: str = ""
    visible_scope: dict[str, Any] = Field(default_factory=lambda: {"type": "ALL", "values": []})
    settings: dict[str, Any] = Field(
        default_factory=lambda: {
            "allowWithdraw": True,
            "autoDeduplicate": True,
            "initiatorAutoPass": False,
            "requireSignature": False,
            "enablePrint": True,
        }
    )
    summary_fields: list[str] = Field(default_factory=list)
    form_schema: list[dict[str, Any]]
    process_model: dict[str, Any]
    publish_note: str = ""
    sort_order: int = 20


class TemplateStatusPayload(BaseModel):
    status: int


class FlowPreviewPayload(BaseModel):
    dept_id: int = 0
    form_data: dict[str, Any] = Field(default_factory=dict)
    applicant_selected: dict[str, list[str]] = Field(default_factory=dict)


class SubmitInstancePayload(BaseModel):
    template_id: int
    dept_id: int = 0
    form_data: dict[str, Any] = Field(default_factory=dict)
    applicant_selected: dict[str, list[str]] = Field(default_factory=dict)


class ApproveActionPayload(BaseModel):
    task_id: int = 0
    comment: str = ""
    signature_data: str = ""
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    form_patch: dict[str, Any] = Field(default_factory=dict)


class RejectActionPayload(BaseModel):
    task_id: int = 0
    comment: str = ""
    attachments: list[dict[str, Any]] = Field(default_factory=list)


class ReturnActionPayload(BaseModel):
    task_id: int = 0
    target_node_id: str = "START"
    comment: str = ""


class ResubmitActionPayload(BaseModel):
    form_data: dict[str, Any] = Field(default_factory=dict)
    applicant_selected: dict[str, list[str]] | None = None
    comment: str = ""


class TransferActionPayload(BaseModel):
    task_id: int = 0
    target_uid: str
    comment: str = ""
    admin_intervene: bool = False


class AddSignActionPayload(BaseModel):
    task_id: int = 0
    add_uids: list[str]
    position: str = "BEFORE"  # BEFORE | AFTER
    multi_mode: str = "AND"
    comment: str = ""


class CancelOrUrgePayload(BaseModel):
    comment: str = ""


class CommentActionPayload(BaseModel):
    comment: str = ""
    attachments: list[dict[str, Any]] = Field(default_factory=list)


def _is_template_visible_to_user(tpl: WfTemplate, user: CurrentUser) -> bool:
    if user.is_super_admin or user.has_perm("wf:template:design"):
        return True
    scope = loads_json(tpl.visible_scope_json, {"type": "ALL", "values": []})
    stype = str(scope.get("type") or "ALL").upper()
    vals = {str(v) for v in (scope.get("values") or [])}
    if stype == "ALL" or not vals:
        return True
    if stype == "USERS":
        return user.uid in vals
    if stype == "ROLES":
        return bool(user.role_codes & vals) or any(str(rid) in vals for rid in user.role_ids)
    if stype == "DEPTS":
        return any(str(did) in vals for did in user.dept_ids)
    return True


@router.get("/categories")
def list_categories(
    _user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cats = db.scalars(select(WfCategory).order_by(WfCategory.sort_order.asc(), WfCategory.id.asc())).all()
    counts = dict(
        db.execute(select(WfTemplate.category_id, func.count(WfTemplate.id)).group_by(WfTemplate.category_id)).all()
    )
    return {
        "items": [
            {
                "id": c.id,
                "code": c.code,
                "name": c.name,
                "icon": c.icon,
                "sort_order": c.sort_order,
                "template_count": int(counts.get(c.id, 0)),
            }
            for c in cats
        ]
    }


@router.post("/categories")
def create_category(
    body: CategoryPayload,
    _user: CurrentUser = Depends(require_perm("wf:template:design")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    name = body.name.strip()
    if not name or len(name) > 64:
        raise HTTPException(status_code=400, detail="审批分类名称不能为空且长度不能超过 64 字")
    if db.scalars(select(WfCategory).where(WfCategory.name == name)).first():
        raise HTTPException(status_code=400, detail="该审批分类名称已存在")

    code = body.code.strip() or f"cat_{uuid.uuid4().hex[:8]}"
    if db.scalars(select(WfCategory).where(WfCategory.code == code)).first():
        raise HTTPException(status_code=400, detail=f"审批分类编码 {code} 已存在")

    if body.sort_order > 0:
        sort_order = body.sort_order
    else:
        max_sort = db.scalar(select(func.max(WfCategory.sort_order))) or 0
        sort_order = int(max_sort) + 1

    cat = WfCategory(
        code=code,
        name=name,
        icon=body.icon.strip() or "folder",
        sort_order=sort_order,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return {
        "id": cat.id,
        "code": cat.code,
        "name": cat.name,
        "icon": cat.icon,
        "sort_order": cat.sort_order,
        "template_count": 0,
    }


@router.put("/categories/{category_id}")
def update_category(
    category_id: int,
    body: CategoryPayload,
    _user: CurrentUser = Depends(require_perm("wf:template:design")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cat = db.get(WfCategory, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="审批分类不存在")

    name = body.name.strip()
    if not name or len(name) > 64:
        raise HTTPException(status_code=400, detail="审批分类名称不能为空且长度不能超过 64 字")

    dup = db.scalars(
        select(WfCategory).where(WfCategory.name == name, WfCategory.id != category_id)
    ).first()
    if dup:
        raise HTTPException(status_code=400, detail="该审批分类名称已存在")

    cat.name = name
    if body.icon.strip():
        cat.icon = body.icon.strip()
    if body.sort_order > 0:
        cat.sort_order = body.sort_order
    db.commit()

    tpl_cnt = db.scalar(select(func.count(WfTemplate.id)).where(WfTemplate.category_id == category_id)) or 0
    return {
        "id": cat.id,
        "code": cat.code,
        "name": cat.name,
        "icon": cat.icon,
        "sort_order": cat.sort_order,
        "template_count": int(tpl_cnt),
    }


@router.delete("/categories/{category_id}")
def delete_category(
    category_id: int,
    _user: CurrentUser = Depends(require_perm("wf:template:design")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cat = db.get(WfCategory, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="审批分类不存在")

    total_cats = db.scalar(select(func.count(WfCategory.id))) or 0
    if total_cats <= 1:
        raise HTTPException(status_code=400, detail="系统至少需保留 1 个审批分类")

    tpl_cnt = db.scalar(select(func.count(WfTemplate.id)).where(WfTemplate.category_id == category_id)) or 0
    if tpl_cnt > 0:
        raise HTTPException(
            status_code=400,
            detail=f"该分类下仍有 {tpl_cnt} 个审批模板，请先将这些模板调整至其他分类后再删除",
        )

    db.delete(cat)
    db.commit()
    return {"deleted": category_id}


@router.get("/templates")
def list_templates(
    manage: bool = Query(False),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cats = db.scalars(select(WfCategory).order_by(WfCategory.sort_order.asc(), WfCategory.id.asc())).all()
    stmt = select(WfTemplate).order_by(WfTemplate.sort_order.asc(), WfTemplate.id.asc())
    if not manage:
        stmt = stmt.where(WfTemplate.status == 1)
    elif not (user.has_perm("wf:template:view") or user.has_perm("wf:template:design")):
        raise HTTPException(status_code=403, detail="无权访问审批模板管理库")

    tpls = db.scalars(stmt).all()
    cat_map = {c.id: c.name for c in cats}

    flat_items = []
    grouped: dict[int, list[dict[str, Any]]] = {c.id: [] for c in cats}
    for t in tpls:
        if not manage and not _is_template_visible_to_user(t, user):
            continue
        item = {
            "id": t.id,
            "code": t.code,
            "name": t.name,
            "icon": t.icon,
            "color": t.color,
            "category_id": t.category_id,
            "category_name": cat_map.get(t.category_id, "其他"),
            "description": t.description,
            "latest_version": t.latest_version,
            "visible_scope": loads_json(t.visible_scope_json, {"type": "ALL", "values": []}),
            "settings": loads_json(t.settings_json, {}),
            "is_builtin": t.is_builtin,
            "status": t.status,
            "sort_order": t.sort_order,
            "updated_at": t.updated_at.isoformat() if t.updated_at else "",
        }
        flat_items.append(item)
        grouped.setdefault(t.category_id, []).append(item)

    groups_out = [
        {"category_id": c.id, "category_code": c.code, "category_name": c.name, "templates": grouped.get(c.id, [])}
        for c in cats
        if manage or grouped.get(c.id)
    ]
    return {"groups": groups_out, "items": flat_items}


@router.get("/templates/{template_id}")
def get_template_detail(
    template_id: int,
    version: int = Query(0),
    _user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tpl = db.get(WfTemplate, template_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="审批模板不存在")
    ver_num = version if version > 0 else tpl.latest_version
    ver = db.scalars(
        select(WfTemplateVersion).where(
            WfTemplateVersion.template_id == tpl.id,
            WfTemplateVersion.version == ver_num,
        )
    ).first()
    if not ver:
        raise HTTPException(status_code=404, detail="未找到对应模板版本定义")

    versions = db.scalars(
        select(WfTemplateVersion)
        .where(WfTemplateVersion.template_id == tpl.id)
        .order_by(WfTemplateVersion.version.desc())
    ).all()

    return {
        "id": tpl.id,
        "code": tpl.code,
        "name": tpl.name,
        "icon": tpl.icon,
        "color": tpl.color,
        "category_id": tpl.category_id,
        "description": tpl.description,
        "latest_version": tpl.latest_version,
        "current_version": ver.version,
        "is_builtin": tpl.is_builtin,
        "status": tpl.status,
        "sort_order": tpl.sort_order,
        "visible_scope": loads_json(tpl.visible_scope_json, {"type": "ALL", "values": []}),
        "settings": loads_json(tpl.settings_json, {}),
        "summary_fields": loads_json(ver.summary_fields_json, []),
        "form_schema": loads_json(ver.form_schema_json, []),
        "process_model": loads_json(ver.process_model_json, {}),
        "versions": [
            {
                "version": v.version,
                "publish_note": v.publish_note,
                "created_by": v.created_by,
                "created_at": v.created_at.isoformat(),
            }
            for v in versions
        ],
    }


@router.post("/templates")
def create_custom_template(
    body: TemplateDesignPayload,
    user: CurrentUser = Depends(require_perm("wf:template:design")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="审批模板名称不能为空")
    if not db.get(WfCategory, body.category_id):
        raise HTTPException(status_code=400, detail="所属审批分组不存在")

    val_errors = validate_template_definition(body.form_schema, body.process_model)
    if val_errors:
        raise HTTPException(status_code=400, detail="；".join(val_errors))

    code = body.code.strip() or f"custom_{uuid.uuid4().hex[:8]}"
    if db.scalars(select(WfTemplate).where(WfTemplate.code == code)).first():
        raise HTTPException(status_code=400, detail=f"模板标识 {code} 已存在")

    tpl = WfTemplate(
        code=code,
        name=name,
        icon=body.icon.strip() or "file-check",
        color=body.color.strip() or "#4A90E2",
        category_id=body.category_id,
        description=body.description.strip(),
        latest_version=1,
        visible_scope_json=dumps_json(body.visible_scope),
        settings_json=dumps_json(body.settings),
        is_builtin=0,
        status=1,
        sort_order=body.sort_order,
        updated_by=user.real_name,
    )
    db.add(tpl)
    db.flush()

    ver = WfTemplateVersion(
        template_id=tpl.id,
        version=1,
        form_schema_json=dumps_json(body.form_schema),
        process_model_json=dumps_json(body.process_model),
        summary_fields_json=dumps_json(body.summary_fields[:3]),
        publish_note=body.publish_note.strip() or f"由 {user.real_name} 创建并发布 v1",
        created_by=user.real_name,
    )
    db.add(ver)
    db.commit()
    return {"id": tpl.id, "code": tpl.code, "version": 1}


@router.put("/templates/{template_id}")
def update_and_publish_template(
    template_id: int,
    body: TemplateDesignPayload,
    user: CurrentUser = Depends(require_perm("wf:template:design")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tpl = db.get(WfTemplate, template_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="审批模板不存在")

    val_errors = validate_template_definition(body.form_schema, body.process_model)
    if val_errors:
        raise HTTPException(status_code=400, detail="；".join(val_errors))

    next_version = tpl.latest_version + 1
    tpl.name = body.name.strip() or tpl.name
    tpl.icon = body.icon.strip() or tpl.icon
    tpl.color = body.color.strip() or tpl.color
    if db.get(WfCategory, body.category_id):
        tpl.category_id = body.category_id
    tpl.description = body.description.strip()
    tpl.visible_scope_json = dumps_json(body.visible_scope)
    tpl.settings_json = dumps_json(body.settings)
    tpl.sort_order = body.sort_order
    tpl.latest_version = next_version
    tpl.updated_by = user.real_name

    ver = WfTemplateVersion(
        template_id=tpl.id,
        version=next_version,
        form_schema_json=dumps_json(body.form_schema),
        process_model_json=dumps_json(body.process_model),
        summary_fields_json=dumps_json(body.summary_fields[:3]),
        publish_note=body.publish_note.strip() or f"由 {user.real_name} 修订并发布 v{next_version}",
        created_by=user.real_name,
    )
    db.add(ver)
    db.commit()
    return {"id": tpl.id, "code": tpl.code, "version": next_version}


@router.patch("/templates/{template_id}/status")
def toggle_template_status(
    template_id: int,
    body: TemplateStatusPayload,
    _user: CurrentUser = Depends(require_perm("wf:template:design")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tpl = db.get(WfTemplate, template_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="审批模板不存在")
    tpl.status = 1 if body.status else 0
    db.commit()
    return {"id": tpl.id, "status": tpl.status}


@router.post("/templates/{template_id}/preview")
def preview_template_flow(
    template_id: int,
    body: FlowPreviewPayload,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tpl = db.get(WfTemplate, template_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="审批模板不存在")
    ver = db.scalars(
        select(WfTemplateVersion).where(
            WfTemplateVersion.template_id == tpl.id,
            WfTemplateVersion.version == tpl.latest_version,
        )
    ).first()
    if not ver:
        raise HTTPException(status_code=404, detail="模板版本快照缺失")

    form_schema = loads_json(ver.form_schema_json, [])
    process_model = loads_json(ver.process_model_json, {})
    dept_id = body.dept_id or user.primary_dept_id
    enriched_data, _ = enrich_and_validate_form_data(form_schema, body.form_data, strict_required=False)
    timeline = preview_process_timeline(
        db=db,
        form_schema=form_schema,
        process_model=process_model,
        initiator_uid=user.uid,
        initiator_dept_id=dept_id,
        raw_form_data=enriched_data,
        applicant_selected=body.applicant_selected,
    )
    return {"enriched_form_data": enriched_data, "preview_nodes": timeline}


def _serialize_instance_brief(inst: WfInstance) -> dict[str, Any]:
    return {
        "id": inst.id,
        "serial_no": inst.serial_no,
        "template_id": inst.template_id,
        "template_code": inst.template_code,
        "template_version": inst.template_version,
        "template_name": inst.template_name,
        "template_icon": inst.template_icon,
        "template_color": inst.template_color,
        "title": inst.title,
        "initiator_uid": inst.initiator_uid,
        "initiator_name": inst.initiator_name,
        "initiator_dept_id": inst.initiator_dept_id,
        "initiator_dept_name": inst.initiator_dept_name,
        "summary_items": loads_json(inst.summary_items_json, []),
        "status": inst.status,
        "status_label": STATUS_LABELS.get(inst.status, inst.status),
        "current_node_names": inst.current_node_names,
        "current_assignee_names": inst.current_assignee_names,
        "submitted_at": inst.submitted_at.isoformat() if inst.submitted_at else "",
        "finished_at": inst.finished_at.isoformat() if inst.finished_at else "",
    }


def _apply_ledger_datascope(stmt, user: CurrentUser):
    """为审批管理台账（scope=ledger）严格注入 5 级 DataScope SQL 数据范围隔离条件"""
    if user.allow_all_data:
        return stmt
    if user.accessible_dept_ids:
        return stmt.where(
            or_(
                WfInstance.initiator_dept_id.in_(user.accessible_dept_ids),
                WfInstance.initiator_uid == user.uid,
            )
        )
    return stmt.where(WfInstance.initiator_uid == user.uid)


@router.post("/instances")
def create_approval_instance(
    body: SubmitInstancePayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    tpl = db.get(WfTemplate, body.template_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="审批模板不存在")
    if not _is_template_visible_to_user(tpl, user):
        raise HTTPException(status_code=403, detail="您不在该审批模板的可发起范围内")

    dept_id = body.dept_id if (body.dept_id and body.dept_id in user.dept_ids) else user.primary_dept_id
    inst = submit_new_instance(
        db=db,
        settings=settings,
        template=tpl,
        initiator_uid=user.uid,
        initiator_name=user.real_name,
        initiator_dept_id=dept_id,
        raw_form_data=body.form_data,
        applicant_selected=body.applicant_selected,
    )
    return _serialize_instance_brief(inst)


@router.get("/instances")
def query_instances(
    scope: str = Query("todo"),  # todo | done | initiated | cc | ledger
    status: str = Query(""),
    template_id: int = Query(0),
    keyword: str = Query(""),
    unread_only: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sc = scope.strip().lower()
    cc_read_map: dict[int, int] = {}

    if sc == "todo":
        inst_ids = list(
            db.scalars(
                select(WfTask.instance_id).where(
                    WfTask.assignee_uid == user.uid,
                    WfTask.status == "PENDING",
                )
            ).all()
        )
        if not inst_ids:
            return {"items": [], "total": 0}
        stmt = select(WfInstance).where(WfInstance.id.in_(set(inst_ids)))

    elif sc == "done":
        inst_ids = list(
            db.scalars(
                select(WfTask.instance_id).where(
                    WfTask.assignee_uid == user.uid,
                    WfTask.status.in_(["APPROVED", "REJECTED", "RETURNED", "TRANSFERRED"]),
                )
            ).all()
        )
        if not inst_ids:
            return {"items": [], "total": 0}
        stmt = select(WfInstance).where(WfInstance.id.in_(set(inst_ids)))

    elif sc == "initiated":
        stmt = select(WfInstance).where(WfInstance.initiator_uid == user.uid)

    elif sc == "cc":
        cc_stmt = select(WfCc).where(WfCc.cc_uid == user.uid)
        if unread_only:
            cc_stmt = cc_stmt.where(WfCc.is_read == 0)
        cc_rows = db.scalars(cc_stmt).all()
        if not cc_rows:
            return {"items": [], "total": 0}
        cc_read_map = {r.instance_id: r.is_read for r in cc_rows}
        stmt = select(WfInstance).where(WfInstance.id.in_(set(cc_read_map.keys())))

    elif sc == "ledger":
        if not user.has_perm("wf:instance:ledger"):
            raise HTTPException(status_code=403, detail="当前角色无审批台账查阅权限")
        stmt = _apply_ledger_datascope(select(WfInstance), user)

    else:
        raise HTTPException(status_code=400, detail=f"不支持的列表查询维度: {scope}")

    if status.strip():
        stmt = stmt.where(WfInstance.status == status.strip().upper())
    if template_id > 0:
        stmt = stmt.where(WfInstance.template_id == template_id)
    kw = keyword.strip()
    if kw:
        pat = f"%{kw}%"
        stmt = stmt.where(
            or_(
                WfInstance.serial_no.like(pat),
                WfInstance.title.like(pat),
                WfInstance.initiator_name.like(pat),
                WfInstance.initiator_dept_name.like(pat),
                WfInstance.form_data_json.like(pat),
            )
        )

    rows = db.scalars(stmt.order_by(desc(WfInstance.id)).limit(limit)).all()
    items = []
    for inst in rows:
        d = _serialize_instance_brief(inst)
        if sc == "cc":
            d["cc_is_read"] = cc_read_map.get(inst.id, 1)
        items.append(d)
    return {"items": items, "total": len(items)}


@router.get("/instances/export.csv")
def export_ledger_csv(
    status: str = Query(""),
    template_id: int = Query(0),
    user: CurrentUser = Depends(require_perm("wf:instance:export")),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    stmt = _apply_ledger_datascope(select(WfInstance), user)
    if status.strip():
        stmt = stmt.where(WfInstance.status == status.strip().upper())
    if template_id > 0:
        stmt = stmt.where(WfInstance.template_id == template_id)

    rows = db.scalars(stmt.order_by(desc(WfInstance.id)).limit(2000)).all()

    buf = io.StringIO()
    buf.write("\ufeff")  # UTF-8 BOM，保证 Excel 双击打开中文零乱码
    writer = csv.writer(buf)
    writer.writerow(["单据编号", "审批类型", "单据标题", "申请人", "所属部门", "摘要内容", "当前状态", "当前节点/处理人", "提交时间", "办结时间"])
    for inst in rows:
        summaries = " | ".join(
            f"{s.get('label')}:{s.get('value')}" for s in loads_json(inst.summary_items_json, [])
        )
        writer.writerow(
            [
                inst.serial_no,
                inst.template_name,
                inst.title,
                inst.initiator_name,
                inst.initiator_dept_name,
                summaries,
                STATUS_LABELS.get(inst.status, inst.status),
                f"{inst.current_node_names} ({inst.current_assignee_names})".strip(" ()"),
                inst.submitted_at.strftime("%Y-%m-%d %H:%M:%S") if inst.submitted_at else "",
                inst.finished_at.strftime("%Y-%m-%d %H:%M:%S") if inst.finished_at else "",
            ]
        )

    csv_bytes = buf.getvalue().encode("utf-8")
    return StreamingResponse(
        io.BytesIO(csv_bytes),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="enpu_approvals_export.csv"'},
    )


@router.get("/instances/{instance_id}")
def get_instance_detail(
    instance_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = db.get(WfInstance, instance_id)
    if not inst:
        raise HTTPException(status_code=404, detail="审批单不存在")

    tasks = list(
        db.scalars(select(WfTask).where(WfTask.instance_id == inst.id).order_by(WfTask.id.asc())).all()
    )
    ccs = list(
        db.scalars(
            select(WfCc).where(WfCc.instance_id == inst.id, WfCc.cc_uid != "__system_skip__").order_by(WfCc.id.asc())
        ).all()
    )

    # 访问权限校验：本人发起 / 本人曾作为审批人 / 本人被抄送 / 拥有台账 DataScope 权限
    is_participant = (
        inst.initiator_uid == user.uid
        or any(t.assignee_uid == user.uid for t in tasks)
        or any(c.cc_uid == user.uid for c in ccs)
    )
    if not is_participant:
        can_view_by_scope = False
        if user.has_perm("wf:instance:ledger"):
            if user.allow_all_data or inst.initiator_dept_id in user.accessible_dept_ids:
                can_view_by_scope = True
        if not can_view_by_scope:
            raise HTTPException(status_code=403, detail="您无权查看该审批单详情")

    # 若当前访问者是未读抄送人，自动标记为已读
    marked_cc = False
    for c in ccs:
        if c.cc_uid == user.uid and c.is_read == 0:
            c.is_read = 1
            c.read_at = utc_now()
            marked_cc = True
    if marked_cc:
        db.commit()

    tpl = db.get(WfTemplate, inst.template_id)
    tpl_ver = db.scalars(
        select(WfTemplateVersion).where(
            WfTemplateVersion.template_id == inst.template_id,
            WfTemplateVersion.version == inst.template_version,
        )
    ).first()

    form_schema = loads_json(tpl_ver.form_schema_json, []) if tpl_ver else []
    process_model = loads_json(tpl_ver.process_model_json, {}) if tpl_ver else {}
    tpl_settings = loads_json(tpl.settings_json, {}) if tpl else {}

    my_pending_task = next((t for t in tasks if t.assignee_uid == user.uid and t.status == "PENDING"), None)

    # 计算节点级表单字段权限（HIDDEN 字段对当前审批人隐藏，WRITE 字段允许当前审批人编辑修订）
    field_perms: dict[str, str] = {str(w.get("key")): "READ" for w in form_schema if w.get("key")}
    if inst.status == "RETURNED" and inst.initiator_uid == user.uid:
        for k in field_perms:
            field_perms[k] = "WRITE"
    elif my_pending_task:
        cur_node = find_node_by_id(process_model, my_pending_task.node_id) or {}
        node_perms = (cur_node.get("props") or {}).get("formPerms") or {}
        for k, perm in node_perms.items():
            if perm in ("READ", "WRITE", "HIDDEN"):
                field_perms[k] = perm

    visible_form_data = dict(loads_json(inst.form_data_json, {}))
    for k, perm in field_perms.items():
        if perm == "HIDDEN":
            visible_form_data.pop(k, None)

    # 提取可退回的历史节点候选列表
    approved_nodes_seen: dict[str, str] = {}
    for t in tasks:
        if t.status == "APPROVED" and t.node_id and (not my_pending_task or t.node_id != my_pending_task.node_id):
            approved_nodes_seen[t.node_id] = t.node_name

    available_actions: list[str] = ["comment"]
    if my_pending_task and inst.status == "RUNNING":
        available_actions.extend(["approve", "reject", "return", "transfer", "add_sign"])
    if inst.initiator_uid == user.uid:
        if inst.status == "RUNNING":
            available_actions.append("urge")
            if tpl_settings.get("allowWithdraw", True):
                available_actions.append("cancel")
        elif inst.status == "RETURNED":
            available_actions.append("resubmit")
            if tpl_settings.get("allowWithdraw", True):
                available_actions.append("cancel")
    if inst.status == "RUNNING" and user.has_perm("wf:instance:intervene"):
        available_actions.append("admin_intervene")

    timelines = db.scalars(
        select(WfTimeline).where(WfTimeline.instance_id == inst.id).order_by(WfTimeline.id.asc())
    ).all()

    return {
        "instance": {
            **_serialize_instance_brief(inst),
            "form_data": visible_form_data,
            "applicant_selected": loads_json(inst.applicant_selected_json, {}),
        },
        "template_settings": tpl_settings,
        "form_schema": [w for w in form_schema if field_perms.get(str(w.get("key"))) != "HIDDEN"],
        "field_perms": field_perms,
        "my_pending_task_id": my_pending_task.id if my_pending_task else 0,
        "available_actions": available_actions,
        "returnable_nodes": [{"node_id": "START", "node_name": "发起人（退回重填）"}]
        + [{"node_id": nid, "node_name": nname} for nid, nname in approved_nodes_seen.items()],
        "tasks": [
            {
                "id": t.id,
                "node_id": t.node_id,
                "node_name": t.node_name,
                "assignee_uid": t.assignee_uid,
                "assignee_name": t.assignee_name,
                "task_type": t.task_type,
                "multi_mode": t.multi_mode,
                "status": t.status,
                "comment": t.comment,
                "signature_data": t.signature_data,
                "attachments": loads_json(t.attachments_json, []),
                "created_at": t.created_at.isoformat() if t.created_at else "",
                "handled_at": t.handled_at.isoformat() if t.handled_at else "",
            }
            for t in tasks
        ],
        "ccs": [
            {
                "id": c.id,
                "node_name": c.node_name,
                "cc_uid": c.cc_uid,
                "cc_name": c.cc_name,
                "is_read": c.is_read,
                "read_at": c.read_at.isoformat() if c.read_at else "",
            }
            for c in ccs
        ],
        "timelines": [
            {
                "id": tl.id,
                "node_id": tl.node_id,
                "node_name": tl.node_name,
                "action": tl.action,
                "operator_uid": tl.operator_uid,
                "operator_name": tl.operator_name,
                "target_names": tl.target_names,
                "comment": tl.comment,
                "signature_data": tl.signature_data,
                "attachments": loads_json(tl.attachments_json, []),
                "created_at": tl.created_at.isoformat() if tl.created_at else "",
            }
            for tl in timelines
        ],
    }


@router.post("/instances/{instance_id}/approve")
def api_approve_instance(
    instance_id: int,
    body: ApproveActionPayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    inst = approve_instance_task(
        db=db,
        settings=settings,
        instance_id=instance_id,
        operator_uid=user.uid,
        operator_name=user.real_name,
        comment=body.comment,
        signature_data=body.signature_data,
        attachments=body.attachments,
        editable_form_patch=body.form_patch,
        task_id=body.task_id,
    )
    return _serialize_instance_brief(inst)


@router.post("/instances/{instance_id}/reject")
def api_reject_instance(
    instance_id: int,
    body: RejectActionPayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    inst = reject_instance_task(
        db=db,
        settings=settings,
        instance_id=instance_id,
        operator_uid=user.uid,
        operator_name=user.real_name,
        comment=body.comment,
        attachments=body.attachments,
        task_id=body.task_id,
    )
    return _serialize_instance_brief(inst)


@router.post("/instances/{instance_id}/return")
def api_return_instance(
    instance_id: int,
    body: ReturnActionPayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    inst = return_instance_task(
        db=db,
        settings=settings,
        instance_id=instance_id,
        operator_uid=user.uid,
        operator_name=user.real_name,
        target_node_id=body.target_node_id,
        comment=body.comment,
        task_id=body.task_id,
    )
    return _serialize_instance_brief(inst)


@router.post("/instances/{instance_id}/resubmit")
def api_resubmit_instance(
    instance_id: int,
    body: ResubmitActionPayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    inst = resubmit_returned_instance(
        db=db,
        settings=settings,
        instance_id=instance_id,
        operator_uid=user.uid,
        raw_form_data=body.form_data,
        applicant_selected=body.applicant_selected,
        comment=body.comment,
    )
    return _serialize_instance_brief(inst)


@router.post("/instances/{instance_id}/transfer")
def api_transfer_instance(
    instance_id: int,
    body: TransferActionPayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.admin_intervene and not user.has_perm("wf:instance:intervene"):
        raise HTTPException(status_code=403, detail="当前角色无管理员强制转交干预权限")
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    inst = transfer_instance_task(
        db=db,
        settings=settings,
        instance_id=instance_id,
        operator_uid=user.uid,
        operator_name=user.real_name,
        target_uid=body.target_uid,
        comment=body.comment,
        is_admin_intervene=body.admin_intervene,
        task_id=body.task_id,
    )
    return _serialize_instance_brief(inst)


@router.post("/instances/{instance_id}/add-sign")
def api_add_sign_instance(
    instance_id: int,
    body: AddSignActionPayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    inst = add_sign_instance_task(
        db=db,
        settings=settings,
        instance_id=instance_id,
        operator_uid=user.uid,
        operator_name=user.real_name,
        add_uids=body.add_uids,
        position=body.position,
        multi_mode=body.multi_mode,
        comment=body.comment,
        task_id=body.task_id,
    )
    return _serialize_instance_brief(inst)


@router.post("/instances/{instance_id}/cancel")
def api_cancel_instance(
    instance_id: int,
    body: CancelOrUrgePayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    inst = cancel_instance_by_initiator(
        db=db,
        settings=settings,
        instance_id=instance_id,
        operator_uid=user.uid,
        operator_name=user.real_name,
        reason=body.comment,
    )
    return _serialize_instance_brief(inst)


@router.post("/instances/{instance_id}/urge")
def api_urge_instance(
    instance_id: int,
    body: CancelOrUrgePayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    inst = urge_running_instance(
        db=db,
        settings=settings,
        instance_id=instance_id,
        operator_uid=user.uid,
        operator_name=user.real_name,
        note=body.comment,
    )
    return _serialize_instance_brief(inst)


@router.post("/instances/{instance_id}/comment")
def api_comment_instance(
    instance_id: int,
    body: CommentActionPayload,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    tl = add_instance_comment(
        db=db,
        settings=settings,
        instance_id=instance_id,
        operator_uid=user.uid,
        operator_name=user.real_name,
        comment=body.comment,
        attachments=body.attachments,
    )
    return {"id": tl.id, "comment": tl.comment, "created_at": tl.created_at.isoformat()}


@router.post("/files/upload")
async def upload_approval_file(
    request: Request,
    file: UploadFile = File(...),
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    orig_name = Path(file.filename or "attachment.bin").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTS:
        raise HTTPException(status_code=400, detail=f"不支持的附件格式 ({ext})")

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="单个附件大小不能超过 20MB")

    safe_name = f"{uuid.uuid4().hex}{ext}"
    dst = settings.upload_dir / safe_name
    dst.write_bytes(content)

    return {
        "name": orig_name,
        "stored_name": safe_name,
        "size": len(content),
        "url": f"/v1/oa/files/{safe_name}",
    }


@router.get("/files/{stored_name}")
def download_approval_file(stored_name: str, request: Request) -> FileResponse:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    if not re.fullmatch(r"[a-f0-9]{32}\.[a-z0-9]{2,6}", stored_name):
        raise HTTPException(status_code=400, detail="非法的文件路径")
    fpath = (settings.upload_dir / stored_name).resolve()
    if not fpath.is_file() or settings.upload_dir.resolve() not in fpath.parents:
        raise HTTPException(status_code=404, detail="附件文件不存在")
    return FileResponse(fpath)


@router.get("/stats/overview")
def get_stats_overview(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    base_stmt = (
        _apply_ledger_datascope(select(WfInstance), user)
        if user.has_perm("wf:instance:ledger")
        else select(WfInstance).where(WfInstance.initiator_uid == user.uid)
    )
    instances = db.scalars(base_stmt).all()

    by_status: dict[str, int] = {"RUNNING": 0, "RETURNED": 0, "APPROVED": 0, "REJECTED": 0, "CANCELED": 0}
    by_tpl: dict[str, int] = {}
    durations_hours: list[float] = []

    for inst in instances:
        by_status[inst.status] = by_status.get(inst.status, 0) + 1
        by_tpl[inst.template_name] = by_tpl.get(inst.template_name, 0) + 1
        if inst.finished_at and inst.submitted_at and inst.status == "APPROVED":
            diff_h = max(0.0, (inst.finished_at - inst.submitted_at).total_seconds() / 3600.0)
            durations_hours.append(diff_h)

    avg_hours = round(sum(durations_hours) / len(durations_hours), 2) if durations_hours else 0.0
    top_templates = sorted(
        [{"name": k, "count": v} for k, v in by_tpl.items()],
        key=lambda x: x["count"],
        reverse=True,
    )[:8]

    return {
        "total_count": len(instances),
        "by_status": by_status,
        "avg_approve_hours": avg_hours,
        "top_templates": top_templates,
    }


# ==============================================================================
# 钉钉 OA 审批模板批量迁移导入接口（仅 wf:template:design 可操作）
# ==============================================================================

MAX_DINGTALK_IMPORT_BYTES = 50 * 1024 * 1024  # 50MB（兼容完整浏览器 HAR 包）


class DingTalkOpenApiFetchPayload(BaseModel):
    app_key: str
    app_secret: str


class DingTalkCommitPayload(BaseModel):
    items: list[dict[str, Any]]
    default_status: int = 0
    conflict_mode: str = "overwrite"  # overwrite | skip | copy
    disable_replaced_builtin: bool = True


@router.post("/dingtalk/parse")
async def parse_dingtalk_import_file(
    request: Request,
    _user: CurrentUser = Depends(require_perm("wf:template:design")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    content_type = (request.headers.get("content-type") or "").lower()
    raw_bytes = b""

    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(status_code=400, detail="请上传钉钉模板采集包（.json）或浏览器录制包（.har）")
        raw_bytes = await upload.read()
    else:
        raw_bytes = await request.body()

    if not raw_bytes:
        raise HTTPException(status_code=400, detail="文件内容为空，请重新导出后上传")
    if len(raw_bytes) > MAX_DINGTALK_IMPORT_BYTES:
        raise HTTPException(status_code=400, detail="上传文件超过 50MB 上限")

    try:
        payload = json.loads(raw_bytes.decode("utf-8-sig", errors="replace"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"不是有效的 JSON / HAR 文件：{exc}") from exc

    raw_templates = extract_raw_dingtalk_templates(payload)
    if not raw_templates:
        raise HTTPException(
            status_code=400,
            detail="未能从文件中识别到钉钉审批模板数据。请确认已在钉钉审批后台（oa.dingtalk.com）使用采集脚本导出，或在 F12 网络面板点开模板后再导出 HAR。",
        )

    return build_dingtalk_import_preview(raw_templates, db)


@router.post("/dingtalk/fetch-openapi")
def fetch_dingtalk_openapi(
    body: DingTalkOpenApiFetchPayload,
    _user: CurrentUser = Depends(require_perm("wf:template:design")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        raw_templates = fetch_dingtalk_templates_via_openapi(body.app_key, body.app_secret)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"连接钉钉开放平台失败：{exc}") from exc

    return build_dingtalk_import_preview(raw_templates, db)


@router.post("/dingtalk/commit")
def commit_dingtalk_import(
    body: DingTalkCommitPayload,
    user: CurrentUser = Depends(require_perm("wf:template:design")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not body.items:
        raise HTTPException(status_code=400, detail="请至少勾选 1 个需要导入的审批模板")
    mode = body.conflict_mode if body.conflict_mode in ("overwrite", "skip", "copy") else "overwrite"
    return commit_dingtalk_templates(
        db=db,
        items=body.items,
        operator_name=user.real_name,
        default_status=body.default_status,
        conflict_mode=mode,
        disable_replaced_builtin=body.disable_replaced_builtin,
    )
