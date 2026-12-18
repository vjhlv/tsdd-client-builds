"""管理员登录滑动窗口防暴力破解限流器单元测试"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from enpu_oa.config import OaSettings
from enpu_oa.routers import auth_router
from enpu_oa.routers.auth_router import reset_admin_login_limiter


@pytest.fixture(autouse=True)
def _clean_limiter():
    reset_admin_login_limiter()
    yield
    reset_admin_login_limiter()


def test_admin_login_lockout_after_five_failures_and_security_log(
    client: TestClient,
    test_settings: OaSettings,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.WARNING, logger="enpu-oa.security")

    # 连续错密 5 次，均应返回 401，且第 5 次触发锁定标志 locked=1
    for idx in range(5):
        resp = client.post(
            "/v1/oa/auth/admin-login",
            json={"username": test_settings.admin_username, "password": f"WrongPwd-{idx}"},
            headers={"X-Forwarded-For": "203.0.113.11"},
        )
        assert resp.status_code == 401, resp.text

    sec_logs = [r.message for r in caplog.records if "[SECURITY][ADMIN_LOGIN_FAIL]" in r.message]
    assert len(sec_logs) == 5
    assert "ip=203.0.113.11" in sec_logs[0]
    assert "locked=0" in sec_logs[0]
    assert "ip=203.0.113.11" in sec_logs[-1]
    assert "locked=1" in sec_logs[-1]

    # 第 6 次即便提交正确密码也应被直接拦截返回 429 + Retry-After
    resp_locked = client.post(
        "/v1/oa/auth/admin-login",
        json={"username": test_settings.admin_username, "password": test_settings.admin_password},
        headers={"X-Forwarded-For": "203.0.113.11"},
    )
    assert resp_locked.status_code == 429, resp_locked.text
    retry_after = int(resp_locked.headers.get("Retry-After", "0"))
    assert 1 <= retry_after <= 900
    assert "失败次数过多" in resp_locked.json()["detail"]


def test_admin_login_success_resets_failure_counter(client: TestClient, test_settings: OaSettings):
    headers = {"X-Forwarded-For": "203.0.113.22"}

    # 先错密 4 次（未达锁定阈值 5）
    for idx in range(4):
        resp = client.post(
            "/v1/oa/auth/admin-login",
            json={"username": test_settings.admin_username, "password": f"bad-{idx}"},
            headers=headers,
        )
        assert resp.status_code == 401

    # 第 5 次使用正确密码成功登录，自动复位计数
    resp_ok = client.post(
        "/v1/oa/auth/admin-login",
        json={"username": test_settings.admin_username, "password": test_settings.admin_password},
        headers=headers,
    )
    assert resp_ok.status_code == 200, resp_ok.text

    # 复位后再错密 4 次不应触发 429
    for idx in range(4):
        resp = client.post(
            "/v1/oa/auth/admin-login",
            json={"username": test_settings.admin_username, "password": f"bad-again-{idx}"},
            headers=headers,
        )
        assert resp.status_code == 401

    # 第 5 次错密后，第 6 次触发 429
    resp_5 = client.post(
        "/v1/oa/auth/admin-login",
        json={"username": test_settings.admin_username, "password": "bad-again-5"},
        headers=headers,
    )
    assert resp_5.status_code == 401
    resp_6 = client.post(
        "/v1/oa/auth/admin-login",
        json={"username": test_settings.admin_username, "password": "bad-again-6"},
        headers=headers,
    )
    assert resp_6.status_code == 429


def test_untrusted_direct_peer_ignores_spoofed_xff(
    client: TestClient,
    test_settings: OaSettings,
    monkeypatch: pytest.MonkeyPatch,
):
    # 1. 验证 _extract_client_ip 对非受信公网直连 IP 严格忽略 X-Forwarded-For 与 X-Real-IP
    fake_req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.77"),
        headers={"x-forwarded-for": "1.2.3.4, 5.6.7.8", "x-real-ip": "9.9.9.9"},
    )
    assert auth_router._extract_client_ip(fake_req) == "198.51.100.77"

    # 2. 端到端模拟：将 TestClient 的对端识别为非受信直连（模拟公网直连攻击者不断伪造不同 XFF）
    monkeypatch.setattr(auth_router, "_DEFAULT_TRUSTED_PROXIES", ())
    monkeypatch.delenv("OA_TRUSTED_PROXIES", raising=False)

    for idx in range(5):
        resp = client.post(
            "/v1/oa/auth/admin-login",
            json={"username": test_settings.admin_username, "password": f"spoof-{idx}"},
            headers={"X-Forwarded-For": f"198.51.100.{idx + 1}", "X-Real-IP": f"203.0.113.{idx + 1}"},
        )
        assert resp.status_code == 401

    # 第 6 次继续伪造全新 X-Forwarded-For 依然被同一真实对端锁定返回 429
    resp_6 = client.post(
        "/v1/oa/auth/admin-login",
        json={"username": test_settings.admin_username, "password": test_settings.admin_password},
        headers={"X-Forwarded-For": "198.51.100.250"},
    )
    assert resp_6.status_code == 429
    assert int(resp_6.headers["Retry-After"]) >= 1


def test_trusted_proxy_isolates_real_client_ips(
    client: TestClient,
    test_settings: OaSettings,
    monkeypatch: pytest.MonkeyPatch,
):
    # 验证扩展环境变量 OA_TRUSTED_PROXIES 生效（含自定义代理 IP 与 CIDR）
    monkeypatch.setenv("OA_TRUSTED_PROXIES", "10.20.30.40,172.18.0.0/16")
    proxy_req = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.5"),
        headers={"x-forwarded-for": "203.0.113.55, 10.20.30.40"},
    )
    assert auth_router._extract_client_ip(proxy_req) == "203.0.113.55"

    # 攻击者 IP A 错密 5 次被锁
    for idx in range(5):
        resp = client.post(
            "/v1/oa/auth/admin-login",
            json={"username": test_settings.admin_username, "password": f"wrong-{idx}"},
            headers={"X-Forwarded-For": "203.0.113.80, 127.0.0.1"},
        )
        assert resp.status_code == 401

    resp_a_locked = client.post(
        "/v1/oa/auth/admin-login",
        json={"username": test_settings.admin_username, "password": test_settings.admin_password},
        headers={"X-Forwarded-For": "203.0.113.80, 127.0.0.1"},
    )
    assert resp_a_locked.status_code == 429

    # 合法管理员 IP B 通过同一受信代理（X-Forwarded-For / X-Real-IP）不受 IP A 封禁影响
    resp_b_ok = client.post(
        "/v1/oa/auth/admin-login",
        json={"username": test_settings.admin_username, "password": test_settings.admin_password},
        headers={"X-Real-IP": "203.0.113.81"},
    )
    assert resp_b_ok.status_code == 200, resp_b_ok.text
    assert resp_b_ok.json()["is_super_admin"] is True


def test_limiter_memory_cap_eviction(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OA_LOGIN_MAX_ENTRIES", "32")
    limiter = auth_router._AdminLoginRateLimiter(max_entries=32)
    base_now = 1000.0
    for i in range(64):
        limiter.record_failure(f"198.51.100.{i}", now=base_now + i)
    assert len(limiter._records) <= 32
