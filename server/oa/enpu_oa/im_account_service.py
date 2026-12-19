"""
TangSengDaoDao v1.5 聊天账号全生命周期联动服务（im_account_service）
- 负责在「用户与组织权限」同屏页面内实现：
  1) 一站式开通 IM 聊天登录账号（调用官方 /v1/manager/user/add 并精确回查真实 uid / short_no）
  2) 一键重置员工 IM 登录密码（双重 MD5 严格对齐 TSDD v1.5 哈希算法 + /v1/user/pwdforget 缓存刷新）
  3) 一键封禁/解封 IM 聊天登录（调用官方 /v1/manager/user/liftban/{uid}/{status} 踢下线并落库）
  4) 批量查询 IM 账号绑定状态、恩普号（short_no）与登录状态
- 同时提供 SQLite / 单元测试内存模拟层（_MOCK_IM_USERS），确保离线自动化测试 100% 可验证。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
import uuid
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from .config import OaSettings

logger = logging.getLogger("enpu-oa.im_account")

# TangSengDaoDao Manager Token 缓存: (api_base, username) -> (token, expires_at)
_MANAGER_TOKEN_CACHE: dict[tuple[str, str], tuple[str, float]] = {}

# 运行时最新通过 TSDD 权威校验的管理员密码缓存: (api_base, username) -> password
# 防止在原生 admin. 后台修改 superAdmin 密码后与 .env 脱节导致 502 鉴权失败
_RUNTIME_ADMIN_PASSWORDS: dict[tuple[str, str], str] = {}

# 进程级共享长连接 HTTP 客户端，复用对本地 TSDD 管理 API 的 Keep-Alive 连接池
_IM_HTTP_CLIENT = httpx.Client(
    timeout=10.0,
    limits=httpx.Limits(max_keepalive_connections=16, max_connections=32),
)

# SQLite / 离线单元测试用模拟 IM 用户表: uid -> {uid, short_no, phone, name, sex, status, password_hash}
_MOCK_IM_USERS: dict[str, dict[str, Any]] = {}


def clear_mock_im_users() -> None:
    """供单元测试 fixture 清理模拟 IM 账号状态"""
    _MOCK_IM_USERS.clear()


def get_mock_im_user(uid: str) -> dict[str, Any] | None:
    return _MOCK_IM_USERS.get(uid)


def hash_tsdd_password(raw_password: str) -> str:
    """TangSengDaoDao v1.5 实测密码哈希算法：双重小写 MD5 -> MD5(MD5(password))"""
    first = hashlib.md5(raw_password.encode("utf-8")).hexdigest()
    return hashlib.md5(first.encode("utf-8")).hexdigest()


def _is_mysql(db: Session) -> bool:
    return db.get_bind().dialect.name == "mysql"


def _normalize_phone(phone: str) -> str:
    cleaned = re.sub(r"[\s\-]+", "", (phone or "").strip())
    return cleaned


def verify_tsdd_manager_login(
    settings: OaSettings,
    username: str,
    password: str,
) -> tuple[bool, bool]:
    """
    以 TangSengDaoDao /v1/manager/login 为权威源校验管理员账密：
    返回 (is_valid, checked_by_tsdd)：
    - 校验成功时自动刷新 _MANAGER_TOKEN_CACHE 与 _RUNTIME_ADMIN_PASSWORDS，彻底消灭双后台密码分裂
    - 若 TSDD 明确返回 400/401/403，返回 (False, True)
    - 若关闭同步或底层服务暂不可达，返回 (False, False) 由调用方回退校验 .env
    """
    if not settings.enable_tsdd_sync:
        return False, False
    url = f"{settings.tsdd_internal_api}/v1/manager/login"
    try:
        resp = _IM_HTTP_CLIENT.post(url, json={"username": username, "password": password}, timeout=6.0)
        if resp.status_code == 200:
            data = resp.json()
            token = str(data.get("token") or "").strip()
            if token:
                cache_key = (settings.tsdd_internal_api, username)
                _MANAGER_TOKEN_CACHE[cache_key] = (token, time.time() + 25 * 60)
                _RUNTIME_ADMIN_PASSWORDS[cache_key] = password
                return True, True
        if resp.status_code in (400, 401, 403):
            return False, True
        return False, False
    except Exception as exc:
        logger.debug("TSDD 管理员登录权威校验不可达，回退本地校验: %s", exc)
        return False, False


def get_tsdd_manager_token(settings: OaSettings, force_refresh: bool = False) -> str:
    """使用超级管理员凭据登录本地 TangSengDaoDao /v1/manager/login 获取管理 Token"""
    cache_key = (settings.tsdd_internal_api, settings.admin_username)
    now = time.time()
    if not force_refresh:
        cached = _MANAGER_TOKEN_CACHE.get(cache_key)
        if cached and cached[1] > now:
            return cached[0]

    url = f"{settings.tsdd_internal_api}/v1/manager/login"
    candidate_pwds: list[str] = []
    runtime_pwd = _RUNTIME_ADMIN_PASSWORDS.get(cache_key)
    if runtime_pwd:
        candidate_pwds.append(runtime_pwd)
    if settings.admin_password and settings.admin_password not in candidate_pwds:
        candidate_pwds.append(settings.admin_password)

    last_detail = ""
    last_status = 502
    try:
        for pwd in candidate_pwds:
            resp = _IM_HTTP_CLIENT.post(
                url,
                json={
                    "username": settings.admin_username,
                    "password": pwd,
                },
                timeout=8.0,
            )
            last_status = resp.status_code
            if resp.status_code == 200:
                data = resp.json()
                token = str(data.get("token") or "").strip()
                if not token:
                    raise HTTPException(status_code=502, detail="IM 管理接口未返回有效 Token")
                _MANAGER_TOKEN_CACHE[cache_key] = (token, now + 25 * 60)
                _RUNTIME_ADMIN_PASSWORDS[cache_key] = pwd
                return token
            try:
                last_detail = str(resp.json().get("msg") or "")
            except Exception:
                last_detail = resp.text[:160]
        raise HTTPException(
            status_code=502,
            detail=f"连接 IM 底层管理接口鉴权失败（HTTP {last_status}）：{last_detail or '请使用最新 superAdmin 密码重新登录 OA 后台同步凭据'}",
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"无法连接本地 IM 服务 ({settings.tsdd_internal_api}): {exc}") from exc


def call_tsdd_manager_api(
    settings: OaSettings,
    method: str,
    path: str,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> Any:
    """统一代理调用 TangSengDaoDao /v1/manager/* 接口（自动续期 Token 与错误转换）"""
    clean_path = path if path.startswith("/") else f"/{path}"
    url = f"{settings.tsdd_internal_api}{clean_path}"
    mgr_token = get_tsdd_manager_token(settings, force_refresh=False)
    try:
        resp = _IM_HTTP_CLIENT.request(
            method.upper(),
            url,
            headers={"token": mgr_token},
            params=params,
            json=json_body,
            timeout=12.0,
        )
        if resp.status_code == 401:
            mgr_token = get_tsdd_manager_token(settings, force_refresh=True)
            resp = _IM_HTTP_CLIENT.request(
                method.upper(),
                url,
                headers={"token": mgr_token},
                params=params,
                json=json_body,
                timeout=12.0,
            )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"请求本地 IM 管理接口失败: {exc}") from exc

    if resp.status_code != 200:
        err_msg = ""
        try:
            err_msg = str(resp.json().get("msg") or resp.json().get("detail") or "")
        except Exception:
            err_msg = resp.text[:200]
        raise HTTPException(
            status_code=400 if 400 <= resp.status_code < 500 else 502,
            detail=err_msg or f"IM 底层管理接口返回错误（HTTP {resp.status_code}）",
        )

    if not resp.text.strip():
        return {"status": 200}
    try:
        return resp.json()
    except Exception:
        return {"status": 200, "raw": resp.text}


def batch_query_im_accounts(db: Session, uids: list[str]) -> dict[str, dict[str, Any]]:
    """批量查询一批 UID 在 TangSengDaoDao user 表中的绑定信息与封禁状态"""
    clean_uids = [u.strip() for u in dict.fromkeys(uids) if u and u.strip()]
    if not clean_uids:
        return {}

    if not _is_mysql(db):
        out: dict[str, dict[str, Any]] = {}
        for u in clean_uids:
            rec = _MOCK_IM_USERS.get(u)
            if rec:
                out[u] = {
                    "im_bound": True,
                    "im_short_no": str(rec.get("short_no") or ""),
                    "im_phone": str(rec.get("phone") or ""),
                    "im_status": int(rec.get("status", 1)),
                    "sex": int(rec.get("sex", 1)),
                }
        return out

    try:
        stmt = text(
            "SELECT uid, short_no, phone, status, sex FROM `user` "
            "WHERE is_destroy = 0 AND uid IN :uids"
        ).bindparams(bindparam("uids", expanding=True))
        rows = db.execute(stmt, {"uids": clean_uids}).fetchall()
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            u = str(row[0] or "").strip()
            if not u:
                continue
            result[u] = {
                "im_bound": True,
                "im_short_no": str(row[1] or ""),
                "im_phone": str(row[2] or ""),
                "im_status": int(row[3]) if row[3] is not None else 1,
                "sex": int(row[4]) if row[4] is not None else 1,
            }
        return result
    except Exception as exc:
        logger.debug("查询同库 IM user 表跳过: %s", exc)
        return {}


def provision_im_account(
    db: Session,
    settings: OaSettings,
    phone: str,
    password: str,
    name: str,
    sex: int = 1,
    zone: str = "0086",
) -> dict[str, Any]:
    """
    开通（或复用已存在手机号的）TangSengDaoDao IM 聊天登录账号，返回真实 uid / short_no / status
    """
    clean_phone = _normalize_phone(phone)
    clean_pwd = (password or "").strip()
    clean_name = (name or "").strip()
    safe_sex = 1 if int(sex) == 1 else 0
    safe_zone = (zone or "0086").strip() or "0086"

    if not clean_phone or not re.fullmatch(r"\d{6,20}", clean_phone):
        raise HTTPException(status_code=400, detail="开通 IM 聊天登录账号必须填写有效的手机号（纯数字，如 11 位手机号）")
    if len(clean_pwd) < 6:
        raise HTTPException(status_code=400, detail="初始登录密码长度不能少于 6 位")
    if not clean_name:
        raise HTTPException(status_code=400, detail="员工姓名不能为空")

    pwd_hash = hash_tsdd_password(clean_pwd)

    # 1. SQLite / 单元测试模式：操作内存模拟 IM 表
    if not _is_mysql(db):
        for existing in _MOCK_IM_USERS.values():
            if existing.get("phone") == clean_phone:
                existing["name"] = clean_name
                existing["sex"] = safe_sex
                existing["password_hash"] = pwd_hash
                existing["status"] = 1
                return {
                    "uid": existing["uid"],
                    "short_no": existing["short_no"],
                    "status": 1,
                    "reused": True,
                }
        im_uid = uuid.uuid4().hex
        short_no = f"EP{clean_phone[-6:]}"
        _MOCK_IM_USERS[im_uid] = {
            "uid": im_uid,
            "short_no": short_no,
            "phone": clean_phone,
            "name": clean_name,
            "sex": safe_sex,
            "status": 1,
            "password_hash": pwd_hash,
        }
        return {"uid": im_uid, "short_no": short_no, "status": 1, "reused": False}

    # 2. MySQL 生产模式：优先查是否已有该手机号的存量 IM 账号
    existing_row = db.execute(
        text("SELECT uid, short_no, status FROM `user` WHERE phone = :phone AND is_destroy = 0 LIMIT 1"),
        {"phone": clean_phone},
    ).fetchone()
    if existing_row:
        im_uid = str(existing_row[0])
        short_no = str(existing_row[1] or "")
        db.execute(
            text(
                "UPDATE `user` SET name = :name, sex = :sex, password = :pwd_hash, status = 1 "
                "WHERE uid = :uid AND is_destroy = 0"
            ),
            {"name": clean_name, "sex": safe_sex, "pwd_hash": pwd_hash, "uid": im_uid},
        )
        db.commit()
        return {"uid": im_uid, "short_no": short_no, "status": 1, "reused": True}

    # 3. 调用 TangSengDaoDao 官方管理接口创建真实 IM 账号
    if settings.enable_tsdd_sync:
        mgr_token = get_tsdd_manager_token(settings, force_refresh=False)
        add_url = f"{settings.tsdd_internal_api}/v1/manager/user/add"
        req_body = {
            "name": clean_name,
            "zone": safe_zone,
            "sex": safe_sex,
            "phone": clean_phone,
            "password": clean_pwd,
        }
        resp = _IM_HTTP_CLIENT.post(add_url, headers={"token": mgr_token}, json=req_body, timeout=10.0)
        if resp.status_code == 401:
            mgr_token = get_tsdd_manager_token(settings, force_refresh=True)
            resp = _IM_HTTP_CLIENT.post(add_url, headers={"token": mgr_token}, json=req_body, timeout=10.0)
        if resp.status_code != 200:
            err_msg = ""
            try:
                err_msg = str(resp.json().get("msg") or "")
            except Exception:
                err_msg = resp.text[:200]
            raise HTTPException(
                status_code=400,
                detail=f"开通 IM 聊天账号失败：{err_msg or f'HTTP {resp.status_code}'}",
            )

    # 回查真实生成的 uid 与 short_no
    created_row = db.execute(
        text("SELECT uid, short_no, status FROM `user` WHERE phone = :phone AND is_destroy = 0 LIMIT 1"),
        {"phone": clean_phone},
    ).fetchone()
    if created_row:
        return {
            "uid": str(created_row[0]),
            "short_no": str(created_row[1] or ""),
            "status": int(created_row[2]) if created_row[2] is not None else 1,
            "reused": False,
        }

    # 极端情况下通过 /v1/manager/user/list 兜底回查
    if settings.enable_tsdd_sync:
        try:
            mgr_token = get_tsdd_manager_token(settings, force_refresh=False)
            r_list = _IM_HTTP_CLIENT.get(
                f"{settings.tsdd_internal_api}/v1/manager/user/list",
                headers={"token": mgr_token},
                params={"keyword": clean_phone, "page_size": 20, "page_index": 1},
                timeout=8.0,
            )
            if r_list.status_code == 200:
                for item in r_list.json().get("list") or []:
                    if str(item.get("phone") or "").strip() == clean_phone:
                        return {
                            "uid": str(item["uid"]),
                            "short_no": str(item.get("short_no") or ""),
                            "status": int(item.get("status", 1)),
                            "reused": False,
                        }
        except Exception as exc:
            logger.warning("回查新建 IM 账号失败: %s", exc)

    raise HTTPException(status_code=500, detail="IM 账号已提交创建但未回查到 UID，请点击「同步存量 IM 用户」核验")


def reset_im_password(
    db: Session,
    settings: OaSettings,
    uid: str,
    new_password: str,
    phone: str = "",
    zone: str = "0086",
) -> None:
    """重置指定员工的 IM 聊天登录密码"""
    clean_pwd = (new_password or "").strip()
    if len(clean_pwd) < 6:
        raise HTTPException(status_code=400, detail="新登录密码长度不能少于 6 位")

    pwd_hash = hash_tsdd_password(clean_pwd)

    if not _is_mysql(db):
        rec = _MOCK_IM_USERS.get(uid)
        if not rec:
            raise HTTPException(status_code=404, detail="该员工尚未开通 IM 聊天登录账号，请先在编辑中为其开通账号")
        rec["password_hash"] = pwd_hash
        return

    row = db.execute(
        text("SELECT uid, phone, zone FROM `user` WHERE uid = :uid AND is_destroy = 0 LIMIT 1"),
        {"uid": uid},
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="该员工尚未开通 IM 聊天登录账号，请先在编辑中为其开通账号")

    real_phone = str(row[1] or phone or "").strip()
    real_zone = str(row[2] or zone or "0086").strip() or "0086"

    db.execute(
        text("UPDATE `user` SET password = :pwd_hash WHERE uid = :uid AND is_destroy = 0"),
        {"pwd_hash": pwd_hash, "uid": uid},
    )
    db.commit()

    # 若配置了万能验证码，顺带通知业务 API 刷新密码缓存（失败不影响已落库的新密码）
    sms_code = os.environ.get("TS_SMSCODE", "").strip()
    if settings.enable_tsdd_sync and sms_code and real_phone:
        try:
            _IM_HTTP_CLIENT.post(
                f"{settings.tsdd_internal_api}/v1/user/pwdforget",
                json={
                    "zone": real_zone,
                    "phone": real_phone,
                    "code": sms_code,
                    "pwd": clean_pwd,
                },
                timeout=5.0,
            )
        except Exception as exc:
            logger.debug("调用 /v1/user/pwdforget 刷新缓存跳过: %s", exc)


def set_im_account_status(
    db: Session,
    settings: OaSettings,
    uid: str,
    im_status: int,
) -> bool:
    """封禁 (0) 或解封恢复 (1) 指定员工的 IM 聊天登录权限（封禁时会踢下线在线设备）"""
    target_status = 1 if int(im_status) == 1 else 0

    if not _is_mysql(db):
        rec = _MOCK_IM_USERS.get(uid)
        if not rec:
            return False
        rec["status"] = target_status
        return True

    row = db.execute(
        text("SELECT uid FROM `user` WHERE uid = :uid AND is_destroy = 0 LIMIT 1"),
        {"uid": uid},
    ).fetchone()
    if not row:
        return False

    # 优先调用 TangSengDaoDao 官方封禁/解禁接口，触发踢下线与 Token 失效
    if settings.enable_tsdd_sync:
        try:
            mgr_token = get_tsdd_manager_token(settings, force_refresh=False)
            url = f"{settings.tsdd_internal_api}/v1/manager/user/liftban/{uid}/{target_status}"
            resp = _IM_HTTP_CLIENT.put(url, headers={"token": mgr_token}, timeout=8.0)
            if resp.status_code == 401:
                mgr_token = get_tsdd_manager_token(settings, force_refresh=True)
                _IM_HTTP_CLIENT.put(url, headers={"token": mgr_token}, timeout=8.0)
        except Exception as exc:
            logger.warning("调用 TSDD liftban 接口异常，将回退直接更新 user.status: %s", exc)

    db.execute(
        text("UPDATE `user` SET status = :status WHERE uid = :uid AND is_destroy = 0"),
        {"status": target_status, "uid": uid},
    )
    db.commit()
    return True


def sync_im_profile_fields(
    db: Session,
    uid: str,
    real_name: str,
    sex: int | None = None,
) -> None:
    """编辑员工姓名或性别时，保持 TangSengDaoDao IM 昵称与性别一致"""
    clean_name = (real_name or "").strip()
    if not clean_name:
        return

    if not _is_mysql(db):
        rec = _MOCK_IM_USERS.get(uid)
        if rec:
            rec["name"] = clean_name
            if sex is not None:
                rec["sex"] = 1 if int(sex) == 1 else 0
        return

    try:
        if sex is not None:
            db.execute(
                text("UPDATE `user` SET name = :name, sex = :sex WHERE uid = :uid AND is_destroy = 0"),
                {"name": clean_name, "sex": 1 if int(sex) == 1 else 0, "uid": uid},
            )
        else:
            db.execute(
                text("UPDATE `user` SET name = :name WHERE uid = :uid AND is_destroy = 0"),
                {"name": clean_name, "uid": uid},
            )
    except Exception as exc:
        logger.debug("同步 IM 昵称跳过: %s", exc)
