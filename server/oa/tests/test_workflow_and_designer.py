"""
审批工作流引擎与零代码设计器全链路端到端自动化测试套件：
1. 12 套内置高频审批模板完整性与 Schema 合法性静态校验
2. 请假条件分支路由（<=3天直属主管->抄送人事；>3天自动加审二级总监->抄送人事）与 /preview 实时路径推演
3. 费用报销明细子表自动求和、人民币大写转换与 >=2000元 分支自动加审二级总监 + 财务专员（finance_auditor）
4. 多人审批模式：会签(AND)、或签(OR)、依次审批(SEQ)
5. 高级流转动作：前加签(BEFORE 挂起与回归)、后加签(AFTER 动态追加)、转交(TRANSFER)、
   退回发起人修改重提(RETURNED -> RESUBMIT)、退回指定历史节点、驳回终结、催办(含5分钟429限频)、评论、撤回
6. 自定义审批设计器：静态校验器拦截残缺流程、PARALLEL_BRANCH 并行会审汇聚、节点级 formPerms 字段修订写回与隐藏、
   v1/v2 版本快照在途单隔离、CSV 台账导出与附件上传下载安全校验
7. 全程校验 RECENT_NOTIFICATIONS 生成标准 WuKongIM #OA_INST:<id># 审批通知卡片
"""

from __future__ import annotations

from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient

from enpu_oa.engine.flow_validator import validate_template_definition
from enpu_oa.im_notifier import RECENT_NOTIFICATIONS


def _flatten_depts(tree: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}

    def _walk(nodes: list[dict[str, Any]]) -> None:
        for n in nodes:
            result[n["code"] or n["name"]] = n
            _walk(n.get("children") or [])

    _walk(tree)
    return result


def _assert_has_oa_card_notification(
    instance_id: int,
    expected_uid: str | None = None,
    expected_badge: str | None = None,
    since_idx: int = 0,
) -> dict[str, Any]:
    """断言 RECENT_NOTIFICATIONS 中生成了包含 #OA_INST:<id># 深链的 WuKongIM 通知卡片"""
    marker = f"#OA_INST:{instance_id}#"
    candidates = [n for n in RECENT_NOTIFICATIONS[since_idx:] if n["instance_id"] == instance_id]
    assert candidates, f"未找到 instance_id={instance_id} 的 WuKongIM 审批通知记录"
    for item in reversed(candidates):
        assert marker in item["content"], f"通知正文缺少深链标记 {marker}: {item['content']}"
        if expected_uid and expected_uid not in item["to_uids"]:
            continue
        if expected_badge and item["badge"] != expected_badge:
            continue
        return item
    raise AssertionError(
        f"未匹配到期望的审批通知 (instance_id={instance_id}, uid={expected_uid}, badge={expected_badge}), "
        f"候选记录={candidates}"
    )


@pytest.fixture()
def org_hierarchy(
    client: TestClient,
    admin_headers: dict[str, str],
) -> dict[str, Any]:
    """
    构建真实企业汇报链与职能角色矩阵：
    - 研发中心 (二级部门总监: u_director_rd)
      └── 后端研发组 (直属主管: u_leader_team, 申请人: u_dev_alice)
    - 人事角色 (org_admin): u_hr_specialist
    - 财务角色 (finance_auditor): u_fin_auditor
    - 协作同事: u_peer_1, u_peer_2, u_peer_3
    """
    depts = _flatten_depts(client.get("/v1/oa/org/depts/tree", headers=admin_headers).json()["tree"])
    root_id = depts["enpu_root"]["id"]
    rd_id = depts["rd_center"]["id"]
    hr_id = depts["hr_admin_dept"]["id"]
    fin_id = depts["finance_dept"]["id"]

    roles = {r["code"]: r["id"] for r in client.get("/v1/oa/rbac/roles", headers=admin_headers).json()["items"]}

    team_dept = client.post(
        "/v1/oa/org/depts",
        headers=admin_headers,
        json={"parent_id": rd_id, "name": "后端研发组", "code": "rd_backend_group"},
    ).json()
    team_id = team_dept["id"]

    # 创建各岗位人员
    members_spec = [
        ("u_director_rd", "赵研发总监", rd_id, 12, [roles["dept_manager"]]),
        ("u_leader_team", "钱后端主管", team_id, 10, [roles["dept_manager"]]),
        ("u_dev_alice", "孙工程师", team_id, 5, [roles["employee"]]),
        ("u_hr_specialist", "周人事专员", hr_id, 8, [roles["org_admin"]]),
        ("u_fin_auditor", "吴财务会计", fin_id, 8, [roles["finance_auditor"]]),
        ("u_peer_1", "郑会审甲", rd_id, 8, [roles["employee"]]),
        ("u_peer_2", "王会审乙", rd_id, 8, [roles["employee"]]),
        ("u_peer_3", "冯会审丙", rd_id, 8, [roles["employee"]]),
    ]
    for uid, rname, did, rank, rids in members_spec:
        res = client.post(
            "/v1/oa/org/members",
            headers=admin_headers,
            json={
                "uid": uid,
                "real_name": rname,
                "rank_level": rank,
                "depts": [{"dept_id": did, "is_primary": 1}],
                "role_ids": rids,
            },
        )
        assert res.status_code == 200, res.text

    # 绑定部门一层直属主管与二层部门总监
    assert (
        client.put(
            f"/v1/oa/org/depts/{rd_id}",
            headers=admin_headers,
            json={"parent_id": root_id, "name": "研发中心", "code": "rd_center", "leader_uid": "u_director_rd"},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/v1/oa/org/depts/{team_id}",
            headers=admin_headers,
            json={"parent_id": rd_id, "name": "后端研发组", "code": "rd_backend_group", "leader_uid": "u_leader_team"},
        ).status_code
        == 200
    )

    tpls = {t["code"]: t["id"] for t in client.get("/v1/oa/templates", headers=admin_headers).json()["items"]}
    cats = {c["code"]: c["id"] for c in client.get("/v1/oa/categories", headers=admin_headers).json()["items"]}

    return {
        "root_id": root_id,
        "rd_id": rd_id,
        "team_id": team_id,
        "hr_id": hr_id,
        "fin_id": fin_id,
        "templates": tpls,
        "categories": cats,
    }


