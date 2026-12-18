"""
服务端性能优化专项自动化测试：
1. 员工列表 GET /v1/oa/org/members 批量预取（25 名员工仅执行 <= 12 条 SQL，彻底消除 7N+2 N+1 查询风暴）
2. RBAC 鉴权安全上下文短缓存命中及写操作（改角色/离职冻结）0 秒立即失效校验
3. 超轻量红点接口 GET /v1/oa/auth/badges 准确性与 /oa-web/ 静态资源 immutable / no-cache 缓存头校验
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from fastapi.testclient import TestClient
from sqlalchemy import event

from enpu_oa import auth as oa_auth
from enpu_oa.db import get_engine
from enpu_oa.im_account_service import clear_mock_im_users


def test_org_members_batch_query_eliminates_n_plus_1(client: TestClient, admin_headers: dict[str, str]):
    """创建 25 名带部门/岗位/角色的员工，断言一次 GET /org/members 执行 SQL 总数 <= 12（旧版 > 180 条）"""
    clear_mock_im_users()
    tree = client.get("/v1/oa/org/depts/tree", headers=admin_headers).json()["tree"]
    root_id = tree[0]["id"]
    roles = {r["code"]: r["id"] for r in client.get("/v1/oa/rbac/roles", headers=admin_headers).json()["items"]}
    post_id = client.post(
        "/v1/oa/org/posts",
        headers=admin_headers,
        json={"code": "PERF_ENG", "name": "性能测试工程师"},
    ).json()["id"]

    # 批量创建 25 名员工
    for idx in range(1, 26):
        resp = client.post(
            "/v1/oa/org/members",
            headers=admin_headers,
            json={
                "real_name": f"压测员工{idx:02d}",
                "mobile": f"1390013{idx:04d}",
                "create_im_account": True,
                "login_password": "PerfPwd2026!",
                "depts": [{"dept_id": root_id, "is_primary": 1, "is_leader": 0}],
                "post_ids": [post_id],
                "role_ids": [roles["employee"]],
            },
        )
        assert resp.status_code == 200, resp.text

    # 预热一次管理员上下文缓存后精确统计单次 GET /org/members 的 SQL 执行条数
    assert client.get("/v1/oa/auth/badges", headers=admin_headers).status_code == 200

    sql_statements: list[str] = []
    engine = get_engine()

    def _count_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
        sql_statements.append(statement)

    event.listen(engine, "before_cursor_execute", _count_sql)
    try:
        r_list = client.get("/v1/oa/org/members", headers=admin_headers)
    finally:
        event.remove(engine, "before_cursor_execute", _count_sql)

    assert r_list.status_code == 200, r_list.text
    items = r_list.json()["items"]
    assert len(items) >= 25
    # 验证批量拼装出的部门/岗位/角色/IM 状态字段齐全
    sample = next(it for it in items if it["real_name"] == "压测员工01")
    assert sample["im_bound"] is True
    assert sample["primary_dept_id"] == root_id
    assert len(sample["posts"]) == 1
    assert len(sample["roles"]) == 1

    # 25 名员工固定只需极少批量 SQL（旧版 N+1 会执行 180+ 条）
    assert len(sql_statements) <= 12, f"检测到 N+1 回退！执行了 {len(sql_statements)} 条 SQL: {sql_statements}"
    clear_mock_im_users()


def test_security_context_cache_hit_and_immediate_invalidation(
    client: TestClient,
    admin_headers: dict[str, str],
    make_headers: Callable[[str], dict[str, str]],
):
    """验证 RBAC 上下文短缓存生效且角色升级、员工离职写操作 0 秒立即失效"""
    tree = client.get("/v1/oa/org/depts/tree", headers=admin_headers).json()["tree"]
    root_id = tree[0]["id"]
    roles = {r["code"]: r["id"] for r in client.get("/v1/oa/rbac/roles", headers=admin_headers).json()["items"]}

    r_create = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "uid": "u_cache_test",
            "real_name": "缓存测试员",
            "depts": [{"dept_id": root_id, "is_primary": 1, "is_leader": 0}],
            "role_ids": [roles["employee"]],
        },
    )
    assert r_create.status_code == 200, r_create.text
    emp_h = make_headers("u_cache_test")

    # 第 1 次访问预热缓存：普通员工无权新增岗位（403）
    assert client.post("/v1/oa/org/posts", headers=emp_h, json={"code": "NO_PERM", "name": "无权"}).status_code == 403
    assert "u_cache_test" in oa_auth._SECURITY_CTX_CACHE

    # 第 2 次访问 /auth/badges 命中缓存，鉴权阶段无需重查 RBAC 权限表
    sql_calls: list[str] = []
    engine = get_engine()

    def _spy(_conn, _cursor, statement, _parameters, _context, _executemany):
        sql_calls.append(statement)

    event.listen(engine, "before_cursor_execute", _spy)
    try:
        r_badge = client.get("/v1/oa/auth/badges", headers=emp_h)
    finally:
        event.remove(engine, "before_cursor_execute", _spy)

    assert r_badge.status_code == 200
    assert not any("enpu_rbac_" in s for s in sql_calls), f"命中缓存时不应再查 RBAC 表: {sql_calls}"

    # 管理员将 u_cache_test 升级为 org_admin -> 缓存立即失效，下一次请求立刻允许新增岗位
    r_promote = client.put(
        f"/v1/oa/rbac/roles/{roles['org_admin']}/members",
        headers=admin_headers,
        json={"uids": ["u_cache_test"]},
    )
    assert r_promote.status_code == 200
    assert "u_cache_test" not in oa_auth._SECURITY_CTX_CACHE
    assert client.post("/v1/oa/org/posts", headers=emp_h, json={"code": "NOW_OK", "name": "立即生效"}).status_code == 200

    # 管理员将其办理离职冻结 -> 立即被 403 拦截，绝不因 20s 缓存继续放行
    r_resign = client.put(
        "/v1/oa/org/members/u_cache_test",
        headers=admin_headers,
        json={
            "real_name": "缓存测试员",
            "employment_status": 3,
            "depts": [{"dept_id": root_id, "is_primary": 1, "is_leader": 0}],
            "role_ids": [roles["org_admin"]],
        },
    )
    assert r_resign.status_code == 200
    assert client.get("/v1/oa/auth/badges", headers=emp_h).status_code == 403


def test_lightweight_badges_and_static_immutable_cache_headers(
    client: TestClient,
    admin_headers: dict[str, str],
    test_settings,
):
    """验证轻量 /auth/badges 返回结构完整，且静态入口 no-cache、带哈希 assets 资源返回 immutable 强缓存"""
    # 在测试用 static_web_dir 中放置模拟带哈希的静态脚本
    assets_dir: Path = test_settings.static_web_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (assets_dir / "vendor-react-abc123.js").write_text("console.log('enpu');", encoding="utf-8")

    r_idx = client.get("/oa-web/")
    assert r_idx.status_code == 200
    assert "no-cache" in r_idx.headers.get("cache-control", "").lower()

    r_js = client.get("/oa-web/assets/vendor-react-abc123.js")
    assert r_js.status_code == 200
    cc_js = r_js.headers.get("cache-control", "").lower()
    assert "immutable" in cc_js and "31536000" in cc_js

    r_badges = client.get("/v1/oa/auth/badges", headers=admin_headers)
    assert r_badges.status_code == 200
    body = r_badges.json()
    assert body["uid"] == "oa_super_admin"
    assert set(body["badges"].keys()) >= {"pending_todo", "unread_cc", "my_running", "my_returned", "total_attention"}
