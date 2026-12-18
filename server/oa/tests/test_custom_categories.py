"""
自定义审批分类（新增 / 重命名 / 排序 / 删除）自动化测试：
1. 普通员工无 wf:template:design 权限增删改分类 -> 403
2. 管理员新建自定义分类 + 重名校验 400 + 用新分类创建模板后在 /templates 分组展示
3. 重命名与调整 sort_order 实时生效
4. 非空分类禁止删除（400）；删除空分类成功；再次执行 seed_all_defaults 不会重生已删除的空分类
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from enpu_oa.db import get_session_factory
from enpu_oa.seed import seed_all_defaults


def test_custom_approval_categories_full_lifecycle(client: TestClient, admin_headers, make_headers):
    # 0. 创建普通员工测试越权拦截
    r_emp = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={"uid": "u_cat_emp", "real_name": "普通同事", "job_title": "专员"},
    )
    assert r_emp.status_code == 200

    # 普通员工尝试创建分类 -> 403
    r_forbid_add = client.post(
        "/v1/oa/categories",
        headers=make_headers("u_cat_emp"),
        json={"name": "非法分类"},
    )
    assert r_forbid_add.status_code == 403

    # 1. 查询初始分类列表（含 template_count）
    r_init = client.get("/v1/oa/categories", headers=admin_headers)
    assert r_init.status_code == 200
    init_cats = r_init.json()["items"]
    assert len(init_cats) >= 4
    assert all("template_count" in c for c in init_cats)
    fallback_cat_id = init_cats[0]["id"]

    # 2. 管理员新建自定义分类「法务合同」
    r_add = client.post(
        "/v1/oa/categories",
        headers=admin_headers,
        json={"name": "法务合同", "sort_order": 5},
    )
    assert r_add.status_code == 200, r_add.text
    created_cat = r_add.json()
    cat_id = created_cat["id"]
    assert created_cat["name"] == "法务合同"
    assert created_cat["sort_order"] == 5
    assert created_cat["template_count"] == 0

    # 重名分类校验 -> 400
    r_dup = client.post(
        "/v1/oa/categories",
        headers=admin_headers,
        json={"name": "法务合同"},
    )
    assert r_dup.status_code == 400

    # 3. 使用该自定义分类发布一套新审批模板
    tpl_payload = {
        "name": "销售合同用印审定",
        "category_id": cat_id,
        "description": "合同审查专用",
        "form_schema": [
            {"key": "contract_title", "type": "text", "label": "合同标题", "required": True},
        ],
        "process_model": {
            "id": "node_root",
            "type": "START",
            "name": "发起人",
            "props": {"initiatorScope": {"type": "ALL"}},
            "childNode": {
                "id": "node_appr_1",
                "type": "APPROVAL",
                "name": "法务审核",
                "props": {
                    "assigneeType": "DEPT_LEADER",
                    "leaderLevel": 1,
                    "multiMode": "AND",
                    "emptyAction": "TO_ADMIN",
                },
                "childNode": None,
            },
        },
    }
    r_tpl = client.post("/v1/oa/templates", headers=admin_headers, json=tpl_payload)
    assert r_tpl.status_code == 200, r_tpl.text
    tpl_id = r_tpl.json()["id"]

    # 员工端 /templates 的 groups 自动展示「法务合同」分组
    r_groups = client.get("/v1/oa/templates", headers=make_headers("u_cat_emp"))
    assert r_groups.status_code == 200
    groups = r_groups.json()["groups"]
    legal_grp = next((g for g in groups if g["category_id"] == cat_id), None)
    assert legal_grp is not None
    assert legal_grp["category_name"] == "法务合同"
    assert any(t["id"] == tpl_id for t in legal_grp["templates"])

    # 4. 非空分类禁止删除 -> 400
    r_del_nonempty = client.delete(f"/v1/oa/categories/{cat_id}", headers=admin_headers)
    assert r_del_nonempty.status_code == 400

    # 普通员工尝试改名/删除 -> 403
    assert (
        client.put(
            f"/v1/oa/categories/{cat_id}",
            headers=make_headers("u_cat_emp"),
            json={"name": "越权改名"},
        ).status_code
        == 403
    )
    assert client.delete(f"/v1/oa/categories/{cat_id}", headers=make_headers("u_cat_emp")).status_code == 403

    # 5. 管理员重命名分类并调至排序 #1
    r_upd = client.put(
        f"/v1/oa/categories/{cat_id}",
        headers=admin_headers,
        json={"name": "法务与合规", "sort_order": 1},
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["name"] == "法务与合规"
    assert r_upd.json()["sort_order"] == 1
    assert r_upd.json()["template_count"] == 1

    # 6. 将模板移回其他分类后删除该空分类，并验证 seed_all_defaults 不会重生已删分类
    tpl_payload["category_id"] = fallback_cat_id
    r_move = client.put(f"/v1/oa/templates/{tpl_id}", headers=admin_headers, json=tpl_payload)
    assert r_move.status_code == 200, r_move.text

    r_del_ok = client.delete(f"/v1/oa/categories/{cat_id}", headers=admin_headers)
    assert r_del_ok.status_code == 200, r_del_ok.text

    # 验证再次执行 seed_all_defaults 后仍保持幂等，不重生不存在的分类
    with get_session_factory()() as db:
        seed_all_defaults(db)

    r_after = client.get("/v1/oa/categories", headers=admin_headers)
    assert r_after.status_code == 200
    assert all(c["id"] != cat_id for c in r_after.json()["items"])