def test_12_builtin_templates_exist_and_schemas_valid(client: TestClient, admin_headers: dict[str, str]):
    """验证 12 套内置常用审批模板全部存在且表单/流程 Schema 全部通过静态校验"""
    resp = client.get("/v1/oa/templates", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    items = data["items"]
    expected_codes = {
        "leave_request",
        "overtime_request",
        "card_reissue",
        "field_work",
        "business_trip",
        "expense_reimburse",
        "purchase_apply",
        "payment_apply",
        "seal_apply",
        "supplies_claim",
        "hr_change_apply",
        "general_approval",
    }
    actual_codes = {t["code"] for t in items if t["is_builtin"] == 1}
    assert actual_codes == expected_codes
    assert len(actual_codes) == 12
    assert len(data["groups"]) == 4

    for tpl in items:
        detail = client.get(f"/v1/oa/templates/{tpl['id']}", headers=admin_headers)
        assert detail.status_code == 200
        d = detail.json()
        assert d["latest_version"] == 1
        errors = validate_template_definition(d["form_schema"], d["process_model"])
        assert errors == [], f"内置模板 {tpl['code']} Schema 校验失败: {errors}"


def test_leave_condition_routing_and_realtime_preview(
    client: TestClient,
    make_headers: Callable[[str], dict[str, str]],
    org_hierarchy: dict[str, Any],
):
    """
    验证请假条件分支路由与提交前 /preview 实时路径推演：
    - <=3天（2天）：只走 直属主管(u_leader_team) -> 抄送人事(u_hr_specialist)
    - 4天（>3天）：自动走 直属主管(u_leader_team) -> 二级部门总监(u_director_rd) -> 抄送人事(u_hr_specialist)
    """
    leave_id = org_hierarchy["templates"]["leave_request"]
    alice_h = make_headers("u_dev_alice")
    lead_h = make_headers("u_leader_team")
    dir_h = make_headers("u_director_rd")
    hr_h = make_headers("u_hr_specialist")

    # ---------------- 场景 A：请假 2 天 (<= 3 天) ----------------
    form_short = {
        "leave_type": "年假",
        "date_range": ["2026-12-21", "2026-12-22"],
        "duration_days": 2,
        "reason": "年末探亲休年假两天",
    }
    prev_short = client.post(
        f"/v1/oa/templates/{leave_id}/preview",
        headers=alice_h,
        json={"form_data": form_short},
    )
    assert prev_short.status_code == 200
    p_nodes_short = prev_short.json()["preview_nodes"]
    assert [n["node_type"] for n in p_nodes_short] == ["START", "APPROVAL", "CC"]
    assert p_nodes_short[1]["assignees"][0]["uid"] == "u_leader_team"
    assert "u_hr_specialist" in [a["uid"] for a in p_nodes_short[2]["assignees"]]

    mark_idx = len(RECENT_NOTIFICATIONS)
    inst_short = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={"template_id": leave_id, "form_data": form_short},
    ).json()
    short_id = inst_short["id"]
    assert inst_short["status"] == "RUNNING"
    _assert_has_oa_card_notification(short_id, expected_uid="u_leader_team", expected_badge="待您审批", since_idx=mark_idx)

    # 直属主管同意 -> 无需二级总监，直接抄送人事并办结 APPROVED
    mark_idx = len(RECENT_NOTIFICATIONS)
    ap_short = client.post(
        f"/v1/oa/instances/{short_id}/approve",
        headers=lead_h,
        json={"comment": "准假两天"},
    )
    assert ap_short.status_code == 200
    assert ap_short.json()["status"] == "APPROVED"
    _assert_has_oa_card_notification(short_id, expected_uid="u_hr_specialist", expected_badge="抄送给您", since_idx=mark_idx)
    _assert_has_oa_card_notification(short_id, expected_uid="u_dev_alice", expected_badge="已通过", since_idx=mark_idx)

    # 人事收到未读抄送红点，查阅详情后自动消红标为已读
    hr_me_before = client.get("/v1/oa/auth/me", headers=hr_h).json()
    assert hr_me_before["badges"]["unread_cc"] >= 1
    hr_detail = client.get(f"/v1/oa/instances/{short_id}", headers=hr_h)
    assert hr_detail.status_code == 200
    hr_me_after = client.get("/v1/oa/auth/me", headers=hr_h).json()
    assert hr_me_after["badges"]["unread_cc"] == hr_me_before["badges"]["unread_cc"] - 1

    # ---------------- 场景 B：请假 4 天 (> 3 天) ----------------
    form_long = {
        "leave_type": "事假",
        "date_range": ["2026-12-21", "2026-12-24"],
        "reason": "回老家办事请假四天",
    }
    prev_long = client.post(
        f"/v1/oa/templates/{leave_id}/preview",
        headers=alice_h,
        json={"form_data": form_long},
    )
    assert prev_long.status_code == 200
    assert prev_long.json()["enriched_form_data"]["duration_days"] == 4.0
    p_nodes_long = prev_long.json()["preview_nodes"]
    assert [n["node_type"] for n in p_nodes_long] == ["START", "APPROVAL", "APPROVAL", "CC"]
    assert p_nodes_long[1]["assignees"][0]["uid"] == "u_leader_team"
    assert p_nodes_long[2]["assignees"][0]["uid"] == "u_director_rd"

    inst_long = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={"template_id": leave_id, "form_data": form_long},
    ).json()
    long_id = inst_long["id"]

    # 第一步：直属主管同意 -> 自动流转至二级研发总监（保持 RUNNING）
    mark_idx = len(RECENT_NOTIFICATIONS)
    ap1 = client.post(f"/v1/oa/instances/{long_id}/approve", headers=lead_h, json={"comment": "组内工作已交接，同意"}).json()
    assert ap1["status"] == "RUNNING"
    assert "二级部门总监" in ap1["current_node_names"]
    _assert_has_oa_card_notification(long_id, expected_uid="u_director_rd", expected_badge="待您审批", since_idx=mark_idx)

    # 第二步：二级部门总监同意 -> 自动抄送人事并办结 APPROVED
    mark_idx = len(RECENT_NOTIFICATIONS)
    ap2 = client.post(f"/v1/oa/instances/{long_id}/approve", headers=dir_h, json={"comment": "研发中心批准"}).json()
    assert ap2["status"] == "APPROVED"
    _assert_has_oa_card_notification(long_id, expected_uid="u_hr_specialist", expected_badge="抄送给您", since_idx=mark_idx)
    _assert_has_oa_card_notification(long_id, expected_uid="u_dev_alice", expected_badge="已通过", since_idx=mark_idx)


