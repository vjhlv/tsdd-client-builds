"""
钉钉 OA 审批模板批量迁移解析与转换引擎（dingtalk_importer）

支持三种输入源统一转换为 enpu-oa 动态表单与 SimpleFlow 树形流程模型：
1. 内置「钉钉网页端悬浮采集脚本」导出的 .json 包（format: enpu_dingtalk_export_v1）
2. 浏览器 DevTools 导出的 .har 网络录制包（自动提取并按 processCode 归并 schemaContent + processConfig）
3. 钉钉开放平台企业内部应用在线拉取（AppKey + AppSecret）

核心特性：
- 完整支持 17 类控件与 TableField 明细子表、DDHolidayField 请假套件展开、数组型日期区间标题清洗
- 完整转换 processConfig 中的审批人（主管/连续主管/自选/指定人/角色/表单内联系人）、抄送人及条件分支
- 适应新系统「尚未全员录号」现状：指定人/角色优先按手机号/姓名匹配现有员工或角色，未匹配自动降级为
  INITIATOR_SELECT 并在节点名称保留原审批人备注（如 `[原: 王会计]`），确保 100% 通过流程校验
- 智能勾选建议：默认跳过「智能财务」「智能薪酬」「码上放心」等强绑钉钉外部套件的单据，保留核心业务单据
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import uuid
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .engine.flow_validator import SUPPORTED_WIDGET_TYPES, validate_template_definition
from .models import OrgMember, OrgPost, RbacRole, WfCategory, WfTemplate, WfTemplateVersion, dumps_json

logger = logging.getLogger("enpu-oa.dingtalk_importer")

_SAFE_KEY_RE = re.compile(r"[^A-Za-z0-9_]+")
_PROC_CODE_RE = re.compile(r"\b(PROC-[A-Za-z0-9\-_]{8,})\b")

# 常见钉钉角色名 -> 本系统内置 RBAC 角色编码同义映射
_ROLE_SYNONYMS: dict[str, list[str]] = {
    "finance_auditor": ["财务", "会计", "出纳", "资金", "财务审核", "财务主管", "财务部"],
    "org_admin": ["人事", "行政", "hr", "hrbp", "人事行政", "招聘", "薪酬"],
    "wf_admin": ["审批管理员", "流程管理员", "oa管理员"],
    "super_admin": ["超级管理员", "总经办", "管理员"],
}

_SKIP_CATEGORY_KEYWORDS = ("智能财务",)
_SKIP_TEMPLATE_KEYWORDS = ("智能薪酬", "码上放心")

_DEFAULT_TABLE_COLS = [
    {"key": "item_name", "label": "明细事项", "type": "text", "required": True},
    {"key": "amount", "label": "金额", "type": "money", "required": False, "summary": True},
]

_ALLOWED_TABLE_COL_TYPES = {"text", "number", "money", "date", "select"}


def _try_json_loads(val: Any) -> Any:
    if isinstance(val, (dict, list)):
        return val
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s or s[0] not in ("{", "["):
        return None
    try:
        return json.loads(s)
    except Exception:
        return None


def _clean_key(raw: str, fallback: str) -> str:
    s = _SAFE_KEY_RE.sub("_", str(raw or "").strip()).strip("_").lower()
    if not s:
        s = fallback
    if s[0].isdigit():
        s = f"f_{s}"
    return s[:48]


def _make_unique_key(raw: str, fallback: str, used: set[str]) -> str:
    base = _clean_key(raw, fallback)
    cand = base
    idx = 2
    while cand in used:
        suffix = f"_{idx}"
        cand = f"{base[:48 - len(suffix)]}{suffix}"
        idx += 1
    used.add(cand)
    return cand


def _clean_label(raw: Any, fallback: str = "未命名字段") -> str:
    if isinstance(raw, str):
        maybe = _try_json_loads(raw)
        if isinstance(maybe, list):
            raw = maybe
        else:
            s = raw.strip()
            return s[:64] if s else fallback
    if isinstance(raw, list):
        parts = [str(x).strip() for x in raw if str(x).strip()]
        if len(parts) >= 2:
            if "开始" in parts[0] and "结束" in parts[1]:
                return "起止时间"
            return f"{parts[0]}至{parts[1]}"[:64]
        if parts:
            return parts[0][:64]
    if raw is None:
        return fallback
    s = str(raw).strip()
    return s[:64] if s else fallback


def _is_money_like_label(label: str) -> bool:
    return any(k in label for k in ("金额", "总额", "合计", "费用", "单价", "总价", "报销", "付款", "收款", "备用金", "兑付", "扣款"))


def _infer_icon_and_color(category_name: str, template_name: str) -> tuple[str, str]:
    text_all = f"{category_name} {template_name}"
    if any(k in text_all for k in ("报销", "备用金", "付款", "收款", "转账", "税", "资信", "兑付", "抵款", "财务", "坏账")):
        return "credit-card" if any(k in text_all for k in ("付款", "收款", "转账", "资信")) else "receipt", "#2563EB"
    if any(k in text_all for k in ("车", "维修", "保养")):
        return "car", "#0EA5E9"
    if any(k in text_all for k in ("章", "印", "资质", "证照")):
        return "stamp", "#EF4444"
    if any(k in text_all for k in ("合同", "签署", "档案")):
        return "file-signature", "#6366F1"
    if any(k in text_all for k in ("出差", "差旅")):
        return "plane", "#14B8A6"
    if any(k in text_all for k in ("请假", "外出", "补卡", "休假", "考勤")):
        return "calendar-clock", "#4A90E2"
    if any(k in text_all for k in ("入职", "转正", "离职", "工号", "招聘", "人员需求", "调薪", "定薪")):
        return "user-plus", "#10B981"
    if any(k in text_all for k in ("采购", "盘点", "拒收", "货品", "退货", "报损", "药品", "发货", "物流", "仓储")):
        return "shopping-cart", "#F59E0B"
    if any(k in text_all for k in ("软件", "ERP", "IT", "电脑", "设备")):
        return "laptop", "#6366F1"
    if any(k in text_all for k in ("奖励", "福利", "酒水", "会议")):
        return "award", "#EC4899"
    return "file-check", "#4A90E2"


def _compute_recommendation(category_name: str, template_name: str) -> tuple[bool, str]:
    cat = (category_name or "").strip()
    name = (template_name or "").strip()
    if any(k in cat for k in _SKIP_CATEGORY_KEYWORDS):
        return False, "钉钉「智能财务」专有账套单，默认跳过（如需迁移可手动勾选）"
    if any(k in name for k in _SKIP_TEMPLATE_KEYWORDS):
        return False, "强绑钉钉外部套件/监管平台插件，默认跳过（如需留档可手动勾选）"
    return True, ""


def _parse_options(raw_opts: Any) -> list[str]:
    if not raw_opts:
        return []
    if isinstance(raw_opts, str):
        parsed = _try_json_loads(raw_opts)
        raw_opts = parsed if isinstance(parsed, list) else [x.strip() for x in raw_opts.split(",") if x.strip()]
    out: list[str] = []
    if isinstance(raw_opts, list):
        for item in raw_opts:
            if isinstance(item, dict):
                txt = str(item.get("value") or item.get("label") or item.get("text") or item.get("key") or "").strip()
            else:
                txt = str(item or "").strip()
            if txt and txt not in out:
                out.append(txt)
    return out


# ==============================================================================
# 一、多源钉钉 JSON / HAR 归一化提取
# ==============================================================================

def _merge_template_bucket(buckets: dict[str, dict[str, Any]], cand: dict[str, Any]) -> None:
    name = str(cand.get("name") or cand.get("formName") or cand.get("processName") or cand.get("title") or "").strip()
    pcode = str(cand.get("processCode") or cand.get("process_code") or cand.get("code") or "").strip()
    if not name and not pcode:
        return
    bucket_key = pcode or f"name::{name}"

    existing = buckets.get(bucket_key)
    if existing is None and pcode and f"name::{name}" in buckets:
        existing = buckets.pop(f"name::{name}")
        buckets[bucket_key] = existing
    elif existing is None and not pcode and name:
        for k, v in buckets.items():
            if v.get("name") == name:
                existing = v
                break

    if existing is None:
        existing = {
            "processCode": pcode,
            "name": name or pcode,
            "category": "",
            "description": "",
            "items": [],
            "processConfig": None,
            "icon": "",
        }
        buckets[bucket_key] = existing

    if pcode and not existing.get("processCode"):
        existing["processCode"] = pcode
    if name and (not existing.get("name") or existing["name"] == existing.get("processCode")):
        existing["name"] = name

    cat = str(
        cand.get("category")
        or cand.get("groupName")
        or cand.get("dirName")
        or cand.get("categoryName")
        or ""
    ).strip()
    if cat and (not existing.get("category") or existing["category"] == "其他"):
        existing["category"] = cat

    desc = str(cand.get("description") or cand.get("memo") or cand.get("desc") or "").strip()
    if desc and not existing.get("description"):
        existing["description"] = desc

    # 提取表单控件 items
    items: list[Any] = []
    for fkey in ("items", "formItems", "formComponentList", "components", "formSchema"):
        val = cand.get(fkey)
        if isinstance(val, list) and len(val) > 0:
            items = val
            break
    if not items:
        for skey in ("schemaContent", "formContent", "content"):
            raw_s = _try_json_loads(cand.get(skey))
            if isinstance(raw_s, dict):
                sub_items = raw_s.get("items") or raw_s.get("formItems") or raw_s.get("components")
                if isinstance(sub_items, list) and len(sub_items) > 0:
                    items = sub_items
                    if not existing.get("name") and raw_s.get("title"):
                        existing["name"] = str(raw_s["title"]).strip()
                    break
            elif isinstance(raw_s, list) and len(raw_s) > 0:
                items = raw_s
                break
    if items and len(items) >= len(existing.get("items") or []):
        existing["items"] = items

    # 提取流程树 processConfig
    raw_proc = cand.get("processConfig") or cand.get("process_config") or cand.get("flowConfig")
    if raw_proc:
        parsed_proc = _try_json_loads(raw_proc)
        if isinstance(parsed_proc, dict) and (parsed_proc.get("type") or parsed_proc.get("nodeId") or parsed_proc.get("childNode")):
            existing["processConfig"] = parsed_proc


def _scan_json_tree_for_dingtalk(obj: Any, buckets: dict[str, dict[str, Any]], hint_category: str = "", hint_pcode: str = "") -> None:
    """递归扫描任意钉钉 API 响应 JSON，自动收集模板列表、分组目录、表单 schemaContent 与流程 processConfig"""
    if isinstance(obj, str):
        parsed = _try_json_loads(obj)
        if parsed is not None:
            _scan_json_tree_for_dingtalk(parsed, buckets, hint_category=hint_category, hint_pcode=hint_pcode)
        return

    if isinstance(obj, list):
        for elem in obj:
            _scan_json_tree_for_dingtalk(elem, buckets, hint_category=hint_category, hint_pcode=hint_pcode)
        return

    if not isinstance(obj, dict):
        return

    # 识别分组容器（如 {"groupName": "财务", "processList": [...]}）
    group_name = str(obj.get("groupName") or obj.get("dirName") or obj.get("categoryName") or "").strip()
    cur_cat = group_name or hint_category
    cur_pcode = str(obj.get("processCode") or obj.get("process_code") or "").strip() or hint_pcode

    has_template_hint = bool(
        obj.get("processCode")
        or obj.get("process_code")
        or obj.get("schemaContent")
        or obj.get("processConfig")
        or obj.get("formContent")
        or obj.get("formComponentList")
        or (isinstance(obj.get("items"), list) and any(isinstance(x, dict) and ("componentName" in x or "componentType" in x) for x in obj["items"]))
    )

    if has_template_hint:
        cand = dict(obj)
        if cur_cat and not cand.get("category"):
            cand["category"] = cur_cat
        if cur_pcode and not cand.get("processCode"):
            cand["processCode"] = cur_pcode
        # 处理钉钉 v1.0 schemaContent 内嵌对象结构 {"result": {"schemaContent": {"title":..., "items": [...]}}}
        if not cand.get("name"):
            sc = _try_json_loads(obj.get("schemaContent"))
            if isinstance(sc, dict) and sc.get("title"):
                cand["name"] = sc.get("title")
        _merge_template_bucket(buckets, cand)

    # 继续下钻常见包装字段
    for child_key in (
        "templates",
        "result",
        "data",
        "module",
        "list",
        "processList",
        "items",
        "processes",
        "formList",
        "groups",
        "categories",
        "models",
        "modelList",
        "formVoList",
        "content",
    ):
        val = obj.get(child_key)
        if isinstance(val, (dict, list)):
            # 避免把表单控件列表当成模板列表重复扫描
            if child_key == "items" and isinstance(val, list) and any(
                isinstance(x, dict) and ("componentName" in x or "componentType" in x) for x in val
            ):
                continue
            _scan_json_tree_for_dingtalk(val, buckets, hint_category=cur_cat, hint_pcode=cur_pcode)
        elif isinstance(val, str) and val.strip()[:1] in ("{", "["):
            _scan_json_tree_for_dingtalk(val, buckets, hint_category=cur_cat, hint_pcode=cur_pcode)


def extract_raw_dingtalk_templates(payload: Any) -> list[dict[str, Any]]:
    """统一解析采集脚本 JSON、浏览器 HAR 包或原始钉钉 API JSON"""
    buckets: dict[str, dict[str, Any]] = {}

    if isinstance(payload, dict) and isinstance(payload.get("templates"), list):
        # 标准 enpu_dingtalk_export_v1 采集包
        for item in payload["templates"]:
            if isinstance(item, dict):
                _merge_template_bucket(buckets, item)
    elif isinstance(payload, dict) and isinstance(payload.get("log"), dict) and isinstance(payload["log"].get("entries"), list):
        # 浏览器 DevTools 导出的 .har 文件
        for entry in payload["log"]["entries"]:
            if not isinstance(entry, dict):
                continue
            req = entry.get("request") or {}
            resp = entry.get("response") or {}
            content_obj = resp.get("content") or {}
            raw_text = content_obj.get("text") or ""
            if not raw_text:
                continue
            if content_obj.get("encoding") == "base64":
                try:
                    raw_text = base64.b64decode(raw_text).decode("utf-8", errors="ignore")
                except Exception:
                    continue
            parsed_resp = _try_json_loads(raw_text)
            if not parsed_resp:
                continue

            # 从请求 URL / queryString / postData 中尽量提取 processCode 辅助归并
            hint_pcode = ""
            url_str = str(req.get("url") or "")
            qs = parse_qs(urlparse(url_str).query)
            if qs.get("processCode"):
                hint_pcode = qs["processCode"][0]
            elif qs.get("process_code"):
                hint_pcode = qs["process_code"][0]
            if not hint_pcode:
                m = _PROC_CODE_RE.search(url_str)
                if m:
                    hint_pcode = m.group(1)
            if not hint_pcode:
                post_txt = str((req.get("postData") or {}).get("text") or "")
                m2 = _PROC_CODE_RE.search(post_txt)
                if m2:
                    hint_pcode = m2.group(1)

            _scan_json_tree_for_dingtalk(parsed_resp, buckets, hint_pcode=hint_pcode)
    else:
        _scan_json_tree_for_dingtalk(payload, buckets)

    result: list[dict[str, Any]] = []
    for rec in buckets.values():
        if not rec.get("name"):
            continue
        if not rec.get("category"):
            rec["category"] = "其他"
        result.append(rec)
    return result


# ==============================================================================
# 二、钉钉表单控件 Schema 转换引擎
# ==============================================================================

def _convert_table_column(col: dict[str, Any], used_keys: set[str], idx: int) -> dict[str, Any] | None:
    if not isinstance(col, dict):
        return None
    ctype_raw = str(col.get("componentName") or col.get("componentType") or col.get("type") or "").strip()
    props = col.get("props") if isinstance(col.get("props"), dict) else col
    raw_id = str(props.get("id") or col.get("componentId") or col.get("id") or f"col_{idx + 1}")
    label = _clean_label(props.get("label") or col.get("label"), f"列{idx + 1}")
    key = _make_unique_key(raw_id, f"col_{idx + 1}", used_keys)
    required = bool(props.get("required") or col.get("required"))

    col_type = "text"
    summary = False
    options: list[str] = []

    if ctype_raw in ("MoneyField",):
        col_type = "money"
        summary = True
    elif ctype_raw in ("NumberField", "CalculateField", "RateField"):
        if ctype_raw == "CalculateField" and _is_money_like_label(label):
            col_type = "money"
        else:
            col_type = "number"
        summary = bool(props.get("statField") or props.get("needSum") or _is_money_like_label(label))
    elif ctype_raw in ("DDDateField", "DDDateRangeField"):
        col_type = "date"
    elif ctype_raw in ("DDSelectField", "RadioField", "DDMultiSelectField", "CheckboxField"):
        col_type = "select"
        options = _parse_options(props.get("options") or col.get("options")) or ["选项1", "选项2"]
    else:
        col_type = "text"

    if col_type not in _ALLOWED_TABLE_COL_TYPES:
        col_type = "text"

    out: dict[str, Any] = {
        "key": key,
        "label": label,
        "type": col_type,
        "required": required,
    }
    if summary:
        out["summary"] = True
    if options:
        out["options"] = options
    return out


def convert_dingtalk_form_schema(
    raw_items: list[Any],
    warnings: list[str],
) -> tuple[list[dict[str, Any]], dict[str, str], list[str], bool]:
    """将钉钉表单 items 数组转换为 enpu-oa 支持的 17 类控件 schema"""
    if not raw_items:
        fallback_schema = [
            {"key": "reason", "type": "textarea", "label": "申请事由", "required": True, "props": {"placeholder": "请详细说明申请事由"}},
            {"key": "remark", "type": "text", "label": "补充说明", "required": False, "props": {"placeholder": "选填备注信息"}},
            {"key": "attachments", "type": "file", "label": "相关附件", "required": False, "props": {"maxCount": 5}},
        ]
        warnings.append("未采集到明细表单控件，已自动生成通用 3 字段表单（可在设计器中继续补充）")
        return fallback_schema, {"reason": "reason", "申请事由": "reason"}, ["reason"], False

    form_schema: list[dict[str, Any]] = []
    id_to_key: dict[str, str] = {}
    used_keys: set[str] = set()
    seq = 0

    def _register_mapping(raw_id: str, label: str, key: str) -> None:
        if raw_id:
            id_to_key[raw_id] = key
            id_to_key[raw_id.lower()] = key
        if label:
            id_to_key.setdefault(label, key)

    def _append_widget(widget: dict[str, Any], raw_id: str = "") -> None:
        wtype = str(widget.get("type") or "text")
        if wtype not in SUPPORTED_WIDGET_TYPES:
            widget["type"] = "text"
        form_schema.append(widget)
        _register_mapping(raw_id, str(widget.get("label") or ""), str(widget.get("key") or ""))

    def _walk_item(item: Any) -> None:
        nonlocal seq
        if not isinstance(item, dict):
            return
        comp_type = str(item.get("componentName") or item.get("componentType") or item.get("type") or "TextField").strip()
        props = item.get("props") if isinstance(item.get("props"), dict) else item
        raw_id = str(props.get("id") or item.get("componentId") or item.get("id") or "").strip()
        label = _clean_label(props.get("label") or item.get("label"), "")
        required = bool(props.get("required") or item.get("required"))
        placeholder = str(props.get("placeholder") or item.get("placeholder") or "").strip()
        children = item.get("children") or props.get("children") or props.get("items") or []

        # 明细子表单独处理，不展开为平铺字段
        if comp_type == "TableField":
            seq += 1
            tkey = _make_unique_key(raw_id, f"table_{seq}", used_keys)
            col_used: set[str] = set()
            cols: list[dict[str, Any]] = []
            if isinstance(children, list):
                for cidx, child in enumerate(children):
                    converted_col = _convert_table_column(child, col_used, cidx)
                    if converted_col:
                        cols.append(converted_col)
            if not cols:
                cols = [dict(c) for c in _DEFAULT_TABLE_COLS]
                warnings.append(f"明细表「{label or '明细表'}」未包含子列定义，已生成默认两列")
            _append_widget(
                {
                    "key": tkey,
                    "type": "table",
                    "label": label or "明细表",
                    "required": required,
                    "props": {"columns": cols, "summaryField": ""},
                },
                raw_id=raw_id,
            )
            return

        # 请假套件展开为 标准请假类型 + 起止时间 + 请假时长
        if comp_type == "DDHolidayField":
            if isinstance(children, list) and children:
                for ch in children:
                    _walk_item(ch)
                return
            seq += 1
            k_type = _make_unique_key(f"{raw_id}_type" if raw_id else "", f"leave_type_{seq}", used_keys)
            k_range = _make_unique_key(f"{raw_id}_range" if raw_id else "", f"leave_range_{seq}", used_keys)
            k_dur = _make_unique_key(f"{raw_id}_days" if raw_id else "", f"leave_days_{seq}", used_keys)
            _append_widget(
                {
                    "key": k_type,
                    "type": "select",
                    "label": "请假类型",
                    "required": required or True,
                    "props": {"options": ["事假", "病假", "年假", "调休", "婚假", "产假", "陪产假", "丧假"]},
                }
            )
            _append_widget(
                {
                    "key": k_range,
                    "type": "date_range",
                    "label": "请假起止时间",
                    "required": required or True,
                    "props": {"unit": "hour", "showTime": True, "durationField": k_dur},
                },
                raw_id=raw_id,
            )
            _append_widget(
                {
                    "key": k_dur,
                    "type": "number",
                    "label": "请假时长(小时/天)",
                    "required": True,
                    "props": {"step": 0.5, "min": 0.5, "isConditionField": True},
                }
            )
            warnings.append("已将钉钉「请假套件」自动展开为 请假类型 + 起止时间 + 请假时长 三个标准控件")
            return

        # 其他带 children 的业务套件容器（如出差/外出/补卡套件）递归展开
        if isinstance(children, list) and len(children) > 0:
            for ch in children:
                _walk_item(ch)
            return

        # 说明文字控件
        if comp_type == "TextNote":
            seq += 1
            nkey = _make_unique_key(raw_id, f"notice_{seq}", used_keys)
            content = str(props.get("text") or props.get("content") or label or "请按要求填写申请信息。").strip()
            _append_widget(
                {
                    "key": nkey,
                    "type": "notice",
                    "label": label or "说明提示",
                    "required": False,
                    "props": {"content": content[:500]},
                },
                raw_id=raw_id,
            )
            return

        seq += 1
        key = _make_unique_key(raw_id, f"field_{seq}", used_keys)
        final_label = label or f"字段{seq}"

        if comp_type in ("TextField", "PhoneField", "LocationField", "SerialNumberField", "IDCardField"):
            w = {"key": key, "type": "text", "label": final_label, "required": required, "props": {"placeholder": placeholder or f"请输入{final_label}"}}
        elif comp_type == "TextareaField":
            w = {"key": key, "type": "textarea", "label": final_label, "required": required, "props": {"placeholder": placeholder or f"请输入{final_label}"}}
        elif comp_type == "MoneyField":
            w = {"key": key, "type": "money", "label": final_label, "required": required, "props": {"showChineseUpper": True, "min": 0, "isConditionField": True}}
        elif comp_type in ("NumberField", "CalculateField", "RateField"):
            if comp_type == "CalculateField" and _is_money_like_label(final_label):
                w = {"key": key, "type": "money", "label": final_label, "required": required, "props": {"showChineseUpper": True, "min": 0, "isConditionField": True}}
            else:
                w = {"key": key, "type": "number", "label": final_label, "required": required, "props": {"step": 1, "min": 0, "isConditionField": True}}
        elif comp_type in ("DDSelectField", "RadioField"):
            opts = _parse_options(props.get("options") or item.get("options")) or ["选项1", "选项2"]
            w = {"key": key, "type": "select", "label": final_label, "required": required, "props": {"options": opts, "placeholder": placeholder or f"请选择{final_label}", "isConditionField": True}}
        elif comp_type in ("DDMultiSelectField", "CheckboxField"):
            opts = _parse_options(props.get("options") or item.get("options")) or ["选项A", "选项B"]
            w = {"key": key, "type": "checkbox", "label": final_label, "required": required, "props": {"options": opts}}
        elif comp_type == "DDDateField":
            fmt = str(props.get("format") or "").lower()
            w = {"key": key, "type": "date", "label": final_label, "required": required, "props": {"showTime": "hh" in fmt or "mm" in fmt}}
        elif comp_type == "DDDateRangeField":
            unit_raw = str(props.get("unit") or "").lower()
            fmt_raw = str(props.get("format") or "").lower()
            unit = "hour" if ("hour" in unit_raw or "时" in unit_raw) else "day"
            show_time = unit == "hour" or "hh" in fmt_raw
            w = {"key": key, "type": "date_range", "label": final_label, "required": required, "props": {"unit": unit, "showTime": show_time, "durationField": ""}}
        elif comp_type == "InnerContactField":
            is_multi = bool(props.get("choice") == 1 or props.get("multiple") is True or str(props.get("mode") or "").lower() == "multi")
            w = {"key": key, "type": "member", "label": final_label, "required": required, "props": {"multiple": is_multi}}
        elif comp_type == "DepartmentField":
            is_multi = bool(props.get("multiple") is True)
            w = {"key": key, "type": "dept", "label": final_label, "required": required, "props": {"multiple": is_multi}}
        elif comp_type in ("RelateField", "ProcRelateField", "AssociateField"):
            w = {"key": key, "type": "related_instance", "label": final_label, "required": required, "props": {}}
        elif comp_type in ("DDPhotoField", "ImageField"):
            w = {"key": key, "type": "image", "label": final_label, "required": required, "props": {"maxCount": 6}}
        elif comp_type in ("DDAttachment", "AttachmentField"):
            w = {"key": key, "type": "file", "label": final_label, "required": required, "props": {"maxCount": 5}}
        elif comp_type in ("SignatureField", "HandWriteField"):
            w = {"key": key, "type": "signature", "label": final_label, "required": required, "props": {}}
        else:
            w = {"key": key, "type": "text", "label": final_label, "required": required, "props": {"placeholder": placeholder or f"请输入{final_label}"}}
            warnings.append(f"控件「{final_label}」（原类型 {comp_type}）已安全降级为单行文本")

        _append_widget(w, raw_id=raw_id)

    for raw_item in raw_items:
        _walk_item(raw_item)

    if not form_schema:
        return convert_dingtalk_form_schema([], warnings)

    summary_fields = [
        str(w["key"])
        for w in form_schema
        if w.get("type") not in ("notice", "image", "file", "signature", "table")
    ][:3]
    return form_schema, id_to_key, summary_fields, True


# ==============================================================================
# 三、钉钉审批流程树 processConfig 转换与人员智能映射
# ==============================================================================

def _make_default_process_model() -> dict[str, Any]:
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
            "childNode": None,
        },
    }


def _build_org_match_index(db: Session) -> dict[str, Any]:
    members = db.scalars(select(OrgMember).where(OrgMember.employment_status != 3)).all()
    by_mobile: dict[str, str] = {}
    by_name: dict[str, str] = {}
    for m in members:
        mob = re.sub(r"[\s\-]+", "", str(m.mobile or ""))
        if mob:
            by_mobile[mob] = m.uid
        nm = str(m.real_name or "").strip()
        if nm:
            by_name[nm] = m.uid

    roles = db.scalars(select(RbacRole).where(RbacRole.status == 1)).all()
    role_by_name: dict[str, str] = {}
    role_by_code: dict[str, str] = {}
    for r in roles:
        role_by_name[r.name.strip().lower()] = r.code
        role_by_code[r.code.strip().lower()] = r.code

    posts = db.scalars(select(OrgPost).where(OrgPost.status == 1)).all()
    post_by_name: dict[str, str] = {}
    for p in posts:
        post_by_name[p.name.strip().lower()] = p.code
        post_by_name[p.code.strip().lower()] = p.code

    return {
        "by_mobile": by_mobile,
        "by_name": by_name,
        "role_by_name": role_by_name,
        "role_by_code": role_by_code,
        "post_by_name": post_by_name,
    }


def _match_role_or_post(label_name: str, org_idx: dict[str, Any]) -> tuple[str, str]:
    clean = (label_name or "").strip().lower()
    if not clean:
        return "", ""
    if clean in org_idx["role_by_name"]:
        return "ROLE", org_idx["role_by_name"][clean]
    if clean in org_idx["role_by_code"]:
        return "ROLE", org_idx["role_by_code"][clean]
    for target_code, aliases in _ROLE_SYNONYMS.items():
        if target_code in org_idx["role_by_code"] and any(a in clean for a in aliases):
            return "ROLE", target_code
    if clean in org_idx["post_by_name"]:
        return "POST", org_idx["post_by_name"][clean]
    return "", ""


def _extract_condition_rules(
    raw_cond_node: dict[str, Any],
    id_to_key: dict[str, str],
) -> list[dict[str, Any]]:
    """提取并转换单个钉钉条件分支节点上的规则列表"""
    props = raw_cond_node.get("properties") if isinstance(raw_cond_node.get("properties"), dict) else {}
    raw_groups = props.get("conditions") or raw_cond_node.get("conditions") or []
    rules_out: list[dict[str, Any]] = []

    def _visit_cond_item(c: Any) -> None:
        if isinstance(c, list):
            for sub in c:
                _visit_cond_item(sub)
            return
        if not isinstance(c, dict):
            return
        param_key = str(c.get("paramKey") or c.get("field") or c.get("id") or "").strip()
        param_label = str(c.get("paramLabel") or "").strip()
        mapped_field = id_to_key.get(param_key) or id_to_key.get(param_key.lower()) or id_to_key.get(param_label) or ""
        if not mapped_field:
            return

        cond_type = str(c.get("type") or "").lower()
        # 区间数字条件（如 lowerBound / upperBound）
        lb = c.get("lowerBound")
        ub = c.get("upperBound")
        if lb not in (None, "") or ub not in (None, ""):
            if lb not in (None, ""):
                rules_out.append({"field": mapped_field, "op": ">=", "value": float(lb) if str(lb).replace(".", "", 1).lstrip("-").isdigit() else lb})
            if ub not in (None, ""):
                rules_out.append({"field": mapped_field, "op": "<=", "value": float(ub) if str(ub).replace(".", "", 1).lstrip("-").isdigit() else ub})
            return

        pvals = c.get("paramValues")
        if isinstance(pvals, list) and pvals:
            clean_vals = [str(v).strip() for v in pvals if str(v).strip()]
            if not clean_vals:
                return
            op_raw = str(c.get("op") or c.get("operator") or "").strip()
            if op_raw in ("==", "!=", ">", ">=", "<", "<=", "in", "contains"):
                rules_out.append({"field": mapped_field, "op": op_raw, "value": clean_vals if op_raw == "in" else clean_vals[0]})
            elif len(clean_vals) == 1:
                rules_out.append({"field": mapped_field, "op": "==", "value": clean_vals[0]})
            else:
                rules_out.append({"field": mapped_field, "op": "in", "value": clean_vals})
            return

        if c.get("value") not in (None, ""):
            op_raw = str(c.get("op") or "==").strip()
            if op_raw not in ("==", "!=", ">", ">=", "<", "<=", "in", "contains", "not_empty"):
                op_raw = "=="
            rules_out.append({"field": mapped_field, "op": op_raw, "value": c.get("value")})
        elif cond_type == "dingtalk_actioner_range_condition":
            # 单值 boundEqual
            be = c.get("boundEqual")
            if be not in (None, ""):
                rules_out.append({"field": mapped_field, "op": "==", "value": be})

    _visit_cond_item(raw_groups)
    return rules_out


def convert_dingtalk_process_config(
    raw_process: Any,
    id_to_key: dict[str, str],
    form_schema: list[dict[str, Any]],
    db: Session,
    warnings: list[str],
) -> tuple[dict[str, Any], bool, dict[str, int]]:
    """将钉钉 processConfig 转换为 SimpleFlow 树形流程模型"""
    stats = {"node_count": 0, "branch_count": 0, "unmatched_assignees": 0, "matched_assignees": 0}
    parsed = _try_json_loads(raw_process)
    if not isinstance(parsed, dict) or not (parsed.get("type") or parsed.get("childNode") or parsed.get("nodeId")):
        default_flow = _make_default_process_model()
        stats["node_count"] = 2
        return default_flow, False, stats

    org_idx = _build_org_match_index(db)
    widget_type_map = {str(w.get("key")): str(w.get("type")) for w in form_schema}
    used_nids: set[str] = set()
    nid_seq = 0

    def _new_nid(raw_id: str, prefix: str) -> str:
        nonlocal nid_seq
        nid_seq += 1
        cand = _SAFE_KEY_RE.sub("_", str(raw_id or "").strip()).strip("_") or f"{prefix}_{nid_seq}"
        if cand in used_nids:
            cand = f"{prefix}_{nid_seq}_{uuid.uuid4().hex[:4]}"
        used_nids.add(cand)
        return cand[:60]

    def _resolve_actioner_props(raw_props: dict[str, Any], node_name: str, is_cc: bool) -> tuple[dict[str, Any], str]:
        rules = raw_props.get("actionerRules") or []
        rule = rules[0] if isinstance(rules, list) and rules and isinstance(rules[0], dict) else {}
        rtype = str(rule.get("type") or "").strip().lower()

        activate = str(raw_props.get("activateType") or "").upper()
        if activate == "ONE_BY_ONE":
            multi_mode = "SEQ"
        elif activate == "OR" or raw_props.get("agreeAll") is False:
            multi_mode = "OR"
        else:
            multi_mode = "AND"

        base_props: dict[str, Any] = {
            "assigneeType": "INITIATOR_SELECT" if is_cc else "DEPT_LEADER",
            "multiMode": multi_mode,
            "emptyAction": "TO_ADMIN",
        }
        if is_cc:
            base_props["allowInitiatorAdd"] = True

        final_name = node_name
        if rtype == "target_management":
            level = max(1, int(rule.get("level") or 1))
            base_props["assigneeType"] = "DEPT_LEADER"
            base_props["leaderLevel"] = level
        elif rtype == "target_managers":
            base_props["assigneeType"] = "CONTINUOUS_LEADERS"
            base_props["maxLevel"] = max(1, int(rule.get("level") or 3))
        elif rtype == "target_select":
            base_props["assigneeType"] = "INITIATOR_SELECT"
            base_props["selectMultiple"] = bool(rule.get("multi") == 1 or rule.get("selectScope") == "multi")
        elif rtype == "target_originator":
            base_props["assigneeType"] = "INITIATOR_SELF"
        elif rtype in ("target_contacts", "target_form"):
            fk = str(rule.get("formField") or rule.get("key") or "").strip()
            mapped_fk = id_to_key.get(fk) or id_to_key.get(fk.lower()) or ""
            if mapped_fk and widget_type_map.get(mapped_fk) == "member":
                base_props["assigneeType"] = "FORM_MEMBER"
                base_props["formField"] = mapped_fk
            elif mapped_fk and widget_type_map.get(mapped_fk) == "dept":
                base_props["assigneeType"] = "FORM_DEPT_LEADER"
                base_props["formField"] = mapped_fk
            else:
                base_props["assigneeType"] = "INITIATOR_SELECT"
                stats["unmatched_assignees"] += 1
        elif rtype == "target_label":
            lbl_names = str(rule.get("labelNames") or rule.get("labelName") or "").strip()
            first_lbl = re.split(r"[,，、;]", lbl_names)[0].strip() if lbl_names else ""
            match_kind, match_code = _match_role_or_post(first_lbl, org_idx)
            if match_kind == "ROLE":
                base_props["assigneeType"] = "ROLE"
                base_props["roleCodes"] = [match_code]
                stats["matched_assignees"] += 1
            elif match_kind == "POST":
                base_props["assigneeType"] = "POST"
                base_props["postCodes"] = [match_code]
                stats["matched_assignees"] += 1
            else:
                base_props["assigneeType"] = "INITIATOR_SELECT"
                if first_lbl:
                    final_name = f"{node_name} [原角色: {first_lbl}]"
                    warnings.append(f"节点「{node_name}」原钉钉角色「{first_lbl}」未匹配，已暂设为发起人自选")
                stats["unmatched_assignees"] += 1
        elif rtype == "target_approval":
            approvals = rule.get("approvals") or []
            matched_uids: list[str] = []
            unmatched_names: list[str] = []
            for ap in approvals:
                if not isinstance(ap, dict):
                    continue
                ap_mob = re.sub(r"[\s\-]+", "", str(ap.get("mobile") or ap.get("phone") or ""))
                ap_name = str(ap.get("userName") or ap.get("name") or "").strip()
                uid = org_idx["by_mobile"].get(ap_mob) if ap_mob else None
                if not uid and ap_name:
                    uid = org_idx["by_name"].get(ap_name)
                if uid:
                    if uid not in matched_uids:
                        matched_uids.append(uid)
                    stats["matched_assignees"] += 1
                else:
                    if ap_name:
                        unmatched_names.append(ap_name)
                    stats["unmatched_assignees"] += 1
            if matched_uids:
                base_props["assigneeType"] = "USERS"
                base_props["userIds"] = matched_uids
                if unmatched_names:
                    final_name = f"{node_name} [待补: {'、'.join(unmatched_names[:3])}]"
                    warnings.append(f"节点「{node_name}」部分原审批人（{'、'.join(unmatched_names[:5])}）暂未建号，已保留其余匹配人")
            else:
                base_props["assigneeType"] = "INITIATOR_SELECT"
                hint_txt = "、".join(unmatched_names[:3]) if unmatched_names else "原钉钉指定人"
                final_name = f"{node_name} [原: {hint_txt}]"
                warnings.append(f"节点「{node_name}」原审批人（{hint_txt}）暂未在本系统建号，已暂设为发起人自选并保留原名备注")
        else:
            if not is_cc:
                base_props["assigneeType"] = "DEPT_LEADER"
                base_props["leaderLevel"] = 1
            else:
                base_props["assigneeType"] = "INITIATOR_SELECT"

        return base_props, final_name[:120]

    def _walk(raw_node: Any) -> dict[str, Any] | None:
        if not isinstance(raw_node, dict):
            return None
        ntype_raw = str(raw_node.get("type") or "").strip().lower()
        nname = str(raw_node.get("name") or "").strip()
        raw_props = raw_node.get("properties") if isinstance(raw_node.get("properties"), dict) else {}
        nid = _new_nid(str(raw_node.get("nodeId") or raw_node.get("id") or ""), ntype_raw or "node")
        child = _walk(raw_node.get("childNode"))

        if ntype_raw in ("start", "root"):
            stats["node_count"] += 1
            return {
                "id": nid,
                "type": "START",
                "name": nname or "发起人",
                "props": {"initiatorScope": {"type": "ALL"}},
                "childNode": child,
            }

        if ntype_raw in ("approver", "audit", "deal"):
            stats["node_count"] += 1
            node_props, final_name = _resolve_actioner_props(raw_props, nname or "审批人", is_cc=False)
            return {
                "id": nid,
                "type": "APPROVAL",
                "name": final_name,
                "props": node_props,
                "childNode": child,
            }

        if ntype_raw in ("notifier", "cc", "copy"):
            stats["node_count"] += 1
            node_props, final_name = _resolve_actioner_props(raw_props, nname or "抄送人", is_cc=True)
            return {
                "id": nid,
                "type": "CC",
                "name": final_name,
                "props": node_props,
                "childNode": child,
            }

        if ntype_raw == "route":
            raw_conds = raw_node.get("conditionNodes") or []
            converted_conds: list[dict[str, Any]] = []
            for idx_c, rc in enumerate(raw_conds):
                if not isinstance(rc, dict):
                    continue
                cid = _new_nid(str(rc.get("nodeId") or ""), f"cond_{idx_c + 1}")
                cname = str(rc.get("name") or f"条件{idx_c + 1}").strip()
                cchild = _walk(rc.get("childNode"))
                extracted_rules = _extract_condition_rules(rc, id_to_key)
                is_default = (idx_c == len(raw_conds) - 1 and not extracted_rules) or bool(
                    (rc.get("properties") or {}).get("isDefault")
                )
                if not extracted_rules and not is_default:
                    # 钉钉原条件引用了无法映射的外部部门 ID 等，降级为默认兜底或跳过空分支
                    is_default = True
                    warnings.append(f"条件分支「{cname}」含未映射的钉钉部门/外部规则，已调整为兜底分支请核对")
                converted_conds.append(
                    {
                        "id": cid,
                        "type": "CONDITION",
                        "name": cname,
                        "priority": idx_c + 1,
                        "props": {
                            "isDefault": is_default,
                            "groupsLogic": "AND",
                            "groups": [] if is_default else [{"logic": "AND", "rules": extracted_rules}],
                        },
                        "childNode": cchild,
                    }
                )

            if len(converted_conds) >= 2:
                if not any((c.get("props") or {}).get("isDefault") for c in converted_conds):
                    converted_conds.append(
                        {
                            "id": _new_nid("", "cond_default"),
                            "type": "CONDITION",
                            "name": "其他情况（默认）",
                            "priority": len(converted_conds) + 1,
                            "props": {"isDefault": True, "groupsLogic": "AND", "groups": []},
                            "childNode": None,
                        }
                    )
                stats["branch_count"] += 1
                stats["node_count"] += 1
                return {
                    "id": nid,
                    "type": "EXCLUSIVE_BRANCH",
                    "name": nname or "条件分支",
                    "conditionNodes": converted_conds,
                    "childNode": child,
                }
            # 若有效分支不足 2 条，直接顺接子节点避免触发分支数校验报错
            return child

        return child

    root = _walk(parsed)
    if not root or root.get("type") != "START":
        root = {
            "id": "node_root",
            "type": "START",
            "name": "发起人",
            "props": {"initiatorScope": {"type": "ALL"}},
            "childNode": root,
        }

    # 用现有 validator 做一次严格自检，若仍无审批节点或结构异常则安全兜底
    errors = validate_template_definition(form_schema, root)
    if errors:
        warnings.append(f"原流程树存在不兼容节点（{errors[0]}），已自动回退为「发起人 → 直属主管审批」")
        return _make_default_process_model(), False, {"node_count": 2, "branch_count": 0, "unmatched_assignees": stats["unmatched_assignees"], "matched_assignees": stats["matched_assignees"]}

    return root, True, stats


# ==============================================================================
# 四、统一预览构建器（兼容 JSON/HAR 解析与 OpenAPI 拉取）
# ==============================================================================

def _build_stable_code(process_code: str, name: str) -> str:
    if process_code:
        cleaned = _SAFE_KEY_RE.sub("_", process_code.strip()).strip("_").lower()
        if cleaned:
            return f"dt_{cleaned[:48]}"
    digest = hashlib.md5(name.encode("utf-8")).hexdigest()[:10]
    return f"dt_{digest}"


def build_dingtalk_import_preview(
    raw_templates: list[dict[str, Any]],
    db: Session,
) -> dict[str, Any]:
    existing_tpls = db.scalars(select(WfTemplate)).all()
    existing_by_code = {t.code: t for t in existing_tpls}
    existing_by_name: dict[str, WfTemplate] = {}
    for t in existing_tpls:
        existing_by_name.setdefault(t.name.strip(), t)

    items_out: list[dict[str, Any]] = []
    categories_seen: dict[str, dict[str, Any]] = {}
    full_schema_cnt = 0
    full_process_cnt = 0
    unmatched_total = 0

    for raw in raw_templates:
        name = str(raw.get("name") or "").strip()
        if not name:
            continue
        category = str(raw.get("category") or "其他").strip() or "其他"
        pcode = str(raw.get("processCode") or "").strip()
        desc = str(raw.get("description") or "").strip()
        code = _build_stable_code(pcode, name)

        warnings: list[str] = []
        form_schema, id_to_key, summary_fields, has_full_schema = convert_dingtalk_form_schema(
            raw.get("items") or [],
            warnings,
        )
        process_model, has_full_process, pstats = convert_dingtalk_process_config(
            raw.get("processConfig"),
            id_to_key,
            form_schema,
            db,
            warnings,
        )
        icon, color = _infer_icon_and_color(category, name)
        recommended, skip_reason = _compute_recommendation(category, name)

        if has_full_schema:
            full_schema_cnt += 1
        if has_full_process:
            full_process_cnt += 1
        unmatched_total += pstats["unmatched_assignees"]

        conflict_tpl = existing_by_code.get(code) or existing_by_name.get(name)
        conflict_info = None
        if conflict_tpl:
            conflict_info = {
                "template_id": conflict_tpl.id,
                "name": conflict_tpl.name,
                "code": conflict_tpl.code,
                "is_builtin": bool(conflict_tpl.is_builtin == 1),
            }

        cat_entry = categories_seen.setdefault(
            category,
            {"name": category, "total": 0, "recommended": 0},
        )
        cat_entry["total"] += 1
        if recommended:
            cat_entry["recommended"] += 1

        items_out.append(
            {
                "key": code,
                "process_code": pcode,
                "code": code,
                "name": name,
                "category": category,
                "icon": icon,
                "color": color,
                "description": desc or f"从钉钉迁移导入（{category}）",
                "recommended": recommended,
                "skip_reason": skip_reason,
                "has_full_schema": has_full_schema,
                "has_full_process": has_full_process,
                "field_count": len([w for w in form_schema if w.get("type") != "notice"]),
                "field_labels": [str(w.get("label") or w.get("key")) for w in form_schema if w.get("type") != "notice"][:20],
                "node_count": pstats["node_count"],
                "branch_count": pstats["branch_count"],
                "unmatched_assignees": pstats["unmatched_assignees"],
                "matched_assignees": pstats["matched_assignees"],
                "conflict": conflict_info,
                "warnings": warnings,
                "summary_fields": summary_fields,
                "form_schema": form_schema,
                "process_model": process_model,
            }
        )

    return {
        "summary": {
            "category_count": len(categories_seen),
            "template_count": len(items_out),
            "recommended_count": sum(1 for x in items_out if x["recommended"]),
            "full_schema_count": full_schema_cnt,
            "full_process_count": full_process_cnt,
            "unmatched_assignee_nodes": unmatched_total,
        },
        "categories": list(categories_seen.values()),
        "items": items_out,
    }


# ==============================================================================
# 五、钉钉开放平台在线拉取（备用通道：AppKey + AppSecret）
# ==============================================================================

def fetch_dingtalk_templates_via_openapi(
    app_key: str,
    app_secret: str,
) -> list[dict[str, Any]]:
    ak = app_key.strip()
    sec = app_secret.strip()
    if not ak or not sec:
        raise ValueError("请输入完整的钉钉企业内部应用 AppKey 和 AppSecret")

    with httpx.Client(timeout=20.0) as client:
        # 1. 获取企业内部应用 accessToken
        tok_resp = client.post(
            "https://api.dingtalk.com/v1.0/oauth2/accessToken",
            json={"appKey": ak, "appSecret": sec},
        )
        if tok_resp.status_code != 200:
            raise ValueError(f"获取钉钉 accessToken 失败（HTTP {tok_resp.status_code}）：{tok_resp.text[:200]}")
        access_token = str((tok_resp.json() or {}).get("accessToken") or "").strip()
        if not access_token:
            raise ValueError("钉钉未返回有效的 accessToken，请检查 AppKey / AppSecret 是否正确")

        headers = {"x-acs-dingtalk-access-token": access_token}
        raw_templates: list[dict[str, Any]] = []
        seen_codes: set[str] = set()

        # 2. 分页拉取模板列表（旧版 topapi 可不传 userid 获取企业全部可管理模板）
        offset = 0
        for _ in range(20):
            list_resp = client.post(
                f"https://oapi.dingtalk.com/topapi/process/listbyuserid?access_token={access_token}",
                json={"offset": offset, "size": 100},
            )
            if list_resp.status_code != 200:
                break
            data = list_resp.json() or {}
            res_obj = data.get("result") or {}
            plist = res_obj.get("process_list") or []
            for p in plist:
                pcode = str(p.get("process_code") or "").strip()
                pname = str(p.get("name") or "").strip()
                if not pcode or pcode in seen_codes:
                    continue
                seen_codes.add(pcode)
                raw_templates.append(
                    {
                        "processCode": pcode,
                        "name": pname or pcode,
                        "category": str(p.get("group_name") or "其他").strip() or "其他",
                        "description": str(p.get("memo") or "").strip(),
                        "items": [],
                    }
                )
            next_off = res_obj.get("next_cursor")
            if not next_off or next_off == offset or len(plist) < 100:
                break
            offset = int(next_off)

        # 3. 逐个拉取表单 schemaContent
        for tpl in raw_templates:
            pcode = tpl["processCode"]
            try:
                sc_resp = client.get(
                    "https://api.dingtalk.com/v1.0/workflow/forms/schemas/processCodes",
                    params={"processCode": pcode},
                    headers=headers,
                )
                if sc_resp.status_code == 200:
                    sc_json = (sc_resp.json() or {}).get("result") or {}
                    content_obj = _try_json_loads(sc_json.get("schemaContent") or sc_json.get("content"))
                    if isinstance(content_obj, dict) and isinstance(content_obj.get("items"), list):
                        tpl["items"] = content_obj["items"]
                    if not tpl.get("name") and sc_json.get("name"):
                        tpl["name"] = str(sc_json["name"]).strip()
            except Exception as exc:
                logger.warning("拉取钉钉模板 %s 表单结构失败: %s", pcode, exc)

        if not raw_templates:
            raise ValueError("未从钉钉开放平台拉取到任何审批模板，请确认应用已开通「工作流模板读权限（Workflow.Form.Read）」")

        return raw_templates


# ==============================================================================
# 六、批量落库提交（自动建分类、防重冲突处理、内置示例模板停用）
# ==============================================================================

def commit_dingtalk_templates(
    db: Session,
    items: list[dict[str, Any]],
    operator_name: str,
    default_status: int = 0,
    conflict_mode: str = "overwrite",
    disable_replaced_builtin: bool = True,
) -> dict[str, Any]:
    created_categories: list[str] = []
    created_count = 0
    updated_count = 0
    skipped_count = 0
    disabled_builtins: list[str] = []
    failed_items: list[dict[str, str]] = []

    cats = db.scalars(select(WfCategory).order_by(WfCategory.sort_order.asc(), WfCategory.id.asc())).all()
    cat_by_name: dict[str, WfCategory] = {c.name.strip(): c for c in cats}
    max_sort = max((c.sort_order for c in cats), default=0)

    def _ensure_category(cat_name: str) -> WfCategory:
        nonlocal max_sort
        clean = (cat_name or "其他").strip()[:64] or "其他"
        if clean in cat_by_name:
            return cat_by_name[clean]
        max_sort += 1
        code = f"dt_cat_{hashlib.md5(clean.encode('utf-8')).hexdigest()[:8]}"
        if db.scalars(select(WfCategory).where(WfCategory.code == code)).first():
            code = f"dt_cat_{uuid.uuid4().hex[:8]}"
        new_cat = WfCategory(code=code, name=clean, icon="folder", sort_order=max_sort)
        db.add(new_cat)
        db.flush()
        cat_by_name[clean] = new_cat
        created_categories.append(clean)
        return new_cat

    for raw in items:
        name = str(raw.get("name") or "").strip()[:120]
        if not name:
            continue
        cat_name = str(raw.get("category") or "其他").strip() or "其他"
        form_schema = raw.get("form_schema") or []
        process_model = raw.get("process_model") or _make_default_process_model()

        val_errors = validate_template_definition(form_schema, process_model)
        if val_errors:
            failed_items.append({"name": name, "reason": "；".join(val_errors)})
            continue

        cat = _ensure_category(cat_name)
        base_code = _clean_key(str(raw.get("code") or _build_stable_code(str(raw.get("process_code") or ""), name)), f"dt_{uuid.uuid4().hex[:8]}")

        existing_code_tpl = db.scalars(select(WfTemplate).where(WfTemplate.code == base_code)).first()
        same_name_tpls = db.scalars(select(WfTemplate).where(WfTemplate.name == name)).all()
        builtin_dup = next((t for t in same_name_tpls if t.is_builtin == 1), None)
        custom_dup = existing_code_tpl or next((t for t in same_name_tpls if t.is_builtin == 0), None)

        icon = str(raw.get("icon") or "file-check").strip() or "file-check"
        color = str(raw.get("color") or "#4A90E2").strip() or "#4A90E2"
        desc = str(raw.get("description") or f"从钉钉迁移导入（{cat_name}）").strip()[:255]
        summary_fields = list(raw.get("summary_fields") or [])[:3]
        settings_payload = {
            "allowWithdraw": True,
            "autoDeduplicate": True,
            "initiatorAutoPass": False,
            "requireSignature": False,
            "enablePrint": True,
        }

        if conflict_mode == "skip" and (custom_dup or builtin_dup):
            skipped_count += 1
            continue

        if conflict_mode == "overwrite" and custom_dup:
            custom_dup.name = name
            custom_dup.category_id = cat.id
            custom_dup.icon = icon
            custom_dup.color = color
            custom_dup.description = desc
            custom_dup.latest_version += 1
            custom_dup.updated_by = operator_name
            db.add(
                WfTemplateVersion(
                    template_id=custom_dup.id,
                    version=custom_dup.latest_version,
                    form_schema_json=dumps_json(form_schema),
                    process_model_json=dumps_json(process_model),
                    summary_fields_json=dumps_json(summary_fields),
                    publish_note=f"由 {operator_name} 从钉钉重新导入覆盖（v{custom_dup.latest_version}）",
                    created_by=operator_name,
                )
            )
            updated_count += 1
        else:
            final_code = base_code
            if db.scalars(select(WfTemplate).where(WfTemplate.code == final_code)).first():
                final_code = f"{base_code[:40]}_{uuid.uuid4().hex[:6]}"
            new_tpl = WfTemplate(
                code=final_code,
                name=name,
                icon=icon,
                color=color,
                category_id=cat.id,
                description=desc,
                latest_version=1,
                visible_scope_json=dumps_json({"type": "ALL", "values": []}),
                settings_json=dumps_json(settings_payload),
                is_builtin=0,
                status=1 if int(default_status) == 1 else 0,
                sort_order=20,
                updated_by=operator_name,
            )
            db.add(new_tpl)
            db.flush()
            db.add(
                WfTemplateVersion(
                    template_id=new_tpl.id,
                    version=1,
                    form_schema_json=dumps_json(form_schema),
                    process_model_json=dumps_json(process_model),
                    summary_fields_json=dumps_json(summary_fields),
                    publish_note=f"由 {operator_name} 从钉钉迁移导入（初始状态：{'已启用' if int(default_status) == 1 else '待核对/已停用'}）",
                    created_by=operator_name,
                )
            )
            created_count += 1

        # 导入企业真实同名模板后，可选自动停用系统自带示例模板，避免员工端出现重复入口
        if disable_replaced_builtin and builtin_dup and builtin_dup.status == 1:
            builtin_dup.status = 0
            disabled_builtins.append(builtin_dup.name)

    db.commit()
    return {
        "created_categories": created_categories,
        "created_count": created_count,
        "updated_count": updated_count,
        "skipped_count": skipped_count,
        "disabled_builtins": disabled_builtins,
        "failed_items": failed_items,
    }
