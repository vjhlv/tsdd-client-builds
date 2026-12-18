"""
组织架构（enpu_org_*）、角色权限（enpu_rbac_*）与树形审批流（enpu_wf_*）核心 ORM 模型
对标设计参考：
- ruoyi-vue-pro (yudao-module-system & yudao-module-bpm SimpleModel)
- wflow 仿企业微信/钉钉 JSON 树形审批与动态表单引擎
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

_LAST_UTC_NOW: datetime | None = None


def utc_now() -> datetime:
    global _LAST_UTC_NOW
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if _LAST_UTC_NOW is not None and now <= _LAST_UTC_NOW:
        now = _LAST_UTC_NOW + timedelta(microseconds=1)
    _LAST_UTC_NOW = now
    return now


def dumps_json(val: Any) -> str:
    return json.dumps(val, ensure_ascii=False)


def loads_json(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


# ==============================================================================
# 一、组织架构模型（无限层级部门树、一人多部门、主副负责人、岗位与职级）
# ==============================================================================


class OrgDept(Base):
    __tablename__ = "enpu_org_dept"
    __table_args__ = (
        Index("idx_enpu_org_dept_parent", "parent_id"),
        Index("idx_enpu_org_dept_code", "code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # 物化祖先路径，例如 "0" 或 "0,1,4"，加速本部门及全部子部门 DataScope 查询
    ancestors: Mapped[str] = mapped_column(String(512), default="0", nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    leader_uid: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    im_group_no: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1:正常 0:停用
    remark: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class OrgPost(Base):
    __tablename__ = "enpu_org_post"
    __table_args__ = (UniqueConstraint("code", name="uk_enpu_org_post_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class OrgMember(Base):
    __tablename__ = "enpu_org_member"
    __table_args__ = (
        Index("idx_enpu_org_member_mobile", "mobile"),
        Index("idx_enpu_org_member_emp_no", "emp_no"),
        Index("idx_enpu_org_member_status", "employment_status"),
    )

    # 与 TangSengDaoDao user.uid 一一对应
    uid: Mapped[str] = mapped_column(String(64), primary_key=True)
    emp_no: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    real_name: Mapped[str] = mapped_column(String(128), nullable=False)
    mobile: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    email: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    avatar: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    job_title: Mapped[str] = mapped_column(String(128), default="员工", nullable=False)
    # 职级数值（如 5=专员, 8=高级/组长, 10=经理M1, 12=总监M2, 15=VP, 18=总经理），用于连续多级主管截止判断
    rank_level: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    # 单独指定的直属上级（为空时自动取主部门负责人）
    direct_leader_uid: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # 1:正式在职 2:试用期 3:已离职（禁用）
    employment_status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    joined_date: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    hide_mobile: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # 高管号码隐藏保护
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class OrgMemberDept(Base):
    __tablename__ = "enpu_org_member_dept"
    __table_args__ = (
        UniqueConstraint("uid", "dept_id", name="uk_enpu_member_dept"),
        Index("idx_enpu_member_dept_dept", "dept_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    uid: Mapped[str] = mapped_column(String(64), nullable=False)
    dept_id: Mapped[int] = mapped_column(Integer, nullable=False)
    is_primary: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1:主部门 0:兼职部门
    is_leader: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # 1:该部门负责人/副主管


class OrgMemberPost(Base):
    __tablename__ = "enpu_org_member_post"
    __table_args__ = (UniqueConstraint("uid", "post_id", name="uk_enpu_member_post"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    uid: Mapped[str] = mapped_column(String(64), nullable=False)
    post_id: Mapped[int] = mapped_column(Integer, nullable=False)


# ==============================================================================
# 二、RBAC 角色、功能权限菜单与 5 级 DataScope 数据权限模型
# ==============================================================================
# data_scope 取值规范（对标 RuoYi / 芋道 DataScopeEnum）：
# 1 = 全部数据权限
# 2 = 指定自定义部门数据权限（读取 custom_dept_ids_json）
# 3 = 本部门数据权限（含主部门与兼职部门）
# 4 = 本部门及以下所有子孙部门数据权限
# 5 = 仅本人数据权限


class RbacRole(Base):
    __tablename__ = "enpu_rbac_role"
    __table_args__ = (UniqueConstraint("code", name="uk_enpu_rbac_role_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    data_scope: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    custom_dept_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    is_builtin: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    remark: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class RbacMenu(Base):
    __tablename__ = "enpu_rbac_menu"
    __table_args__ = (UniqueConstraint("perm_code", name="uk_enpu_rbac_menu_perm"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    perm_code: Mapped[str] = mapped_column(String(128), nullable=False)
    menu_type: Mapped[str] = mapped_column(String(16), default="BTN", nullable=False)  # DIR / MENU / BTN
    sort_order: Mapped[int] = mapped_column(Integer, default=10, nullable=False)


class RbacRoleMenu(Base):
    __tablename__ = "enpu_rbac_role_menu"
    __table_args__ = (UniqueConstraint("role_id", "menu_id", name="uk_enpu_role_menu"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    role_id: Mapped[int] = mapped_column(Integer, nullable=False)
    menu_id: Mapped[int] = mapped_column(Integer, nullable=False)


class RbacUserRole(Base):
    __tablename__ = "enpu_rbac_user_role"
    __table_args__ = (
        UniqueConstraint("uid", "role_id", name="uk_enpu_user_role"),
        Index("idx_enpu_user_role_role", "role_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    uid: Mapped[str] = mapped_column(String(64), nullable=False)
    role_id: Mapped[int] = mapped_column(Integer, nullable=False)


# ==============================================================================
# 三、审批模板、版本快照与实例流转引擎模型（enpu_wf_*）
# ==============================================================================


class WfCategory(Base):
    __tablename__ = "enpu_wf_category"
    __table_args__ = (UniqueConstraint("code", name="uk_enpu_wf_category_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    icon: Mapped[str] = mapped_column(String(64), default="folder", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=10, nullable=False)


class WfTemplate(Base):
    __tablename__ = "enpu_wf_template"
    __table_args__ = (
        UniqueConstraint("code", name="uk_enpu_wf_template_code"),
        Index("idx_enpu_wf_tpl_category", "category_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    icon: Mapped[str] = mapped_column(String(64), default="file-check", nullable=False)
    color: Mapped[str] = mapped_column(String(32), default="#4A90E2", nullable=False)
    category_id: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    latest_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # 发起可见范围: {"type": "ALL" | "DEPTS" | "ROLES" | "USERS", "values": [...]}
    visible_scope_json: Mapped[str] = mapped_column(Text, default='{"type":"ALL","values":[]}', nullable=False)
    # 高级设置: {"allowWithdraw": true, "autoDeduplicate": true, "initiatorAutoPass": false, "requireSignature": false}
    settings_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    is_builtin: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # 1:启用 0:停用
    sort_order: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class WfTemplateVersion(Base):
    __tablename__ = "enpu_wf_template_version"
    __table_args__ = (UniqueConstraint("template_id", "version", name="uk_enpu_wf_tpl_ver"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    template_id: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    form_schema_json: Mapped[str] = mapped_column(Text, nullable=False)
    process_model_json: Mapped[str] = mapped_column(Text, nullable=False)
    summary_fields_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    publish_note: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


class WfInstance(Base):
    __tablename__ = "enpu_wf_instance"
    __table_args__ = (
        UniqueConstraint("serial_no", name="uk_enpu_wf_inst_serial"),
        Index("idx_enpu_wf_inst_initiator", "initiator_uid"),
        Index("idx_enpu_wf_inst_dept", "initiator_dept_id"),
        Index("idx_enpu_wf_inst_status", "status"),
        Index("idx_enpu_wf_inst_tpl", "template_id"),
        Index("idx_enpu_wf_inst_dept_status_time", "initiator_dept_id", "status", "submitted_at"),
        Index("idx_enpu_wf_inst_init_status", "initiator_uid", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    serial_no: Mapped[str] = mapped_column(String(40), nullable=False)
    template_id: Mapped[int] = mapped_column(Integer, nullable=False)
    template_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    template_version: Mapped[int] = mapped_column(Integer, nullable=False)
    template_name: Mapped[str] = mapped_column(String(128), nullable=False)
    template_icon: Mapped[str] = mapped_column(String(64), default="file-check", nullable=False)
    template_color: Mapped[str] = mapped_column(String(32), default="#4A90E2", nullable=False)
    category_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    initiator_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    initiator_name: Mapped[str] = mapped_column(String(128), nullable=False)
    initiator_dept_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    initiator_dept_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    form_data_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    summary_items_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    applicant_selected_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    # RUNNING | RETURNED | APPROVED | REJECTED | CANCELED
    status: Mapped[str] = mapped_column(String(24), default="RUNNING", nullable=False)
    current_node_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    current_node_names: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    current_assignee_names: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    last_urge_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class WfTask(Base):
    __tablename__ = "enpu_wf_task"
    __table_args__ = (
        Index("idx_enpu_wf_task_inst", "instance_id"),
        Index("idx_enpu_wf_task_assignee_status", "assignee_uid", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instance_id: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    node_name: Mapped[str] = mapped_column(String(128), nullable=False)
    assignee_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    assignee_name: Mapped[str] = mapped_column(String(128), nullable=False)
    # APPROVE | ADD_SIGN_BEFORE | ADD_SIGN_AFTER | TRANSFER
    task_type: Mapped[str] = mapped_column(String(32), default="APPROVE", nullable=False)
    # AND | OR | SEQ
    multi_mode: Mapped[str] = mapped_column(String(16), default="AND", nullable=False)
    seq_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    parent_task_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    return_to_task_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # WAITING | PENDING | PAUSED | APPROVED | REJECTED | RETURNED | TRANSFERRED | CANCELED | AUTO_PASSED
    status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    signature_data: Mapped[str] = mapped_column(Text, default="", nullable=False)
    attachments_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class WfCc(Base):
    __tablename__ = "enpu_wf_cc"
    __table_args__ = (
        Index("idx_enpu_wf_cc_inst", "instance_id"),
        Index("idx_enpu_wf_cc_user", "cc_uid", "is_read"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instance_id: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    node_name: Mapped[str] = mapped_column(String(128), nullable=False)
    cc_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    cc_name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_read: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class WfTimeline(Base):
    __tablename__ = "enpu_wf_timeline"
    __table_args__ = (Index("idx_enpu_wf_timeline_inst", "instance_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instance_id: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    node_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    operator_uid: Mapped[str] = mapped_column(String(64), nullable=False)
    operator_name: Mapped[str] = mapped_column(String(128), nullable=False)
    target_names: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    attachments_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    signature_data: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)


# ==============================================================================
# 四、全平台版本号管理与客户端在线更新发行记录（enpu_sys_release）
# ==============================================================================


class SysRelease(Base):
    __tablename__ = "enpu_sys_release"
    __table_args__ = (
        UniqueConstraint("version", name="uk_enpu_sys_release_version"),
        Index("idx_enpu_sys_release_code", "version_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    version_code: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    release_date: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    hero_tagline: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    notes_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    is_force: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_current: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    published_by: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)
