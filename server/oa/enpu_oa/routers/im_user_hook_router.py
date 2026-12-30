"""
TangSengDaoDao 用户自主注册与资料修改透明代理钩子路由（im_user_hook_router）：
1) POST /v1/user/register（及 /api/v1/user/register）：
   - 若客户端未填写初始昵称（name 为空），自动注入申请注册的手机号，避免原生服务端随机分配花名
   - 注册成功后立即在 OA 组织架构建档入库
2) PUT /v1/user/current（及 /api/v1/user/current）：
   - 接管 `short_no`（恩普内部通信号）修改：修复上游 Go 强制要求包含数字的缺陷，
     允许以英文字母开头、6～20 位字母/数字/下划线 `_`/减号 `-` 自由组合，严格校验一次修改与大小写不敏感唯一性
   - 员工在手机 App 或电脑端修改个人昵称后，立即失效 Auth 缓存并触发同库增量同步，
     让 OA 管理后台「用户与组织权限」与全员「企业通讯录」0 延迟同步最新姓名
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import (
    find_cached_uid_by_tsdd_token,
    invalidate_security_cache,
    invalidate_tsdd_auth_cache,
    verify_tsdd_token_sync,
)
from ..config import OaSettings, build_settings
from ..db import get_db
from ..im_account_service import _IM_HTTP_CLIENT, _MOCK_IM_USERS, _is_mysql
from ..org_service import ensure_member_registered, sync_users_from_tsdd_mysql

logger = logging.getLogger("enpu-oa.im_user_hook")

im_user_hook_router = APIRouter(tags=["im-user-hooks"])

_SKIP_FORWARD_HEADERS = {"host", "content-length", "connection", "transfer-encoding"}
_SHORT_NO_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{5,19}$")
_SHORT_NO_RULE_MSG = "恩普内部通信号须以英文字母开头，仅支持 6～20 位字母、数字、下划线（_）、减号（-）自由组合"


def _tsdd_json_response(payload: dict[str, Any], status_code: int = 200) -> Response:
    return Response(
        content=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        status_code=status_code,
        media_type="application/json",
    )


def _tsdd_error_response(msg: str, status_code: int = 400) -> Response:
    return _tsdd_json_response({"msg": msg, "status": status_code}, status_code=status_code)


def _build_forward_headers(request: Request) -> dict[str, str]:
    headers: dict[str, str] = {}
    for k, v in request.headers.items():
        lk = k.lower()
        if lk in _SKIP_FORWARD_HEADERS:
            continue
        headers[k] = v
    return headers


def _forward_to_tsdd(
    settings: OaSettings,
    method: str,
    path: str,
    headers: dict[str, str],
    content: bytes,
) -> tuple[int, bytes, str]:
    """将客户端请求透明转发至本地 TangSengDaoDao 业务服务端（便于单测 monkeypatch）"""
    url = f"{settings.tsdd_internal_api}{path}"
    resp = _IM_HTTP_CLIENT.request(
        method.upper(),
        url,
        headers=headers,
        content=content,
        timeout=15.0,
    )
    media_type = resp.headers.get("content-type", "application/json")
    return resp.status_code, resp.content, media_type


@im_user_hook_router.post("/user/register", include_in_schema=False)
async def hook_user_register(
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    raw_body = await request.body()
    payload: dict[str, Any] | None = None
    clean_phone = ""
    raw_name = ""
    modified = False

    if raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
            if isinstance(parsed, dict):
                payload = parsed
                clean_phone = re.sub(r"[\s\-]+", "", str(payload.get("phone") or "").strip())
                raw_name = str(payload.get("name") or "").strip()
                if not raw_name and clean_phone:
                    payload["name"] = clean_phone
                    raw_name = clean_phone
                    modified = True
        except Exception:
            payload = None

    forward_body = (
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if modified and payload is not None
        else raw_body
    )
    fwd_headers = _build_forward_headers(request)
    if modified:
        fwd_headers["content-type"] = "application/json"

    try:
        status_code, resp_bytes, media_type = _forward_to_tsdd(
            settings=settings,
            method="POST",
            path="/v1/user/register",
            headers=fwd_headers,
            content=forward_body,
        )
    except Exception as exc:
        logger.warning("转发 /v1/user/register 至本地 TSDD 失败: %s", exc)
        return Response(
            content=json.dumps({"msg": "注册服务暂时不可用，请稍后重试"}, ensure_ascii=False).encode("utf-8"),
            status_code=502,
            media_type="application/json",
        )

    if status_code == 200:
        try:
            resp_json = json.loads(resp_bytes.decode("utf-8"))
            if isinstance(resp_json, dict):
                new_uid = str(resp_json.get("uid") or "").strip()
                final_name = str(resp_json.get("name") or raw_name or clean_phone).strip()
                if new_uid:
                    ensure_member_registered(
                        db,
                        uid=new_uid,
                        name=final_name,
                        mobile=clean_phone,
                        sync_existing_name=True,
                    )
                    invalidate_security_cache()
        except Exception as exc:
            logger.debug("自主注册成功后自动建档跳过: %s", exc)

    return Response(content=resp_bytes, status_code=status_code, media_type=media_type)


def _resolve_im_login_uid(
    request: Request,
    db: Session,
    settings: OaSettings,
) -> tuple[str | None, Response | None]:
    """校验 IM Token 并解析当前登录用户 UID（优先命中缓存，否则复用 TSDD /v1/user/qrcode 鉴权）"""
    im_token = request.headers.get("token", "").strip()
    if not im_token:
        return None, _tsdd_error_response("token不能为空，请先登录！", 401)

    cached_uid = find_cached_uid_by_tsdd_token(im_token)
    if cached_uid:
        return cached_uid, None

    hint_uid = (request.headers.get("X-OA-UID") or request.headers.get("uid") or "").strip()
    if hint_uid:
        ok, _name, _phone = verify_tsdd_token_sync(settings, hint_uid, im_token)
        if ok:
            return hint_uid, None

    try:
        qr_status, qr_bytes, qr_media = _forward_to_tsdd(
            settings=settings,
            method="GET",
            path="/v1/user/qrcode",
            headers={"token": im_token},
            content=b"",
        )
    except Exception as exc:
        logger.warning("校验用户 Token（/v1/user/qrcode）失败: %s", exc)
        return None, _tsdd_error_response("鉴权服务暂时不可用，请稍后重试", 502)

    if qr_status != 200:
        return None, Response(content=qr_bytes, status_code=qr_status, media_type=qr_media)

    qr_vercode = ""
    try:
        qr_json = json.loads(qr_bytes.decode("utf-8"))
        qr_data = str(qr_json.get("data") or "") if isinstance(qr_json, dict) else ""
        if "vercode_" in qr_data:
            qr_vercode = qr_data.split("vercode_", 1)[1].strip()
    except Exception:
        qr_vercode = ""

    if not qr_vercode:
        return None, _tsdd_error_response("登录用户不存在！", 400)

    if _is_mysql(db):
        row = db.execute(
            text("SELECT uid FROM `user` WHERE qr_vercode = :qrv AND is_destroy = 0 LIMIT 1"),
            {"qrv": qr_vercode},
        ).fetchone()
        if not row or not row[0]:
            return None, _tsdd_error_response("登录用户不存在！", 400)
        return str(row[0]).strip(), None

    for uid_key, rec in _MOCK_IM_USERS.items():
        if int(rec.get("is_destroy", 0) or 0) == 0 and str(rec.get("qr_vercode") or "") == qr_vercode:
            return str(rec.get("uid") or uid_key), None
    return None, _tsdd_error_response("登录用户不存在！", 400)


def _handle_short_no_update(db: Session, login_uid: str, raw_short_no: Any) -> Response | None:
    """接管恩普内部通信号（short_no）校验与原子落库，移除上游强制包含数字的错误限制"""
    if os.environ.get("TS_SHORTNO_EDITOFF", "").strip().lower() in ("1", "true", "yes"):
        return _tsdd_error_response("当前系统已关闭修改恩普内部通信号", 400)

    if not isinstance(raw_short_no, str) or not _SHORT_NO_RE.fullmatch(raw_short_no):
        return _tsdd_error_response(_SHORT_NO_RULE_MSG, 400)

    if _is_mysql(db):
        user_row = db.execute(
            text("SELECT short_no, short_status FROM `user` WHERE uid = :uid AND is_destroy = 0 LIMIT 1"),
            {"uid": login_uid},
        ).fetchone()
        if not user_row:
            return _tsdd_error_response("用户信息不存在！", 400)
        if int(user_row[1] or 0) == 1:
            return _tsdd_error_response("恩普内部通信号只允许修改一次", 400)

        dup_row = db.execute(
            text("SELECT uid FROM `user` WHERE short_no = :short_no LIMIT 1"),
            {"short_no": raw_short_no},
        ).fetchone()
        if dup_row:
            return _tsdd_error_response("该恩普内部通信号已被占用，请换一个", 400)

        try:
            res = db.execute(
                text(
                    "UPDATE `user` SET short_no = :short_no, short_status = 1, updated_at = NOW() "
                    "WHERE uid = :uid AND is_destroy = 0 AND short_status = 0"
                ),
                {"short_no": raw_short_no, "uid": login_uid},
            )
            if (res.rowcount or 0) == 0:
                db.rollback()
                return _tsdd_error_response("恩普内部通信号只允许修改一次", 400)
            db.commit()
            return None
        except IntegrityError:
            db.rollback()
            return _tsdd_error_response("该恩普内部通信号已被占用，请换一个", 400)
        except Exception as exc:
            db.rollback()
            logger.warning("更新恩普内部通信号失败 uid=%s: %s", login_uid, exc)
            return _tsdd_error_response("修改用户资料失败", 400)

    rec = _MOCK_IM_USERS.get(login_uid)
    if not rec or int(rec.get("is_destroy", 0) or 0) == 1:
        return _tsdd_error_response("用户信息不存在！", 400)
    if int(rec.get("short_status", 0) or 0) == 1:
        return _tsdd_error_response("恩普内部通信号只允许修改一次", 400)

    target_lower = raw_short_no.lower()
    for other in _MOCK_IM_USERS.values():
        if str(other.get("short_no") or "").lower() == target_lower:
            return _tsdd_error_response("该恩普内部通信号已被占用，请换一个", 400)

    rec["short_no"] = raw_short_no
    rec["short_status"] = 1
    return None


@im_user_hook_router.put("/user/current", include_in_schema=False)
async def hook_user_current_update(
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    raw_body = await request.body()
    parsed: dict[str, Any] | None = None
    new_name = ""

    if raw_body:
        try:
            maybe = json.loads(raw_body.decode("utf-8"))
            if isinstance(maybe, dict):
                parsed = maybe
        except Exception:
            parsed = None

    fwd_headers = _build_forward_headers(request)
    forward_body = raw_body

    if parsed is not None and "short_no" in parsed:
        login_uid, auth_err = _resolve_im_login_uid(request, db, settings)
        if auth_err is not None or not login_uid:
            return auth_err or _tsdd_error_response("请先登录！", 401)

        short_err = _handle_short_no_update(db, login_uid, parsed.get("short_no"))
        if short_err is not None:
            return short_err

        remaining = {k: v for k, v in parsed.items() if k != "short_no"}
        if not remaining:
            return _tsdd_json_response({"status": 200}, 200)
        parsed = remaining
        forward_body = json.dumps(remaining, ensure_ascii=False).encode("utf-8")
        fwd_headers["content-type"] = "application/json"

    if parsed is not None and "name" in parsed:
        new_name = str(parsed.get("name") or "").strip()

    try:
        status_code, resp_bytes, media_type = _forward_to_tsdd(
            settings=settings,
            method="PUT",
            path="/v1/user/current",
            headers=fwd_headers,
            content=forward_body,
        )
    except Exception as exc:
        logger.warning("转发 /v1/user/current 至本地 TSDD 失败: %s", exc)
        return _tsdd_error_response("更新资料服务暂时不可用，请稍后重试", 502)

    if status_code == 200 and new_name:
        try:
            im_token = request.headers.get("token", "").strip()
            if im_token:
                invalidate_tsdd_auth_cache(token=im_token)
            hint_uid = (request.headers.get("X-OA-UID") or request.headers.get("uid") or "").strip()
            if hint_uid:
                invalidate_tsdd_auth_cache(uid=hint_uid)
                ensure_member_registered(db, uid=hint_uid, name=new_name, sync_existing_name=True)
            sync_users_from_tsdd_mysql(db, bot_uid=settings.approval_bot_uid)
            invalidate_security_cache()
        except Exception as exc:
            logger.debug("用户修改昵称后自动同步 OA 跳过: %s", exc)

    return Response(content=resp_bytes, status_code=status_code, media_type=media_type)
