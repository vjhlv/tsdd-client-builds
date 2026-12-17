"""
企业组织架构（无限级部门树、物化路径 ancestors 递归重算、一人多部门、主管配置、高管号码脱敏、离职即刻冻结与卸任）
及 RBAC 功能权限拦截 + 5 级 DataScope 台账数据隔离端到端自动化测试
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi.testclient import TestClient


def _flatten_depts(tree: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}

    def _walk(nodes: list[dict[str, Any]]) -> None:
        for n in nodes:
            result[n["code"] or n["name"]] = n
            _walk(n.get("children") or [])

    _walk(tree)
    return result


def test_seed_defaults_ready(client: TestClient, admin_headers: dict[str, str]):
    """验证种子初始化：双路由前缀健康检查、默认部门树、7大岗位、三级菜单树、6大预置角色自动就绪"""
    # 1. 双前缀挂载校验
    r1 = client.get("/v1/oa/health")
    r2 = client.get("/api/v1/oa/health")
    assert r1.status_code == 200 and r1.json()["status"] == "up"
    assert r2.status_code == 200 and r2.json()["service"] == "enpu-oa"

    # 2. 默认部门树：恩普科技 -> 5 个一级业务部门
    dept_resp = client.get("/v1/oa/org/depts/tree", headers=admin_headers)
    assert dept_resp.status_code == 200
    tree = dept_resp.json()["tree"]
    assert len(tree) == 1
    root = tree[0]
    assert root["name"] == "恩普科技"
    assert root["code"] == "enpu_root"
    assert root["ancestors"] == "0"
    child_codes = {c["code"] for c in root["children"]}
    assert child_codes == {"exec_office", "rd_center", "finance_dept", "hr_admin_dept", "biz_ops_dept"}
    for c in root["children"]:
        assert c["ancestors"] == f"0,{root['id']}"

    # 3. 标准岗位
    post_resp = client.get("/v1/oa/org/posts", headers=admin_headers)
    assert post_resp.status_code == 200
    post_codes = {p["code"] for p in post_resp.json()["items"]}
    assert {"ceo", "dept_director", "team_lead", "hrbp", "fin_accountant", "fin_cashier", "engineer"} <= post_codes

    # 4. 三级菜单权限树（DIR -> MENU -> BTN）
    menu_resp = client.get("/v1/oa/rbac/menus", headers=admin_headers)
    assert menu_resp.status_code == 200
    menu_data = menu_resp.json()
    menu_tree = menu_data["tree"]
    flat_menus = menu_data["flat"]
    assert len(menu_tree) == 3  # org, rbac, wf 三大一级目录
    assert len(flat_menus) >= 18
    assert "sys:release:manage" in {m["perm_code"] for m in flat_menus}
    dir_types = {m["menu_type"] for m in menu_tree}
    assert dir_types == {"DIR"}
    # 验证存在完整的 DIR -> MENU -> BTN 三层深度
    has_level_3_btn = any(
        btn["menu_type"] == "BTN"
        for d in menu_tree
        for m in d["children"]
        if m["menu_type"] == "MENU"
        for btn in m["children"]
    )
    assert has_level_3_btn is True

    # 5. 6 大预置角色
    role_resp = client.get("/v1/oa/rbac/roles", headers=admin_headers)
    assert role_resp.status_code == 200
    roles = {r["code"]: r for r in role_resp.json()["items"]}
    expected_scopes = {
        "super_admin": 1,
        "org_admin": 1,
        "wf_admin": 1,
        "finance_auditor": 1,
        "dept_manager": 4,
        "employee": 5,
    }
    assert set(expected_scopes.keys()) <= set(roles.keys())
    for code, scope in expected_scopes.items():
        assert roles[code]["data_scope"] == scope
        assert roles[code]["is_builtin"] == 1


def test_multi_level_dept_move_ancestors_and_cycle_guard(client: TestClient, admin_headers: dict[str, str]):
    """验证多级部门创建、移动父节点时子树 ancestors 物化路径自动递归更新及防环拦截"""
    tree = client.get("/v1/oa/org/depts/tree", headers=admin_headers).json()["tree"]
    depts = _flatten_depts(tree)
    root_id = depts["enpu_root"]["id"]
    rd_id = depts["rd_center"]["id"]
    ops_id = depts["biz_ops_dept"]["id"]

    # 在研发中心下创建三级子树：平台架构部 -> 后端研发组 -> 核心引擎小组
    d_plat = client.post(
        "/v1/oa/org/depts",
        headers=admin_headers,
        json={"parent_id": rd_id, "name": "平台架构部", "code": "plat_arch", "sort_order": 1},
    ).json()
    d_backend = client.post(
        "/v1/oa/org/depts",
        headers=admin_headers,
        json={"parent_id": d_plat["id"], "name": "后端研发组", "code": "backend_team", "sort_order": 1},
    ).json()
    d_engine = client.post(
        "/v1/oa/org/depts",
        headers=admin_headers,
        json={"parent_id": d_backend["id"], "name": "核心引擎小组", "code": "engine_sub", "sort_order": 1},
    ).json()

    assert d_plat["ancestors"] == f"0,{root_id},{rd_id}"
    assert d_backend["ancestors"] == f"0,{root_id},{rd_id},{d_plat['id']}"
    assert d_engine["ancestors"] == f"0,{root_id},{rd_id},{d_plat['id']},{d_backend['id']}"

    # 防环拦截 1：不能将自身设为父部门
    self_parent_resp = client.put(
        f"/v1/oa/org/depts/{d_plat['id']}",
        headers=admin_headers,
        json={"parent_id": d_plat["id"], "name": "平台架构部", "code": "plat_arch"},
    )
    assert self_parent_resp.status_code == 400

    # 防环拦截 2：不能将父部门移动到其子孙部门（核心引擎小组）下
    cycle_resp = client.put(
        f"/v1/oa/org/depts/{d_plat['id']}",
        headers=admin_headers,
        json={"parent_id": d_engine["id"], "name": "平台架构部", "code": "plat_arch"},
    )
    assert cycle_resp.status_code == 400
    assert "子部门" in cycle_resp.json()["detail"]

    # 正常移动：将「平台架构部」从「研发中心」整体迁移至「市场运营部」下
    move_resp = client.put(
        f"/v1/oa/org/depts/{d_plat['id']}",
        headers=admin_headers,
        json={"parent_id": ops_id, "name": "平台架构部", "code": "plat_arch"},
    )
    assert move_resp.status_code == 200
    assert move_resp.json()["ancestors"] == f"0,{root_id},{ops_id}"

    # 校验整棵子树的 ancestors 均已递归重算更新
    updated_tree = client.get("/v1/oa/org/depts/tree", headers=admin_headers).json()["tree"]
    updated_map = _flatten_depts(updated_tree)
    assert updated_map["plat_arch"]["ancestors"] == f"0,{root_id},{ops_id}"
    assert updated_map["backend_team"]["ancestors"] == f"0,{root_id},{ops_id},{d_plat['id']}"
    assert updated_map["engine_sub"]["ancestors"] == f"0,{root_id},{ops_id},{d_plat['id']},{d_backend['id']}"

    # 含子部门时禁止直接删除父部门
    del_non_empty = client.delete(f"/v1/oa/org/depts/{d_plat['id']}", headers=admin_headers)
    assert del_non_empty.status_code == 400


def test_member_multi_depts_leader_mobile_mask_and_resignation_freeze(
    client: TestClient,
    admin_headers: dict[str, str],
    make_headers: Callable[[str], dict[str, str]],
):
    """
    验证：
    1. 员工创建、一人多部门（1 主部门 + 2 兼职部门）、设为主管
    2. 高管手机号对普通员工自动脱敏（139****8899），对人事管理员与高管本人显示明文
    3. 员工设为离职（employment_status=3）后立即被 403 拦截，且自动从部门主管职位卸任
    """
    depts = _flatten_depts(client.get("/v1/oa/org/depts/tree", headers=admin_headers).json()["tree"])
    exec_id = depts["exec_office"]["id"]
    rd_id = depts["rd_center"]["id"]
    fin_id = depts["finance_dept"]["id"]
    ops_id = depts["biz_ops_dept"]["id"]

    # 1. 创建开启号码隐藏保护的高管（hide_mobile=1）
    vp_resp = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "uid": "u_vp_zhang",
            "emp_no": "EP0002",
            "real_name": "张副总裁",
            "mobile": "13912348899",
            "job_title": "副总裁",
            "rank_level": 15,
            "hide_mobile": 1,
            "depts": [{"dept_id": exec_id, "is_primary": 1, "is_leader": 1}],
        },
    )
    assert vp_resp.status_code == 200

    # 2. 创建一人多部门主管（主部门：研发中心；兼职部门：财务部、市场运营部）
    lead_resp = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "uid": "u_multi_lead",
            "emp_no": "EP0010",
            "real_name": "李研发总监",
            "mobile": "13800001111",
            "job_title": "研发总监",
            "rank_level": 12,
            "depts": [
                {"dept_id": rd_id, "is_primary": 1, "is_leader": 0},
                {"dept_id": fin_id, "is_primary": 0, "is_leader": 0},
                {"dept_id": ops_id, "is_primary": 0, "is_leader": 0},
            ],
        },
    )
    assert lead_resp.status_code == 200
    lead_data = lead_resp.json()
    assert lead_data["primary_dept_id"] == rd_id
    assert len(lead_data["depts"]) == 3
    assert sum(1 for d in lead_data["depts"] if d["is_primary"] == 1) == 1
    assert sum(1 for d in lead_data["depts"] if d["is_primary"] == 0) == 2

    # 通过部门更新接口将李研发总监设为研发中心负责人（自动授予 dept_manager 角色）
    set_leader_resp = client.put(
        f"/v1/oa/org/depts/{rd_id}",
        headers=admin_headers,
        json={"parent_id": depts["enpu_root"]["id"], "name": "研发中心", "code": "rd_center", "leader_uid": "u_multi_lead"},
    )
    assert set_leader_resp.status_code == 200

    # 验证李研发总监当前可正常访问并自动拥有 dept_manager 角色
    me_lead = client.get("/v1/oa/auth/me", headers=make_headers("u_multi_lead"))
    assert me_lead.status_code == 200
    assert "dept_manager" in me_lead.json()["security"]["role_codes"]

    # 3. 创建普通员工王小明，校验查看高管手机号自动脱敏
    emp_resp = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "uid": "u_normal_emp",
            "emp_no": "EP0099",
            "real_name": "王小明",
            "mobile": "13766667777",
            "job_title": "工程师",
            "rank_level": 5,
            "depts": [{"dept_id": rd_id, "is_primary": 1, "is_leader": 0}],
        },
    )
    assert emp_resp.status_code == 200

    # 普通员工查看通讯录 -> 张副总裁手机号被脱敏，未开启隐藏的同事显示正常
    emp_view = client.get("/v1/oa/org/members", headers=make_headers("u_normal_emp"))
    assert emp_view.status_code == 200
    members_for_emp = {m["uid"]: m for m in emp_view.json()["items"]}
    assert members_for_emp["u_vp_zhang"]["mobile"] == "139****8899"
    assert members_for_emp["u_multi_lead"]["mobile"] == "13800001111"

    # 管理员与高管本人查看通讯录 -> 显示完整明文手机号
    admin_view = client.get("/v1/oa/org/members", headers=admin_headers).json()["items"]
    assert {m["uid"]: m for m in admin_view}["u_vp_zhang"]["mobile"] == "13912348899"
    vp_self_view = client.get("/v1/oa/org/members", headers=make_headers("u_vp_zhang")).json()["items"]
    assert {m["uid"]: m for m in vp_self_view}["u_vp_zhang"]["mobile"] == "13912348899"

    # 4. 将研发中心负责人「李研发总监」办理离职（employment_status=3，模拟前端表单原样携带 depts）
    resign_resp = client.put(
        "/v1/oa/org/members/u_multi_lead",
        headers=admin_headers,
        json={
            "uid": "u_multi_lead",
            "emp_no": "EP0010",
            "real_name": "李研发总监",
            "mobile": "13800001111",
            "job_title": "研发总监",
            "rank_level": 12,
            "employment_status": 3,
            "depts": [
                {"dept_id": rd_id, "is_primary": 1, "is_leader": 1},
                {"dept_id": fin_id, "is_primary": 0, "is_leader": 0},
            ],
        },
    )
    assert resign_resp.status_code == 200
    assert resign_resp.json()["employment_status"] == 3
    assert all(d["is_leader"] == 0 for d in resign_resp.json()["depts"])

    # 离职员工立即被 403 冻结拦截
    frozen_resp = client.get("/v1/oa/auth/me", headers=make_headers("u_multi_lead"))
    assert frozen_resp.status_code == 403
    assert "离职" in frozen_resp.json()["detail"]

    # 研发中心主管位自动卸任清空
    after_tree = _flatten_depts(client.get("/v1/oa/org/depts/tree", headers=admin_headers).json()["tree"])
    assert after_tree["rd_center"]["leader_uid"] == ""
    assert after_tree["rd_center"]["leader_name"] == ""


def test_rbac_permission_interception_and_5_level_datascope(
    client: TestClient,
    admin_headers: dict[str, str],
    make_headers: Callable[[str], dict[str, str]],
):
    """
    验证 RBAC 权限拦截（普通员工调用管理接口 403）
    以及 5 级 DataScope 台账数据隔离（1=全公司, 2=自定义部门, 3=仅本部门, 4=本部门及所有子孙部门, 5=仅本人）
    """
    depts = _flatten_depts(client.get("/v1/oa/org/depts/tree", headers=admin_headers).json()["tree"])
    rd_id = depts["rd_center"]["id"]
    fin_id = depts["finance_dept"]["id"]
    ops_id = depts["biz_ops_dept"]["id"]

    # 在研发中心下建立子部门「后端部」与孙部门「存储组」
    d_child = client.post(
        "/v1/oa/org/depts",
        headers=admin_headers,
        json={"parent_id": rd_id, "name": "后端部", "code": "rd_child"},
    ).json()["id"]
    d_grand = client.post(
        "/v1/oa/org/depts",
        headers=admin_headers,
        json={"parent_id": d_child, "name": "存储组", "code": "rd_grand"},
    ).json()["id"]

    # 创建普通员工并验证 RBAC 管理接口 403 拦截
    client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "uid": "u_plain_staff",
            "real_name": "普通员工甲",
            "depts": [{"dept_id": rd_id, "is_primary": 1}],
        },
    )
    staff_h = make_headers("u_plain_staff")
    assert client.post("/v1/oa/org/depts", headers=staff_h, json={"name": "非法部门"}).status_code == 403
    assert client.post("/v1/oa/org/members", headers=staff_h, json={"real_name": "非法员工"}).status_code == 403
    assert client.post("/v1/oa/rbac/roles", headers=staff_h, json={"code": "x", "name": "x"}).status_code == 403
    assert client.get("/v1/oa/instances?scope=ledger", headers=staff_h).status_code == 403
    assert client.get("/v1/oa/templates?manage=true", headers=staff_h).status_code == 403

    # 系统预置角色保护校验
    roles = {r["code"]: r for r in client.get("/v1/oa/rbac/roles", headers=admin_headers).json()["items"]}
    assert client.delete(f"/v1/oa/rbac/roles/{roles['employee']['id']}", headers=admin_headers).status_code == 400
    assert (
        client.put(
            f"/v1/oa/rbac/roles/{roles['super_admin']['id']}",
            headers=admin_headers,
            json={"code": "super_admin", "name": "超管", "data_scope": 5},
        ).status_code
        == 400
    )

    # 在 5 个不同部门分别创建员工并发起「外出公干」审批单作为台账样本
    tpls = {t["code"]: t["id"] for t in client.get("/v1/oa/templates", headers=admin_headers).json()["items"]}
    fw_tpl_id = tpls["field_work"]

    dept_authors = [
        ("u_author_rd", "研发本部员工", rd_id),
        ("u_author_child", "后端子部员工", d_child),
        ("u_author_grand", "存储孙组员工", d_grand),
        ("u_author_fin", "财务部员工", fin_id),
        ("u_author_ops", "运营部员工", ops_id),
    ]
    inst_by_dept: dict[int, int] = {}
    for uid, rname, did in dept_authors:
        r_m = client.post(
            "/v1/oa/org/members",
            headers=admin_headers,
            json={"uid": uid, "real_name": rname, "depts": [{"dept_id": did, "is_primary": 1}]},
        )
        assert r_m.status_code == 200
        r_inst = client.post(
            "/v1/oa/instances",
            headers=make_headers(uid),
            json={
                "template_id": fw_tpl_id,
                "dept_id": did,
                "form_data": {
                    "destination": f"客户现场-{did}",
                    "out_range": ["2026-12-18 09:00", "2026-12-18 13:00"],
                    "out_hours": 4,
                    "reason": f"部门{did}外出联调",
                },
            },
        )
        assert r_inst.status_code == 200, r_inst.text
        inst_by_dept[did] = r_inst.json()["id"]

    # 创建 5 个分别绑定 DataScope = 1, 2, 3, 4, 5 且拥有 wf:instance:ledger 权限的角色
    scope_configs = [
        ("role_ds_1", "台账全公司权限", 1, []),
        ("role_ds_2", "台账自定义财务运营权限", 2, [fin_id, ops_id]),
        ("role_ds_3", "台账仅本部门权限", 3, []),
        ("role_ds_4", "台账本部门及子孙权限", 4, []),
        ("role_ds_5", "台账仅本人权限", 5, []),
    ]
    viewer_uids: dict[int, str] = {}
    for r_code, r_name, ds, custom_ids in scope_configs:
        cr = client.post(
            "/v1/oa/rbac/roles",
            headers=admin_headers,
            json={
                "code": r_code,
                "name": r_name,
                "data_scope": ds,
                "custom_dept_ids": custom_ids,
                "perm_codes": ["wf:workplace:use", "wf:instance:ledger", "wf:instance:export"],
            },
        )
        assert cr.status_code == 200, cr.text
        rid = cr.json()["id"]
        v_uid = f"u_viewer_ds{ds}"
        viewer_uids[ds] = v_uid
        # 5 名测试观察员均隶属于「研发中心 (rd_id)」主部门，且各自发起 1 张本人单据
        cm = client.post(
            "/v1/oa/org/members",
            headers=admin_headers,
            json={
                "uid": v_uid,
                "real_name": f"观察员DS{ds}",
                "depts": [{"dept_id": rd_id, "is_primary": 1}],
                "role_ids": [rid],
            },
        )
        assert cm.status_code == 200

    # 让 DataScope=5 的观察员自己发起一张审批单
    own_ds5_inst = client.post(
        "/v1/oa/instances",
        headers=make_headers(viewer_uids[5]),
        json={
            "template_id": fw_tpl_id,
            "dept_id": rd_id,
            "form_data": {
                "destination": "DS5本人外出地点",
                "out_range": ["2026-12-19 14:00", "2026-12-19 17:00"],
                "out_hours": 3,
                "reason": "本人外出",
            },
        },
    ).json()["id"]

    def _query_ledger_ids(uid: str) -> set[int]:
        res = client.get("/v1/oa/instances?scope=ledger", headers=make_headers(uid))
        assert res.status_code == 200, res.text
        return {item["id"] for item in res.json()["items"]}

    all_sample_ids = set(inst_by_dept.values()) | {own_ds5_inst}

    # DataScope = 1：看全公司全部审批单
    ds1_ids = _query_ledger_ids(viewer_uids[1])
    assert ds1_ids == all_sample_ids

    # DataScope = 2：仅看自定义指定的 [财务部, 市场运营部]
    ds2_ids = _query_ledger_ids(viewer_uids[2])
    assert ds2_ids == {inst_by_dept[fin_id], inst_by_dept[ops_id]}

    # DataScope = 3：仅看本部门（研发中心本级，不含后端子部与存储孙组，也不含财务/运营）
    ds3_ids = _query_ledger_ids(viewer_uids[3])
    assert ds3_ids == {inst_by_dept[rd_id], own_ds5_inst}

    # DataScope = 4：看本部门及全部子孙部门（研发中心 + 后端部 + 存储组，不含财务/运营）
    ds4_ids = _query_ledger_ids(viewer_uids[4])
    assert ds4_ids == {inst_by_dept[rd_id], inst_by_dept[d_child], inst_by_dept[d_grand], own_ds5_inst}

    # DataScope = 5：仅本人（虽然同在研发中心，但看不到研发中心其他同事发起的单据！）
    ds5_ids = _query_ledger_ids(viewer_uids[5])
    assert ds5_ids == {own_ds5_inst}
    # DataScope = 5 直接调他人单据详情接口应被 403 拒绝
    assert client.get(f"/v1/oa/instances/{inst_by_dept[rd_id]}", headers=make_headers(viewer_uids[5])).status_code == 403


def test_post_crud_and_role_member_assignment(
    client: TestClient,
    admin_headers: dict[str, str],
    make_headers: Callable[[str], dict[str, str]],
):
    """验证岗位创建编辑、角色成员批量授权、super_admin 最小人数保护与自定义角色生命周期"""
    # 1. 创建与修改岗位
    cp = client.post(
        "/v1/oa/org/posts",
        headers=admin_headers,
        json={"code": "arch_expert", "name": "首席架构师", "sort_order": 2},
    )
    assert cp.status_code == 200
    pid = cp.json()["id"]
    assert client.post("/v1/oa/org/posts", headers=admin_headers, json={"code": "arch_expert", "name": "重复"}).status_code == 400
    up = client.put(
        f"/v1/oa/org/posts/{pid}",
        headers=admin_headers,
        json={"code": "arch_expert", "name": "首席系统架构师", "sort_order": 1, "status": 1},
    )
    assert up.status_code == 200 and up.json()["name"] == "首席系统架构师"

    # 2. 创建自定义角色并绑定成员，有成员时禁止直接删除，解绑后可正常删除
    cr = client.post(
        "/v1/oa/rbac/roles",
        headers=admin_headers,
        json={"code": "temp_auditor", "name": "临时审计角色", "data_scope": 3, "perm_codes": ["org:dept:view"]},
    )
    assert cr.status_code == 200
    rid = cr.json()["id"]

    client.post("/v1/oa/org/members", headers=admin_headers, json={"uid": "u_temp_1", "real_name": "临时员"})
    bind_res = client.put(f"/v1/oa/rbac/roles/{rid}/members", headers=admin_headers, json={"uids": ["u_temp_1"]})
    assert bind_res.status_code == 200 and bind_res.json()["member_count"] == 1

    # 仍有关联员工时不可删除
    assert client.delete(f"/v1/oa/rbac/roles/{rid}", headers=admin_headers).status_code == 400

    # 解除关联员工后可删除
    assert client.put(f"/v1/oa/rbac/roles/{rid}/members", headers=admin_headers, json={"uids": []}).status_code == 200
    assert client.delete(f"/v1/oa/rbac/roles/{rid}", headers=admin_headers).status_code == 200

    # super_admin 不允许清空为 0 人
    roles = {r["code"]: r for r in client.get("/v1/oa/rbac/roles", headers=admin_headers).json()["items"]}
    assert (
        client.put(
            f"/v1/oa/rbac/roles/{roles['super_admin']['id']}/members",
            headers=admin_headers,
            json={"uids": []},
        ).status_code
        == 400
    )

