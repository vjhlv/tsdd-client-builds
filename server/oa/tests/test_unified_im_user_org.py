"""
用户账号（IM 聊天登录）与组织架构同屏管理自动化测试：
1. TangSengDaoDao v1.5 双重 MD5 密码哈希精确校验
2. 一步创建员工并同时开通 IM 聊天登录账号 + 手机号重复拦截 + 短密码校验 + im_status 筛选
3. 独立改密接口 + 短密码拦截 + 普通员工 403 RBAC 越权防护
4. 手动封禁/解封 IM 聊天登录 + 禁止封禁本人 + 普通员工 403 越权防护
5. 员工办理离职（employment_status=3）自动卸任部门主管并同步封禁 IM 登录；复职自动恢复 IM 登录
6. 存量未开通 IM 账号的 OA 员工通过编辑补开 IM 账号：UID 平滑迁移且部门/岗位/角色不丢失
"""

from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

from enpu_oa.im_account_service import (
    clear_mock_im_users,
    get_mock_im_user,
    hash_tsdd_password,
)


@pytest.fixture(autouse=True)
def _reset_mock_im_store():
    clear_mock_im_users()
    yield
    clear_mock_im_users()


def _create_dept_and_post(client: TestClient, admin_headers: dict[str, str]) -> tuple[int, int, int]:
    """辅助创建测试部门、岗位，并返回 (dept_id, post_id, employee_role_id)"""
    r_tree = client.get("/v1/oa/org/depts/tree", headers=admin_headers)
    assert r_tree.status_code == 200, r_tree.text
    root_id = r_tree.json()["tree"][0]["id"]

    r_dept = client.post(
        "/v1/oa/org/depts",
        headers=admin_headers,
        json={"parent_id": root_id, "name": "一体化研发部", "code": "UNIFIED_RD"},
    )
    assert r_dept.status_code == 200, r_dept.text
    dept_id = r_dept.json()["id"]

    r_post = client.post(
        "/v1/oa/org/posts",
        headers=admin_headers,
        json={"code": "SR_ENG", "name": "高级工程师"},
    )
    assert r_post.status_code == 200, r_post.text
    post_id = r_post.json()["id"]

    r_roles = client.get("/v1/oa/rbac/roles", headers=admin_headers)
    assert r_roles.status_code == 200, r_roles.text
    roles = r_roles.json()["items"]
    emp_role = next(r for r in roles if r["code"] == "employee")
    return dept_id, post_id, emp_role["id"]


def test_tsdd_double_md5_password_hash():
    """验证 TangSengDaoDao v1.5 双重小写 MD5 算法精确一致"""
    raw = "Enpu2026!"
    expected = hashlib.md5(hashlib.md5(raw.encode("utf-8")).hexdigest().encode("utf-8")).hexdigest()
    assert hash_tsdd_password(raw) == expected
    assert len(hash_tsdd_password(raw)) == 32


def test_create_member_with_im_account_and_validations(client: TestClient, admin_headers: dict[str, str]):
    """测试一步建员工并同时开通 IM 聊天账号、手机号重复拦截、短密码拦截及列表 IM 状态筛选"""
    dept_id, post_id, emp_role_id = _create_dept_and_post(client, admin_headers)

    # 1) 密码少于 6 位被拦截
    r_short = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "real_name": "密码太短",
            "mobile": "13800138001",
            "create_im_account": True,
            "login_password": "123",
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 0}],
        },
    )
    assert r_short.status_code == 400, r_short.text

    # 2) 正常一步创建员工 + IM 登录账号
    r_ok = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "real_name": "张一站",
            "mobile": "13800138001",
            "sex": 1,
            "job_title": "后端开发",
            "create_im_account": True,
            "login_password": "Enpu2026!",
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 0}],
            "post_ids": [post_id],
            "role_ids": [emp_role_id],
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    created = r_ok.json()
    assert created["im_bound"] is True
    assert created["im_status"] == 1
    assert created["im_short_no"] != ""
    assert created["mobile"] == "13800138001"

    mock_rec = get_mock_im_user(created["uid"])
    assert mock_rec is not None
    assert mock_rec["password_hash"] == hash_tsdd_password("Enpu2026!")

    # 3) 同一手机号再次开号被 400 拦截
    r_dup = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "real_name": "重复手机号",
            "mobile": "13800138001",
            "create_im_account": True,
            "login_password": "Enpu2026!",
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 0}],
        },
    )
    assert r_dup.status_code == 400, r_dup.text

    # 4) 按 im_status=1 可筛选到该员工，im_status=0 筛不到
    r_list_ok = client.get("/v1/oa/org/members?im_status=1", headers=admin_headers)
    assert r_list_ok.status_code == 200
    assert any(m["uid"] == created["uid"] for m in r_list_ok.json()["items"])

    r_list_ban = client.get("/v1/oa/org/members?im_status=0", headers=admin_headers)
    assert r_list_ban.status_code == 200
    assert not any(m["uid"] == created["uid"] for m in r_list_ban.json()["items"])


