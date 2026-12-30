"""
钉钉 OA 审批模板批量迁移导入（JSON 采集包 / 浏览器 HAR / OpenAPI 拉取 / 批量落库与真实发起流转）自动化测试
"""

from __future__ import annotations

import json
from fastapi.testclient import TestClient

from enpu_oa.routers import workflow_router


def _sample_dingtalk_export_payload() -> dict:
    return {
        "format": "enpu_dingtalk_export_v1",
        "templates": [
            {
                "processCode": "PROC-DRUG-DAMAGE-001",
                "name": "报损药品操作流程",
                "category": "质管",
                "description": "医药仓储及门店报损药品审批",
                "items": [
                    {
                        "componentName": "TextField",
                        "props": {"id": "TextField_reason", "label": "报损原因", "required": True},
                    },
                    {
                        "componentName": "TableField",
                        "props": {"id": "TableField_drugs", "label": "报损药品明细", "required": True},
                        "children": [
                            {"componentName": "TextField", "props": {"id": "drug_name", "label": "药品名称", "required": True}},
                            {"componentName": "NumberField", "props": {"id": "drug_qty", "label": "数量", "required": True}},
                            {"componentName": "MoneyField", "props": {"id": "drug_amt", "label": "损失金额", "required": True}},
                        ],
                    },
                ],
                "processConfig": {
                    "type": "start",
                    "nodeId": "sid-start",
                    "childNode": {
                        "type": "approver",
                        "nodeId": "node-leader",
                        "name": "质管主管",
                        "properties": {
                            "activateType": "AND",
                            "actionerRules": [{"type": "target_management", "level": 1}],
                        },
                        "childNode": None,
                    },
                },
            },
            {
                "processCode": "PROC-SALES-PAY-002",
                "name": "商业销售每日单品兑付流程",
                "category": "销售/业务",
                "items": [
                    {
                        "componentName": "MoneyField",
                        "props": {"id": "MoneyField_total", "label": "兑付金额", "required": True},
                    },
                    {
                        "componentName": "DDDateRangeField",
                        "props": {"id": "DateRange_period", "label": ["开始时间", "结束时间"], "unit": "day", "required": False},
                    },
                ],
                "processConfig": {
                    "type": "start",
                    "nodeId": "start_pay",
                    "childNode": {
                        "type": "route",
                        "nodeId": "route_amt",
                        "conditionNodes": [
                            {
                                "type": "condition",
                                "nodeId": "cond_big",
                                "name": "金额大于等于5000",
                                "properties": {
                                    "conditions": [
                                        [{"paramKey": "MoneyField_total", "lowerBound": 5000}]
                                    ]
                                },
                                "childNode": {
                                    "type": "approver",
                                    "nodeId": "node_wang",
                                    "name": "财务复核",
                                    "properties": {
                                        "activateType": "ONE_BY_ONE",
                                        "actionerRules": [
                                            {
                                                "type": "target_approval",
                                                "approvals": [{"userName": "未建号王会计", "mobile": "13999998888"}],
                                            }
                                        ],
                                    },
                                },
                            },
                            {
                                "type": "condition",
                                "nodeId": "cond_small",
                                "name": "其他情况",
                                "properties": {"isDefault": True},
                                "childNode": {
                                    "type": "approver",
                                    "nodeId": "node_matched",
                                    "name": "销售专员复核",
                                    "properties": {
                                        "activateType": "OR",
                                        "actionerRules": [
                                            {
                                                "type": "target_approval",
                                                "approvals": [{"userName": "已建号李经理", "mobile": "13800007777"}],
                                            }
                                        ],
                                    },
                                },
                            },
                        ],
                    },
                },
            },
            {
                "processCode": "PROC-LEAVE-003",
                "name": "请假申请",
                "category": "出勤休假",
                "items": [
                    {"componentName": "DDHolidayField", "props": {"id": "holiday_1", "label": "请假套件", "required": True}}
                ],
            },
            {
                "processCode": "PROC-SMART-FIN-004",
                "name": "应收坏账",
                "category": "智能财务",
                "items": [],
            },
        ],
    }


