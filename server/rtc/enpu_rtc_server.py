#!/usr/bin/env python3
"""
恩普内部通信（Enpu IM）1v1 + 多人语音/视频会议信令、LiveKit JWT 签发与动态 TURN 凭证微服务（enpu-rtc）
- 零外部商业依赖，纯自建开源（Python3 + aiohttp + coturn + LiveKit SFU）
- 校验 TangSengDaoDao 业务服务端真实登录 Token
- 完整保留五端 1v1 加密直连通话信令，并新增对标企业微信的多人语音/视频房间状态机与屏幕共享支持
- 托管跨端统一多人会议室静态前端（/rtc-web/）
"""

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import mimetypes
import os
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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
WUKONGIM_API_URL = os.environ.get("WUKONGIM_API_URL", "http://127.0.0.1:5001").rstrip("/")
EXTERNAL_IP = os.environ.get("EXTERNAL_IP", "").strip()
TURN_HOST = os.environ.get("TURN_HOST", "").strip() or EXTERNAL_IP
TURN_PORT = int(os.environ.get("TURN_PORT", "3478"))
TURN_SECRET = os.environ.get("TURN_SECRET", "").strip()
TURN_TTL = int(os.environ.get("TURN_TTL", "86400"))
RING_TIMEOUT_SECONDS = int(os.environ.get("RTC_RING_TIMEOUT", "60"))
DISCONNECT_GRACE_SECONDS = float(os.environ.get("RTC_DISCONNECT_GRACE", "15"))

# LiveKit SFU 配置
LIVEKIT_API_KEY = os.environ.get("LIVEKIT_API_KEY", "ALKEnpuLiveKit").strip()
LIVEKIT_API_SECRET = (
    os.environ.get("LIVEKIT_API_SECRET", "").strip()
    or TURN_SECRET
    or "enpu_dev_livekit_secret_32chars_min_ok"
)
LIVEKIT_WS_URL = os.environ.get("LIVEKIT_WS_URL", "").strip()
MAX_ROOM_PARTICIPANTS = int(os.environ.get("RTC_MAX_PARTICIPANTS", "25"))

WEB_DIST_DIR = Path(
    os.environ.get("RTC_WEB_DIST_DIR", str(Path(__file__).resolve().parent / "web_dist"))
).resolve()

SYSTEM_BOT_UIDS = {"u_enpu_approval", "fileHelper", "filehelper", "system", "u_10000"}

# Token 校验缓存: (uid, token) -> (expires_at, user_name)
AUTH_CACHE: Dict[Tuple[str, str], Tuple[float, str]] = {}
AUTH_CACHE_TTL = 60.0
AUTH_CACHE_MAX_SIZE = 2048

# 鉴权失败按 IP 轻量限流与单 UID 最大并发 WS 连接数配置
RTC_AUTH_FAIL_WINDOW_SECONDS = int(os.environ.get("RTC_AUTH_FAIL_WINDOW_SECONDS", "60"))
RTC_AUTH_FAIL_MAX_ATTEMPTS = int(os.environ.get("RTC_AUTH_FAIL_MAX_ATTEMPTS", "15"))
RTC_AUTH_FAIL_LOCKOUT_SECONDS = int(os.environ.get("RTC_AUTH_FAIL_LOCKOUT_SECONDS", "300"))
RTC_MAX_CONNS_PER_UID = int(os.environ.get("RTC_MAX_CONNS_PER_UID", "12"))
RTC_AUTH_LIMITER_MAX_ENTRIES = 4096
_RTC_DEFAULT_TRUSTED_PROXIES = ("127.0.0.1", "::1")

# IP 鉴权失败记录: ip -> {"attempts": List[float], "locked_until": float, "last_seen": float}
AUTH_FAIL_RECORDS: Dict[str, dict] = {}