def test_reset_im_password_and_rbac_guard(client: TestClient, admin_headers: dict[str, str], make_headers):
    """测试独立重置 IM 密码接口、短密码校验及普通员工 403 RBAC 越权拦截"""
    dept_id, _, emp_role_id = _create_dept_and_post(client, admin_headers)

    r_emp = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "real_name": "李改密",
            "mobile": "13800138002",
            "create_im_account": True,
            "login_password": "OldPassword1",
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 0}],
            "role_ids": [emp_role_id],
        },
    )
    assert r_emp.status_code == 200, r_emp.text
    uid = r_emp.json()["uid"]

    # 短密码校验 -> 400
    r_bad = client.post(
        f"/v1/oa/org/members/{uid}/reset-password",
        headers=admin_headers,
        json={"new_password": "12345"},
    )
    assert r_bad.status_code == 400

    # 普通员工尝试越权改密 -> 403
    r_forbidden = client.post(
        f"/v1/oa/org/members/{uid}/reset-password",
        headers=make_headers(uid),
        json={"new_password": "HackPassword99"},
    )
    assert r_forbidden.status_code == 403

    # 管理员正常改密 -> 200 且底层哈希已更新
    r_ok = client.post(
        f"/v1/oa/org/members/{uid}/reset-password",
        headers=admin_headers,
        json={"new_password": "NewStrongPwd2026"},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["ok"] is True
    rec = get_mock_im_user(uid)
    assert rec is not None
    assert rec["password_hash"] == hash_tsdd_password("NewStrongPwd2026")


def test_im_status_ban_unban_and_self_ban_protection(client: TestClient, admin_headers: dict[str, str], make_headers):
    """测试手动封禁/解封 IM 聊天登录、禁止封禁管理员本人、普通员工 403 越权拦截"""
    dept_id, _, emp_role_id = _create_dept_and_post(client, admin_headers)

    # 创建一个普通员工
    r_emp = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "real_name": "王封禁",
            "mobile": "13800138003",
            "create_im_account": True,
            "login_password": "InitPwd2026",
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 0}],
            "role_ids": [emp_role_id],
        },
    )
    assert r_emp.status_code == 200, r_emp.text
    uid = r_emp.json()["uid"]

    # 普通员工尝试封禁 -> 403
    r_forbid = client.post(
        f"/v1/oa/org/members/{uid}/im-status",
        headers=make_headers(uid),
        json={"status": 0},
    )
    assert r_forbid.status_code == 403

    # 管理员封禁 -> im_status == 0
    r_ban = client.post(
        f"/v1/oa/org/members/{uid}/im-status",
        headers=admin_headers,
        json={"status": 0},
    )
    assert r_ban.status_code == 200, r_ban.text
    assert r_ban.json()["im_status"] == 0
    assert get_mock_im_user(uid)["status"] == 0

    # 管理员解封 -> im_status == 1
    r_unban = client.post(
        f"/v1/oa/org/members/{uid}/im-status",
        headers=admin_headers,
        json={"status": 1},
    )
    assert r_unban.status_code == 200, r_unban.text
    assert r_unban.json()["im_status"] == 1
    assert get_mock_im_user(uid)["status"] == 1

    # 创建一个拥有 super_admin 角色的管理员账号，验证禁止封禁自己 -> 400
    r_roles = client.get("/v1/oa/rbac/roles", headers=admin_headers)
    sa_role_id = next(r["id"] for r in r_roles.json()["items"] if r["code"] == "super_admin")
    r_sa = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "real_name": "赵超管",
            "mobile": "13800138009",
            "create_im_account": True,
            "login_password": "AdminPwd2026",
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 0}],
            "role_ids": [sa_role_id],
        },
    )
    assert r_sa.status_code == 200, r_sa.text
    sa_uid = r_sa.json()["uid"]

    r_self_ban = client.post(
        f"/v1/oa/org/members/{sa_uid}/im-status",
        headers=make_headers(sa_uid),
        json={"status": 0},
    )
    assert r_self_ban.status_code == 400, r_self_ban.text