def test_expense_reimburse_subtable_sum_rmb_upper_and_threshold_routing(
    client: TestClient,
    make_headers: Callable[[str], dict[str, str]],
    org_hierarchy: dict[str, Any],
):
    """
    验证费用报销：
    - 明细子表自动求和（1200.50 + 1380.00 = 2580.50）
    - 人民币大写自动生成（贰仟伍佰捌拾元伍角）
    - >= 2000 元自动走 直属主管 -> 二级总监 -> 财务角色(finance_auditor) 三级审批
    """
    exp_id = org_hierarchy["templates"]["expense_reimburse"]
    alice_h = make_headers("u_dev_alice")
    lead_h = make_headers("u_leader_team")
    dir_h = make_headers("u_director_rd")
    fin_h = make_headers("u_fin_auditor")

    # 不手动传入 total_amount，完全验证后端子表权威自动汇总与大写转换
    submit_resp = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={
            "template_id": exp_id,
            "form_data": {
                "reimburse_type": "差旅费报销",
                "expense_items": [
                    {"item_name": "往返高铁票", "occur_date": "2026-12-10", "amount": 1200.5, "invoice_no": "INV001"},
                    {"item_name": "客户驻场酒店住宿", "occur_date": "2026-12-12", "amount": 1380, "invoice_no": "INV002"},
                ],
                "payee_account": "本人招行工资卡 6225****8888",
                "invoices": [{"name": "invoice.pdf", "url": "/v1/oa/files/demo.pdf"}],
            },
        },
    )
    assert submit_resp.status_code == 200, submit_resp.text
    inst_id = submit_resp.json()["id"]

    detail = client.get(f"/v1/oa/instances/{inst_id}", headers=alice_h).json()
    fdata = detail["instance"]["form_data"]
    assert fdata["total_amount"] == 2580.5
    assert fdata["total_amount_upper"] == "贰仟伍佰捌拾元伍角"

    # 1. 直属主管审批通过 -> 因 2580.5 >= 2000，进入二级总监加审
    r1 = client.post(f"/v1/oa/instances/{inst_id}/approve", headers=lead_h, json={"comment": "差旅属实"}).json()
    assert r1["status"] == "RUNNING"
    assert "赵研发总监" in r1["current_assignee_names"]

    # 2. 二级总监审批通过 -> 进入财务专员（finance_auditor）审核付款
    mark_idx = len(RECENT_NOTIFICATIONS)
    r2 = client.post(f"/v1/oa/instances/{inst_id}/approve", headers=dir_h, json={"comment": "总监同意报销"}).json()
    assert r2["status"] == "RUNNING"
    assert "吴财务会计" in r2["current_assignee_names"]
    _assert_has_oa_card_notification(inst_id, expected_uid="u_fin_auditor", expected_badge="待您审批", since_idx=mark_idx)

    # 3. 财务专员审核通过 -> 正式办结
    r3 = client.post(f"/v1/oa/instances/{inst_id}/approve", headers=fin_h, json={"comment": "发票核验无误，已排款"}).json()
    assert r3["status"] == "APPROVED"


def test_multi_approver_modes_and_or_seq(
    client: TestClient,
    admin_headers: dict[str, str],
    make_headers: Callable[[str], dict[str, str]],
    org_hierarchy: dict[str, Any],
):
    """验证多人审批三大模式：会签(AND 全员同意)、或签(OR 一人同意即跳过他人)、依次审批(SEQ 按序逐个唤醒)"""
    cat_id = org_hierarchy["categories"]["general"]
    alice_h = make_headers("u_dev_alice")
    p1_h = make_headers("u_peer_1")
    p2_h = make_headers("u_peer_2")
    p3_h = make_headers("u_peer_3")

    for mode in ("AND", "OR", "SEQ"):
        tpl = client.post(
            "/v1/oa/templates",
            headers=admin_headers,
            json={
                "code": f"tpl_multi_{mode.lower()}",
                "name": f"多人{mode}模式测试单",
                "category_id": cat_id,
                "form_schema": [{"key": "title_txt", "type": "text", "label": "事项名称", "required": True}],
                "process_model": {
                    "id": "node_root",
                    "type": "START",
                    "name": "发起人",
                    "childNode": {
                        "id": f"node_{mode.lower()}",
                        "type": "APPROVAL",
                        "name": f"{mode}三人审批节点",
                        "props": {
                            "assigneeType": "USERS",
                            "userIds": ["u_peer_1", "u_peer_2", "u_peer_3"],
                            "multiMode": mode,
                        },
                        "childNode": None,
                    },
                },
            },
        )
        assert tpl.status_code == 200, tpl.text
        tpl_id = tpl.json()["id"]

        inst = client.post(
            "/v1/oa/instances",
            headers=alice_h,
            json={"template_id": tpl_id, "form_data": {"title_txt": f"测试{mode}会审"}},
        ).json()
        iid = inst["id"]

        if mode == "AND":
            # 会签：前两人同意仍为 RUNNING，第三人同意后才 APPROVED
            assert client.post(f"/v1/oa/instances/{iid}/approve", headers=p1_h, json={}).json()["status"] == "RUNNING"
            assert client.post(f"/v1/oa/instances/{iid}/approve", headers=p2_h, json={}).json()["status"] == "RUNNING"
            assert client.post(f"/v1/oa/instances/{iid}/approve", headers=p3_h, json={}).json()["status"] == "APPROVED"

        elif mode == "OR":
            # 或签：任意一人（如 u_peer_2）同意，立即 APPROVED 且其余两人任务变为 CANCELED
            res_or = client.post(f"/v1/oa/instances/{iid}/approve", headers=p2_h, json={"comment": "或签一票通过"}).json()
            assert res_or["status"] == "APPROVED"
            tasks_or = client.get(f"/v1/oa/instances/{iid}", headers=alice_h).json()["tasks"]
            status_by_u = {t["assignee_uid"]: t["status"] for t in tasks_or}
            assert status_by_u == {"u_peer_1": "CANCELED", "u_peer_2": "APPROVED", "u_peer_3": "CANCELED"}

        elif mode == "SEQ":
            # 依次审批：初始仅 u_peer_1 为 PENDING，u_peer_2/3 为 WAITING（u_peer_2 抢先审批会被 403 拒绝）
            det0 = client.get(f"/v1/oa/instances/{iid}", headers=alice_h).json()["tasks"]
            assert [t["status"] for t in det0] == ["PENDING", "WAITING", "WAITING"]
            assert client.post(f"/v1/oa/instances/{iid}/approve", headers=p2_h, json={}).status_code == 403

            # u_peer_1 同意 -> 唤醒 u_peer_2
            mark_idx = len(RECENT_NOTIFICATIONS)
            assert client.post(f"/v1/oa/instances/{iid}/approve", headers=p1_h, json={}).json()["status"] == "RUNNING"
            _assert_has_oa_card_notification(iid, expected_uid="u_peer_2", expected_badge="待您审批", since_idx=mark_idx)
            det1 = client.get(f"/v1/oa/instances/{iid}", headers=alice_h).json()["tasks"]
            assert [t["status"] for t in det1] == ["APPROVED", "PENDING", "WAITING"]

            # u_peer_2 同意 -> 唤醒 u_peer_3
            assert client.post(f"/v1/oa/instances/{iid}/approve", headers=p2_h, json={}).json()["status"] == "RUNNING"
            # u_peer_3 同意 -> 全节点完成 APPROVED
            assert client.post(f"/v1/oa/instances/{iid}/approve", headers=p3_h, json={}).json()["status"] == "APPROVED"


