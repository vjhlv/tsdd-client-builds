"""
动态表单衍生值权威计算（日期区间时长、明细子表自动求和、人民币大写）
与安全结构化条件分支求值引擎（零 eval 注入风险）
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any


CN_NUMS = "零壹贰叁肆伍陆柒捌玖"
CN_INT_RADICE = ["", "拾", "佰", "仟"]
CN_INT_UNITS = ["", "万", "亿", "兆"]
CN_DEC_UNITS = ["角", "分"]


def amount_to_chinese_upper(value: Any) -> str:
    """将金额数值转换为标准财务人民币大写，例如 2580.5 -> 贰仟伍佰捌拾元伍角"""
    try:
        dec = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return ""
    if dec < 0:
        return "负" + amount_to_chinese_upper(-dec)
    if dec == 0:
        return "零元整"

    integer_num = int(dec)
    decimal_num = int((dec - Decimal(integer_num)) * 100)

    chinese_str = ""
    if integer_num > 0:
        zero_count = 0
        int_str = str(integer_num)
        int_len = len(int_str)
        for i, ch in enumerate(int_str):
            n = int(ch)
            p = int_len - i - 1
            q = p // 4
            m = p % 4
            if n == 0:
                zero_count += 1
            else:
                if zero_count > 0:
                    chinese_str += CN_NUMS[0]
                zero_count = 0
                chinese_str += CN_NUMS[n] + CN_INT_RADICE[m]
            if m == 0 and zero_count < 4:
                chinese_str += CN_INT_UNITS[q]
        chinese_str += "元"

    if decimal_num == 0:
        chinese_str += "整"
    else:
        jiao = decimal_num // 10
        fen = decimal_num % 10
        if jiao > 0:
            chinese_str += CN_NUMS[jiao] + CN_DEC_UNITS[0]
        elif integer_num > 0 and fen > 0:
            chinese_str += CN_NUMS[0]
        if fen > 0:
            chinese_str += CN_NUMS[fen] + CN_DEC_UNITS[1]

    return chinese_str


def _parse_dt(val: Any) -> datetime | None:
    if not val or not isinstance(val, str):
        return None
    s = val.strip().replace("T", " ").replace("/", "-")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def enrich_and_validate_form_data(
    form_schema: list[dict[str, Any]],
    raw_data: dict[str, Any],
    strict_required: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """
    根据动态表单 JSON Schema 校验必填项，并自动计算衍生字段：
    - date_range: 若配置了 durationField / unit(day|hour)，自动计算时长写入 data[durationField]
    - money: 自动生成 data[f"{key}_upper"] 人民币大写
    - table (明细子表): 自动汇总配置了 summary=True 的数字/金额列，写入 data[summaryField] 或 data[f"{key}_total"]
    """
    data = dict(raw_data or {})
    errors: list[str] = []

    for widget in form_schema or []:
        key = str(widget.get("key") or "").strip()
        wtype = str(widget.get("type") or "text").strip()
        label = str(widget.get("label") or key)
        required = bool(widget.get("required", False))
        props = widget.get("props") or {}
        if not key or wtype == "notice":
            continue

        val = data.get(key)

        if wtype == "date_range":
            # 支持 ["2026-12-18 09:00", "2026-12-19 18:00"] 或 {"start": ..., "end": ...}
            start_s, end_s = "", ""
            if isinstance(val, list) and len(val) >= 2:
                start_s, end_s = str(val[0] or ""), str(val[1] or "")
            elif isinstance(val, dict):
                start_s, end_s = str(val.get("start") or ""), str(val.get("end") or "")
            dt1, dt2 = _parse_dt(start_s), _parse_dt(end_s)
            if dt1 and dt2:
                if dt2 < dt1:
                    errors.append(f"「{label}」结束时间不能早于开始时间")
                else:
                    unit = str(props.get("unit") or "day")
                    diff_hours = max(0.0, (dt2 - dt1).total_seconds() / 3600.0)
                    if unit == "hour":
                        dur = round(diff_hours, 1)
                    else:
                        # 如果是纯日期格式按自然天(+1)，带时间若 <24h 按 0.5 天步进折算
                        if len(start_s.strip()) <= 10 and len(end_s.strip()) <= 10:
                            dur = float((dt2.date() - dt1.date()).days + 1)
                        else:
                            raw_days = diff_hours / 24.0
                            dur = max(0.5, round(raw_days * 2) / 2.0)
                    dur_field = str(props.get("durationField") or "").strip()
                    if dur_field and (data.get(dur_field) in (None, "", 0)):
                        data[dur_field] = dur
                    data[f"{key}_duration"] = dur

        elif wtype == "money":
            if val not in (None, ""):
                try:
                    num = round(float(val), 2)
                    data[key] = num
                    data[f"{key}_upper"] = amount_to_chinese_upper(num)
                except (ValueError, TypeError):
                    errors.append(f"「{label}」金额格式不正确")

        elif wtype == "number":
            if val not in (None, ""):
                try:
                    fval = float(val)
                    data[key] = int(fval) if fval.is_integer() else round(fval, 2)
                except (ValueError, TypeError):
                    errors.append(f"「{label}」数字格式不正确")

        elif wtype == "table":
            rows = val if isinstance(val, list) else []
            columns = props.get("columns") or []
            col_sums: dict[str, float] = {}
            for row_idx, row in enumerate(rows):
                if not isinstance(row, dict):
                    continue
                # 支持行内数量*单价自动算小计
                qty_col = props.get("rowMultiplyQty")
                price_col = props.get("rowMultiplyPrice")
                sub_col = props.get("rowMultiplyTarget")
                if qty_col and price_col and sub_col:
                    try:
                        q = float(row.get(qty_col) or 0)
                        p = float(row.get(price_col) or 0)
                        row[sub_col] = round(q * p, 2)
                    except (ValueError, TypeError):
                        pass

                for col in columns:
                    ckey = str(col.get("key") or "")
                    clabel = str(col.get("label") or ckey)
                    ctype = str(col.get("type") or "text")
                    if strict_required and col.get("required") and row.get(ckey) in (None, "", []):
                        errors.append(f"「{label}」第 {row_idx + 1} 行缺少必填项「{clabel}」")
                    if ctype in ("number", "money") and col.get("summary"):
                        try:
                            col_sums[ckey] = round(col_sums.get(ckey, 0.0) + float(row.get(ckey) or 0), 2)
                        except (ValueError, TypeError):
                            pass

            summary_field = str(props.get("summaryField") or "").strip()
            if col_sums:
                primary_sum = next(iter(col_sums.values()))
                data[f"{key}_total"] = primary_sum
                data[f"{key}_total_upper"] = amount_to_chinese_upper(primary_sum)
                if summary_field:
                    data[summary_field] = primary_sum
                    data[f"{summary_field}_upper"] = amount_to_chinese_upper(primary_sum)

        if strict_required and required:
            cur = data.get(key)
            is_missing = cur is None or cur == "" or cur == [] or cur == {}
            if wtype == "date_range" and isinstance(cur, list):
                is_missing = len(cur) < 2 or not cur[0] or not cur[1]
            if is_missing:
                errors.append(f"请填写必填项「{label}」")

    return data, errors


def extract_summary_items(
    form_schema: list[dict[str, Any]],
    form_data: dict[str, Any],
    summary_fields: list[str] | None = None,
) -> list[dict[str, str]]:
    """提取最多 3 个关键摘要字段用于列表与 IM 审批通知卡片展示"""
    schema_map = {str(w.get("key")): w for w in (form_schema or []) if w.get("key")}
    keys = list(summary_fields or [])
    if not keys:
        keys = [
            str(w.get("key"))
            for w in (form_schema or [])
            if w.get("key") and w.get("type") not in ("notice", "image", "file", "signature", "table")
        ][:3]

    items: list[dict[str, str]] = []
    for k in keys:
        w = schema_map.get(k)
        label = str(w.get("label")) if w else k
        raw = form_data.get(k)
        if raw in (None, "", [], {}):
            continue
        wtype = str(w.get("type")) if w else "text"
        if wtype == "date_range" and isinstance(raw, list) and len(raw) >= 2:
            disp = f"{raw[0]} 至 {raw[1]}"
        elif wtype == "money":
            disp = f"¥{float(raw):,.2f}"
        elif isinstance(raw, list):
            disp = "、".join(str(x) for x in raw[:4])
        else:
            disp = str(raw)
        if len(disp) > 48:
            disp = disp[:45] + "..."
        items.append({"label": label, "value": disp})
        if len(items) >= 3:
            break
    return items


def _to_number(val: Any) -> float | None:
    if isinstance(val, bool) or val is None or val == "":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def eval_single_rule(rule: dict[str, Any], variables: dict[str, Any]) -> bool:
    field_key = str(rule.get("field") or "").strip()
    op = str(rule.get("op") or "==").strip().lower()
    expected = rule.get("value")

    actual = variables.get(field_key)

    if op == "is_empty":
        return actual in (None, "", [], {})
    if op == "not_empty":
        return actual not in (None, "", [], {})

    num_actual = _to_number(actual)
    num_expected = _to_number(expected)

    if op in (">", ">=", "<", "<="):
        if num_actual is None or num_expected is None:
            return False
        if op == ">":
            return num_actual > num_expected
        if op == ">=":
            return num_actual >= num_expected
        if op == "<":
            return num_actual < num_expected
        return num_actual <= num_expected

    if op in ("==", "eq", "="):
        if num_actual is not None and num_expected is not None:
            return abs(num_actual - num_expected) < 1e-9
        return str(actual or "") == str(expected or "")

    if op in ("!=", "neq", "<>"):
        if num_actual is not None and num_expected is not None:
            return abs(num_actual - num_expected) >= 1e-9
        return str(actual or "") != str(expected or "")

    if op == "in":
        exp_list = expected if isinstance(expected, list) else [x.strip() for x in str(expected or "").split(",") if x.strip()]
        if isinstance(actual, (list, set)):
            return any(str(a) in {str(e) for e in exp_list} for a in actual)
        return str(actual or "") in {str(e) for e in exp_list}

    if op == "not_in":
        return not eval_single_rule({**rule, "op": "in"}, variables)

    if op == "contains":
        if isinstance(actual, (list, set)):
            return str(expected) in {str(a) for a in actual}
        return str(expected or "") in str(actual or "")

    return False


def evaluate_condition_node(cond_props: dict[str, Any], variables: dict[str, Any]) -> bool:
    """
    求值企业微信/wflow 风格的双层条件组：
    props = {
      "isDefault": false,
      "groupsLogic": "AND" | "OR",
      "groups": [
        { "logic": "AND" | "OR", "rules": [ { "field": "days", "op": ">", "value": 3 } ] }
      ]
    }
    """
    if cond_props.get("isDefault"):
        return True

    groups = cond_props.get("groups") or []
    if not groups:
        # 兼容简化版单层 rules
        simple_rules = cond_props.get("rules") or []
        if not simple_rules:
            return False
        logic = str(cond_props.get("logic") or "AND").upper()
        results = [eval_single_rule(r, variables) for r in simple_rules]
        return all(results) if logic == "AND" else any(results)

    groups_logic = str(cond_props.get("groupsLogic") or "AND").upper()
    group_results: list[bool] = []
    for grp in groups:
        rules = grp.get("rules") or []
        if not rules:
            continue
        g_logic = str(grp.get("logic") or "AND").upper()
        r_res = [eval_single_rule(r, variables) for r in rules]
        group_results.append(all(r_res) if g_logic == "AND" else any(r_res))

    if not group_results:
        return False
    return all(group_results) if groups_logic == "AND" else any(group_results)
