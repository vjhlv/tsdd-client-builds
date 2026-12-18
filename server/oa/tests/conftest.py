"""
enpu-oa 后端自动化测试公共夹具：
- 使用完全隔离的 SQLite 内存库（sqlite:///:memory:）与临时附件目录
- 开启 OA_TEST_TRUST_TOKEN=1 模拟不同角色、不同部门真实员工的端到端请求
- 每次用例自动清空 RECENT_NOTIFICATIONS 与鉴权缓存，确保用例间零状态污染
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

import pytest
from fastapi.testclient import TestClient

OA_ROOT = Path(__file__).resolve().parent.parent
if str(OA_ROOT) not in sys.path:
    sys.path.insert(0, str(OA_ROOT))

from enpu_oa import auth as oa_auth
from enpu_oa.app import create_app
from enpu_oa.config import OaSettings
from enpu_oa.im_notifier import RECENT_NOTIFICATIONS


@pytest.fixture()
def test_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> OaSettings:
    monkeypatch.setenv("OA_TEST_TRUST_TOKEN", "1")
    upload_dir = tmp_path / "oa_uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    web_dir = tmp_path / "web_dist"
    web_dir.mkdir(parents=True, exist_ok=True)
    (web_dir / "index.html").write_text("<!doctype html><html><body>EnpuOA Test</body></html>", encoding="utf-8")

    return OaSettings(
        listen_host="127.0.0.1",
        listen_port=8096,
        db_url="sqlite:///:memory:",
        tsdd_internal_api="http://127.0.0.1:18090",
        wukongim_api_url="disabled",
        admin_username="superAdmin",
        admin_password="TestAdminPwd2026!",
        jwt_secret="unit-test-hmac-secret-2026",
        upload_dir=upload_dir,
        static_web_dir=web_dir,
        enable_tsdd_sync=False,
        approval_bot_uid="u_enpu_approval",
        approval_bot_name="审批通知",
    )


@pytest.fixture()
def client(test_settings: OaSettings):
    RECENT_NOTIFICATIONS.clear()
    oa_auth._TSDD_AUTH_CACHE.clear()
    oa_auth.invalidate_security_cache()
    app = create_app(test_settings)
    with TestClient(app) as tc:
        yield tc
    RECENT_NOTIFICATIONS.clear()
    oa_auth._TSDD_AUTH_CACHE.clear()
    oa_auth.invalidate_security_cache()


@pytest.fixture()
def make_headers() -> Callable[[str], dict[str, str]]:
    """构造指定员工 UID 的 IM SSO 测试鉴权请求头"""

    def _builder(uid: str) -> dict[str, str]:
        return {
            "X-OA-UID": uid,
            "token": f"test-token-{uid}",
        }

    return _builder


@pytest.fixture()
def admin_headers(client: TestClient, test_settings: OaSettings) -> dict[str, str]:
    """通过真实管理员登录接口签发 oa1.* HMAC 会话 Token"""
    resp = client.post(
        "/v1/oa/auth/admin-login",
        json={
            "username": test_settings.admin_username,
            "password": test_settings.admin_password,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["is_super_admin"] is True
    assert data["token"].startswith("oa1.")
    return {"Authorization": f"Bearer {data['token']}"}
