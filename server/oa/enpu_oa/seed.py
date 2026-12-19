"""
幂等种子数据初始化模块：
1. 企业初始部门树（恩普科技 -> 总经办 / 研发中心 / 财务部 / 人事行政部 / 业务运营部）
2. 6 大标准企业岗位（Post）
3. 三级 RBAC 功能权限码（Menu）与 6 大预置角色（含 1~5 级 DataScope）
4. 4 大审批分组与 12 套企业微信高频内置审批模板（含智能表单套件与条件分支流程）
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    OrgDept,
    OrgPost,
    RbacMenu,
    RbacRole,
    RbacRoleMenu,
    SysRelease,
    WfCategory,
    WfTemplate,
    WfTemplateVersion,
    dumps_json,
)


def _make_simple_leader_flow(
    extra_role_code: str = "",
    extra_role_name: str = "",
    cc_role_code: str = "",
    cc_role_name: str = "抄送归档",
    allow_cc_add: bool = True,
) -> dict[str, Any]:
    """构造通用 [发起人 -> 直属主管 -> (可选角色二审) -> (可选抄送)] 流程树"""
    tail_node: dict[str, Any] | None = None
    if cc_role_code:
        tail_node = {
            "id": "node_cc_archive",
            "type": "CC",
            "name": cc_role_name,
            "props": {
                "assigneeType": "ROLE",
                "roleCodes": [cc_role_code],
                "allowInitiatorAdd": allow_cc_add,
            },
            "childNode": None,
        }

    second_node = tail_node
    if extra_role_code:
        second_node = {
            "id": "node_role_audit",
            "type": "APPROVAL",
            "name": extra_role_name or "职能专员审批",
            "props": {
                "assigneeType": "ROLE",
                "roleCodes": [extra_role_code],
                "multiMode": "OR",
                "emptyAction": "TO_ADMIN",
            },
            "childNode": tail_node,
        }

    return {
        "id": "node_root",
        "type": "START",
        "name": "发起人",
        "props": {"initiatorScope": {"type": "ALL"}},
        "childNode": {
            "id": "node_direct_leader",
            "type": "APPROVAL",
            "name": "直属主管审批",
            "props": {
                "assigneeType": "DEPT_LEADER",
                "leaderLevel": 1,
                "multiMode": "AND",
                "emptyAction": "TO_ADMIN",
                "sameAsInitiator": "NORMAL",
            },
            "childNode": second_node,
        },
    }


def _make_threshold_branch_flow(
    field_key: str,
    threshold: float,
    cond_label: str,
    high_node_name: str = "二级主管/总监加审",
    final_role_code: str = "",
    final_role_name: str = "",
    cc_role_code: str = "org_admin",
    cc_role_name: str = "抄送人事归档",
) -> dict[str, Any]:
    """构造带阈值条件分支的企业级流程（如请假 > 3 天 / 报销 >= 2000 元 / 采购 >= 5000 元）"""
    cc_node: dict[str, Any] | None = None
    if cc_role_code:
        cc_node = {
            "id": "node_cc_final",
            "type": "CC",
            "name": cc_role_name,
            "props": {
                "assigneeType": "ROLE",
                "roleCodes": [cc_role_code],
                "allowInitiatorAdd": True,
            },
            "childNode": None,
        }

    after_branch = cc_node
    if final_role_code:
        after_branch = {
            "id": "node_final_role",
            "type": "APPROVAL",
            "name": final_role_name or "专员复核",
            "props": {
                "assigneeType": "ROLE",
                "roleCodes": [final_role_code],
                "multiMode": "OR",
                "emptyAction": "TO_ADMIN",
            },
            "childNode": cc_node,
        }

    return {
        "id": "node_root",
        "type": "START",
        "name": "发起人",
        "props": {"initiatorScope": {"type": "ALL"}},
        "childNode": {
            "id": "node_leader_1",
            "type": "APPROVAL",
            "name": "直属主管审批",
            "props": {
                "assigneeType": "DEPT_LEADER",
                "leaderLevel": 1,
                "multiMode": "AND",
                "emptyAction": "TO_ADMIN",
            },
            "childNode": {
                "id": "node_branch_threshold",
                "type": "EXCLUSIVE_BRANCH",
                "name": "条件分流判断",
                "conditionNodes": [
                    {
                        "id": "cond_high",
                        "type": "CONDITION",
                        "name": cond_label,
                        "priority": 1,
                        "props": {
                            "isDefault": False,
                            "groupsLogic": "AND",
                            "groups": [
                                {
                                    "logic": "AND",
                                    "rules": [{"field": field_key, "op": ">=", "value": threshold}],
                                }
                            ],
                        },
                        "childNode": {
                            "id": "node_leader_2",
                            "type": "APPROVAL",
                            "name": high_node_name,
                            "props": {
                                "assigneeType": "DEPT_LEADER",
                                "leaderLevel": 2,
                                "multiMode": "OR",
                                "emptyAction": "AUTO_PASS",
                            },
                            "childNode": None,
                        },
                    },
                    {
                        "id": "cond_default",
                        "type": "CONDITION",
                        "name": "其他情况（默认）",
                        "priority": 99,
                        "props": {"isDefault": True},
                        "childNode": None,
                    },
                ],
                "childNode": after_branch,
            },
        },
    }


BUILTIN_TEMPLATES: list[dict[str, Any]] = [
    # ==================== 1. 假勤人事（5 套） ====================
    {
        "code": "leave_request",
        "name": "请假",
        "category": "attendance_hr",
        "icon": "calendar-clock",
        "color": "#4A90E2",
        "sort_order": 1,
        "description": "适用于员工事假、病假、年假、调休、婚产假等休假申请，自动核算休假时长",
        "summary_fields": ["leave_type", "date_range", "duration_days"],
        "form_schema": [
            {
                "key": "leave_type",
                "type": "select",
                "label": "请假类型",
                "required": True,
                "props": {
                    "placeholder": "请选择请假类型",
                    "options": ["年假", "事假", "病假", "调休假", "婚假", "产假", "陪产假", "丧假"],
                },
            },
            {
                "key": "date_range",
                "type": "date_range",
                "label": "起止时间",
                "required": True,
                "props": {"unit": "day", "showTime": True, "durationField": "duration_days"},
            },
            {
                "key": "duration_days",
                "type": "number",
                "label": "请假天数",
                "required": True,
                "props": {"placeholder": "根据起止时间自动计算，可微调", "step": 0.5, "min": 0.5, "isConditionField": True},
            },
            {
                "key": "reason",
                "type": "textarea",
                "label": "请假事由",
                "required": True,
                "props": {"placeholder": "请简要说明请假原因及休假期间工作交接安排"},
            },
            {
                "key": "handover_uid",
                "type": "member",
                "label": "工作代办交接人",
                "required": False,
                "props": {"multiple": False},
            },
            {
                "key": "proof_images",
                "type": "image",
                "label": "证明图片（病假条等）",
                "required": False,
                "props": {"maxCount": 6},
            },
        ],
        "process_model": _make_threshold_branch_flow(
            field_key="duration_days",
            threshold=3.5,
            cond_label="请假超过 3 天",
            high_node_name="二级部门总监加审",
            cc_role_code="org_admin",
            cc_role_name="抄送人事考勤归档",
        ),
    },
    {
        "code": "overtime_request",
        "name": "加班",
        "category": "attendance_hr",
        "icon": "clock",
        "color": "#3B82F6",
        "sort_order": 2,
        "description": "工作日延时、周末及法定节假日加班报备与调休核算",
        "summary_fields": ["ot_type", "ot_range", "ot_hours"],
        "form_schema": [
            {
                "key": "ot_type",
                "type": "radio",
                "label": "加班性质",
                "required": True,
                "props": {"options": ["工作日加班", "周末休息日加班", "法定节假日加班"]},
            },
            {
                "key": "ot_range",
                "type": "date_range",
                "label": "加班起止时间",
                "required": True,
                "props": {"unit": "hour", "showTime": True, "durationField": "ot_hours"},
            },
            {
                "key": "ot_hours",
                "type": "number",
                "label": "加班时长（小时）",
                "required": True,
                "props": {"min": 0.5, "step": 0.5, "isConditionField": True},
            },
            {
                "key": "compensate_mode",
                "type": "radio",
                "label": "核算补偿方式",
                "required": True,
                "props": {"options": ["计入调休假期", "按规定核算加班补贴"]},
            },
            {
                "key": "reason",
                "type": "textarea",
                "label": "加班工作内容",
                "required": True,
                "props": {"placeholder": "请说明具体加班任务与产出目标"},
            },
        ],
        "process_model": _make_simple_leader_flow(cc_role_code="org_admin", cc_role_name="抄送人事考勤归档"),
    },
    {
        "code": "card_reissue",
        "name": "补卡申请",
        "category": "attendance_hr",
        "icon": "badge-check",
        "color": "#0EA5E9",
        "sort_order": 3,
        "description": "忘打卡、外勤未打卡或考勤设备异常时的异常考勤补登",
        "summary_fields": ["miss_date", "shift_type", "reason_type"],
        "form_schema": [
            {
                "key": "miss_date",
                "type": "date",
                "label": "异常考勤日期",
                "required": True,
                "props": {},
            },
            {
                "key": "shift_type",
                "type": "radio",
                "label": "补卡班次",
                "required": True,
                "props": {"options": ["上班卡（09:00）", "下班卡（18:00）", "全天上下班卡"]},
            },
            {
                "key": "reason_type",
                "type": "select",
                "label": "缺卡原因分类",
                "required": True,
                "props": {"options": ["忘记打卡", "外出拜访客户", "网络/打卡设备故障", "其他特殊原因"]},
            },
            {
                "key": "detail",
                "type": "textarea",
                "label": "补充说明",
                "required": True,
                "props": {"placeholder": "请填写实际到岗/离岗时间及具体原因"},
            },
            {
                "key": "evidence",
                "type": "image",
                "label": "佐证截图",
                "required": False,
                "props": {"maxCount": 4},
            },
        ],
        "process_model": _make_simple_leader_flow(cc_role_code="org_admin", cc_role_name="抄送人事考勤归档"),
    },
    {
        "code": "field_work",
        "name": "外出公干",
        "category": "attendance_hr",
        "icon": "map-pin",
        "color": "#14B8A6",
        "sort_order": 4,
        "description": "市内拜访客户、政务办理、驻场调试等当日公出登记",
        "summary_fields": ["destination", "out_range", "out_hours"],
        "form_schema": [
            {
                "key": "destination",
                "type": "text",
                "label": "外出地点 / 拜访单位",
                "required": True,
                "props": {"placeholder": "如：上海市浦东新区XX客户现场"},
            },
            {
                "key": "out_range",
                "type": "date_range",
                "label": "外出起止时间",
                "required": True,
                "props": {"unit": "hour", "showTime": True, "durationField": "out_hours"},
            },
            {
                "key": "out_hours",
                "type": "number",
                "label": "外出时长（小时）",
                "required": True,
                "props": {"min": 0.5, "step": 0.5},
            },
            {
                "key": "reason",
                "type": "textarea",
                "label": "外出公干事由",
                "required": True,
                "props": {"placeholder": "请填写外出办理事项"},
            },
        ],
        "process_model": _make_simple_leader_flow(),
    },
    {
        "code": "business_trip",
        "name": "出差申请",
        "category": "attendance_hr",
        "icon": "plane",
        "color": "#2563EB",
        "sort_order": 5,
        "description": "跨城差旅行程报批，可作为后续差旅费用报销的关联前置单据",
        "summary_fields": ["trip_reason", "total_days", "estimated_budget"],
        "form_schema": [
            {
                "key": "trip_reason",
                "type": "textarea",
                "label": "出差事由",
                "required": True,
                "props": {"placeholder": "请说明出差目的、拜访客户或项目名称"},
            },
            {
                "key": "itinerary_list",
                "type": "table",
                "label": "行程明细",
                "required": True,
                "props": {
                    "summaryField": "total_days",
                    "columns": [
                        {"key": "transport", "label": "交通工具", "type": "select", "options": ["高铁/动车", "飞机", "公司派车", "自驾/其他"], "required": True},
                        {"key": "from_city", "label": "出发城市", "type": "text", "required": True},
                        {"key": "to_city", "label": "目的城市", "type": "text", "required": True},
                        {"key": "days", "label": "预计天数", "type": "number", "required": True, "summary": True},
                    ],
                },
            },
            {
                "key": "total_days",
                "type": "number",
                "label": "合计出差天数",
                "required": True,
                "props": {"isConditionField": True},
            },
            {
                "key": "companions",
                "type": "member",
                "label": "同行人员",
                "required": False,
                "props": {"multiple": True},
            },
            {
                "key": "estimated_budget",
                "type": "money",
                "label": "预估差旅预算（元）",
                "required": False,
                "props": {"isConditionField": True},
            },
        ],
        "process_model": _make_threshold_branch_flow(
            field_key="total_days",
            threshold=5,
            cond_label="出差 >= 5 天",
            high_node_name="二级部门总监加审",
            cc_role_code="org_admin",
            cc_role_name="抄送人事与行政备案",
        ),
    },
    # ==================== 2. 财务费用（3 套） ====================
    {
        "code": "expense_reimburse",
        "name": "费用报销",
        "category": "finance",
        "icon": "receipt",
        "color": "#F59E0B",
        "sort_order": 6,
        "description": "差旅费、招待费、办公采购及日常费用报销，支持多行明细自动合计、大写转换与电子发票上传",
        "summary_fields": ["reimburse_type", "total_amount", "payee_account"],
        "form_schema": [
            {
                "key": "reimburse_type",
                "type": "select",
                "label": "报销类别",
                "required": True,
                "props": {"options": ["差旅费报销", "业务招待费", "日常办公费", "研发及云资源费", "市内交通通讯费", "其他费用"]},
            },
            {
                "key": "related_trip",
                "type": "related_instance",
                "label": "关联前置出差/采购单",
                "required": False,
                "props": {"filterTemplateCode": "business_trip"},
            },
            {
                "key": "expense_items",
                "type": "table",
                "label": "报销费用明细",
                "required": True,
                "props": {
                    "summaryField": "total_amount",
                    "columns": [
                        {"key": "item_name", "label": "费用摘要", "type": "text", "required": True},
                        {"key": "occur_date", "label": "发生日期", "type": "date", "required": True},
                        {"key": "amount", "label": "金额(元)", "type": "money", "required": True, "summary": True},
                        {"key": "invoice_no", "label": "发票号/备注", "type": "text", "required": False},
                    ],
                },
            },
            {
                "key": "total_amount",
                "type": "money",
                "label": "报销总金额（元）",
                "required": True,
                "props": {"showChineseUpper": True, "isConditionField": True},
            },
            {
                "key": "payee_account",
                "type": "text",
                "label": "收款人开户行及账号",
                "required": True,
                "props": {"placeholder": "默认打入工资卡可填“本人建行工资卡”"},
            },
            {
                "key": "invoices",
                "type": "file",
                "label": "电子发票与支付凭证附件",
                "required": True,
                "props": {"maxCount": 10},
            },
        ],
        "process_model": _make_threshold_branch_flow(
            field_key="total_amount",
            threshold=2000,
            cond_label="报销金额 >= 2000 元",
            high_node_name="二级总监/总经理审批",
            final_role_code="finance_auditor",
            final_role_name="财务专员审核付款",
            cc_role_code="",
        ),
    },
    {
        "code": "purchase_apply",
        "name": "采购申请",
        "category": "finance",
        "icon": "shopping-cart",
        "color": "#D97706",
        "sort_order": 7,
        "description": "软硬件设备、办公物资、外部服务采购立项与比价审批",
        "summary_fields": ["purchase_title", "expect_date", "total_price"],
        "form_schema": [
            {
                "key": "purchase_title",
                "type": "text",
                "label": "采购项目名称",
                "required": True,
                "props": {"placeholder": "如：研发测试服务器采购"},
            },
            {
                "key": "expect_date",
                "type": "date",
                "label": "期望交付日期",
                "required": True,
                "props": {},
            },
            {
                "key": "goods_list",
                "type": "table",
                "label": "采购物品清单",
                "required": True,
                "props": {
                    "rowMultiplyQty": "qty",
                    "rowMultiplyPrice": "unit_price",
                    "rowMultiplyTarget": "subtotal",
                    "summaryField": "total_price",
                    "columns": [
                        {"key": "name", "label": "名称及规格", "type": "text", "required": True},
                        {"key": "qty", "label": "数量", "type": "number", "required": True},
                        {"key": "unit_price", "label": "预估单价(元)", "type": "money", "required": True},
                        {"key": "subtotal", "label": "小计(元)", "type": "money", "required": False, "summary": True},
                    ],
                },
            },
            {
                "key": "total_price",
                "type": "money",
                "label": "预估采购总额（元）",
                "required": True,
                "props": {"showChineseUpper": True, "isConditionField": True},
            },
            {
                "key": "reason",
                "type": "textarea",
                "label": "采购用途与选型说明",
                "required": True,
                "props": {},
            },
            {
                "key": "quote_files",
                "type": "file",
                "label": "供应商报价单/比价表",
                "required": False,
                "props": {"maxCount": 6},
            },
        ],
        "process_model": _make_threshold_branch_flow(
            field_key="total_price",
            threshold=5000,
            cond_label="采购总额 >= 5000 元",
            high_node_name="总经理审批",
            final_role_code="finance_auditor",
            final_role_name="财务预算复核",
            cc_role_code="",
        ),
    },
    {
        "code": "payment_apply",
        "name": "付款/借款申请",
        "category": "finance",
        "icon": "credit-card",
        "color": "#EA580C",
        "sort_order": 8,
        "description": "对公合同付款、供应商结算及员工公务备用金借款申请",
        "summary_fields": ["pay_kind", "payee_name", "pay_amount"],
        "form_schema": [
            {
                "key": "pay_kind",
                "type": "radio",
                "label": "款项类型",
                "required": True,
                "props": {"options": ["对公合同付款", "预付款项", "员工备用金借款"]},
            },
            {
                "key": "payee_name",
                "type": "text",
                "label": "收款单位 / 收款人全称",
                "required": True,
                "props": {},
            },
            {
                "key": "bank_info",
                "type": "text",
                "label": "收款开户行及银行账号",
                "required": True,
                "props": {},
            },
            {
                "key": "pay_amount",
                "type": "money",
                "label": "申请付款金额（元）",
                "required": True,
                "props": {"showChineseUpper": True, "isConditionField": True},
            },
            {
                "key": "due_date",
                "type": "date",
                "label": "最晚付款日期",
                "required": True,
                "props": {},
            },
            {
                "key": "reason",
                "type": "textarea",
                "label": "付款事由及合同编号",
                "required": True,
                "props": {},
            },
            {
                "key": "contract_files",
                "type": "file",
                "label": "合同/请款单/发票附件",
                "required": True,
                "props": {"maxCount": 8},
            },
        ],
        "process_model": _make_threshold_branch_flow(
            field_key="pay_amount",
            threshold=10000,
            cond_label="付款金额 >= 10000 元",
            high_node_name="总经理终审",
            final_role_code="finance_auditor",
            final_role_name="财务审核出纳排款",
            cc_role_code="",
        ),
    },
    # ==================== 3. 行政综合（2 套） ====================
    {
        "code": "seal_apply",
        "name": "用印申请",
        "category": "admin",
        "icon": "stamp",
        "color": "#8B5CF6",
        "sort_order": 9,
        "description": "公司公章、合同专用章、法人章、财务章盖章及外借登记",
        "summary_fields": ["seal_type", "doc_name", "take_out"],
        "form_schema": [
            {
                "key": "seal_type",
                "type": "checkbox",
                "label": "申请印章类型",
                "required": True,
                "props": {"options": ["公司公章", "合同专用章", "财务专用章", "法定代表人章", "电子签章"]},
            },
            {
                "key": "doc_name",
                "type": "text",
                "label": "用印文件名称",
                "required": True,
                "props": {"placeholder": "请填写完整的合同或函件名称"},
            },
            {
                "key": "copies",
                "type": "number",
                "label": "用印份数",
                "required": True,
                "props": {"min": 1, "step": 1},
            },
            {
                "key": "take_out",
                "type": "radio",
                "label": "是否外带印章",
                "required": True,
                "props": {"options": ["否（办公室现场盖章）", "是（需外带并专人保管）"]},
            },
            {
                "key": "reason",
                "type": "textarea",
                "label": "用印事由说明",
                "required": True,
                "props": {},
            },
            {
                "key": "doc_files",
                "type": "file",
                "label": "待盖章文件定稿附件",
                "required": True,
                "props": {"maxCount": 6},
            },
        ],
        "process_model": _make_simple_leader_flow(
            extra_role_code="org_admin",
            extra_role_name="行政印章管理员审批",
        ),
    },
    {
        "code": "supplies_claim",
        "name": "物品领用",
        "category": "admin",
        "icon": "package",
        "color": "#6366F1",
        "sort_order": 10,
        "description": "办公耗材、电脑外设、礼品宣传册等公司行政物资申领",
        "summary_fields": ["purpose", "supplies_list"],
        "form_schema": [
            {
                "key": "purpose",
                "type": "text",
                "label": "领用用途",
                "required": True,
                "props": {"placeholder": "如：新员工入职办公设备领用 / 客户拜访伴手礼"},
            },
            {
                "key": "supplies_list",
                "type": "table",
                "label": "领用物品清单",
                "required": True,
                "props": {
                    "columns": [
                        {"key": "item_name", "label": "物品名称", "type": "text", "required": True},
                        {"key": "spec", "label": "规格型号", "type": "text", "required": False},
                        {"key": "qty", "label": "申领数量", "type": "number", "required": True, "summary": True},
                    ]
                },
            },
            {
                "key": "remark",
                "type": "textarea",
                "label": "备注说明",
                "required": False,
                "props": {},
            },
        ],
        "process_model": _make_simple_leader_flow(
            extra_role_code="org_admin",
            extra_role_name="行政库管核准发放",
        ),
    },
    # ==================== 4. 通用与人事异动（2 套） ====================
    {
        "code": "hr_change_apply",
        "name": "转正/离职申请",
        "category": "general",
        "icon": "user-check",
        "color": "#10B981",
        "sort_order": 11,
        "description": "试用期员工转正述职评估，或离职工作与固定资产交接会签",
        "summary_fields": ["change_type", "target_date", "handover_person"],
        "form_schema": [
            {
                "key": "change_type",
                "type": "radio",
                "label": "办理事项类型",
                "required": True,
                "props": {"options": ["试用期转正申请", "离职及交接申请"]},
            },
            {
                "key": "join_date",
                "type": "date",
                "label": "入职日期",
                "required": True,
                "props": {},
            },
            {
                "key": "target_date",
                "type": "date",
                "label": "拟转正日期 / 预计最后工作日",
                "required": True,
                "props": {},
            },
            {
                "key": "summary_report",
                "type": "textarea",
                "label": "试用期工作总结 / 离职原因与交接清单",
                "required": True,
                "props": {"placeholder": "请详细填写试用期工作成果，或离职待交接的文档、账号与设备清单"},
            },
            {
                "key": "handover_person",
                "type": "member",
                "label": "工作对接人（离职必填）",
                "required": False,
                "props": {"multiple": False},
            },
            {
                "key": "attachments",
                "type": "file",
                "label": "述职报告 / 交接确认表附件",
                "required": False,
                "props": {"maxCount": 5},
            },
        ],
        "process_model": {
            "id": "node_root",
            "type": "START",
            "name": "发起人",
            "props": {"initiatorScope": {"type": "ALL"}},
            "childNode": {
                "id": "node_leader_1",
                "type": "APPROVAL",
                "name": "直属主管评估",
                "props": {"assigneeType": "DEPT_LEADER", "leaderLevel": 1, "multiMode": "AND", "emptyAction": "TO_ADMIN"},
                "childNode": {
                    "id": "node_leader_2",
                    "type": "APPROVAL",
                    "name": "二级部门负责人审批",
                    "props": {"assigneeType": "DEPT_LEADER", "leaderLevel": 2, "multiMode": "OR", "emptyAction": "AUTO_PASS"},
                    "childNode": {
                        "id": "node_hr_audit",
                        "type": "APPROVAL",
                        "name": "人事行政部归档审批",
                        "props": {"assigneeType": "ROLE", "roleCodes": ["org_admin"], "multiMode": "OR", "emptyAction": "TO_ADMIN"},
                        "childNode": None,
                    },
                },
            },
        },
    },
    {
        "code": "general_approval",
        "name": "通用审批",
        "category": "general",
        "icon": "file-text",
        "color": "#4A90E2",
        "sort_order": 12,
        "description": "适用于跨部门请示、特殊事项报批、方案签报等一切非常规事项的万能审批单",
        "summary_fields": ["subject", "urgency"],
        "form_schema": [
            {
                "key": "subject",
                "type": "text",
                "label": "申请事项标题",
                "required": True,
                "props": {"placeholder": "请输入简明扼要的请示主题"},
            },
            {
                "key": "urgency",
                "type": "radio",
                "label": "紧急程度",
                "required": True,
                "props": {"options": ["普通", "重要", "特急"]},
            },
            {
                "key": "content",
                "type": "textarea",
                "label": "申请详细说明",
                "required": True,
                "props": {"placeholder": "请详细说明背景、具体诉求及预期结果"},
            },
            {
                "key": "images",
                "type": "image",
                "label": "相关图片",
                "required": False,
                "props": {"maxCount": 9},
            },
            {
                "key": "files",
                "type": "file",
                "label": "相关文件附件",
                "required": False,
                "props": {"maxCount": 6},
            },
        ],
        "process_model": {
            "id": "node_root",
            "type": "START",
            "name": "发起人",
            "props": {"initiatorScope": {"type": "ALL"}},
            "childNode": {
                "id": "node_leader_1",
                "type": "APPROVAL",
                "name": "直属主管审批",
                "props": {"assigneeType": "DEPT_LEADER", "leaderLevel": 1, "multiMode": "AND", "emptyAction": "TO_ADMIN"},
                "childNode": {
                    "id": "node_free_cc",
                    "type": "CC",
                    "name": "自选抄送知会",
                    "props": {"assigneeType": "INITIATOR_SELECT", "allowInitiatorAdd": True},
                    "childNode": None,
                },
            },
        },
    },
]


def seed_all_defaults(db: Session) -> None:
    """幂等初始化组织树、岗位、RBAC 权限树、预置角色及 12 套内置常用审批模板"""
    # 1. 初始化默认部门树（仅当尚无任何部门时初始化标准示范树）
    has_dept = db.scalars(select(OrgDept).limit(1)).first()
    if not has_dept:
        root = OrgDept(parent_id=0, ancestors="0", name="恩普科技", code="enpu_root", sort_order=1, status=1)
        db.add(root)
        db.flush()
        sub_depts = [
            ("总经办", "exec_office", 1),
            ("研发中心", "rd_center", 2),
            ("财务部", "finance_dept", 3),
            ("人事行政部", "hr_admin_dept", 4),
            ("市场运营部", "biz_ops_dept", 5),
        ]
        for d_name, d_code, s_ord in sub_depts:
            db.add(
                OrgDept(
                    parent_id=root.id,
                    ancestors=f"0,{root.id}",
                    name=d_name,
                    code=d_code,
                    sort_order=s_ord,
                    status=1,
                )
            )
        db.flush()

    # 2. 初始化标准岗位
    default_posts = [
        ("ceo", "总经理", 1),
        ("dept_director", "部门总监", 2),
        ("team_lead", "团队主管", 3),
        ("hrbp", "人事行政专员", 4),
        ("fin_accountant", "财务审核会计", 5),
        ("fin_cashier", "财务出纳", 6),
        ("engineer", "研发工程师", 7),
    ]
    existing_posts = {p.code for p in db.scalars(select(OrgPost)).all()}
    for code, name, s_ord in default_posts:
        if code not in existing_posts:
            db.add(OrgPost(code=code, name=name, sort_order=s_ord, status=1))
    db.flush()

    # 3. 初始化三级 RBAC 权限菜单树
    menu_tree = [
        # (perm_code, name, menu_type, parent_perm_code, sort_order)
        ("org", "组织架构中心", "DIR", "", 10),
        ("org:dept:view", "查看部门架构", "MENU", "org", 11),
        ("org:dept:manage", "新建/编辑/停用部门", "BTN", "org:dept:view", 12),
        ("org:member:view", "查看员工花名册", "MENU", "org", 13),
        ("org:member:manage", "员工档案/兼职部门/设为主管/离职停用", "BTN", "org:member:view", 14),
        ("org:post:manage", "岗位与职级管理", "BTN", "org", 15),
        ("sys:release:manage", "系统版本号与在线更新发布管理", "MENU", "org", 16),
        ("sys:im:manage", "IM 群组监管、违禁词与安全策略管控", "MENU", "org", 17),
        ("rbac", "角色与权限管理", "DIR", "", 20),
        ("rbac:role:view", "查看角色列表与权限矩阵", "MENU", "rbac", 21),
        ("rbac:role:manage", "创建/修改角色功能权限与DataScope数据范围", "BTN", "rbac:role:view", 22),
        ("rbac:assign:manage", "员工角色授权分配", "BTN", "rbac:role:view", 23),
        ("wf", "审批工作流管理", "DIR", "", 30),
        ("wf:workplace:use", "使用审批工作台（发起/审批/抄送）", "MENU", "wf", 31),
        ("wf:template:view", "查看审批模板库", "MENU", "wf", 32),
        ("wf:template:design", "新建/可视化设计自定义表单与流程/发布模板", "BTN", "wf:template:view", 33),
        ("wf:instance:ledger", "查阅数据权限范围内的审批台账", "MENU", "wf", 34),
        ("wf:instance:export", "导出审批单据报表（CSV/打印）", "BTN", "wf:instance:ledger", 35),
        ("wf:instance:intervene", "异常卡点审批单管理员强制转交干预", "BTN", "wf:instance:ledger", 36),
    ]
    menus_by_code = {m.perm_code: m for m in db.scalars(select(RbacMenu)).all()}
    for p_code, m_name, m_type, parent_code, s_ord in menu_tree:
        if p_code in menus_by_code:
            continue
        parent_id = menus_by_code[parent_code].id if (parent_code and parent_code in menus_by_code) else 0
        m = RbacMenu(parent_id=parent_id, name=m_name, perm_code=p_code, menu_type=m_type, sort_order=s_ord)
        db.add(m)
        db.flush()
        menus_by_code[p_code] = m

    # 4. 初始化 6 大预置角色及对应 DataScope (1~5) 与菜单权限绑定
    role_defs = [
        (
            "super_admin",
            "超级管理员",
            1,
            "拥有全系统组织架构、角色权限、流程设计器及全公司全部数据权限",
            list(menus_by_code.keys()),
            1,
        ),
        (
            "org_admin",
            "人事组织管理员",
            1,
            "负责部门架构维护、员工入转调离、角色授权及作为人事/行政类审批处理人",
            [
                "org",
                "org:dept:view",
                "org:dept:manage",
                "org:member:view",
                "org:member:manage",
                "org:post:manage",
                "rbac:role:view",
                "rbac:assign:manage",
                "wf:workplace:use",
                "wf:instance:ledger",
                "wf:instance:export",
            ],
            2,
        ),
        (
            "wf_admin",
            "审批流程管理员",
            1,
            "负责内置模板维护、零代码设计发布自定义审批流程、全公司审批台账监控与异常转交",
            [
                "org:dept:view",
                "org:member:view",
                "wf",
                "wf:workplace:use",
                "wf:template:view",
                "wf:template:design",
                "wf:instance:ledger",
                "wf:instance:export",
                "wf:instance:intervene",
            ],
            3,
        ),
        (
            "finance_auditor",
            "财务审批专员",
            1,
            "作为费用报销、采购申请、付款借款流程的固定财务审核节点候选人并导出财务审批台账",
            ["org:dept:view", "org:member:view", "wf:workplace:use", "wf:instance:ledger", "wf:instance:export"],
            4,
        ),
        (
            "dept_manager",
            "部门负责人",
            4,
            "自动享有【本部门及以下子部门（DataScope=4）】数据范围的员工与审批台账查阅统计权限",
            ["org:dept:view", "org:member:view", "wf:workplace:use", "wf:instance:ledger", "wf:instance:export"],
            5,
        ),
        (
            "employee",
            "普通员工",
            5,
            "基础员工角色，享有【仅本人（DataScope=5）】数据范围，正常浏览企业通讯录与发起/处理个人审批",
            ["org:dept:view", "org:member:view", "wf:workplace:use"],
            6,
        ),
    ]
    existing_roles = {r.code: r for r in db.scalars(select(RbacRole)).all()}
    for r_code, r_name, d_scope, remark, perms, s_ord in role_defs:
        if r_code in existing_roles:
            continue
        role = RbacRole(
            code=r_code,
            name=r_name,
            data_scope=d_scope,
            custom_dept_ids_json="[]",
            is_builtin=1,
            sort_order=s_ord,
            status=1,
            remark=remark,
        )
        db.add(role)
        db.flush()
        for pc in perms:
            menu_obj = menus_by_code.get(pc)
            if menu_obj:
                db.add(RbacRoleMenu(role_id=role.id, menu_id=menu_obj.id))
        db.flush()

    # 5. 初始化 4 大审批分组与 12 套内置高频审批模板
    cat_defs = [
        ("attendance_hr", "假勤人事", "calendar", 1),
        ("finance", "财务费用", "wallet", 2),
        ("admin", "行政综合", "building", 3),
        ("general", "通用与异动", "layers", 4),
    ]
    existing_tpls = {t.code for t in db.scalars(select(WfTemplate)).all()}
    cats_by_code = {c.code: c for c in db.scalars(select(WfCategory)).all()}
    needed_cat_codes = {tdef["category"] for tdef in BUILTIN_TEMPLATES if tdef["code"] not in existing_tpls}
    for c_code, c_name, c_icon, s_ord in cat_defs:
        if c_code not in cats_by_code and (not cats_by_code or c_code in needed_cat_codes):
            cat = WfCategory(code=c_code, name=c_name, icon=c_icon, sort_order=s_ord)
            db.add(cat)
            db.flush()
            cats_by_code[c_code] = cat

    for tdef in BUILTIN_TEMPLATES:
        if tdef["code"] in existing_tpls:
            continue
        cat_obj = cats_by_code[tdef["category"]]
        default_settings = {
            "allowWithdraw": True,
            "autoDeduplicate": True,
            "initiatorAutoPass": False,
            "requireSignature": False,
            "enablePrint": True,
        }
        tpl = WfTemplate(
            code=tdef["code"],
            name=tdef["name"],
            icon=tdef["icon"],
            color=tdef["color"],
            category_id=cat_obj.id,
            description=tdef["description"],
            latest_version=1,
            visible_scope_json='{"type":"ALL","values":[]}',
            settings_json=dumps_json(default_settings),
            is_builtin=1,
            status=1,
            sort_order=tdef["sort_order"],
            updated_by="system",
        )
        db.add(tpl)
        db.flush()

        ver = WfTemplateVersion(
            template_id=tpl.id,
            version=1,
            form_schema_json=dumps_json(tdef["form_schema"]),
            process_model_json=dumps_json(tdef["process_model"]),
            summary_fields_json=dumps_json(tdef["summary_fields"]),
            publish_note="系统内置初始标准版本 v1",
            created_by="system",
        )
        db.add(ver)

    db.commit()


def seed_releases_from_manifest(db: Session, manifest_path: Path | None = None) -> SysRelease | None:
    """从单一权威版本源 RELEASE.json 幂等导入/同步版本历史记录，返回当前生效正式版"""
    candidates: list[Path] = []
    if manifest_path:
        candidates.append(manifest_path)
    oa_root = Path(__file__).resolve().parent.parent
    candidates.extend([oa_root / "RELEASE.json", oa_root.parent.parent / "RELEASE.json"])

    manifest_data: dict[str, Any] | None = None
    for cand in candidates:
        if cand.is_file():
            try:
                manifest_data = json.loads(cand.read_text(encoding="utf-8"))
                break
            except Exception:
                continue

    if not manifest_data:
        manifest_data = {
            "current_version": "1.4.0",
            "version_code": 5,
            "release_date": "2026-12-17",
            "hero_tagline": "内置企业审批中心、组织架构权限、全端在线更新与 1v1 加密音视频",
            "releases": [
                {
                    "version": "1.4.0",
                    "version_code": 5,
                    "date": "2026-12-17",
                    "title": "全平台版本号管理与客户端在线检查更新",
                    "is_force": False,
                    "notes": ["上线全平台版本号统一管理、在线检查更新与后台发布中心。"],
                }
            ],
        }

    default_tagline = str(manifest_data.get("hero_tagline") or "").strip()
    existing_by_ver = {r.version: r for r in db.scalars(select(SysRelease)).all()}
    max_existing_code = max((r.version_code for r in existing_by_ver.values()), default=0)

    added_any = False
    for item in manifest_data.get("releases") or []:
        ver = str(item.get("version") or "").strip().lstrip("v")
        if not ver or ver in existing_by_ver:
            continue
        vcode = int(item.get("version_code") or 1)
        rel = SysRelease(
            version=ver,
            version_code=vcode,
            release_date=str(item.get("date") or manifest_data.get("release_date") or "").strip(),
            title=str(item.get("title") or f"版本 {ver}").strip(),
            hero_tagline=str(item.get("hero_tagline") or default_tagline).strip(),
            notes_json=dumps_json(item.get("notes") or []),
            is_force=1 if item.get("is_force") else 0,
            is_current=0,
            published_by="system",
        )
        db.add(rel)
        existing_by_ver[ver] = rel
        added_any = True

    db.flush()
    all_rels = list(
        db.scalars(select(SysRelease).order_by(SysRelease.version_code.desc(), SysRelease.id.desc())).all()
    )
    if not all_rels:
        return None

    # 若新导入了更高 version_code 的版本，或尚无当前正式版标记，则自动将最高版本设为 current
    cur_rel = next((r for r in all_rels if r.is_current == 1), None)
    top_rel = all_rels[0]
    if not cur_rel or (added_any and top_rel.version_code > max_existing_code):
        for r in all_rels:
            r.is_current = 1 if r.id == top_rel.id else 0
        cur_rel = top_rel

    db.commit()
    return cur_rel
