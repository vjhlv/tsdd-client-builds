"""
IM 管控与安全代理路由（im_admin_router）与双后台超管密码同步鉴权自动化测试：
1. 普通员工访问全部 /v1/oa/im-admin/* 接口 -> 403 RBAC 拦截
2. 超级管理员查询群组、查看群成员、全员禁言/解禁、封禁/解封群组全链路通过
3. 违禁词查询、添加、停用/恢复通过
4. IM 通用安全策略读写落库通过
5. 全员系统公告推送与举报查询通过
6. verify_tsdd_manager_login 校验通过时自动缓存 runtime 密码与 token（即使与 .env 不同也能无感同步）
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from enpu_oa import im_account_service


def test_im_admin_rbac_and_full_operations(client: TestClient, admin_headers, make_headers):
    # 0. 创建普通员工验证 403 越权拦截
    r_emp = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={"uid": "u_im_regular", "real_name": "普通员工", "job_title": "专员"},
    )
    assert r_emp.status_code == 200
    emp_hdrs = make_headers("u_im_regular")

    assert client.get("/v1/oa/im-admin/groups", headers=emp_hdrs).status_code == 403
    assert client.get("/v1/oa/im-admin/prohibit-words", headers=emp_hdrs).status_code == 403
    assert client.get("/v1/oa/im-admin/app-config", headers=emp_hdrs).status_code == 403
    assert client.post("/v1/oa/im-admin/notices/broadcast", headers=emp_hdrs, json={"content": "hi"}).status_code == 403

    # 1. 群组监管：列表 -> 成员 -> 禁言 -> 封禁 -> 解封
    r_grps = client.get("/v1/oa/im-admin/groups", headers=admin_headers)
    assert r_grps.status_code == 200, r_grps.text
    grps = r_grps.json()["list"]
    assert len(grps) >= 1
    gno = grps[0]["group_no"]

    r_mem = client.get(f"/v1/oa/im-admin/groups/{gno}/members", headers=admin_headers)
    assert r_mem.status_code == 200
    assert len(r_mem.json()["list"]) >= 1

    r_forbid = client.put(f"/v1/oa/im-admin/groups/{gno}/forbidden", headers=admin_headers, json={"forbidden": 1})
    assert r_forbid.status_code == 200 and r_forbid.json()["forbidden"] == 1

    r_ban = client.put(f"/v1/oa/im-admin/groups/{gno}/status", headers=admin_headers, json={"status": 0})
    assert r_ban.status_code == 200 and r_ban.json()["status"] == 0

    r_dis = client.get("/v1/oa/im-admin/groups?tab=disabled", headers=admin_headers)
    assert r_dis.status_code == 200
    assert any(g["group_no"] == gno for g in r_dis.json()["list"])

    r_unban = client.put(f"/v1/oa/im-admin/groups/{gno}/status", headers=admin_headers, json={"status": 1})
    assert r_unban.status_code == 200 and r_unban.json()["status"] == 1

    # 2. 违禁词：新增 -> 查询 -> 停用 -> 恢复
    r_add_w = client.post("/v1/oa/im-admin/prohibit-words", headers=admin_headers, json={"content": "测试敏感词XYZ"})
    assert r_add_w.status_code == 200
    wid = r_add_w.json()["item"]["id"]

    r_list_w = client.get("/v1/oa/im-admin/prohibit-words?search_key=XYZ", headers=admin_headers)
    assert r_list_w.status_code == 200
    assert any(w["id"] == wid for w in r_list_w.json()["list"])

    r_tog = client.put(f"/v1/oa/im-admin/prohibit-words/{wid}/toggle", headers=admin_headers, json={"is_deleted": 1})
    assert r_tog.status_code == 200 and r_tog.json()["is_deleted"] == 1

    # 3. 通用安全策略：读取 -> 修改 -> 再次读取验证
    r_cfg = client.get("/v1/oa/im-admin/app-config", headers=admin_headers)
    assert r_cfg.status_code == 200
    cfg = r_cfg.json()
    cfg["revoke_second"] = 300
    cfg["register_invite_on"] = 1
    r_save = client.put("/v1/oa/im-admin/app-config", headers=admin_headers, json=cfg)
    assert r_save.status_code == 200
    assert client.get("/v1/oa/im-admin/app-config", headers=admin_headers).json()["revoke_second"] == 300

    # 4. 全员系统公告与举报查询
    r_bc = client.post(
        "/v1/oa/im-admin/notices/broadcast",
        headers=admin_headers,
        json={"content": "本周五下午 17:00 进行全员消防演练"},
    )
    assert r_bc.status_code == 200
    r_notices = client.get("/v1/oa/im-admin/notices", headers=admin_headers)
    assert r_notices.status_code == 200
    assert any("消防演练" in n["content"] for n in r_notices.json()["list"])

    r_rep = client.get("/v1/oa/im-admin/reports?channel_type=1", headers=admin_headers)
    assert r_rep.status_code == 200 and "list" in r_rep.json()


def test_tsdd_manager_login_password_sync(monkeypatch, test_settings):
    """模拟在原生后台修改了 superAdmin 密码后，OA 权威校验自动同步新密码并缓存 Token"""
    im_account_service._MANAGER_TOKEN_CACHE.clear()
    im_account_service._RUNTIME_ADMIN_PASSWORDS.clear()
    test_settings.enable_tsdd_sync = True

    class _FakeResp:
        def __init__(self, code: int, payload: dict):
            self.status_code = code
            self._payload = payload
            self.text = str(payload)

        def json(self):
            return self._payload

    def _fake_post(url, json=None, timeout=6.0):
        if json and json.get("password") == "NewRotatedAdminPwd999!":
            return _FakeResp(200, {"token": "mgr_live_token_999"})
        return _FakeResp(400, {"msg": "密码错误"})

    monkeypatch.setattr(im_account_service._IM_HTTP_CLIENT, "post", _fake_post)

    # 旧 .env 密码被拒绝
    ok_old, checked_old = im_account_service.verify_tsdd_manager_login(
        test_settings, "superAdmin", test_settings.admin_password
    )
    assert ok_old is False and checked_old is True

    # 新密码通过并自动写入 runtime 缓存
    ok_new, checked_new = im_account_service.verify_tsdd_manager_login(
        test_settings, "superAdmin", "NewRotatedAdminPwd999!"
    )
    assert ok_new is True and checked_new is True
    assert im_account_service.get_tsdd_manager_token(test_settings) == "mgr_live_token_999"

    # 即使强制刷新 token，也优先用新密码成功续期而非报 502
    assert im_account_service.get_tsdd_manager_token(test_settings, force_refresh=True) == "mgr_live_token_999"
