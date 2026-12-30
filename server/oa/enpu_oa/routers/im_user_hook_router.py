"""
TangSengDaoDao 用户自主注册与资料修改透明代理钩子路由（im_user_hook_router）：
1) POST /v1/user/register（及 /api/v1/user/register）：
   - 若客户端未填写初始昵称（name 为空），自动注入申请注册的手机号，避免原生服务端随机分配花名
   - 注册成功后立即在 OA 组织架构建档入库
2) PUT /v1/user/current（及 /api/v1/user/current）：
   - 员工在手机 App 或电脑端修改个人昵称后，立即失效 Auth 缓存并触发同库增量同步，
     让 OA 管理后台「用户与组织权限」与全员「企业通讯录」0 延迟同步最新姓名
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from ..auth import invalidate_security_cache, invalidate_tsdd_auth_cache
from ..config import OaSettings, build_settings
from ..db import get_db
from ..im_account_service import _IM_HTTP_CLIENT
from ..org_service import ensure_member_registered, sync_users_from_tsdd_mysql

logger = logging.getLogger("enpu-oa.im_user_hook")

im_user_hook_router = APIRouter(tags=["im-user-hooks"])

_SKIP_FORWARD_HEADERS = {"host", "content-length", "connection", "transfer-encoding"}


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


@im_user_hook_router.put("/user/current", include_in_schema=False)
async def hook_user_current_update(
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    raw_body = await request.body()
    new_name = ""

    if raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
            if isinstance(parsed, dict) and "name" in parsed:
                new_name = str(parsed.get("name") or "").strip()
        except Exception:
            pass

    fwd_headers = _build_forward_headers(request)
    try:
        status_code, resp_bytes, media_type = _forward_to_tsdd(
            settings=settings,
            method="PUT",
            path="/v1/user/current",
            headers=fwd_headers,
            content=raw_body,
        )
    except Exception as exc:
        logger.warning("转发 /v1/user/current 至本地 TSDD 失败: %s", exc)
        return Response(
            content=json.dumps({"msg": "更新资料服务暂时不可用，请稍后重试"}, ensure_ascii=False).encode("utf-8"),
            status_code=502,
            media_type="application/json",
        )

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