def test_resignation_auto_ban_and_reinstatement_unban(client: TestClient, admin_headers: dict[str, str]):
    """测试员工办理离职（employment_status=3）自动解除部门主管并同步封禁 IM；恢复在职自动解封"""
    dept_id, _, emp_role_id = _create_dept_and_post(client, admin_headers)

    r_mgr = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "real_name": "陈主管",
            "mobile": "13800138004",
            "job_title": "研发经理",
            "create_im_account": True,
            "login_password": "LeaderPwd2026",
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 1}],
            "role_ids": [emp_role_id],
        },
    )
    assert r_mgr.status_code == 200, r_mgr.text
    mgr = r_mgr.json()
    uid = mgr["uid"]
    assert mgr["im_status"] == 1
    assert mgr["depts"][0]["is_leader"] == 1

    # 办理离职 -> 自动清空部门主管 + 自动封禁 IM 登录
    r_resign = client.put(
        f"/v1/oa/org/members/{uid}",
        headers=admin_headers,
        json={
            "real_name": "陈主管",
            "mobile": "13800138004",
            "job_title": "研发经理",
            "employment_status": 3,
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 1}],
            "role_ids": [emp_role_id],
        },
    )
    assert r_resign.status_code == 200, r_resign.text
    resigned = r_resign.json()
    assert resigned["employment_status"] == 3
    assert resigned["im_status"] == 0
    assert resigned["depts"][0]["is_leader"] == 0
    assert get_mock_im_user(uid)["status"] == 0

    # 部门树上的 leader_uid 也已清空
    r_tree = client.get("/v1/oa/org/depts/tree", headers=admin_headers)
    sub_depts = r_tree.json()["tree"][0]["children"]
    target_dept = next(d for d in sub_depts if d["id"] == dept_id)
    assert target_dept["leader_uid"] == ""

    # 员工复职 -> 自动解除 IM 封禁恢复正常登录
    r_rejoin = client.put(
        f"/v1/oa/org/members/{uid}",
        headers=admin_headers,
        json={
            "real_name": "陈主管",
            "mobile": "13800138004",
            "job_title": "研发经理",
            "employment_status": 1,
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 0}],
            "role_ids": [emp_role_id],
        },
    )
    assert r_rejoin.status_code == 200, r_rejoin.text
    rejoined = r_rejoin.json()
    assert rejoined["employment_status"] == 1
    assert rejoined["im_status"] == 1
    assert get_mock_im_user(uid)["status"] == 1