def test_advanced_actions_addsign_transfer_return_resubmit_urge_comment_cancel(
    client: TestClient,
    admin_headers: dict[str, str],
    make_headers: Callable[[str], dict[str, str]],
    org_hierarchy: dict[str, Any],
):
    """
    全量覆盖高级审批动作与通知卡片：
    1. 前加签(BEFORE 挂起原任务，加签人审完自动回归原审批人) + 后加签(AFTER 审完动态追加) + 转交(TRANSFER)
    2. 退回发起人(RETURNED) -> 修改表单重新提交(RESUBMIT) -> 最终审批通过（含带前置抄送节点防环验证）
    3. 退回指定历史审批节点 -> 从该历史节点重新向后推进通过
    4. 催办(URGE + 5分钟内重复催办 429 拦截)、评论(COMMENT)、撤回(CANCEL) 与驳回(REJECT)
    """
    cat_id = org_hierarchy["categories"]["general"]
    alice_h = make_headers("u_dev_alice")
    lead_h = make_headers("u_leader_team")
    dir_h = make_headers("u_director_rd")
    fin_h = make_headers("u_fin_auditor")
    p1_h = make_headers("u_peer_1")
    p2_h = make_headers("u_peer_2")
    p3_h = make_headers("u_peer_3")

    # 创建三级串联审批模板：发起人 -> 节点1(钱后端主管) -> 抄送人事 -> 节点2(赵研发总监) -> 节点3(吴财务会计)
    tpl_resp = client.post(
        "/v1/oa/templates",
        headers=admin_headers,
        json={
            "code": "tpl_three_stage_chain",
            "name": "三级串联高级动作测试单",
            "category_id": cat_id,
            "settings": {"allowWithdraw": True, "autoDeduplicate": False},
            "form_schema": [
                {"key": "topic", "type": "text", "label": "申请主题", "required": True},
                {"key": "budget", "type": "money", "label": "申请预算", "required": True},
            ],
            "process_model": {
                "id": "node_root",
                "type": "START",
                "name": "发起人",
                "childNode": {
                    "id": "node_step_1",
                    "type": "APPROVAL",
                    "name": "一级主管初审",
                    "props": {"assigneeType": "USERS", "userIds": ["u_leader_team"], "multiMode": "AND"},
                    "childNode": {
                        "id": "node_mid_cc",
                        "type": "CC",
                        "name": "中段抄送人事备案",
                        "props": {"assigneeType": "ROLE", "roleCodes": ["org_admin"]},
                        "childNode": {
                            "id": "node_step_2",
                            "type": "APPROVAL",
                            "name": "二级总监复审",
                            "props": {"assigneeType": "USERS", "userIds": ["u_director_rd"], "multiMode": "AND"},
                            "childNode": {
                                "id": "node_step_3",
                                "type": "APPROVAL",
                                "name": "三级财务终审",
                                "props": {"assigneeType": "USERS", "userIds": ["u_fin_auditor"], "multiMode": "AND"},
                                "childNode": None,
                            },
                        },
                    },
                },
            },
        },
    )
    assert tpl_resp.status_code == 200, tpl_resp.text
    chain_tpl_id = tpl_resp.json()["id"]

    # ================ 1. 前加签(BEFORE) -> 回归 -> 后加签(AFTER) -> 转交(TRANSFER) ================
    inst1 = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={"template_id": chain_tpl_id, "form_data": {"topic": "专项立项A", "budget": 6000}},
    ).json()
    id1 = inst1["id"]

    # 钱后端主管执行「前加签」给 [u_peer_1, u_peer_2]
    mark_idx = len(RECENT_NOTIFICATIONS)
    bs_resp = client.post(
        f"/v1/oa/instances/{id1}/add-sign",
        headers=lead_h,
        json={"add_uids": ["u_peer_1", "u_peer_2"], "position": "BEFORE", "multi_mode": "AND", "comment": "请架构师先会审"},
    )
    assert bs_resp.status_code == 200
    _assert_has_oa_card_notification(id1, expected_uid="u_peer_1", expected_badge="加签待审", since_idx=mark_idx)

    # 此时钱后端主管原任务处于 PAUSED（若直接点同意应返回 403）
    assert client.post(f"/v1/oa/instances/{id1}/approve", headers=lead_h, json={}).status_code == 403
    det_paused = client.get(f"/v1/oa/instances/{id1}", headers=alice_h).json()["tasks"]
    orig_lead_task = next(t for t in det_paused if t["assignee_uid"] == "u_leader_team")
    assert orig_lead_task["status"] == "PAUSED"

    # 前加签人 u_peer_1、u_peer_2 依次审毕 -> 自动唤醒回归原审批人钱后端主管！
    assert client.post(f"/v1/oa/instances/{id1}/approve", headers=p1_h, json={"comment": "架构评估可行"}).status_code == 200
    mark_idx = len(RECENT_NOTIFICATIONS)
    assert client.post(f"/v1/oa/instances/{id1}/approve", headers=p2_h, json={"comment": "安全评估可行"}).status_code == 200
    _assert_has_oa_card_notification(id1, expected_uid="u_leader_team", expected_badge="加签已完成", since_idx=mark_idx)

    # 原审批人钱后端主管已恢复为 PENDING，现在执行「后加签(AFTER)」给 u_peer_3
    mark_idx = len(RECENT_NOTIFICATIONS)
    as_resp = client.post(
        f"/v1/oa/instances/{id1}/add-sign",
        headers=lead_h,
        json={"add_uids": ["u_peer_3"], "position": "AFTER", "multi_mode": "AND", "comment": "本人同意，追加冯会审确认"},
    )
    assert as_resp.status_code == 200
    assert as_resp.json()["status"] == "RUNNING"
    assert "冯会审丙" in as_resp.json()["current_assignee_names"]
    _assert_has_oa_card_notification(id1, expected_uid="u_peer_3", expected_badge="加签待审", since_idx=mark_idx)

    # 后加签人 u_peer_3 审完同意 -> 节点1正式完成，越过中段抄送进入节点2（赵研发总监）
    r_after = client.post(f"/v1/oa/instances/{id1}/approve", headers=p3_h, json={"comment": "后加签确认通过"}).json()
    assert r_after["status"] == "RUNNING"
    assert "赵研发总监" in r_after["current_assignee_names"]

    # 节点2：赵研发总监将任务「转交(TRANSFER)」给 u_peer_1 代审
    mark_idx = len(RECENT_NOTIFICATIONS)
    tr_resp = client.post(
        f"/v1/oa/instances/{id1}/transfer",
        headers=dir_h,
        json={"target_uid": "u_peer_1", "comment": "出差中，委托郑工代为复审"},
    )
    assert tr_resp.status_code == 200
    assert "郑会审甲" in tr_resp.json()["current_assignee_names"]
    _assert_has_oa_card_notification(id1, expected_uid="u_peer_1", expected_badge="转交待审", since_idx=mark_idx)

    # 被转交人 u_peer_1 同意 -> 进入节点3（吴财务会计），财务同意后整单 APPROVED
    assert client.post(f"/v1/oa/instances/{id1}/approve", headers=p1_h, json={"comment": "代审同意"}).json()["status"] == "RUNNING"
    assert client.post(f"/v1/oa/instances/{id1}/approve", headers=fin_h, json={"comment": "终审通过"}).json()["status"] == "APPROVED"

    # ================ 2. 退回发起人(RETURNED) -> 修改重提(RESUBMIT) -> 退回指定历史节点 -> 办结 ================
    inst2 = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={"template_id": chain_tpl_id, "form_data": {"topic": "专项立项B-初稿", "budget": 9000}},
    ).json()
    id2 = inst2["id"]

    # 节点1通过（同时经过中段 CC 节点到达节点2）
    assert client.post(f"/v1/oa/instances/{id2}/approve", headers=lead_h, json={}).json()["status"] == "RUNNING"

    # 节点2（赵研发总监）退回给发起人（START）要求修改预算
    mark_idx = len(RECENT_NOTIFICATIONS)
    ret_start = client.post(
        f"/v1/oa/instances/{id2}/return",
        headers=dir_h,
        json={"target_node_id": "START", "comment": "预算偏高，请核减至5000以内重提"},
    )
    assert ret_start.status_code == 200
    assert ret_start.json()["status"] == "RETURNED"
    _assert_has_oa_card_notification(id2, expected_uid="u_dev_alice", expected_badge="退回修改", since_idx=mark_idx)

    # 校验发起人待修改角标与全字段可写权限
    alice_me = client.get("/v1/oa/auth/me", headers=alice_h).json()
    assert alice_me["badges"]["my_returned"] == 1
    det_returned = client.get(f"/v1/oa/instances/{id2}", headers=alice_h).json()
    assert det_returned["field_perms"] == {"topic": "WRITE", "budget": "WRITE"}

    # 发起人修改表单后重新提交（RESUBMIT）
    resub = client.post(
        f"/v1/oa/instances/{id2}/resubmit",
        headers=alice_h,
        json={
            "form_data": {"topic": "专项立项B-修订稿", "budget": 4500},
            "comment": "已按总监意见下调预算至4500元",
        },
    )
    assert resub.status_code == 200
    assert resub.json()["status"] == "RUNNING"
    assert "钱后端主管" in resub.json()["current_assignee_names"]

    # 重新经过节点1、中段 CC 节点、节点2 到达节点3（吴财务会计）
    assert client.post(f"/v1/oa/instances/{id2}/approve", headers=lead_h, json={}).json()["status"] == "RUNNING"
    assert client.post(f"/v1/oa/instances/{id2}/approve", headers=dir_h, json={}).json()["status"] == "RUNNING"

    # 在节点3（吴财务会计）查看可退回的历史节点列表，并指定退回至历史节点「node_step_2（二级总监复审）」
    fin_det = client.get(f"/v1/oa/instances/{id2}", headers=fin_h).json()
    returnable_ids = {n["node_id"] for n in fin_det["returnable_nodes"]}
    assert {"START", "node_step_1", "node_step_2"} <= returnable_ids

    mark_idx = len(RECENT_NOTIFICATIONS)
    ret_hist = client.post(
        f"/v1/oa/instances/{id2}/return",
        headers=fin_h,
        json={"target_node_id": "node_step_2", "comment": "请总监补充确认成本中心归属"},
    )
    assert ret_hist.status_code == 200
    assert ret_hist.json()["status"] == "RUNNING"
    assert "赵研发总监" in ret_hist.json()["current_assignee_names"]
    _assert_has_oa_card_notification(id2, expected_uid="u_director_rd", expected_badge="待您审批", since_idx=mark_idx)

    # 无需重走节点1，直接由赵研发总监复审通过 -> 吴财务会计终审通过 -> APPROVED！
    assert client.post(f"/v1/oa/instances/{id2}/approve", headers=dir_h, json={"comment": "归属研发成本中心"}).json()["status"] == "RUNNING"
    final_ok = client.post(f"/v1/oa/instances/{id2}/approve", headers=fin_h, json={"comment": "核准通过"}).json()
    assert final_ok["status"] == "APPROVED"

    # ================ 3. 催办(含5分钟429限频)、评论、撤回 与 驳回 ================
    inst3 = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={"template_id": chain_tpl_id, "form_data": {"topic": "紧急催办与撤回测试", "budget": 1000}},
    ).json()
    id3 = inst3["id"]

    # 首次催办成功并发送通知卡片
    mark_idx = len(RECENT_NOTIFICATIONS)
    urge1 = client.post(f"/v1/oa/instances/{id3}/urge", headers=alice_h, json={"comment": "客户现场等结果，麻烦加急"})
    assert urge1.status_code == 200
    _assert_has_oa_card_notification(id3, expected_uid="u_leader_team", expected_badge="紧急催办", since_idx=mark_idx)

    # 5 分钟内重复催办触发 429 限频保护
    urge2 = client.post(f"/v1/oa/instances/{id3}/urge", headers=alice_h, json={"comment": "再次催办"})
    assert urge2.status_code == 429

    # 发表审批评论并通知发起人
    mark_idx = len(RECENT_NOTIFICATIONS)
    cmt_resp = client.post(
        f"/v1/oa/instances/{id3}/comment",
        headers=lead_h,
        json={"comment": "收到，我先核对一下排期表"},
    )
    assert cmt_resp.status_code == 200
    _assert_has_oa_card_notification(id3, expected_uid="u_dev_alice", expected_badge="新评论", since_idx=mark_idx)

    # 发起人主动撤回审批单
    mark_idx = len(RECENT_NOTIFICATIONS)
    cancel_resp = client.post(
        f"/v1/oa/instances/{id3}/cancel",
        headers=alice_h,
        json={"comment": "计划变更，主动撤回"},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "CANCELED"
    _assert_has_oa_card_notification(id3, expected_uid="u_leader_team", expected_badge="已撤回", since_idx=mark_idx)

    # 再测一单驳回终结（REJECTED）
    inst4 = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={"template_id": chain_tpl_id, "form_data": {"topic": "驳回测试单", "budget": 99999}},
    ).json()
    id4 = inst4["id"]
    mark_idx = len(RECENT_NOTIFICATIONS)
    rej = client.post(f"/v1/oa/instances/{id4}/reject", headers=lead_h, json={"comment": "不符合本季度预算立项规范"})
    assert rej.status_code == 200 and rej.json()["status"] == "REJECTED"
    _assert_has_oa_card_notification(id4, expected_uid="u_dev_alice", expected_badge="已驳回", since_idx=mark_idx)


