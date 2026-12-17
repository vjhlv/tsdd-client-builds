#!/usr/bin/env python3
"""
恩普内部通信（Enpu IM）1v1 音视频通话信令与动态 TURN 凭证微服务（enpu-rtc）
- 零外部商业依赖，纯自建开源（Python3 + aiohttp + coturn）
- 校验 TangSengDaoDao 业务服务端真实登录 Token
- 为五端（Android / iOS / Windows / macOS / Web）提供动态 HMAC-SHA1 TURN 凭证与 JSON WebSocket 信令
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from typing import Dict, Optional, Tuple

import aiohttp
from aiohttp import web

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [enpu-rtc] %(levelname)s %(message)s",
)
logger = logging.getLogger("enpu-rtc")

LISTEN_HOST = os.environ.get("RTC_LISTEN_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("RTC_LISTEN_PORT", "8095"))
TSDD_INTERNAL_API = os.environ.get("TSDD_INTERNAL_API", "http://127.0.0.1:8090").rstrip("/")
EXTERNAL_IP = os.environ.get("EXTERNAL_IP", "").strip()
TURN_HOST = os.environ.get("TURN_HOST", "").strip() or EXTERNAL_IP
TURN_PORT = int(os.environ.get("TURN_PORT", "3478"))
TURN_SECRET = os.environ.get("TURN_SECRET", "").strip()
TURN_TTL = int(os.environ.get("TURN_TTL", "86400"))
RING_TIMEOUT_SECONDS = int(os.environ.get("RTC_RING_TIMEOUT", "60"))

# Token 校验缓存: (uid, token) -> (expires_at, user_name)
AUTH_CACHE: Dict[Tuple[str, str], Tuple[float, str]] = {}
AUTH_CACHE_TTL = 60.0

# 在线连接: uid -> { conn_id: {"ws": WebSocketResponse, "device": str, "name": str} }
CONNECTIONS: Dict[str, Dict[str, dict]] = {}

# 活跃通话: call_id -> dict
CALLS: Dict[str, dict] = {}


def cors_headers(request: web.Request) -> Dict[str, str]:
    origin = request.headers.get("Origin", "*")
    return {
        "Access-Control-Allow-Origin": origin if origin else "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, token, Authorization",
        "Access-Control-Max-Age": "86400",
    }


def make_turn_credentials(uid: str) -> dict:
    """按 coturn use-auth-secret 规范生成有时效的 HMAC-SHA1 动态凭证"""
    host = TURN_HOST or EXTERNAL_IP or "127.0.0.1"
    ice_servers = [
        {"urls": [f"stun:{host}:{TURN_PORT}"]},
    ]
    if TURN_SECRET:
        expiry = int(time.time()) + TURN_TTL
        safe_uid = (uid or "enpu").replace(":", "_")[:48]
        username = f"{expiry}:{safe_uid}"
        digest = hmac.new(
            TURN_SECRET.encode("utf-8"),
            username.encode("utf-8"),
            hashlib.sha1,
        ).digest()
        credential = base64.b64encode(digest).decode("ascii")
        ice_servers.append(
            {
                "urls": [
                    f"turn:{host}:{TURN_PORT}?transport=udp",
                    f"turn:{host}:{TURN_PORT}?transport=tcp",
                ],
                "username": username,
                "credential": credential,
            }
        )
    return {"ttl": TURN_TTL, "iceServers": ice_servers}


async def verify_token(session: aiohttp.ClientSession, token: str, uid: str = "") -> Tuple[bool, str]:
    """调用本地 TangSengDaoDao API 校验登录 Token 有效性"""
    if not token or len(token) < 8:
        return False, ""

    cache_key = (uid, token)
    now = time.time()
    cached = AUTH_CACHE.get(cache_key)
    if cached and cached[0] > now:
        return True, cached[1]

    headers = {"token": token}
    try:
        if uid:
            url = f"{TSDD_INTERNAL_API}/v1/users/{uid}"
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                if resp.status != 200:
                    return False, ""
                data = await resp.json(content_type=None)
                if not isinstance(data, dict) or data.get("uid") != uid:
                    return False, ""
                name = str(data.get("name") or "")
                AUTH_CACHE[cache_key] = (now + AUTH_CACHE_TTL, name)
                return True, name
        else:
            url = f"{TSDD_INTERNAL_API}/v1/user/devices"
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                if resp.status != 200:
                    return False, ""
                AUTH_CACHE[cache_key] = (now + AUTH_CACHE_TTL, "")
                return True, ""
    except Exception as exc:
        logger.warning("verify_token error for uid=%s: %s", uid, exc)
        return False, ""


async def send_ws_json(ws: web.WebSocketResponse, payload: dict) -> bool:
    if ws.closed:
        return False
    try:
        await ws.send_json(payload)
        return True
    except Exception:
        return False


async def broadcast_to_user(uid: str, payload: dict, exclude_conn_id: Optional[str] = None) -> int:
    conns = list(CONNECTIONS.get(uid, {}).items())
    sent = 0
    for cid, info in conns:
        if exclude_conn_id and cid == exclude_conn_id:
            continue
        if await send_ws_json(info["ws"], payload):
            sent += 1
    return sent


async def send_to_conn(uid: str, conn_id: Optional[str], payload: dict, fallback_all: bool = True) -> bool:
    user_conns = CONNECTIONS.get(uid, {})
    if conn_id and conn_id in user_conns:
        return await send_ws_json(user_conns[conn_id]["ws"], payload)
    if fallback_all:
        return (await broadcast_to_user(uid, payload)) > 0
    return False


def cleanup_stale_calls() -> None:
    now = time.time()
    stale_ids = []
    for cid, call in list(CALLS.items()):
        age = now - call.get("created_at", now)
        if call.get("state") == "ringing" and age > RING_TIMEOUT_SECONDS + 15:
            stale_ids.append(cid)
        elif age > 12 * 3600:
            stale_ids.append(cid)
    for cid in stale_ids:
        remove_call(cid)


def remove_call(call_id: str) -> Optional[dict]:
    call = CALLS.pop(call_id, None)
    if call:
        task = call.get("timeout_task")
        if task and not task.done():
            task.cancel()
    return call


def find_user_active_call(uid: str) -> Optional[dict]:
    cleanup_stale_calls()
    for call in CALLS.values():
        if call["caller"] == uid or call["callee"] == uid:
            return call
    return None


async def handle_ring_timeout(call_id: str) -> None:
    try:
        await asyncio.sleep(RING_TIMEOUT_SECONDS)
    except asyncio.CancelledError:
        return
    call = CALLS.get(call_id)
    if not call or call.get("state") != "ringing":
        return
    remove_call(call_id)
    logger.info("call timeout call_id=%s caller=%s callee=%s", call_id, call["caller"], call["callee"])
    payload = {"type": "call.timeout", "callId": call_id}
    await send_to_conn(call["caller"], call.get("caller_conn"), payload, fallback_all=True)
    await broadcast_to_user(call["callee"], payload)


async def handle_health(request: web.Request) -> web.Response:
    cleanup_stale_calls()
    return web.json_response(
        {
            "status": "up",
            "online_users": len(CONNECTIONS),
            "online_conns": sum(len(v) for v in CONNECTIONS.values()),
            "active_calls": len(CALLS),
            "turn_configured": bool(TURN_SECRET and TURN_HOST),
        },
        headers=cors_headers(request),
    )


async def handle_options(request: web.Request) -> web.Response:
    return web.Response(status=204, headers=cors_headers(request))


async def handle_iceservers(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    token = request.headers.get("token") or request.query.get("token", "")
    uid = request.query.get("uid", "")
    ok, _ = await verify_token(request.app["http_session"], token, uid=uid)
    if not ok:
        return web.json_response({"msg": "unauthorized"}, status=401, headers=headers)
    return web.json_response(make_turn_credentials(uid), headers=headers)


async def handle_signal_message(uid: str, conn_id: str, user_name: str, ws: web.WebSocketResponse, msg: dict) -> None:
    mtype = str(msg.get("type") or "")
    if mtype == "ping":
        await send_ws_json(ws, {"type": "pong", "ts": int(time.time() * 1000)})
        return

    call_id = str(msg.get("callId") or "")
    target = str(msg.get("to") or "")

    if mtype == "call.invite":
        if not call_id:
            call_id = uuid.uuid4().hex
        if not target or target == uid:
            await send_ws_json(ws, {"type": "call.error", "callId": call_id, "reason": "invalid_target"})
            return

        # 若主叫自身存在未结束的旧呼叫，自动清理旧振铃
        existing_self = find_user_active_call(uid)
        if existing_self and existing_self["call_id"] != call_id:
            if existing_self["state"] == "ringing" and existing_self["caller"] == uid:
                old = remove_call(existing_self["call_id"])
                if old:
                    await broadcast_to_user(old["callee"], {"type": "call.cancel", "callId": old["call_id"], "from": uid})
            else:
                await send_ws_json(ws, {"type": "call.busy", "callId": call_id, "from": uid, "reason": "self_busy"})
                return

        # 检查被叫是否在线
        if target not in CONNECTIONS or not CONNECTIONS[target]:
            await send_ws_json(ws, {"type": "call.offline", "callId": call_id, "to": target})
            return

        # 检查被叫是否正忙
        existing_peer = find_user_active_call(target)
        if existing_peer:
            await send_ws_json(ws, {"type": "call.busy", "callId": call_id, "from": target})
            return

        call_type = "video" if msg.get("callType") == "video" else "audio"
        caller_name = str(msg.get("callerName") or user_name or uid)
        caller_avatar = str(msg.get("callerAvatar") or "")

        call = {
            "call_id": call_id,
            "caller": uid,
            "caller_conn": conn_id,
            "callee": target,
            "callee_conn": None,
            "call_type": call_type,
            "state": "ringing",
            "created_at": time.time(),
            "timeout_task": asyncio.create_task(handle_ring_timeout(call_id)),
        }
        CALLS[call_id] = call

        invite_payload = {
            "type": "call.invite",
            "callId": call_id,
            "from": uid,
            "fromName": caller_name,
            "fromAvatar": caller_avatar,
            "callType": call_type,
            "ts": int(time.time() * 1000),
        }
        delivered = await broadcast_to_user(target, invite_payload)
        if delivered <= 0:
            remove_call(call_id)
            await send_ws_json(ws, {"type": "call.offline", "callId": call_id, "to": target})
            return

        await send_ws_json(ws, {"type": "call.ringing", "callId": call_id, "to": target, "callType": call_type})
        logger.info("call.invite call_id=%s %s -> %s (%s)", call_id, uid, target, call_type)
        return

    if mtype == "call.accept":
        call = CALLS.get(call_id)
        if not call or call["callee"] != uid:
            await send_ws_json(ws, {"type": "call.hangup", "callId": call_id, "reason": "not_found"})
            return
        if call["state"] != "ringing":
            await send_ws_json(ws, {"type": "call.handled", "callId": call_id, "reason": "already_handled"})
            return
        call["state"] = "active"
        call["callee_conn"] = conn_id
        task = call.get("timeout_task")
        if task and not task.done():
            task.cancel()

        await send_to_conn(
            call["caller"],
            call["caller_conn"],
            {"type": "call.accept", "callId": call_id, "from": uid, "callType": call["call_type"]},
            fallback_all=True,
        )
        # 通知被叫其他已登录设备停止振铃
        await broadcast_to_user(
            uid,
            {"type": "call.handled", "callId": call_id, "reason": "accepted_elsewhere"},
            exclude_conn_id=conn_id,
        )
        logger.info("call.accept call_id=%s callee=%s", call_id, uid)
        return

    if mtype == "call.reject":
        call = remove_call(call_id)
        reason = str(msg.get("reason") or "rejected")
        if call:
            peer = call["caller"] if call["callee"] == uid else call["callee"]
            peer_conn = call["caller_conn"] if call["callee"] == uid else call["callee_conn"]
            await send_to_conn(peer, peer_conn, {"type": "call.reject", "callId": call_id, "from": uid, "reason": reason})
            await broadcast_to_user(
                uid,
                {"type": "call.handled", "callId": call_id, "reason": "rejected_elsewhere"},
                exclude_conn_id=conn_id,
            )
        elif target:
            await broadcast_to_user(target, {"type": "call.reject", "callId": call_id, "from": uid, "reason": reason})
        logger.info("call.reject call_id=%s by=%s", call_id, uid)
        return

    if mtype == "call.cancel":
        call = remove_call(call_id)
        if call:
            await broadcast_to_user(call["callee"], {"type": "call.cancel", "callId": call_id, "from": uid})
        elif target:
            await broadcast_to_user(target, {"type": "call.cancel", "callId": call_id, "from": uid})
        logger.info("call.cancel call_id=%s by=%s", call_id, uid)
        return

    if mtype == "call.hangup":
        call = remove_call(call_id)
        reason = str(msg.get("reason") or "hangup")
        if call:
            peer = call["callee"] if call["caller"] == uid else call["caller"]
            peer_conn = call["callee_conn"] if call["caller"] == uid else call["caller_conn"]
            await send_to_conn(peer, peer_conn, {"type": "call.hangup", "callId": call_id, "from": uid, "reason": reason})
        elif target:
            await broadcast_to_user(target, {"type": "call.hangup", "callId": call_id, "from": uid, "reason": reason})
        logger.info("call.hangup call_id=%s by=%s", call_id, uid)
        return

    if mtype in ("call.offer", "call.answer", "call.ice"):
        call = CALLS.get(call_id)
        forward = dict(msg)
        forward["from"] = uid
        if call:
            if call["caller"] == uid:
                await send_to_conn(call["callee"], call["callee_conn"], forward, fallback_all=True)
            elif call["callee"] == uid:
                await send_to_conn(call["caller"], call["caller_conn"], forward, fallback_all=True)
        elif target:
            await broadcast_to_user(target, forward)
        return


async def handle_ws(request: web.Request) -> web.StreamResponse:
    uid = request.query.get("uid", "").strip()
    token = request.query.get("token", "").strip() or request.headers.get("token", "").strip()
    device = request.query.get("device", "unknown").strip()[:32]

    if not uid or not token:
        return web.json_response({"msg": "missing uid or token"}, status=401)

    ok, user_name = await verify_token(request.app["http_session"], token, uid=uid)
    if not ok:
        return web.json_response({"msg": "unauthorized"}, status=401)

    ws = web.WebSocketResponse(heartbeat=25.0, max_msg_size=1024 * 512)
    await ws.prepare(request)

    conn_id = uuid.uuid4().hex
    CONNECTIONS.setdefault(uid, {})[conn_id] = {
        "ws": ws,
        "device": device,
        "name": user_name,
    }
    logger.info("ws connected uid=%s device=%s conn=%s (total_users=%d)", uid, device, conn_id[:8], len(CONNECTIONS))

    await send_ws_json(ws, {"type": "hello", "uid": uid, "connId": conn_id, "ts": int(time.time() * 1000)})

    try:
        async for raw_msg in ws:
            if raw_msg.type == aiohttp.WSMsgType.TEXT:
                try:
                    data = json.loads(raw_msg.data)
                    if isinstance(data, dict):
                        await handle_signal_message(uid, conn_id, user_name, ws, data)
                except json.JSONDecodeError:
                    pass
            elif raw_msg.type == aiohttp.WSMsgType.ERROR:
                logger.warning("ws error uid=%s: %s", uid, ws.exception())
    finally:
        user_conns = CONNECTIONS.get(uid)
        if user_conns and conn_id in user_conns:
            del user_conns[conn_id]
            if not user_conns:
                CONNECTIONS.pop(uid, None)

        # 断线自动挂断已绑定的通话，避免对方卡死在通话页
        for cid, call in list(CALLS.items()):
            if call["caller"] == uid and call.get("caller_conn") == conn_id:
                remove_call(cid)
                await send_to_conn(
                    call["callee"],
                    call.get("callee_conn"),
                    {"type": "call.hangup", "callId": cid, "from": uid, "reason": "peer_disconnect"},
                    fallback_all=True,
                )
            elif call["callee"] == uid:
                if call["state"] == "active" and call.get("callee_conn") == conn_id:
                    remove_call(cid)
                    await send_to_conn(
                        call["caller"],
                        call.get("caller_conn"),
                        {"type": "call.hangup", "callId": cid, "from": uid, "reason": "peer_disconnect"},
                        fallback_all=True,
                    )
                elif call["state"] == "ringing" and uid not in CONNECTIONS:
                    remove_call(cid)
                    await send_to_conn(
                        call["caller"],
                        call.get("caller_conn"),
                        {"type": "call.hangup", "callId": cid, "from": uid, "reason": "callee_offline"},
                        fallback_all=True,
                    )

        logger.info("ws disconnected uid=%s device=%s conn=%s", uid, device, conn_id[:8])

    return ws


async def on_startup(app: web.Application) -> None:
    app["http_session"] = aiohttp.ClientSession()
    logger.info(
        "enpu-rtc started on %s:%d (turn_host=%s:%d turn_secret=%s)",
        LISTEN_HOST,
        LISTEN_PORT,
        TURN_HOST,
        TURN_PORT,
        "set" if TURN_SECRET else "EMPTY",
    )


async def on_cleanup(app: web.Application) -> None:
    for cid in list(CALLS.keys()):
        remove_call(cid)
    await app["http_session"].close()


def create_app() -> web.Application:
    app = web.Application()
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    for prefix in ("/v1/rtc", "/api/v1/rtc"):
        app.router.add_get(f"{prefix}/health", handle_health)
        app.router.add_get(f"{prefix}/iceservers", handle_iceservers)
        app.router.add_route("OPTIONS", f"{prefix}/iceservers", handle_options)
        app.router.add_get(f"{prefix}/ws", handle_ws)
    return app


if __name__ == "__main__":
    web.run_app(create_app(), host=LISTEN_HOST, port=LISTEN_PORT, access_log=None)