def test_unbound_oa_member_upgrade_to_im_migrates_uid_cleanly(client: TestClient, admin_headers: dict[str, str]):
    """测试存量未开通 IM 账号的 OA 员工在编辑中补开 IM 账号：UID 平滑迁移且部门/岗位/角色完整保留"""
    dept_id, post_id, emp_role_id = _create_dept_and_post(client, admin_headers)

    # 先创建仅 OA 档案（不勾选开通 IM 账号）
    r_legacy = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={
            "uid": "legacy_emp_0088",
            "real_name": "孙存量",
            "mobile": "13800138088",
            "job_title": "财务专员",
            "create_im_account": False,
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 0}],
            "post_ids": [post_id],
            "role_ids": [emp_role_id],
        },
    )
    assert r_legacy.status_code == 200, r_legacy.text
    legacy = r_legacy.json()
    assert legacy["uid"] == "legacy_emp_0088"
    assert legacy["im_bound"] is False
    assert legacy["im_status"] == -1

    # 在编辑弹窗中为其补开 IM 聊天登录账号
    r_upgrade = client.put(
        "/v1/oa/org/members/legacy_emp_0088",
        headers=admin_headers,
        json={
            "real_name": "孙存量（已开号）",
            "mobile": "13800138088",
            "sex": 0,
            "job_title": "高级财务专员",
            "create_im_account": True,
            "login_password": "UpgradePwd88!",
            "depts": [{"dept_id": dept_id, "is_primary": 1, "is_leader": 0}],
            "post_ids": [post_id],
            "role_ids": [emp_role_id],
        },
    )
    assert r_upgrade.status_code == 200, r_upgrade.text
    upgraded = r_upgrade.json()
    new_uid = upgraded["uid"]
    assert new_uid != "legacy_emp_0088"
    assert upgraded["im_bound"] is True
    assert upgraded["im_status"] == 1
    assert upgraded["im_short_no"] != ""
    assert upgraded["sex"] == 0
    assert [d["dept_id"] for d in upgraded["depts"]] == [dept_id]
    assert [p["id"] for p in upgraded["posts"]] == [post_id]
    assert [r["id"] for r in upgraded["roles"]] == [emp_role_id]

    # 旧 UID 已不存在，列表中仅有迁移后的新 UID
    r_list = client.get("/v1/oa/org/members?keyword=13800138088", headers=admin_headers)
    assert r_list.status_code == 200
    matched = r_list.json()["items"]
    assert len(matched) == 1
    assert matched[0]["uid"] == new_uid
    assert matched[0]["im_bound"] is True