def test_custom_designer_validation_parallel_formperms_version_isolation_export_and_files(
    client: TestClient,
    admin_headers: dict[str, str],
    make_headers: Callable[[str], dict[str, str]],
    org_hierarchy: dict[str, Any],
):
    """
    验证自定义审批设计器与周边安全能力：
    1. 静态校验器拦截残缺流程（空表单、无审批节点、排他分支无默认兜底、并行分支不足2条等）
    2. 发布含并行会审分支(PARALLEL_BRANCH)汇聚 + 节点级表单权限(formPerms: HIDDEN/WRITE)的自定义模板 v1
    3. 发起 v1 在途单 -> 修改模板发布 v2 新版本快照 -> 验证在途 v1 单不受影响继续按 v1 并行汇聚+修订写回正常办结，新单走 v2
    4. CSV 台账导出与附件上传/下载后缀白名单及路径穿越安全校验
    """
    cat_id = org_hierarchy["categories"]["finance"]
    alice_h = make_headers("u_dev_alice")
    p1_h = make_headers("u_peer_1")
    p2_h = make_headers("u_peer_2")
    fin_h = make_headers("u_fin_auditor")

    # ================ 1. 静态校验器拦截残缺流程 ================
    # 1a. 空表单拦截
    bad_empty_form = client.post(
        "/v1/oa/templates",
        headers=admin_headers,
        json={
            "name": "残缺空表单模板",
            "category_id": cat_id,
            "form_schema": [],
            "process_model": {"id": "root", "type": "START", "name": "发起人", "childNode": None},
        },
    )
    assert bad_empty_form.status_code == 400

    # 1b. 条件分支缺少默认兜底分支 + 审批节点未选人拦截
    bad_branch_tpl = client.post(
        "/v1/oa/templates",
        headers=admin_headers,
        json={
            "name": "残缺无默认分支模板",
            "category_id": cat_id,
            "form_schema": [{"key": "amt", "type": "money", "label": "金额", "required": True}],
            "process_model": {
                "id": "node_root",
                "type": "START",
                "name": "发起人",
                "childNode": {
                    "id": "eb_1",
                    "type": "EXCLUSIVE_BRANCH",
                    "name": "残缺分支",
                    "conditionNodes": [
                        {
                            "id": "c1",
                            "type": "CONDITION",
                            "name": "条件1",
                            "props": {"isDefault": False, "rules": [{"field": "amt", "op": ">", "value": 100}]},
                            "childNode": {
                                "id": "ap1",
                                "type": "APPROVAL",
                                "name": "空角色审批",
                                "props": {"assigneeType": "ROLE", "roleCodes": []},
                                "childNode": None,
                            },
                        }
                    ],
                    "childNode": None,
                },
            },
        },
    )
    assert bad_branch_tpl.status_code == 400
    detail_err = bad_branch_tpl.json()["detail"]
    assert "至少需要 2 条分支" in detail_err
    assert "默认" in detail_err
    assert "未选择任何角色" in detail_err

    # 1c. 并行分支少于 2 条子路径拦截
    bad_parallel = client.post(
        "/v1/oa/templates",
        headers=admin_headers,
        json={
            "name": "残缺单路并行模板",
            "category_id": cat_id,
            "form_schema": [{"key": "amt", "type": "money", "label": "金额", "required": True}],
            "process_model": {
                "id": "node_root",
                "type": "START",
                "name": "发起人",
                "childNode": {
                    "id": "pb_1",
                    "type": "PARALLEL_BRANCH",
                    "name": "单路并行",
                    "parallelNodes": [
                        {
                            "id": "pp_1",
                            "type": "PARALLEL_PATH",
                            "name": "分支1",
                            "childNode": {
                                "id": "ap_ok",
                                "type": "APPROVAL",
                                "name": "审批",
                                "props": {"assigneeType": "DEPT_LEADER", "leaderLevel": 1},
                                "childNode": None,
                            },
                        }
                    ],
                    "childNode": None,
                },
            },
        },
    )
    assert bad_parallel.status_code == 400
    assert "至少需要 2 条并行子路径" in bad_parallel.json()["detail"]

    # ================ 2. 发布自定义模板 v1（含 PARALLEL_BRANCH 并行汇聚 + 节点级 formPerms） ================
    v1_schema = [
        {"key": "project_name", "type": "text", "label": "采购合同名称", "required": True},
        {"key": "apply_amount", "type": "money", "label": "申请金额", "required": True},
        {"key": "audit_amount", "type": "money", "label": "财务核定结算金额", "required": False},
        {"key": "internal_note", "type": "text", "label": "商务底价机密备注", "required": False},
    ]
    v1_process = {
        "id": "node_root",
        "type": "START",
        "name": "发起人",
        "childNode": {
            "id": "node_parallel_gate",
            "type": "PARALLEL_BRANCH",
            "name": "技术与法务并行会审",
            "parallelNodes": [
                {
                    "id": "p_path_tech",
                    "type": "PARALLEL_PATH",
                    "name": "技术评审分支",
                    "childNode": {
                        "id": "node_tech_review",
                        "type": "APPROVAL",
                        "name": "技术架构会审",
                        "props": {
                            "assigneeType": "USERS",
                            "userIds": ["u_peer_1"],
                            # 技术评审人隐藏商务底价字段
                            "formPerms": {"internal_note": "HIDDEN", "audit_amount": "READ"},
                        },
                        "childNode": None,
                    },
                },
                {
                    "id": "p_path_legal",
                    "type": "PARALLEL_PATH",
                    "name": "法务评审分支",
                    "childNode": {
                        "id": "node_legal_review",
                        "type": "APPROVAL",
                        "name": "法务合规会审",
                        "props": {
                            "assigneeType": "USERS",
                            "userIds": ["u_peer_2"],
                            "formPerms": {"internal_note": "READ"},
                        },
                        "childNode": None,
                    },
                },
            ],
            "childNode": {
                "id": "node_fin_converge",
                "type": "APPROVAL",
                "name": "财务汇聚核定终审",
                "props": {
                    "assigneeType": "ROLE",
                    "roleCodes": ["finance_auditor"],
                    "multiMode": "OR",
                    # 仅允许财务终审节点修订写回 audit_amount
                    "formPerms": {"audit_amount": "WRITE", "project_name": "READ"},
                },
                "childNode": None,
            },
        },
    }

    create_v1 = client.post(
        "/v1/oa/templates",
        headers=admin_headers,
        json={
            "code": "custom_contract_audit",
            "name": "重大合同并行会审单",
            "category_id": cat_id,
            "summary_fields": ["project_name", "apply_amount", "audit_amount"],
            "form_schema": v1_schema,
            "process_model": v1_process,
            "publish_note": "首发并行会审版 v1",
        },
    )
    assert create_v1.status_code == 200, create_v1.text
    custom_tpl_id = create_v1.json()["id"]
    assert create_v1.json()["version"] == 1

    # 发起 v1 在途审批单：验证并行两分支同时激活待办！
    inst_v1 = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={
            "template_id": custom_tpl_id,
            "form_data": {
                "project_name": "核心数据库集群维保合同",
                "apply_amount": 50000,
                "audit_amount": 50000,
                "internal_note": "供应商底价可谈至4.6万",
            },
        },
    ).json()
    v1_inst_id = inst_v1["id"]
    assert inst_v1["template_version"] == 1
    assert inst_v1["status"] == "RUNNING"
    assert "技术架构会审" in inst_v1["current_node_names"]
    assert "法务合规会审" in inst_v1["current_node_names"]

    # 验证节点级 HIDDEN 字段隔离：u_peer_1 查看详情时看不到 internal_note 字段
    tech_det = client.get(f"/v1/oa/instances/{v1_inst_id}", headers=p1_h).json()
    assert "internal_note" not in tech_det["instance"]["form_data"]
    assert all(w["key"] != "internal_note" for w in tech_det["form_schema"])

    # 先完成并行分支 1（u_peer_1 同意） -> 因分支 2 尚未完成，绝不能提前进入财务汇聚节点！
    after_b1 = client.post(f"/v1/oa/instances/{v1_inst_id}/approve", headers=p1_h, json={"comment": "技术指标达标"}).json()
    assert after_b1["status"] == "RUNNING"
    assert after_b1["current_node_names"] == "法务合规会审"

    # ================ 3. 修改模板发布 v2 新版本快照，验证在途 v1 单完全隔离 ================
    update_v2 = client.put(
        f"/v1/oa/templates/{custom_tpl_id}",
        headers=admin_headers,
        json={
            "code": "custom_contract_audit",
            "name": "重大合同并行会审单(极简v2)",
            "category_id": cat_id,
            "form_schema": [{"key": "quick_note", "type": "text", "label": "极简说明v2", "required": True}],
            "process_model": {
                "id": "node_root",
                "type": "START",
                "name": "发起人",
                "childNode": {
                    "id": "node_v2_only_lead",
                    "type": "APPROVAL",
                    "name": "v2直属主管单级审批",
                    "props": {"assigneeType": "DEPT_LEADER", "leaderLevel": 1},
                    "childNode": None,
                },
            },
            "publish_note": "升级为极简 v2",
        },
    )
    assert update_v2.status_code == 200
    assert update_v2.json()["version"] == 2

    # 新发起的单据自动绑定 v2
    inst_v2 = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={"template_id": custom_tpl_id, "form_data": {"quick_note": "这是v2新单"}},
    ).json()
    assert inst_v2["template_version"] == 2
    assert inst_v2["current_node_names"] == "v2直属主管单级审批"

    # 而此前在途的 v1 单继续按 v1 快照流转：并行分支 2（u_peer_2）同意后，成功汇聚到 v1 的「财务汇聚核定终审」！
    after_b2 = client.post(f"/v1/oa/instances/{v1_inst_id}/approve", headers=p2_h, json={"comment": "合同条款合规"}).json()
    assert after_b2["status"] == "RUNNING"
    assert after_b2["current_node_names"] == "财务汇聚核定终审"

    # 财务专员在终审节点通过 form_patch 修订 WRITE 字段 audit_amount=46800，同时企图越权修改 READ 字段 project_name 会被安全忽略
    fin_ap = client.post(
        f"/v1/oa/instances/{v1_inst_id}/approve",
        headers=fin_h,
        json={
            "comment": "已按商务谈判核减结算价",
            "form_patch": {
                "audit_amount": 46800,
                "project_name": "企图篡改只读合同名",
            },
        },
    )
    assert fin_ap.status_code == 200
    assert fin_ap.json()["status"] == "APPROVED"

    final_v1_det = client.get(f"/v1/oa/instances/{v1_inst_id}", headers=alice_h).json()
    assert final_v1_det["instance"]["template_version"] == 1
    assert final_v1_det["instance"]["form_data"]["audit_amount"] == 46800
    assert final_v1_det["instance"]["form_data"]["audit_amount_upper"] == "肆万陆仟捌佰元整"
    assert final_v1_det["instance"]["form_data"]["project_name"] == "核心数据库集群维保合同"

    # ================ 4. CSV 台账导出与统计概览 + 附件上传下载安全校验 ================
    csv_resp = client.get("/v1/oa/instances/export.csv", headers=admin_headers)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    csv_text = csv_resp.content.decode("utf-8-sig")
    assert "单据编号,审批类型,单据标题,申请人" in csv_text
    assert "核心数据库集群维保合同" in csv_text

    stats_resp = client.get("/v1/oa/stats/overview", headers=admin_headers)
    assert stats_resp.status_code == 200
    assert stats_resp.json()["total_count"] >= 2
    assert stats_resp.json()["by_status"]["APPROVED"] >= 1

    # 附件上传：合法 PDF 上传与原样下载校验
    raw_pdf = b"%PDF-1.4\nEnpuOA attachment security test payload\n%%EOF"
    up_ok = client.post(
        "/v1/oa/files/upload",
        headers=alice_h,
        files={"file": ("contract_quote.pdf", raw_pdf, "application/pdf")},
    )
    assert up_ok.status_code == 200
    up_meta = up_ok.json()
    assert up_meta["name"] == "contract_quote.pdf"
    dl_ok = client.get(up_meta["url"])
    assert dl_ok.status_code == 200
    assert dl_ok.content == raw_pdf

    # 附件上传：危险可执行脚本后缀拦截
    for bad_name in ("malware.exe", "exploit.sh", "backdoor.py"):
        up_bad = client.post(
            "/v1/oa/files/upload",
            headers=alice_h,
            files={"file": (bad_name, b"dangerous", "application/octet-stream")},
        )
        assert up_bad.status_code == 400

    # 附件下载：路径穿越与非法文件名拦截
    assert client.get("/v1/oa/files/..%2Fmain.py").status_code in (400, 404)
    assert client.get("/v1/oa/files/not_a_valid_md5_name.pdf").status_code == 400
    assert client.get("/v1/oa/files/" + "a" * 32 + ".pdf").status_code == 404