def test_dingtalk_import_rbac_parse_har_commit_and_submit(client: TestClient, admin_headers, make_headers, monkeypatch):
    # 0. 创建普通员工与一名已建号匹配审批人
    r_emp = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={"uid": "u_dt_regular", "real_name": "普通员工小张", "mobile": "13800006666"},
    )
    assert r_emp.status_code == 200
    r_mgr = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={"uid": "u_dt_li", "real_name": "已建号李经理", "mobile": "13800007777"},
    )
    assert r_mgr.status_code == 200
    emp_hdrs = make_headers("u_dt_regular")

    # 1. 普通员工无设计权限 -> 403
    assert client.post("/v1/oa/dingtalk/parse", headers=emp_hdrs, json={}).status_code == 403
    assert client.post("/v1/oa/dingtalk/fetch-openapi", headers=emp_hdrs, json={"app_key": "a", "app_secret": "b"}).status_code == 403
    assert client.post("/v1/oa/dingtalk/commit", headers=emp_hdrs, json={"items": []}).status_code == 403

    # 2. 解析标准采集 JSON 包（multipart 上传）
    payload = _sample_dingtalk_export_payload()
    r_parse = client.post(
        "/v1/oa/dingtalk/parse",
        headers=admin_headers,
        files={"file": ("dingtalk.json", json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json")},
    )
    assert r_parse.status_code == 200, r_parse.text
    parsed = r_parse.json()
    assert parsed["summary"]["template_count"] == 4
    assert parsed["summary"]["category_count"] == 4
    assert parsed["summary"]["recommended_count"] == 3

    by_name = {it["name"]: it for it in parsed["items"]}
    # 智能财务默认不勾选
    assert by_name["应收坏账"]["recommended"] is False
    # 药品报损包含 TableField 子表
    drug_tpl = by_name["报损药品操作流程"]
    assert drug_tpl["has_full_schema"] is True
    assert drug_tpl["has_full_process"] is True
    assert any(w["type"] == "table" and len(w["props"]["columns"]) == 3 for w in drug_tpl["form_schema"])

    # 兑付流程包含数组型日期标题清洗、条件分支、已匹配人 USERS、未匹配人 [原: 未建号王会计]
    pay_tpl = by_name["商业销售每日单品兑付流程"]
    assert pay_tpl["branch_count"] == 1
    assert any(w["label"] == "起止时间" and w["type"] == "date_range" for w in pay_tpl["form_schema"])
    assert pay_tpl["matched_assignees"] == 1
    assert pay_tpl["unmatched_assignees"] == 1
    proc_txt = json.dumps(pay_tpl["process_model"], ensure_ascii=False)
    assert "u_dt_li" in proc_txt
    assert "未建号王会计" in proc_txt
    assert "INITIATOR_SELECT" in proc_txt

    # 请假套件展开为 3 个标准字段，并识别内置同名冲突
    leave_tpl = by_name["请假申请"]
    assert leave_tpl["field_count"] == 3
    assert any(w["type"] == "date_range" for w in leave_tpl["form_schema"])

    # 3. 验证浏览器 HAR 包解析归并能力（schemaContent 字符串化）
    har_payload = {
        "log": {
            "entries": [
                {
                    "request": {"url": "https://aflow.dingtalk.com/getSchema?processCode=PROC-HAR-99999"},
                    "response": {
                        "content": {
                            "text": json.dumps(
                                {
                                    "result": {
                                        "name": "临时盘点申请单",
                                        "groupName": "仓储",
                                        "schemaContent": json.dumps(
                                            {
                                                "items": [
                                                    {"componentName": "TextField", "props": {"id": "wh", "label": "仓库名称", "required": True}}
                                                ]
                                            },
                                            ensure_ascii=False,
                                        ),
                                    }
                                },
                                ensure_ascii=False,
                            )
                        }
                    },
                }
            ]
        }
    }
    r_har = client.post(
        "/v1/oa/dingtalk/parse",
        headers=admin_headers,
        files={"file": ("dingtalk.har", json.dumps(har_payload, ensure_ascii=False).encode("utf-8"), "application/json")},
    )
    assert r_har.status_code == 200, r_har.text
    assert r_har.json()["items"][0]["name"] == "临时盘点申请单"
    assert r_har.json()["items"][0]["category"] == "仓储"
    assert r_har.json()["items"][0]["has_full_schema"] is True

    # 4. Mock 验证开放平台在线拉取接口
    monkeypatch.setattr(
        workflow_router,
        "fetch_dingtalk_templates_via_openapi",
        lambda ak, sec: [
            {
                "processCode": "PROC-API-001",
                "name": "API拉取采购单",
                "category": "行政",
                "items": [{"componentName": "MoneyField", "props": {"id": "amt", "label": "采购金额", "required": True}}],
            }
        ],
    )
    r_api = client.post(
        "/v1/oa/dingtalk/fetch-openapi",
        headers=admin_headers,
        json={"app_key": "fake_key", "app_secret": "fake_secret"},
    )
    assert r_api.status_code == 200
    assert r_api.json()["items"][0]["name"] == "API拉取采购单"

    # 5. 提交批量导入（默认停用 status=0，自动创建新分组并停用同名内置示例）
    selected_items = [it for it in parsed["items"] if it["recommended"]]
    r_commit = client.post(
        "/v1/oa/dingtalk/commit",
        headers=admin_headers,
        json={
            "items": selected_items,
            "default_status": 0,
            "conflict_mode": "overwrite",
            "disable_replaced_builtin": True,
        },
    )
    assert r_commit.status_code == 200, r_commit.text
    c_res = r_commit.json()
    assert c_res["created_count"] == 3
    assert c_res["failed_items"] == []
    assert "质管" in c_res["created_categories"]
    assert "销售/业务" in c_res["created_categories"]

    # 6. 验证导入模板默认为停用状态；启用后真实发起审批单可流转通过
    r_manage = client.get("/v1/oa/templates?manage=true", headers=admin_headers)
    assert r_manage.status_code == 200
    drug_saved = next(t for t in r_manage.json()["items"] if t["name"] == "报损药品操作流程")
    assert drug_saved["status"] == 0

    r_en = client.patch(f"/v1/oa/templates/{drug_saved['id']}/status", headers=admin_headers, json={"status": 1})
    assert r_en.status_code == 200

    r_submit = client.post(
        "/v1/oa/instances",
        headers=emp_hdrs,
        json={
            "template_id": drug_saved["id"],
            "form_data": {
                "textfield_reason": "效期到期报损",
                "tablefield_drugs": [{"drug_name": "阿莫西林胶囊", "drug_qty": 10, "drug_amt": 280.5}],
            },
        },
    )
    assert r_submit.status_code == 200, r_submit.text
    inst_id = r_submit.json()["id"]
    assert inst_id > 0
