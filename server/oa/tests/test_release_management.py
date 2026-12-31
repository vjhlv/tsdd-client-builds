"""全平台版本号管理、在线检查更新（/v1/oa/releases/check）与管理员发版同步端到端测试"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

REPO_RELEASE_FILE = Path(__file__).resolve().parents[3] / "RELEASE.json"


def _load_repo_release() -> dict:
    return json.loads(REPO_RELEASE_FILE.read_text(encoding="utf-8"))


def test_release_seed_and_public_check_update(client: TestClient):
    meta = _load_repo_release()
    cur_ver = str(meta["current_version"])
    cur_code = int(meta["version_code"])

    # 1. 免登录查询历史发行清单，默认自动从 RELEASE.json 导入全部历史版本
    r_list = client.get("/v1/oa/releases")
    assert r_list.status_code == 200
    body = r_list.json()
    assert body["current"]["version"] == cur_ver
    assert body["current"]["version_code"] == cur_code
    versions = [item["version"] for item in body["items"]]
    assert cur_ver in versions and "1.4.0" in versions and "1.0.0" in versions
    assert len(body["packages"]) >= 5

    # 2. 旧版本 1.3.0 检查更新 -> has_update=True
    r_old = client.get("/v1/oa/releases/check?platform=android&current_version=1.3.0&version_code=4")
    assert r_old.status_code == 200
    d_old = r_old.json()
    assert d_old["has_update"] is True
    assert d_old["latest_version"] == cur_ver
    assert d_old["latest_version_code"] == cur_code
    assert d_old["is_force"] is False
    assert len(d_old["notes"]) >= 2
    assert "/download/" in d_old["download_url"]

    # 3. 初始默认 0.0.0（Web 老版）检查更新 -> has_update=True
    r_web_old = client.get("/v1/oa/releases/check?platform=web&current_version=0.0.0")
    assert r_web_old.status_code == 200
    assert r_web_old.json()["has_update"] is True

    # 4. 当前最新版本检查更新 -> has_update=False
    r_cur = client.get(f"/v1/oa/releases/check?platform=windows&current_version={cur_ver}&version_code={cur_code}")
    assert r_cur.status_code == 200
    assert r_cur.json()["has_update"] is False


def test_release_publish_rbac_force_update_and_delete_guard(client: TestClient, admin_headers, make_headers):
    meta = _load_repo_release()
    cur_ver = str(meta["current_version"])
    cur_code = int(meta["version_code"])

    # 先确保有一个普通员工
    r_emp = client.post(
        "/v1/oa/org/members",
        headers=admin_headers,
        json={"uid": "u_rel_emp", "real_name": "普通测试员", "job_title": "专员"},
    )
    assert r_emp.status_code == 200

    # 1. 普通员工尝试发布版本 -> 403 拒绝
    r_forbid = client.post(
        "/v1/oa/releases",
        headers=make_headers("u_rel_emp"),
        json={
            "version": "9.9.0",
            "title": "越权版本",
            "notes": ["非法发布"],
        },
    )
    assert r_forbid.status_code == 403

    # 2. 超级管理员发布 9.9.0（强制更新 is_force=True）
    r_pub = client.post(
        "/v1/oa/releases",
        headers=admin_headers,
        json={
            "version": "9.9.0",
            "version_code": cur_code + 10,
            "title": "安全加固与强制升级版本",
            "hero_tagline": "企业级安全加固与全端体验升级",
            "notes": ["修复关键安全策略", "优化审批中心移动端手势"],
            "is_force": True,
            "set_as_current": True,
        },
    )
    assert r_pub.status_code == 200
    rel_next = r_pub.json()["release"]
    assert rel_next["version"] == "9.9.0"
    assert rel_next["is_force"] is True
    assert rel_next["is_current"] is True

    # 3. 检查更新接口立刻对当前版本返回 has_update=True 且 is_force=True
    r_chk = client.get(f"/v1/oa/releases/check?platform=ios&current_version={cur_ver}&version_code={cur_code}")
    assert r_chk.status_code == 200
    chk = r_chk.json()
    assert chk["has_update"] is True
    assert chk["latest_version"] == "9.9.0"
    assert chk["is_force"] is True

    # 4. 当前生效正式版不可删除
    r_del_cur = client.delete(f"/v1/oa/releases/{rel_next['id']}", headers=admin_headers)
    assert r_del_cur.status_code == 400

    # 5. 修改为非强制更新，并可删除一条历史非当前版本
    r_edit = client.put(
        f"/v1/oa/releases/{rel_next['id']}",
        headers=admin_headers,
        json={
            "version": "9.9.0",
            "version_code": cur_code + 10,
            "title": "安全加固版本(已解除强更)",
            "notes": ["修复关键安全策略", "支持非强制平滑升级"],
            "is_force": False,
            "set_as_current": True,
        },
    )
    assert r_edit.status_code == 200
    assert r_edit.json()["release"]["is_force"] is False

    # 新增一个历史草稿并删除验证
    r_draft = client.post(
        "/v1/oa/releases",
        headers=admin_headers,
        json={
            "version": "9.8.9",
            "version_code": cur_code + 9,
            "title": "临时预览草稿",
            "notes": ["草稿记录"],
            "is_force": False,
            "set_as_current": False,
        },
    )
    assert r_draft.status_code == 200
    draft_id = r_draft.json()["release"]["id"]
    r_del_ok = client.delete(f"/v1/oa/releases/{draft_id}", headers=admin_headers)
    assert r_del_ok.status_code == 200


def test_hotfix_client_base_suppresses_reinstall_prompt(client: TestClient, admin_headers, monkeypatch):
    """验证服务端热更新配置 OA_HOTFIX_CLIENT_BASE 后，基线客户端免重复弹窗，老客户端正常提示升级"""
    r_pub = client.post(
        "/v1/oa/releases",
        headers=admin_headers,
        json={
            "version": "9.9.1",
            "version_code": 991,
            "title": "纯服务端与管理后台热更新",
            "notes": ["管理后台升级，客户端免重装即时生效"],
            "is_force": False,
            "set_as_current": True,
        },
    )
    assert r_pub.status_code == 200, r_pub.text

    monkeypatch.setenv("OA_HOTFIX_CLIENT_BASE", "9.9.0:9.9.5")

    r_base = client.get("/v1/oa/releases/check?platform=windows&current_version=9.9.0&version_code=990")
    assert r_base.status_code == 200
    assert r_base.json()["latest_version"] == "9.9.1"
    assert r_base.json()["has_update"] is False

    r_web_base = client.get("/v1/oa/releases/check?platform=web&current_version=9.9.0&version_code=990")
    assert r_web_base.status_code == 200
    assert r_web_base.json()["has_update"] is False

    r_old = client.get("/v1/oa/releases/check?platform=windows&current_version=1.3.0&version_code=4")
    assert r_old.status_code == 200
    assert r_old.json()["has_update"] is True


def test_pcupdater_yaml_single_url_and_base64_sha512(client: TestClient, admin_headers, tmp_path, monkeypatch):
    """验证桌面端 /v1/common/pcupdater/latest*.yml 返回合法 YAML、单层地址与 Base64 SHA-512"""
    import base64
    import hashlib

    settings = client.app.state.settings
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir(parents=True, exist_ok=True)
    win_bytes = b"EnpuIM-fake-windows-installer-payload"
    win7_bytes = b"EnpuIM-fake-win7-installer-payload"
    (dl_dir / "EnpuIM-Windows-Setup.exe").write_bytes(win_bytes)
    (dl_dir / "EnpuIM-Win7-Setup.exe").write_bytes(win7_bytes)
    expected_sha512 = base64.b64encode(hashlib.sha512(win_bytes).digest()).decode("ascii")
    expected_win7_sha512 = base64.b64encode(hashlib.sha512(win7_bytes).digest()).decode("ascii")

    monkeypatch.setattr(settings, "download_dir", dl_dir)
    monkeypatch.setattr(settings, "release_json_path", tmp_path / "RELEASE.json")
    monkeypatch.setattr(settings, "public_web_url", "https://chat.example.com")

    # 1. Windows 主安装包 latest.yml
    r_win = client.get("/v1/common/pcupdater/latest.yml")
    assert r_win.status_code == 200
    assert "yaml" in r_win.headers.get("content-type", "")
    txt = r_win.text
    cur_ver = _load_repo_release()["current_version"]
    assert f'version: "{cur_ver}"' in txt
    assert 'url: "https://chat.example.com/download/EnpuIM-Windows-Setup.exe"' in txt
    assert 'path: "https://chat.example.com/download/EnpuIM-Windows-Setup.exe"' in txt
    assert "/v1/https://" not in txt.split("releaseNotes:", 1)[0]
    assert f'sha512: "{expected_sha512}"' in txt
    assert f"size: {len(win_bytes)}" in txt
    assert "releaseDate:" in txt
    assert "releaseNotes: |-" in txt

    # 2. Win7 兼容版 latest-win7.yml（以及 /api/v1 双前缀）
    r_win7 = client.get("/api/v1/common/pcupdater/latest-win7.yml")
    assert r_win7.status_code == 200
    assert 'url: "https://chat.example.com/download/EnpuIM-Win7-Setup.exe"' in r_win7.text
    assert f'sha512: "{expected_win7_sha512}"' in r_win7.text

    # 2b. 智能按 User-Agent 分流：Win7/Electron 22 请求 latest.yml 或 releases/check 自动返回 Win7 兼容版
    win7_ua = {"User-Agent": "Mozilla/5.0 (Windows NT 6.1; Win64; x64) Chrome/108.0.5359.215 Electron/22.3.27"}
    win10_ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/116.0.5845.82 Electron/26.0.0"}
    r_auto_w7 = client.get("/v1/common/pcupdater/latest.yml", headers=win7_ua)
    assert r_auto_w7.status_code == 200
    assert 'url: "https://chat.example.com/download/EnpuIM-Win7-Setup.exe"' in r_auto_w7.text
    r_auto_w10 = client.get("/v1/common/pcupdater/latest.yml", headers=win10_ua)
    assert r_auto_w10.status_code == 200
    assert 'url: "https://chat.example.com/download/EnpuIM-Windows-Setup.exe"' in r_auto_w10.text
    r_chk_w7 = client.get("/v1/oa/releases/check?platform=windows&current_version=1.0.0", headers=win7_ua)
    assert r_chk_w7.status_code == 200
    assert r_chk_w7.json()["download_url"] == "https://chat.example.com/download/EnpuIM-Win7-Setup.exe"

    # 3. 相对路径安装包请求 302 跳转至真实下载文件
    r_redir = client.get("/v1/common/pcupdater/EnpuIM-Windows-Setup.exe", follow_redirects=False)
    assert r_redir.status_code == 302
    assert r_redir.headers["location"] == "https://chat.example.com/download/EnpuIM-Windows-Setup.exe"

    # 4. 热更新基线模式：服务端发布 9.9.2 纯热更版本时，desktop latest.yml 仍返回基线版本 9.9.1
    r_pub = client.post(
        "/v1/oa/releases",
        headers=admin_headers,
        json={
            "version": "9.9.2",
            "version_code": 992,
            "title": "纯服务端热更新",
            "notes": ["修复服务端接口，无需桌面端重复下载安装包"],
            "set_as_current": True,
        },
    )
    assert r_pub.status_code == 200
    monkeypatch.setenv("OA_HOTFIX_CLIENT_BASE", "9.9.1:9.9.2")
    r_hotfix = client.get("/v1/common/pcupdater/latest.yml")
    assert r_hotfix.status_code == 200
    assert 'version: "9.9.1"' in r_hotfix.text

    # 5. 未上传 macOS 安装包时返回 204
    r_mac = client.get("/v1/common/pcupdater/latest-mac.yml")
    assert r_mac.status_code == 204


def test_native_appversion_endpoint_prevents_downgrade_and_aligns_desc(
    client: TestClient, admin_headers, tmp_path, monkeypatch
):
    """验证接管的原生 /v1/common/appversion/{os}/{ver} 严格比大小防降级死循环弹窗，且说明与版本号严格一致。"""
    import plistlib
    import zipfile

    settings = client.app.state.settings
    dl_dir = tmp_path / "dl_mobile"
    dl_dir.mkdir(parents=True, exist_ok=True)
    # 构造带真实 Info.plist (CFBundleShortVersionString=9.9.1) 的最小 IPA 供自动版本识别测试
    ipa_path = dl_dir / "EnpuIM-iOS-sideload.ipa"
    with zipfile.ZipFile(ipa_path, "w") as zf:
        zf.writestr(
            "Payload/EnpuIM.app/Info.plist",
            plistlib.dumps({"CFBundleShortVersionString": "9.9.1", "CFBundleVersion": "991"}),
        )
    (dl_dir / "EnpuIM-Android.apk").write_bytes(b"fake-apk-not-zip")

    monkeypatch.setattr(settings, "download_dir", dl_dir)
    monkeypatch.setattr(settings, "release_json_path", tmp_path / "RELEASE.json")
    monkeypatch.setattr(settings, "public_web_url", "https://chat.example.com")

    r1 = client.post(
        "/v1/oa/releases",
        headers=admin_headers,
        json={
            "version": "9.9.1",
            "version_code": 991,
            "title": "客户端基线正式版",
            "notes": ["内置新地址"],
            "set_as_current": True,
        },
    )
    assert r1.status_code == 200
    r2 = client.post(
        "/v1/oa/releases",
        headers=admin_headers,
        json={
            "version": "9.9.2",
            "version_code": 992,
            "title": "纯服务端热更新",
            "notes": ["仅更新服务端无需重装客户端"],
            "set_as_current": True,
        },
    )
    assert r2.status_code == 200

    # 模拟人为误配 OA_HOTFIX_CLIENT_BASE 为低于真实安装包(9.9.1)的 9.9.0
    monkeypatch.setenv("OA_HOTFIX_CLIENT_BASE", "9.9.0:9.9.2")

    # 1. 已安装真实最新版 9.9.1 的 Android 客户端必须收到 {}，绝不弹 9.9.0 降级框
    r_same = client.get("/v1/common/appversion/android/9.9.1")
    assert r_same.status_code == 200
    assert r_same.json() == {}

    # 2. 旧版 1.5.0 客户端收到纠偏后的 9.9.1 且 update_desc 以 v9.9.1 开头（绝不错位成 v9.9.2）
    r_old = client.get("/v1/common/appversion/android/1.5.0")
    assert r_old.status_code == 200
    body = r_old.json()
    assert body["app_version"] == "9.9.1"
    assert body["update_desc"].startswith("v9.9.1 ")
    assert "v9.9.2" not in body["update_desc"]

    # 3. 网页端调用原生接口一律返回 {}
    r_web = client.get("/v1/common/appversion/web/1.5.0")
    assert r_web.status_code == 200
    assert r_web.json() == {}