def test_self_register_defaults_nickname_to_phone_and_auto_syncs_nickname_change(
    client: TestClient,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
):
    """验证自主注册未填昵称默认取手机号、注册失败原样透传、改昵称双向自动同步"""
    import json
    from enpu_oa.im_account_service import _MOCK_IM_USERS
    from enpu_oa.routers import im_user_hook_router as hook_mod

    captured_payloads: list[dict] = []

    def _fake_forward(settings, method: str, path: str, headers: dict, content: bytes):
        body = json.loads(content.decode("utf-8")) if content else {}
        captured_payloads.append({"method": method, "path": path, "body": body})
        if path == "/v1/user/register":
            if body.get("code") != "886699":
                return 400, json.dumps({"msg": "验证码错误"}).encode("utf-8"), "application/json"
            uid = f"selfreg_{body.get('phone')}"
            _MOCK_IM_USERS[uid] = {
                "uid": uid,
                "short_no": f"EP{str(body.get('phone'))[-4:]}",
                "phone": str(body.get("phone") or ""),
                "name": str(body.get("name") or ""),
                "sex": 1,
                "status": 1,
                "password_hash": "",
            }
            return (
                200,
                json.dumps({"uid": uid, "name": body.get("name"), "phone": body.get("phone")}).encode("utf-8"),
                "application/json",
            )
        if path == "/v1/user/current":
            target_uid = headers.get("x-oa-uid") or headers.get("X-OA-UID") or ""
            if target_uid in _MOCK_IM_USERS and "name" in body:
                _MOCK_IM_USERS[target_uid]["name"] = str(body["name"]).strip()
            return 200, json.dumps({"status": 200}).encode("utf-8"), "application/json"
        return 404, b'{"msg":"not found"}', "application/json"

    monkeypatch.setattr(hook_mod, "_forward_to_tsdd", _fake_forward)

    # 1. 注册未填 name 且验证码正确 -> 自动以手机号作为初始昵称并建档 OA
    r_ok = client.post(
        "/v1/user/register",
        json={"zone": "0086", "phone": "19803220557", "code": "886699", "password": "Password123!"},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert captured_payloads[-1]["body"]["name"] == "19803220557"
    assert r_ok.json()["name"] == "19803220557"

    r_search_phone = client.get("/v1/oa/org/members?keyword=19803220557", headers=admin_headers)
    assert r_search_phone.status_code == 200
    items = r_search_phone.json()["items"]
    assert len(items) == 1
    reg_uid = items[0]["uid"]
    assert items[0]["real_name"] == "19803220557"

    # 2. 注册显式传入 name -> 保留传入值
    r_named = client.post(
        "/v1/user/register",
        json={"zone": "0086", "phone": "13900001111", "code": "886699", "name": "李显式", "password": "Password123!"},
    )
    assert r_named.status_code == 200
    assert captured_payloads[-1]["body"]["name"] == "李显式"

    # 3. 验证码错误 -> 原样透传 400 且不写入 OA OrgMember
    r_bad = client.post(
        "/v1/user/register",
        json={"zone": "0086", "phone": "13900002222", "code": "000000", "password": "Password123!"},
    )
    assert r_bad.status_code == 400
    assert r_bad.json()["msg"] == "验证码错误"
    assert client.get("/v1/oa/org/members?keyword=13900002222", headers=admin_headers).json()["total"] == 0

    # 4. 员工在手机 App 修改昵称为「朱志岗」 -> OA 后台列表与搜索自动同步
    r_upd = client.put(
        "/v1/user/current",
        headers={"token": "fake-tok", "X-OA-UID": reg_uid},
        json={"name": "朱志岗"},
    )
    assert r_upd.status_code == 200
    r_search_new = client.get("/v1/oa/org/members?keyword=朱志岗", headers=admin_headers)
    assert r_search_new.status_code == 200
    assert r_search_new.json()["total"] == 1
    assert r_search_new.json()["items"][0]["real_name"] == "朱志岗"

    # 5. 管理员在 OA 后台编辑改名为「朱志岗-研发」 -> IM 与 OA 双向一致不回退
    r_admin_edit = client.put(
        f"/v1/oa/org/members/{reg_uid}",
        headers=admin_headers,
        json={"real_name": "朱志岗-研发", "mobile": "19803220557"},
    )
    assert r_admin_edit.status_code == 200
    assert _MOCK_IM_USERS[reg_uid]["name"] == "朱志岗-研发"
    r_check_final = client.get("/v1/oa/org/members?keyword=朱志岗-研发", headers=admin_headers)
    assert r_check_final.json()["total"] == 1
    assert r_check_final.json()["items"][0]["real_name"] == "朱志岗-研发"


def test_user_short_no_update_allows_free_combination_without_mandatory_digit(
    client: TestClient,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
):
    """验证修改恩普内部通信号无需强制包含数字，且严格校验登录态、格式、唯一性与一次修改限制"""
    import json
    from enpu_oa.im_account_service import _MOCK_IM_USERS
    from enpu_oa.routers import im_user_hook_router as hook_mod

    # 创建 3 个模拟员工账号（模拟移动端只带 token 头、通过 /v1/user/qrcode 解析归属）
    users = [
        ("u_short_a", "13911110001", "张短号A", "REICaaaa1", "qrv_short_a@3", "mob-tok-a"),
        ("u_short_b", "13911110002", "李短号B", "REICbbbb2", "qrv_short_b@3", "mob-tok-b"),
        ("u_short_c", "13911110003", "陈短号C", "REICcccc3", "qrv_short_c@3", "mob-tok-c"),
    ]
    token_to_qr = {}
    for uid, phone, name, old_sno, qrv, tok in users:
        token_to_qr[tok] = qrv
        _MOCK_IM_USERS[uid] = {
            "uid": uid,
            "short_no": old_sno,
            "short_status": 0,
            "phone": phone,
            "name": name,
            "sex": 1,
            "status": 1,
            "qr_vercode": qrv,
            "password_hash": "",
        }
        client.post(
            "/v1/oa/org/members",
            headers=admin_headers,
            json={"uid": uid, "real_name": name, "mobile": phone, "create_im_account": False},
        )

    forwarded_put_calls: list[tuple[str, str, bytes]] = []

    def _fake_forward(settings, method: str, path: str, headers: dict, content: bytes):
        if method.upper() == "GET" and path == "/v1/user/qrcode":
            tok = headers.get("token", "").strip()
            qrv = token_to_qr.get(tok)
            if not qrv:
                return 401, json.dumps({"msg": "请先登录！"}).encode("utf-8"), "application/json"
            return (
                200,
                json.dumps({"data": f"https://api.example.com/v1/qrcode/vercode_{qrv}"}).encode("utf-8"),
                "application/json",
            )
        forwarded_put_calls.append((method, path, content))
        return 200, json.dumps({"status": 200}).encode("utf-8"), "application/json"

    monkeypatch.setattr(hook_mod, "_forward_to_tsdd", _fake_forward)

    # 1. 无 token 或无效 token -> 401
    r_no_tok = client.put("/v1/user/current", json={"short_no": "Devil_zhan"})
    assert r_no_tok.status_code == 401

    r_bad_tok = client.put(
        "/v1/user/current",
        headers={"token": "invalid-tok"},
        json={"short_no": "Devil_zhan"},
    )
    assert r_bad_tok.status_code == 401

    # 2. 非法格式 -> 400
    invalid_values = ["1Devil_z", "_Devil_z", "Dev_z", "a" * 21, "Devil张zhan", "Devil@zhan", 123456]
    for bad_val in invalid_values:
        r_inv = client.put(
            "/v1/user/current",
            headers={"token": "mob-tok-a"},
            json={"short_no": bad_val},
        )
        assert r_inv.status_code == 400, f"expected 400 for {bad_val!r}, got {r_inv.status_code}: {r_inv.text}"

    # 3. 合法无数字组合 Devil_zhan -> 200，不转发至上游 PUT /v1/user/current
    r_ok_a = client.put(
        "/v1/user/current",
        headers={"token": "mob-tok-a"},
        json={"short_no": "Devil_zhan"},
    )
    assert r_ok_a.status_code == 200, r_ok_a.text
    assert r_ok_a.json() == {"status": 200}
    assert _MOCK_IM_USERS["u_short_a"]["short_no"] == "Devil_zhan"
    assert _MOCK_IM_USERS["u_short_a"]["short_status"] == 1
    assert forwarded_put_calls == []

    r_oa_a = client.get("/v1/oa/org/members?keyword=13911110001", headers=admin_headers)
    assert r_oa_a.status_code == 200
    assert r_oa_a.json()["items"][0]["im_short_no"] == "Devil_zhan"

    # 4. 同一用户第二次修改 -> 400（只允许修改一次）
    r_second = client.put(
        "/v1/user/current",
        headers={"token": "mob-tok-a"},
        json={"short_no": "Devil_zhan2"},
    )
    assert r_second.status_code == 400
    assert "一次" in r_second.json()["msg"]

    # 5. 其他用户大小写冲突 -> 400（已被占用）
    r_dup = client.put(
        "/v1/user/current",
        headers={"token": "mob-tok-b"},
        json={"short_no": "devil_zhan"},
    )
    assert r_dup.status_code == 400
    assert "占用" in r_dup.json()["msg"]

    # 6. 其他用户纯字母 / 字母+减号（均无数字）-> 200
    r_ok_b = client.put(
        "/v1/user/current",
        headers={"token": "mob-tok-b"},
        json={"short_no": "EnpuZhang"},
    )
    assert r_ok_b.status_code == 200 and _MOCK_IM_USERS["u_short_b"]["short_no"] == "EnpuZhang"

    r_ok_c = client.put(
        "/v1/user/current",
        headers={"token": "mob-tok-c"},
        json={"short_no": "enpu-chen"},
    )
    assert r_ok_c.status_code == 200 and _MOCK_IM_USERS["u_short_c"]["short_no"] == "enpu-chen"
    assert forwarded_put_calls == []