def test_candidate_strategies_continuous_leaders_post_form_and_dedup(
    client: TestClient,
    admin_headers: dict[str, str],
    make_headers: Callable[[str], dict[str, str]],
    org_hierarchy: dict[str, Any],
):
    """验证连续多级主管(CONTINUOUS_LEADERS)、指定岗位(POST)、发起人自选(INITIATOR_SELECT)、表单成员/部门主管及同人自动去重"""
    cat_id = org_hierarchy["categories"]["general"]
    alice_h = make_headers("u_dev_alice")
    lead_h = make_headers("u_leader_team")
    dir_h = make_headers("u_director_rd")
    p1_h = make_headers("u_peer_1")

    # 给 u_peer_3 绑定 ceo 岗位
    posts = {p["code"]: p["id"] for p in client.get("/v1/oa/org/posts", headers=admin_headers).json()["items"]}
    assert (
        client.put(
            "/v1/oa/org/members/u_peer_3",
            headers=admin_headers,
            json={
                "uid": "u_peer_3",
                "real_name": "冯总经理",
                "rank_level": 18,
                "depts": [{"dept_id": org_hierarchy["root_id"], "is_primary": 1}],
                "post_ids": [posts["ceo"]],
            },
        ).status_code
        == 200
    )

    tpl = client.post(
        "/v1/oa/templates",
        headers=admin_headers,
        json={
            "code": "tpl_all_strategies",
            "name": "全选人策略与自动去重验证单",
            "category_id": cat_id,
            "settings": {"allowWithdraw": True, "autoDeduplicate": True},
            "form_schema": [
                {"key": "reviewer_uid", "type": "member", "label": "表单指定协审人", "required": True},
                {"key": "target_dept", "type": "dept", "label": "表单关联部门", "required": True},
            ],
            "process_model": {
                "id": "node_root",
                "type": "START",
                "name": "发起人",
                "childNode": {
                    "id": "n_cont",
                    "type": "APPROVAL",
                    "name": "连续多级主管至总监",
                    "props": {
                        "assigneeType": "CONTINUOUS_LEADERS",
                        "maxLevel": 3,
                        "stopRankLevel": 12,
                        "multiMode": "SEQ",
                    },
                    "childNode": {
                        "id": "n_form_dept",
                        "type": "APPROVAL",
                        "name": "表单所选部门主管(预期同人去重自动通过)",
                        "props": {"assigneeType": "FORM_DEPT_LEADER", "formField": "target_dept"},
                        "childNode": {
                            "id": "n_form_mem",
                            "type": "APPROVAL",
                            "name": "表单指定成员审批",
                            "props": {"assigneeType": "FORM_MEMBER", "formField": "reviewer_uid"},
                            "childNode": {
                                "id": "n_init_sel",
                                "type": "APPROVAL",
                                "name": "发起人自选审批人",
                                "props": {"assigneeType": "INITIATOR_SELECT"},
                                "childNode": {
                                    "id": "n_post",
                                    "type": "APPROVAL",
                                    "name": "总经理岗位终审",
                                    "props": {"assigneeType": "POST", "postCodes": ["ceo"]},
                                    "childNode": None,
                                },
                            },
                        },
                    },
                },
            },
        },
    )
    assert tpl.status_code == 200, tpl.text
    tid = tpl.json()["id"]

    # target_dept 选研发中心（主管为 u_director_rd），由于前序连续主管已包含 u_director_rd，n_form_dept 将触发自动去重通过！
    # n_init_sel 发起人自选 u_peer_1（与 n_form_mem 相同，也将触发相邻同人自动去重通过！）
    inst = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={
            "template_id": tid,
            "form_data": {"reviewer_uid": "u_peer_1", "target_dept": org_hierarchy["rd_id"]},
            "applicant_selected": {"n_init_sel": ["u_peer_1"]},
        },
    ).json()
    iid = inst["id"]

    # 1. 连续多级主管依次审批：先钱后端主管 -> 再赵研发总监（达到 rank_level=12 截止）
    assert client.post(f"/v1/oa/instances/{iid}/approve", headers=lead_h, json={}).json()["status"] == "RUNNING"
    after_dir = client.post(f"/v1/oa/instances/{iid}/approve", headers=dir_h, json={}).json()
    # 赵研发总监审完后，n_form_dept 因同为赵研发总监自动去重跳过，直接到达 n_form_mem（郑会审甲 u_peer_1）！
    assert after_dir["current_node_names"] == "表单指定成员审批"

    # 2. u_peer_1 审完 n_form_mem 后，n_init_sel 因同为 u_peer_1 自动去重跳过，直接到达总经理岗位节点（冯总经理 u_peer_3）！
    after_p1 = client.post(f"/v1/oa/instances/{iid}/approve", headers=p1_h, json={}).json()
    assert after_p1["current_node_names"] == "总经理岗位终审"

    # 3. 冯总经理（POST=ceo）同意 -> 办结 APPROVED
    assert client.post(f"/v1/oa/instances/{iid}/approve", headers=make_headers("u_peer_3"), json={}).json()["status"] == "APPROVED"