def _rtc_int_env(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return max(minimum, default)
    try:
        return max(minimum, int(raw))
    except ValueError:
        return max(minimum, default)


def _is_trusted_rtc_proxy(peer_host: str) -> bool:
    host = (peer_host or "").strip()
    if not host:
        return False
    trusted_items = list(_RTC_DEFAULT_TRUSTED_PROXIES)
    extra = os.environ.get("RTC_TRUSTED_PROXIES", "").strip()
    if extra:
        trusted_items.extend(part.strip() for part in extra.split(",") if part.strip())

    peer_ip = None
    try:
        peer_ip = ipaddress.ip_address(host)
    except ValueError:
        peer_ip = None

    for item in trusted_items:
        if host.lower() == item.lower():
            return True
        if peer_ip is not None and "/" in item:
            try:
                if peer_ip in ipaddress.ip_network(item, strict=False):
                    return True
            except ValueError:
                continue
        elif peer_ip is not None:
            try:
                if peer_ip == ipaddress.ip_address(item):
                    return True
            except ValueError:
                continue
    return False


def extract_client_ip(request: web.Request) -> str:
    """提取真实客户端 IP：仅当对端属于受信代理时采信 X-Forwarded-For / X-Real-IP"""
    peer = (request.remote or "").strip()
    if not peer:
        return "unknown"
    if _is_trusted_rtc_proxy(peer):
        xff = request.headers.get("X-Forwarded-For", "").strip()
        if xff:
            first_hop = xff.split(",")[0].strip()
            if first_hop:
                return first_hop
        x_real = request.headers.get("X-Real-IP", "").strip()
        if x_real:
            return x_real
    return peer


def reset_rtc_auth_limiter() -> None:
    """清空 RTC 鉴权失败限流器状态（供单元测试使用）"""
    AUTH_FAIL_RECORDS.clear()


def _prune_rtc_auth_records(now: float, window: int) -> None:
    cutoff = now - window
    expired = []
    for ip, rec in list(AUTH_FAIL_RECORDS.items()):
        rec["attempts"] = [ts for ts in rec["attempts"] if ts >= cutoff]
        if rec["locked_until"] <= now and not rec["attempts"]:
            expired.append(ip)
    for ip in expired:
        AUTH_FAIL_RECORDS.pop(ip, None)

    if len(AUTH_FAIL_RECORDS) >= RTC_AUTH_LIMITER_MAX_ENTRIES:
        overflow = len(AUTH_FAIL_RECORDS) - RTC_AUTH_LIMITER_MAX_ENTRIES + max(1, RTC_AUTH_LIMITER_MAX_ENTRIES // 8)
        oldest = sorted(AUTH_FAIL_RECORDS.items(), key=lambda kv: kv[1]["last_seen"])
        for ip, _ in oldest[:overflow]:
            AUTH_FAIL_RECORDS.pop(ip, None)


def check_rtc_auth_locked(client_ip: str, now: Optional[float] = None) -> int:
    ts = time.monotonic() if now is None else now
    rec = AUTH_FAIL_RECORDS.get(client_ip)
    if not rec:
        return 0
    if rec["locked_until"] > ts:
        return max(1, int(math.ceil(rec["locked_until"] - ts)))
    window = _rtc_int_env("RTC_AUTH_FAIL_WINDOW_SECONDS", RTC_AUTH_FAIL_WINDOW_SECONDS)
    rec["attempts"] = [t for t in rec["attempts"] if t >= ts - window]
    if not rec["attempts"]:
        AUTH_FAIL_RECORDS.pop(client_ip, None)
    return 0


def record_rtc_auth_failure(client_ip: str, now: Optional[float] = None) -> Tuple[bool, int]:
    ts = time.monotonic() if now is None else now
    window = _rtc_int_env("RTC_AUTH_FAIL_WINDOW_SECONDS", RTC_AUTH_FAIL_WINDOW_SECONDS)
    max_attempts = _rtc_int_env("RTC_AUTH_FAIL_MAX_ATTEMPTS", RTC_AUTH_FAIL_MAX_ATTEMPTS)
    lockout = _rtc_int_env("RTC_AUTH_FAIL_LOCKOUT_SECONDS", RTC_AUTH_FAIL_LOCKOUT_SECONDS)

    if client_ip not in AUTH_FAIL_RECORDS and len(AUTH_FAIL_RECORDS) >= RTC_AUTH_LIMITER_MAX_ENTRIES:
        _prune_rtc_auth_records(ts, window)

    rec = AUTH_FAIL_RECORDS.get(client_ip)
    if rec is None:
        rec = {"attempts": [], "locked_until": 0.0, "last_seen": ts}
        AUTH_FAIL_RECORDS[client_ip] = rec

    attempts = [t for t in rec["attempts"] if t >= ts - window]
    attempts.append(ts)
    rec["attempts"] = attempts
    rec["last_seen"] = ts
    if len(attempts) >= max_attempts:
        rec["locked_until"] = ts + lockout
        return True, lockout
    return False, 0


def clear_rtc_auth_failure(client_ip: str) -> None:
    AUTH_FAIL_RECORDS.pop(client_ip, None)


def _set_auth_cache(cache_key: Tuple[str, str], expires_at: float, user_name: str, now: float) -> None:
    if len(AUTH_CACHE) >= AUTH_CACHE_MAX_SIZE:
        expired = [k for k, v in list(AUTH_CACHE.items()) if v[0] <= now]
        for k in expired:
            AUTH_CACHE.pop(k, None)
        if len(AUTH_CACHE) >= AUTH_CACHE_MAX_SIZE:
            for k in list(AUTH_CACHE.keys())[: max(1, len(AUTH_CACHE) // 4)]:
                AUTH_CACHE.pop(k, None)
    AUTH_CACHE[cache_key] = (expires_at, user_name)

# 在线连接: uid -> { conn_id: {"ws": WebSocketResponse, "device": str, "name": str} }
CONNECTIONS: Dict[str, Dict[str, dict]] = {}

# 活跃 1v1 通话: call_id -> dict
CALLS: Dict[str, dict] = {}

# 活跃多人房间: room_id -> dict；以及 群频道 -> 活跃 room_id
ROOMS: Dict[str, dict] = {}
CHANNEL_ROOMS: Dict[str, str] = {}

# 最近推送的 WuKongIM 群通话系统摘要（便于测试断言与运行期审计）
RECENT_GROUP_MESSAGES: List[dict] = []


def cors_headers(request: web.Request) -> Dict[str, str]:
    origin = request.headers.get("Origin", "*")
    return {
        "Access-Control-Allow-Origin": origin if origin else "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, token, Authorization, X-RTC-UID",
        "Access-Control-Max-Age": "86400",
    }


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_livekit_token(
    room_id: str,
    uid: str,
    user_name: str = "",
    avatar: str = "",
    is_host: bool = False,
    ttl_seconds: int = 6 * 3600,
    api_key: Optional[str] = None,
    api_secret: Optional[str] = None,
) -> str:
    """使用 Python 标准库签发符合 LiveKit 规范的 HS256 JWT Access Token（零第三方依赖）"""
    key = (api_key or os.environ.get("LIVEKIT_API_KEY", "").strip() or LIVEKIT_API_KEY).strip()
    secret = (api_secret or os.environ.get("LIVEKIT_API_SECRET", "").strip() or LIVEKIT_API_SECRET).strip()
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    metadata_str = json.dumps(
        {
            "uid": uid,
            "name": user_name or uid,
            "avatar": avatar or "",
            "isHost": bool(is_host),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    payload = {
        "iss": key,
        "sub": uid,
        "name": user_name or uid,
        "metadata": metadata_str,
        "nbf": now - 10,
        "exp": now + max(60, int(ttl_seconds)),
        "jti": f"{room_id}:{uid}:{now}",
        "video": {
            "roomCreate": True,
            "roomJoin": True,
            "room": room_id,
            "canPublish": True,
            "canSubscribe": True,
            "canPublishData": True,
            "canUpdateOwnMetadata": True,
        },
    }
    seg_header = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    seg_payload = _b64url(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{seg_header}.{seg_payload}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{seg_header}.{seg_payload}.{_b64url(sig)}"


def resolve_livekit_ws_url(request: web.Request) -> str:
    configured = os.environ.get("LIVEKIT_WS_URL", "").strip() or LIVEKIT_WS_URL
    if configured:
        return configured.rstrip("/")
    proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "https").lower()
    ws_scheme = "wss" if proto == "https" else "ws"
    host = request.headers.get("X-Forwarded-Host") or request.host or f"{EXTERNAL_IP or '127.0.0.1'}"
    return f"{ws_scheme}://{host}/livekit"


def format_duration_mmss(seconds: float) -> str:
    sec = max(0, int(seconds))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def make_turn_credentials(uid: str) -> dict:
    """按 coturn use-auth-secret 规范生成有时效的 HMAC-SHA1 动态凭证"""
    host = TURN_HOST or EXTERNAL_IP or "127.0.0.1"
    ice_servers: List[dict] = [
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


def extract_auth_from_request(request: web.Request, body: Optional[dict] = None) -> Tuple[str, str]:
    token = (
        request.headers.get("token", "").strip()
        or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        or request.query.get("token", "").strip()
    )
    uid = (
        request.headers.get("X-RTC-UID", "").strip()
        or request.query.get("uid", "").strip()
        or (str(body.get("uid") or "").strip() if isinstance(body, dict) else "")
    )
    return uid, token


async def verify_token(session: aiohttp.ClientSession, token: str, uid: str = "") -> Tuple[bool, str]:
    """调用本地 TangSengDaoDao API 校验登录 Token 有效性"""
    if not token or len(token) < 8:
        return False, ""

    # 单元测试免外部容器信任模式（仅当显式设置 RTC_TEST_TRUST_TOKEN=1）
    if os.environ.get("RTC_TEST_TRUST_TOKEN", "").strip() == "1" and token.startswith("test-token-"):
        return True, f"员工_{uid}" if uid else "测试员工"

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
                _set_auth_cache(cache_key, now + AUTH_CACHE_TTL, name, now)
                return True, name
        else:
            url = f"{TSDD_INTERNAL_API}/v1/user/devices"
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                if resp.status != 200:
                    return False, ""
                _set_auth_cache(cache_key, now + AUTH_CACHE_TTL, "", now)
                return True, ""
    except Exception as exc:
        logger.warning("verify_token error for uid=%s: %s", uid, exc)
        return False, ""


async def authenticate_request(
    request: web.Request,
    token: str,
    uid: str = "",
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[bool, str, Optional[web.Response]]:
    """统一鉴权入口：内置按客户端 IP 失败限流，防止无效 Token 遍历放大压垮 TSDD_INTERNAL_API"""
    resp_headers = dict(headers) if headers else cors_headers(request)
    client_ip = extract_client_ip(request)
    retry_after = check_rtc_auth_locked(client_ip)
    if retry_after > 0:
        logger.warning("[SECURITY][RTC_AUTH_FAIL] ip=%s locked=1", client_ip)
        resp_headers["Retry-After"] = str(retry_after)
        return (
            False,
            "",
            web.json_response(
                {"msg": "鉴权失败次数过多，请稍后再试", "code": "rate_limited"},
                status=429,
                headers=resp_headers,
            ),
        )

    ok, verified_name = await verify_token(request.app["http_session"], token, uid=uid)
    if not ok:
        locked, lockout_sec = record_rtc_auth_failure(client_ip)
        logger.warning("[SECURITY][RTC_AUTH_FAIL] ip=%s locked=%d", client_ip, 1 if locked else 0)
        if locked:
            resp_headers["Retry-After"] = str(lockout_sec)
            return (
                False,
                "",
                web.json_response(
                    {"msg": "鉴权失败次数过多，请稍后再试", "code": "rate_limited"},
                    status=429,
                    headers=resp_headers,
                ),
            )
        return False, "", web.json_response({"msg": "unauthorized"}, status=401, headers=resp_headers)

    clear_rtc_auth_failure(client_ip)
    return True, verified_name, None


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


async def send_wukong_group_message(
    session: aiohttp.ClientSession,
    from_uid: str,
    channel_id: str,
    text: str,
    meta: Optional[dict] = None,
) -> None:
    """向 WuKongIM 群聊发送标准文本通话系统通知/结束摘要"""
    if not channel_id or not text:
        return
    record = {
        "from_uid": from_uid,
        "channel_id": channel_id,
        "channel_type": 2,
        "content": text,
        "meta": meta or {},
        "ts": int(time.time() * 1000),
    }
    RECENT_GROUP_MESSAGES.append(record)
    if len(RECENT_GROUP_MESSAGES) > 200:
        del RECENT_GROUP_MESSAGES[:-200]

    wk_api = os.environ.get("WUKONGIM_API_URL", WUKONGIM_API_URL).strip().rstrip("/")
    if not wk_api or wk_api.lower() == "disabled":
        return

    msg_obj: Dict[str, Any] = {"type": 1, "content": text}
    if meta:
        msg_obj["rtc_room"] = meta
    b64_payload = base64.b64encode(json.dumps(msg_obj, ensure_ascii=False).encode("utf-8")).decode("ascii")
    body = {
        "header": {"no_persist": 0, "red_dot": 1, "sync_once": 0},
        "from_uid": from_uid or "u_enpu_approval",
        "channel_id": channel_id,
        "channel_type": 2,
        "payload": b64_payload,
    }
    try:
        async with session.post(
            f"{wk_api}/message/send",
            json=body,
            timeout=aiohttp.ClientTimeout(total=3),
        ) as resp:
            if resp.status >= 400:
                logger.debug("WuKongIM group msg status=%s channel=%s", resp.status, channel_id)
    except Exception as exc:
        logger.debug("WuKongIM group msg skipped (offline/local): %s", exc)


# ==============================================================================
# 1v1 活跃呼叫管理（完整保持向后兼容）
# ==============================================================================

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


def find_user_active_room(uid: str) -> Optional[dict]:
    cleanup_stale_rooms()
    for room in ROOMS.values():
        if uid in room["participants"]:
            return room
    return None


def is_user_busy(uid: str, exclude_room_id: Optional[str] = None) -> bool:
    if find_user_active_call(uid) is not None:
        return True
    room = find_user_active_room(uid)
    if room is not None and room["room_id"] != exclude_room_id:
        return True
    return False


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


# ==============================================================================
# 多人群通话房间状态机（方案B：LiveKit SFU）
# ==============================================================================

def cleanup_stale_rooms() -> None:
    now = time.time()
    stale_ids = []
    for rid, room in list(ROOMS.items()):
        age = now - room.get("created_at", now)
        if age > 12 * 3600:
            stale_ids.append(rid)
        elif not room.get("participants") and age > 60:
            stale_ids.append(rid)
    for rid in stale_ids:
        room = ROOMS.pop(rid, None)
        if room:
            if CHANNEL_ROOMS.get(room["channel_id"]) == rid:
                CHANNEL_ROOMS.pop(room["channel_id"], None)
            for t in list(room.get("tasks", [])):
                if not t.done():
                    t.cancel()


def serialize_room(room: dict) -> dict:
    now = time.time()
    participants_list = [
        {
            "uid": p["uid"],
            "name": p["name"],
            "avatar": p.get("avatar", ""),
            "isHost": p["uid"] == room["host_uid"],
            "joinedAt": int(p["joined_at"] * 1000),
        }
        for p in room["participants"].values()
    ]
    ringing_list = [
        {
            "uid": inv["uid"],
            "name": inv.get("name") or inv["uid"],
            "state": inv["state"],
        }
        for inv in room["invited"].values()
        if inv.get("state") == "ringing" and inv["uid"] not in room["participants"]
    ]
    return {
        "roomId": room["room_id"],
        "channelId": room["channel_id"],
        "channelType": room["channel_type"],
        "groupName": room["group_name"],
        "callType": room["call_type"],
        "hostUid": room["host_uid"],
        "hostName": room["host_name"],
        "createdAt": int(room["created_at"] * 1000),
        "elapsedSec": max(0, int(now - room["created_at"])),
        "participantCount": len(participants_list),
        "maxParticipants": MAX_ROOM_PARTICIPANTS,
        "participants": participants_list,
        "ringingInvitees": ringing_list,
    }


async def broadcast_room_state(room: dict, extra_uids: Optional[List[str]] = None) -> None:
    snap = serialize_room(room)
    payload = {
        "type": "room.state",
        "roomId": room["room_id"],
        "channelId": room["channel_id"],
        "active": True,
        "room": snap,
    }
    recipients = set(room["participants"].keys()) | set(room["invited"].keys()) | set(room.get("observers", set()))
    if extra_uids:
        recipients.update(extra_uids)
    for target_uid in recipients:
        await broadcast_to_user(target_uid, payload)


async def close_room(
    app: web.Application,
    room_id: str,
    reason: str = "ended",
    actor_uid: str = "",
) -> Optional[dict]:
    room = ROOMS.pop(room_id, None)
    if not room:
        return None
    if CHANNEL_ROOMS.get(room["channel_id"]) == room_id:
        CHANNEL_ROOMS.pop(room["channel_id"], None)

    for task in list(room.get("tasks", [])):
        if not task.done():
            task.cancel()
    for task in list(room.get("disconnect_tasks", {}).values()):
        if not task.done():
            task.cancel()

    duration_sec = max(0, time.time() - room["created_at"])
    total_members = max(1, len(room["ever_joined"]))
    call_label = "群视频通话" if room["call_type"] == "video" else "群语音通话"

    # 取消仍在振铃的被叫
    cancel_payload = {
        "type": "room.cancel",
        "roomId": room_id,
        "channelId": room["channel_id"],
        "reason": reason,
    }
    for inv_uid, inv in list(room["invited"].items()):
        if inv.get("state") == "ringing" and inv_uid not in room["participants"]:
            await broadcast_to_user(inv_uid, cancel_payload)

    ended_payload = {
        "type": "room.ended",
        "roomId": room_id,
        "channelId": room["channel_id"],
        "reason": reason,
        "byUid": actor_uid,
        "durationSec": int(duration_sec),
        "participantTotal": total_members,
    }
    recipients = set(room["participants"].keys()) | set(room["invited"].keys()) | set(room.get("observers", set()))
    for target_uid in recipients:
        await broadcast_to_user(target_uid, ended_payload)

    # 向群聊写入通话结束归档记录
    summary_text = f"[{call_label}] 已结束 · 时长 {format_duration_mmss(duration_sec)} · {total_members}人参与"
    await send_wukong_group_message(
        app["http_session"],
        from_uid=room["host_uid"],
        channel_id=room["channel_id"],
        text=summary_text,
        meta={
            "event": "ended",
            "roomId": room_id,
            "callType": room["call_type"],
            "durationSec": int(duration_sec),
            "participantTotal": total_members,
        },
    )
    logger.info(
        "room closed room_id=%s channel=%s reason=%s duration=%ds total=%d",
        room_id,
        room["channel_id"],
        reason,
        int(duration_sec),
        total_members,
    )
    return room


async def handle_room_invite_timeout(room_id: str, invite_uids: List[str]) -> None:
    try:
        await asyncio.sleep(RING_TIMEOUT_SECONDS)
    except asyncio.CancelledError:
        return
    room = ROOMS.get(room_id)
    if not room:
        return
    changed = False
    for inv_uid in invite_uids:
        inv = room["invited"].get(inv_uid)
        if inv and inv.get("state") == "ringing" and inv_uid not in room["participants"]:
            inv["state"] = "timeout"
            changed = True
            await broadcast_to_user(
                inv_uid,
                {
                    "type": "room.timeout",
                    "roomId": room_id,
                    "channelId": room["channel_id"],
                },
            )
    if changed:
        await broadcast_room_state(room)


async def send_room_invites(
    room: dict,
    inviter_uid: str,
    inviter_name: str,
    inviter_avatar: str,
    invite_uids: List[str],
) -> Tuple[List[str], List[str]]:
    """向勾选的群成员推送 room.invite 振铃，跳过忙线与已在房成员"""
    sent_uids: List[str] = []
    skipped_busy: List[str] = []
    now = time.time()
    clean_uids = [str(u).strip() for u in invite_uids if str(u).strip()]
    unique_uids = list(dict.fromkeys(clean_uids))

    for target_uid in unique_uids:
        if target_uid == inviter_uid or target_uid in SYSTEM_BOT_UIDS:
            continue
        if target_uid in room["participants"]:
            continue
        if is_user_busy(target_uid, exclude_room_id=room["room_id"]):
            skipped_busy.append(target_uid)
            continue

        room["invited"][target_uid] = {
            "uid": target_uid,
            "name": target_uid,
            "invited_at": now,
            "state": "ringing",
        }
        room["observers"].add(target_uid)
        invite_payload = {
            "type": "room.invite",
            "roomId": room["room_id"],
            "channelId": room["channel_id"],
            "groupName": room["group_name"],
            "callType": room["call_type"],
            "from": inviter_uid,
            "fromName": inviter_name,
            "fromAvatar": inviter_avatar,
            "participantCount": len(room["participants"]),
            "participants": serialize_room(room)["participants"],
            "ts": int(now * 1000),
        }
        delivered = await broadcast_to_user(target_uid, invite_payload)
        if delivered > 0:
            sent_uids.append(target_uid)

    if sent_uids:
        task = asyncio.create_task(handle_room_invite_timeout(room["room_id"], sent_uids))
        room["tasks"].append(task)
    return sent_uids, skipped_busy


async def fetch_group_members_from_tsdd(
    app: web.Application,
    group_no: str,
    token: str,
) -> List[dict]:
    """从本地 TangSengDaoDao API 获取群成员列表（测试模式支持 mock_group_members 注入）"""
    mock_map = app.get("mock_group_members")
    if isinstance(mock_map, dict) and group_no in mock_map:
        raw_items = mock_map[group_no]
    else:
        raw_items = []
        session: aiohttp.ClientSession = app["http_session"]
        headers = {"token": token}
        candidate_urls = [
            f"{TSDD_INTERNAL_API}/v1/groups/{group_no}/members?limit=500&page=1",
            f"{TSDD_INTERNAL_API}/v1/groups/{group_no}/membersync?version=0&limit=500",
        ]
        for url in candidate_urls:
            try:
                async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                    if resp.status != 200:
                        continue
                    data = await resp.json(content_type=None)
                    if isinstance(data, list) and data:
                        raw_items = data
                        break
                    if isinstance(data, dict):
                        lst = data.get("list") or data.get("members") or data.get("data")
                        if isinstance(lst, list) and lst:
                            raw_items = lst
                            break
            except Exception as exc:
                logger.debug("fetch_group_members %s failed: %s", url, exc)

    active_room_id = CHANNEL_ROOMS.get(group_no)
    active_room = ROOMS.get(active_room_id) if active_room_id else None
    result: List[dict] = []
    seen = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        if int(item.get("is_deleted") or 0) == 1:
            continue
        m_uid = str(item.get("uid") or item.get("member_uid") or "").strip()
        if not m_uid or m_uid in seen or m_uid in SYSTEM_BOT_UIDS:
            continue
        seen.add(m_uid)
        m_name = str(item.get("remark") or item.get("name") or item.get("member_name") or m_uid).strip()
        result.append(
            {
                "uid": m_uid,
                "name": m_name,
                "role": int(item.get("role") or 0),
                "avatar": str(item.get("avatar") or ""),
                "online": bool(CONNECTIONS.get(m_uid)),
                "inRoom": bool(active_room and m_uid in active_room["participants"]),
            }
        )
    # 在线成员与管理员优先排序
    result.sort(key=lambda x: (0 if x["inRoom"] else 1, 0 if x["online"] else 1, -x["role"], x["name"]))
    return result


# ==============================================================================
# HTTP Handlers
# ==============================================================================

async def handle_health(request: web.Request) -> web.Response:
    cleanup_stale_calls()
    cleanup_stale_rooms()
    return web.json_response(
        {
            "status": "up",
            "online_users": len(CONNECTIONS),
            "online_conns": sum(len(v) for v in CONNECTIONS.values()),
            "active_calls": len(CALLS),
            "active_rooms": len(ROOMS),
            "turn_configured": bool(TURN_SECRET and TURN_HOST),
            "livekit_configured": bool(LIVEKIT_API_KEY and LIVEKIT_API_SECRET),
            "web_dist_ready": (WEB_DIST_DIR / "index.html").is_file(),
        },
        headers=cors_headers(request),
    )


async def handle_options(request: web.Request) -> web.Response:
    return web.Response(status=204, headers=cors_headers(request))


async def handle_iceservers(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    uid, token = extract_auth_from_request(request)
    ok, _, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp
    return web.json_response(make_turn_credentials(uid), headers=headers)


async def handle_group_members(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    group_no = request.match_info.get("group_no", "").strip()
    uid, token = extract_auth_from_request(request)
    ok, _, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp
    if not group_no:
        return web.json_response({"msg": "missing group_no"}, status=400, headers=headers)

    cleanup_stale_rooms()
    members = await fetch_group_members_from_tsdd(request.app, group_no, token)
    active_rid = CHANNEL_ROOMS.get(group_no, "")
    return web.json_response(
        {
            "groupNo": group_no,
            "activeRoomId": active_rid,
            "maxParticipants": MAX_ROOM_PARTICIPANTS,
            "members": members,
        },
        headers=headers,
    )


async def handle_rooms_active(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    uid, token = extract_auth_from_request(request)
    ok, _, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp

    cleanup_stale_rooms()
    channel_id = request.query.get("channel_id", "").strip()
    channel_ids_raw = request.query.get("channel_ids", "").strip()

    if channel_ids_raw:
        cids = [c.strip() for c in channel_ids_raw.split(",") if c.strip()]
        rooms_map = {}
        for cid in cids:
            rid = CHANNEL_ROOMS.get(cid)
            room = ROOMS.get(rid) if rid else None
            if room:
                rooms_map[cid] = serialize_room(room)
        return web.json_response({"rooms": rooms_map}, headers=headers)

    if not channel_id:
        return web.json_response({"hasActive": False, "room": None}, headers=headers)

    rid = CHANNEL_ROOMS.get(channel_id)
    room = ROOMS.get(rid) if rid else None
    if not room:
        return web.json_response({"hasActive": False, "room": None}, headers=headers)
    return web.json_response({"hasActive": True, "room": serialize_room(room)}, headers=headers)


async def handle_room_create(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}

    uid, token = extract_auth_from_request(request, body)
    if not uid:
        return web.json_response({"msg": "missing uid"}, status=400, headers=headers)
    ok, verified_name, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp

    channel_id = str(body.get("channelId") or body.get("channel_id") or "").strip()
    if not channel_id:
        return web.json_response({"msg": "missing channelId"}, status=400, headers=headers)

    cleanup_stale_rooms()
    cleanup_stale_calls()

    # 若主叫当前正处于 1v1 通话或其他群通话中，拒绝发起新通话
    existing_rid = CHANNEL_ROOMS.get(channel_id)
    existing_room = ROOMS.get(existing_rid) if existing_rid else None
    if is_user_busy(uid, exclude_room_id=existing_rid):
        return web.json_response({"msg": "当前正在其他通话中", "code": "self_busy"}, status=409, headers=headers)

    call_type = "video" if str(body.get("callType") or body.get("call_type") or "").lower() == "video" else "audio"
    caller_name = str(body.get("callerName") or body.get("userName") or verified_name or uid).strip()
    caller_avatar = str(body.get("callerAvatar") or body.get("avatar") or "").strip()
    group_name = str(body.get("groupName") or body.get("group_name") or f"群聊 {channel_id[:8]}").strip()
    invite_uids = body.get("inviteUids") or body.get("invite_uids") or []
    if not isinstance(invite_uids, list):
        invite_uids = []

    now = time.time()
    created_new = False
    if existing_room:
        room = existing_room
        if uid not in room["participants"] and len(room["participants"]) >= MAX_ROOM_PARTICIPANTS:
            return web.json_response(
                {"msg": f"通话人数已达上限（{MAX_ROOM_PARTICIPANTS}人）", "code": "room_full"},
                status=409,
                headers=headers,
            )
    else:
        room_id = f"grp_{channel_id[:16]}_{int(now * 1000)}_{uuid.uuid4().hex[:6]}"
        room = {
            "room_id": room_id,
            "channel_id": channel_id,
            "channel_type": 2,
            "group_name": group_name,
            "call_type": call_type,
            "host_uid": uid,
            "host_name": caller_name,
            "created_at": now,
            "participants": {},
            "ever_joined": {},
            "invited": {},
            "observers": set(),
            "tasks": [],
            "disconnect_tasks": {},
        }
        ROOMS[room_id] = room
        CHANNEL_ROOMS[channel_id] = room_id
        created_new = True

    room["participants"][uid] = {
        "uid": uid,
        "name": caller_name,
        "avatar": caller_avatar,
        "conn_id": None,
        "joined_at": now,
    }
    room["ever_joined"][uid] = caller_name
    room["observers"].add(uid)

    sent_uids, skipped_busy = await send_room_invites(room, uid, caller_name, caller_avatar, invite_uids)
    await broadcast_room_state(room)

    if created_new:
        call_label = "群视频通话" if room["call_type"] == "video" else "群语音通话"
        await send_wukong_group_message(
            request.app["http_session"],
            from_uid=uid,
            channel_id=channel_id,
            text=f"🔊 {caller_name} 发起了{call_label}，点击群顶横幅可随时加入",
            meta={
                "event": "started",
                "roomId": room["room_id"],
                "callType": room["call_type"],
                "hostUid": uid,
            },
        )
        logger.info(
            "room created room_id=%s channel=%s host=%s type=%s invited=%d",
            room["room_id"],
            channel_id,
            uid,
            room["call_type"],
            len(sent_uids),
        )

    lk_token = make_livekit_token(
        room_id=room["room_id"],
        uid=uid,
        user_name=caller_name,
        avatar=caller_avatar,
        is_host=(uid == room["host_uid"]),
    )
    return web.json_response(
        {
            "created": created_new,
            "room": serialize_room(room),
            "invitedUids": sent_uids,
            "busyUids": skipped_busy,
            "livekitUrl": resolve_livekit_ws_url(request),
            "livekitToken": lk_token,
            "iceServers": make_turn_credentials(uid)["iceServers"],
        },
        headers=headers,
    )


async def handle_room_join(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    room_id = request.match_info.get("room_id", "").strip()
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}

    uid, token = extract_auth_from_request(request, body)
    if not uid:
        return web.json_response({"msg": "missing uid"}, status=400, headers=headers)
    ok, verified_name, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp

    cleanup_stale_rooms()
    room = ROOMS.get(room_id)
    if not room:
        return web.json_response({"msg": "通话房间已结束", "code": "room_not_found"}, status=404, headers=headers)

    if is_user_busy(uid, exclude_room_id=room_id):
        return web.json_response({"msg": "当前正在其他通话中", "code": "self_busy"}, status=409, headers=headers)

    if uid not in room["participants"] and len(room["participants"]) >= MAX_ROOM_PARTICIPANTS:
        return web.json_response(
            {"msg": f"通话人数已达上限（{MAX_ROOM_PARTICIPANTS}人）", "code": "room_full"},
            status=409,
            headers=headers,
        )

    # 取消该用户的断线宽限任务（若为重连）
    grace_task = room["disconnect_tasks"].pop(uid, None)
    if grace_task and not grace_task.done():
        grace_task.cancel()

    user_name = str(body.get("userName") or body.get("name") or verified_name or uid).strip()
    avatar = str(body.get("avatar") or "").strip()
    conn_id = str(body.get("connId") or "").strip() or None
    now = time.time()

    room["participants"][uid] = {
        "uid": uid,
        "name": user_name,
        "avatar": avatar,
        "conn_id": conn_id,
        "joined_at": room["participants"].get(uid, {}).get("joined_at", now),
    }
    room["ever_joined"][uid] = user_name
    room["observers"].add(uid)
    if uid in room["invited"]:
        room["invited"][uid]["state"] = "joined"

    # 通知同账号其他已登录终端停止群来电振铃
    await broadcast_to_user(
        uid,
        {
            "type": "room.handled",
            "roomId": room_id,
            "channelId": room["channel_id"],
            "reason": "accepted_elsewhere",
        },
        exclude_conn_id=conn_id,
    )
    await broadcast_room_state(room)

    lk_token = make_livekit_token(
        room_id=room_id,
        uid=uid,
        user_name=user_name,
        avatar=avatar,
        is_host=(uid == room["host_uid"]),
    )
    logger.info("room join room_id=%s uid=%s participants=%d", room_id, uid, len(room["participants"]))
    return web.json_response(
        {
            "room": serialize_room(room),
            "livekitUrl": resolve_livekit_ws_url(request),
            "livekitToken": lk_token,
            "iceServers": make_turn_credentials(uid)["iceServers"],
        },
        headers=headers,
    )


async def handle_room_invite(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    room_id = request.match_info.get("room_id", "").strip()
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}

    uid, token = extract_auth_from_request(request, body)
    ok, verified_name, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp

    room = ROOMS.get(room_id)
    if not room:
        return web.json_response({"msg": "通话房间已结束"}, status=404, headers=headers)

    invite_uids = body.get("inviteUids") or body.get("invite_uids") or []
    if not isinstance(invite_uids, list) or not invite_uids:
        return web.json_response({"msg": "请选择需要邀请的群成员"}, status=400, headers=headers)

    inviter_name = str(body.get("inviterName") or verified_name or uid).strip()
    inviter_avatar = str(body.get("inviterAvatar") or "").strip()
    sent_uids, skipped_busy = await send_room_invites(room, uid, inviter_name, inviter_avatar, invite_uids)
    await broadcast_room_state(room)
    return web.json_response(
        {
            "ok": True,
            "invitedUids": sent_uids,
            "busyUids": skipped_busy,
            "room": serialize_room(room),
        },
        headers=headers,
    )


async def handle_room_reject(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    room_id = request.match_info.get("room_id", "").strip()
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}

    uid, token = extract_auth_from_request(request, body)
    ok, verified_name, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp

    conn_id = str(body.get("connId") or "").strip() or None
    reason = str(body.get("reason") or "rejected").strip()
    room = ROOMS.get(room_id)
    if room:
        if uid in room["invited"]:
            room["invited"][uid]["state"] = "rejected"
        # 通知同账号其他终端关闭来电振铃
        await broadcast_to_user(
            uid,
            {
                "type": "room.handled",
                "roomId": room_id,
                "channelId": room["channel_id"],
                "reason": "rejected_elsewhere",
            },
            exclude_conn_id=conn_id,
        )
        # 通知房内成员某人已拒接，但不结束多人房间
        reject_notice = {
            "type": "room.member_rejected",
            "roomId": room_id,
            "uid": uid,
            "name": verified_name or uid,
            "reason": reason,
        }
        for p_uid in list(room["participants"].keys()):
            await broadcast_to_user(p_uid, reject_notice)
        await broadcast_room_state(room)

    return web.json_response({"ok": True}, headers=headers)


async def handle_room_mute(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    room_id = request.match_info.get("room_id", "").strip()
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}

    uid, token = extract_auth_from_request(request, body)
    ok, verified_name, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp

    room = ROOMS.get(room_id)
    if not room:
        return web.json_response({"msg": "通话房间已结束"}, status=404, headers=headers)

    if uid != room["host_uid"]:
        return web.json_response({"msg": "仅发起人可执行全员静音或静音他人"}, status=403, headers=headers)

    target_uid = str(body.get("targetUid") or body.get("target_uid") or "*").strip()
    muted = bool(body.get("muted", True))
    by_name = room["participants"].get(uid, {}).get("name") or verified_name or uid

    payload = {
        "type": "room.mute",
        "roomId": room_id,
        "targetUid": target_uid,
        "muted": muted,
        "byUid": uid,
        "byName": by_name,
    }
    affected: List[str] = []
    if target_uid == "*":
        for p_uid in list(room["participants"].keys()):
            if p_uid == uid:
                continue
            await broadcast_to_user(p_uid, payload)
            affected.append(p_uid)
    else:
        await broadcast_to_user(target_uid, payload)
        affected.append(target_uid)

    return web.json_response({"ok": True, "affectedUids": affected}, headers=headers)


async def handle_room_leave(request: web.Request) -> web.Response:
    headers = cors_headers(request)
    room_id = request.match_info.get("room_id", "").strip()
    try:
        body = await request.json()
        if not isinstance(body, dict):
            body = {}
    except Exception:
        body = {}

    uid, token = extract_auth_from_request(request, body)
    ok, _, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp

    room = ROOMS.get(room_id)
    if not room:
        return web.json_response({"ok": True, "closed": True}, headers=headers)

    end_all = bool(body.get("endAll") or body.get("end_all"))
    if end_all and uid == room["host_uid"]:
        await close_room(request.app, room_id, reason="ended_by_host", actor_uid=uid)
        return web.json_response({"ok": True, "closed": True}, headers=headers)

    grace_task = room["disconnect_tasks"].pop(uid, None)
    if grace_task and not grace_task.done():
        grace_task.cancel()

    room["participants"].pop(uid, None)
    if not room["participants"]:
        await close_room(request.app, room_id, reason="empty", actor_uid=uid)
        return web.json_response({"ok": True, "closed": True}, headers=headers)

    await broadcast_room_state(room, extra_uids=[uid])
    return web.json_response({"ok": True, "closed": False, "room": serialize_room(room)}, headers=headers)


# ==============================================================================
# 跨端多人会议室静态前端托管（/rtc-web/）
# ==============================================================================

async def handle_rtc_web_static(request: web.Request) -> web.StreamResponse:
    rel = (request.match_info.get("path") or "").lstrip("/")
    if not rel or rel.endswith("/"):
        rel = "index.html"

    target = (WEB_DIST_DIR / rel).resolve()
    if not str(target).startswith(str(WEB_DIST_DIR)):
        return web.Response(status=403, text="Forbidden")

    if not target.is_file():
        # SPA 路由回退到 index.html
        fallback = WEB_DIST_DIR / "index.html"
        if not fallback.is_file():
            return web.Response(
                status=503,
                text="EnpuIM Multi-Party RTC Web Dist not built yet.",
                content_type="text/plain",
            )
        target = fallback

    ctype, _ = mimetypes.guess_type(str(target))
    resp = web.FileResponse(path=target)
    if ctype:
        resp.content_type = ctype
    if target.name == "index.html":
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    elif "assets" in target.parts and target.suffix.lower() != ".html":
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        resp.headers["Cache-Control"] = "public, max-age=604800"
    resp.headers["Permissions-Policy"] = "camera=*, microphone=*, display-capture=*, fullscreen=*"
    return resp


# ==============================================================================
# WebSocket 信令处理（兼容 1v1 + 多人房间绑定）
# ==============================================================================

async def handle_signal_message(
    app: web.Application,
    uid: str,
    conn_id: str,
    user_name: str,
    ws: web.WebSocketResponse,
    msg: dict,
) -> None:
    mtype = str(msg.get("type") or "")
    if mtype == "ping":
        await send_ws_json(ws, {"type": "pong", "ts": int(time.time() * 1000)})
        return

    # 多人房间 WebSocket 连接绑定与查询
    if mtype == "room.bind":
        room_id = str(msg.get("roomId") or "").strip()
        room = ROOMS.get(room_id)
        if room and uid in room["participants"]:
            room["participants"][uid]["conn_id"] = conn_id
            grace_task = room["disconnect_tasks"].pop(uid, None)
            if grace_task and not grace_task.done():
                grace_task.cancel()
            await send_ws_json(
                ws,
                {
                    "type": "room.state",
                    "roomId": room_id,
                    "channelId": room["channel_id"],
                    "active": True,
                    "room": serialize_room(room),
                },
            )
        return

    if mtype == "room.subscribe_channel":
        channel_id = str(msg.get("channelId") or "").strip()
        rid = CHANNEL_ROOMS.get(channel_id)
        room = ROOMS.get(rid) if rid else None
        if room:
            room["observers"].add(uid)
            await send_ws_json(
                ws,
                {
                    "type": "room.state",
                    "roomId": room["room_id"],
                    "channelId": channel_id,
                    "active": True,
                    "room": serialize_room(room),
                },
            )
        else:
            await send_ws_json(
                ws,
                {
                    "type": "room.state",
                    "roomId": "",
                    "channelId": channel_id,
                    "active": False,
                    "room": None,
                },
            )
        return

    call_id = str(msg.get("callId") or "")
    target = str(msg.get("to") or "")

    if mtype == "call.invite":
        if not call_id:
            call_id = uuid.uuid4().hex
        if not target or target == uid:
            await send_ws_json(ws, {"type": "call.error", "callId": call_id, "reason": "invalid_target"})
            return

        # 若主叫正在群语音/视频会议中，返回忙线
        if find_user_active_room(uid) is not None:
            await send_ws_json(ws, {"type": "call.busy", "callId": call_id, "from": uid, "reason": "self_busy"})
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

        # 检查被叫是否正忙（含 1v1 与多人会议互斥）
        if is_user_busy(target):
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


async def _schedule_room_participant_cleanup(app: web.Application, room_id: str, uid: str, old_conn_id: str) -> None:
    try:
        await asyncio.sleep(DISCONNECT_GRACE_SECONDS)
    except asyncio.CancelledError:
        return
    room = ROOMS.get(room_id)
    if not room:
        return
    part = room["participants"].get(uid)
    if not part or part.get("conn_id") != old_conn_id:
        return
    room["participants"].pop(uid, None)
    room["disconnect_tasks"].pop(uid, None)
    if not room["participants"]:
        await close_room(app, room_id, reason="participants_disconnected", actor_uid=uid)
    else:
        await broadcast_room_state(room, extra_uids=[uid])


async def handle_ws(request: web.Request) -> web.StreamResponse:
    headers = cors_headers(request)
    uid = request.query.get("uid", "").strip()
    token = request.query.get("token", "").strip() or request.headers.get("token", "").strip()
    device = request.query.get("device", "unknown").strip()[:32]

    client_ip = extract_client_ip(request)
    retry_after = check_rtc_auth_locked(client_ip)
    if retry_after > 0:
        logger.warning("[SECURITY][RTC_AUTH_FAIL] ip=%s locked=1", client_ip)
        headers["Retry-After"] = str(retry_after)
        return web.json_response({"msg": "鉴权失败次数过多，请稍后再试", "code": "rate_limited"}, status=429, headers=headers)

    if not uid or not token:
        locked, lockout_sec = record_rtc_auth_failure(client_ip)
        logger.warning("[SECURITY][RTC_AUTH_FAIL] ip=%s locked=%d", client_ip, 1 if locked else 0)
        if locked:
            headers["Retry-After"] = str(lockout_sec)
            return web.json_response(
                {"msg": "鉴权失败次数过多，请稍后再试", "code": "rate_limited"},
                status=429,
                headers=headers,
            )
        return web.json_response({"msg": "missing uid or token"}, status=401, headers=headers)

    ok, user_name, err_resp = await authenticate_request(request, token, uid=uid, headers=headers)
    if not ok and err_resp is not None:
        return err_resp

    max_conns = _rtc_int_env("RTC_MAX_CONNS_PER_UID", RTC_MAX_CONNS_PER_UID, minimum=1)
    if len(CONNECTIONS.get(uid, {})) >= max_conns:
        logger.warning("ws connection limit reached uid=%s current=%d max=%d", uid, len(CONNECTIONS.get(uid, {})), max_conns)
        return web.json_response(
            {"msg": "该账号并发信令连接数已达上限", "code": "too_many_connections"},
            status=429,
            headers=headers,
        )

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
                        await handle_signal_message(request.app, uid, conn_id, user_name, ws, data)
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

        # 断线自动挂断已绑定的 1v1 通话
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

        # 多人房间绑定连接断线宽限回收
        for rid, room in list(ROOMS.items()):
            part = room["participants"].get(uid)
            if part and part.get("conn_id") == conn_id:
                prev = room["disconnect_tasks"].pop(uid, None)
                if prev and not prev.done():
                    prev.cancel()
                room["disconnect_tasks"][uid] = asyncio.create_task(
                    _schedule_room_participant_cleanup(request.app, rid, uid, conn_id)
                )

        logger.info("ws disconnected uid=%s device=%s conn=%s", uid, device, conn_id[:8])

    return ws


async def on_startup(app: web.Application) -> None:
    app["http_session"] = aiohttp.ClientSession()
    logger.info(
        "enpu-rtc started on %s:%d (turn=%s:%d livekit_key=%s web_dist=%s)",
        LISTEN_HOST,
        LISTEN_PORT,
        TURN_HOST,
        TURN_PORT,
        LIVEKIT_API_KEY,
        WEB_DIST_DIR,
    )


async def on_cleanup(app: web.Application) -> None:
    for cid in list(CALLS.keys()):
        remove_call(cid)
    for rid in list(ROOMS.keys()):
        room = ROOMS.pop(rid, None)
        if room:
            for t in list(room.get("tasks", [])):
                if not t.done():
                    t.cancel()
            for t in list(room.get("disconnect_tasks", {}).values()):
                if not t.done():
                    t.cancel()
    CHANNEL_ROOMS.clear()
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

        # 多人房间与群成员 API
        app.router.add_get(f"{prefix}/groups/{{group_no}}/members", handle_group_members)
        app.router.add_route("OPTIONS", f"{prefix}/groups/{{group_no}}/members", handle_options)

        app.router.add_get(f"{prefix}/rooms/active", handle_rooms_active)
        app.router.add_route("OPTIONS", f"{prefix}/rooms/active", handle_options)

        app.router.add_post(f"{prefix}/rooms", handle_room_create)
        app.router.add_route("OPTIONS", f"{prefix}/rooms", handle_options)

        app.router.add_post(f"{prefix}/rooms/{{room_id}}/join", handle_room_join)
        app.router.add_route("OPTIONS", f"{prefix}/rooms/{{room_id}}/join", handle_options)

        app.router.add_post(f"{prefix}/rooms/{{room_id}}/invite", handle_room_invite)
        app.router.add_route("OPTIONS", f"{prefix}/rooms/{{room_id}}/invite", handle_options)

        app.router.add_post(f"{prefix}/rooms/{{room_id}}/reject", handle_room_reject)
        app.router.add_route("OPTIONS", f"{prefix}/rooms/{{room_id}}/reject", handle_options)

        app.router.add_post(f"{prefix}/rooms/{{room_id}}/mute", handle_room_mute)
        app.router.add_route("OPTIONS", f"{prefix}/rooms/{{room_id}}/mute", handle_options)

        app.router.add_post(f"{prefix}/rooms/{{room_id}}/leave", handle_room_leave)
        app.router.add_route("OPTIONS", f"{prefix}/rooms/{{room_id}}/leave", handle_options)

        # 静态会议室前端别名
        app.router.add_get(f"{prefix}/web", handle_rtc_web_static)
        app.router.add_get(f"{prefix}/web/{{path:.*}}", handle_rtc_web_static)

    # 主挂载路径 /rtc-web/
    app.router.add_get("/rtc-web", handle_rtc_web_static)
    app.router.add_get("/rtc-web/{path:.*}", handle_rtc_web_static)
    return app


if __name__ == "__main__":
    web.run_app(create_app(), host=LISTEN_HOST, port=LISTEN_PORT, access_log=None)