def test_signature_enforcement_purchase_row_multiply_and_admin_intervene(
    client: TestClient,
    admin_headers: dict[str, str],
    make_headers: Callable[[str], dict[str, str]],
    org_hierarchy: dict[str, Any],
):
    """验证采购清单行内数量*单价自动算小计与总额、电子手写签名强制校验、管理员强制干预转交及可见范围/停用控制"""
    alice_h = make_headers("u_dev_alice")
    lead_h = make_headers("u_leader_team")
    p1_h = make_headers("u_peer_1")

    # 1. 采购申请：验证明细行 qty * unit_price 自动计算 subtotal 并汇总 total_price (<5000 不走总经理)
    pur_id = org_hierarchy["templates"]["purchase_apply"]
    pur_inst = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={
            "template_id": pur_id,
            "form_data": {
                "purchase_title": "研发显示器增配",
                "expect_date": "2026-12-28",
                "goods_list": [
                    {"name": "4K显示器", "qty": 2, "unit_price": 1500},
                    {"name": "Type-C扩展坞", "qty": 3, "unit_price": 200},
                ],
                "reason": "新入职工程师办公设备",
            },
        },
    )
    assert pur_inst.status_code == 200, pur_inst.text
    pid = pur_inst.json()["id"]
    p_det = client.get(f"/v1/oa/instances/{pid}", headers=alice_h).json()
    p_form = p_det["instance"]["form_data"]
    assert p_form["goods_list"][0]["subtotal"] == 3000.0
    assert p_form["goods_list"][1]["subtotal"] == 600.0
    assert p_form["total_price"] == 3600.0
    assert p_form["total_price_upper"] == "叁仟陆佰元整"

    # 2. 管理员强制转交干预：普通员工调用 admin_intervene=True 被 403 拒绝，超管调用成功转交
    pending_tid = p_det["tasks"][0]["id"]
    assert (
        client.post(
            f"/v1/oa/instances/{pid}/transfer",
            headers=p1_h,
            json={"task_id": pending_tid, "target_uid": "u_peer_2", "admin_intervene": True},
        ).status_code
        == 403
    )
    intervene_ok = client.post(
        f"/v1/oa/instances/{pid}/transfer",
        headers=admin_headers,
        json={"task_id": pending_tid, "target_uid": "u_peer_1", "comment": "原主管休假，管理员干预转交", "admin_intervene": True},
    )
    assert intervene_ok.status_code == 200
    assert "郑会审甲" in intervene_ok.json()["current_assignee_names"]

    # 3. 手写电子签名强制要求 + 模板发起可见范围 + 模板停用拦截 + /oa-web/ 静态托管探针
    sig_tpl = client.post(
        "/v1/oa/templates",
        headers=admin_headers,
        json={
            "code": "tpl_sig_and_scope",
            "name": "电子签章专属审批",
            "category_id": org_hierarchy["categories"]["admin"],
            "visible_scope": {"type": "USERS", "values": ["u_dev_alice"]},
            "settings": {"requireSignature": True, "allowWithdraw": False},
            "form_schema": [{"key": "note", "type": "text", "label": "签批内容", "required": True}],
            "process_model": {
                "id": "node_root",
                "type": "START",
                "name": "发起人",
                "childNode": {
                    "id": "node_sig",
                    "type": "APPROVAL",
                    "name": "主管手写签批",
                    "props": {"assigneeType": "USERS", "userIds": ["u_leader_team"]},
                    "childNode": None,
                },
            },
        },
    ).json()
    sig_tid = sig_tpl["id"]

    # 不在可见范围内的 u_peer_1 发起被 403 拦截
    assert (
        client.post(
            "/v1/oa/instances",
            headers=p1_h,
            json={"template_id": sig_tid, "form_data": {"note": "越权发起"}},
        ).status_code
        == 403
    )

    # 在可见范围内的 u_dev_alice 正常发起
    sig_inst = client.post(
        "/v1/oa/instances",
        headers=alice_h,
        json={"template_id": sig_tid, "form_data": {"note": "请手写签批"}},
    ).json()
    sid = sig_inst["id"]

    # allowWithdraw=False 时禁止撤回
    assert client.post(f"/v1/oa/instances/{sid}/cancel", headers=alice_h, json={}).status_code == 400

    # requireSignature=True 时未传 signature_data 拒绝通过(400)，传入签名后正常通过
    assert client.post(f"/v1/oa/instances/{sid}/approve", headers=lead_h, json={"comment": "无签名"}).status_code == 400
    ap_sig = client.post(
        f"/v1/oa/instances/{sid}/approve",
        headers=lead_h,
        json={"comment": "已签字", "signature_data": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAUA"},
    )
    assert ap_sig.status_code == 200 and ap_sig.json()["status"] == "APPROVED"

    # 停用模板后禁止发起新单
    assert client.patch(f"/v1/oa/templates/{sig_tid}/status", headers=admin_headers, json={"status": 0}).status_code == 200
    assert (
        client.post(
            "/v1/oa/instances",
            headers=alice_h,
            json={"template_id": sig_tid, "form_data": {"note": "停用后发起"}},
        ).status_code
        == 400
    )

    # 验证 /oa-web/ SPA 静态页托管路由返回 200
    spa_resp = client.get("/oa-web/")
    assert spa_resp.status_code == 200
    assert "EnpuOA Test" in spa_resp.text

