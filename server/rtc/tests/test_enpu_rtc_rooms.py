"""
恩普内部通信（EnpuIM v1.5.0）多人语音/视频房间信令、LiveKit JWT 与 1v1 回归全链路单元测试
"""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import sys
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

RTC_DIR = Path(__file__).resolve().parents[1]
if str(RTC_DIR) not in sys.path:
    sys.path.insert(0, str(RTC_DIR))

os.environ["RTC_TEST_TRUST_TOKEN"] = "1"
os.environ["WUKONGIM_API_URL"] = "disabled"
os.environ["LIVEKIT_API_KEY"] = "ALKTestUnitKey"
os.environ["LIVEKIT_API_SECRET"] = "test_unit_livekit_secret_32chars_ok"

import enpu_rtc_server as rtc  # noqa: E402


def _reset_rtc_state() -> None:
    rtc.AUTH_CACHE.clear()
    rtc.CONNECTIONS.clear()
    rtc.CALLS.clear()
    rtc.ROOMS.clear()
    rtc.CHANNEL_ROOMS.clear()
    rtc.RECENT_GROUP_MESSAGES.clear()


def _decode_jwt_part(seg: str) -> dict:
    pad = "=" * (-len(seg) % 4)
    return json.loads(base64.urlsafe_b64decode(seg + pad).decode("utf-8"))


async def _recv_until_type(ws, expected_type: str, timeout: float = 3.0) -> dict:
    deadline = asyncio.get_event_loop().time() + timeout
    while True:
        rem = max(0.05, deadline - asyncio.get_event_loop().time())
        msg = await ws.receive_json(timeout=rem)
        if msg.get("type") == expected_type:
            return msg


def test_livekit_hs256_jwt_generation_and_signature():
    token = rtc.make_livekit_token(
        room_id="grp_g100_12345",
        uid="u_alice",
        user_name="张经理",
        is_host=True,
        api_key="ALKTestUnitKey",
        api_secret="test_unit_livekit_secret_32chars_ok",
    )
    parts = token.split(".")
    assert len(parts) == 3

    header = _decode_jwt_part(parts[0])
    payload = _decode_jwt_part(parts[1])
    assert header == {"alg": "HS256", "typ": "JWT"}
    assert payload["iss"] == "ALKTestUnitKey"
    assert payload["sub"] == "u_alice"
    assert payload["name"] == "张经理"
    assert payload["video"]["room"] == "grp_g100_12345"
    assert payload["video"]["roomJoin"] is True
    assert payload["video"]["canPublish"] is True
    assert payload["video"]["canSubscribe"] is True
    meta = json.loads(payload["metadata"])
    assert meta["isHost"] is True

    # 严格验签 HS256
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected_sig = base64.urlsafe_b64encode(
        hmac.new(b"test_unit_livekit_secret_32chars_ok", signing_input, hashlib.sha256).digest()
    ).rstrip(b"=").decode("ascii")
    assert hmac.compare_digest(parts[2], expected_sig)


def test_group_room_full_lifecycle_and_multidevice_stop_ringing():
    async def scenario():
        _reset_rtc_state()
        app = rtc.create_app()
        app["mock_group_members"] = {
            "g_dev_001": [
                {"uid": "u_host", "name": "王总监", "role": 1, "is_deleted": 0},
                {"uid": "u_bob", "name": "李工", "role": 0, "is_deleted": 0},
                {"uid": "u_carol", "name": "陈产品", "role": 0, "is_deleted": 0},
                {"uid": "u_enpu_approval", "name": "审批通知", "role": 0, "is_deleted": 0},
            ]
        }
        async with TestClient(TestServer(app)) as client:
            # 1. 连接主叫、被叫（双端设备：手机+PC）和第三位群成员的 WS
            ws_host = await client.ws_connect("/v1/rtc/ws?uid=u_host&token=test-token-host&device=desktop")
            ws_bob_phone = await client.ws_connect("/v1/rtc/ws?uid=u_bob&token=test-token-bob&device=android")
            ws_bob_pc = await client.ws_connect("/v1/rtc/ws?uid=u_bob&token=test-token-bob&device=desktop")
            ws_carol = await client.ws_connect("/v1/rtc/ws?uid=u_carol&token=test-token-carol&device=ios")

            hello_bob_phone = await ws_bob_phone.receive_json()
            await ws_host.receive_json()
            await ws_bob_pc.receive_json()
            await ws_carol.receive_json()

            # 2. 拉取群成员并验证在线状态及系统号过滤
            resp_m = await client.get(
                "/v1/rtc/groups/g_dev_001/members?uid=u_host",
                headers={"token": "test-token-host"},
            )
            assert resp_m.status == 200
            data_m = await resp_m.json()
            member_uids = [m["uid"] for m in data_m["members"]]
            assert "u_bob" in member_uids
            assert "u_enpu_approval" not in member_uids
            assert all(m["online"] is True for m in data_m["members"])

            # 3. 发起群视频通话，邀请 u_bob
            resp_create = await client.post(
                "/v1/rtc/rooms",
                headers={"token": "test-token-host"},
                json={
                    "uid": "u_host",
                    "channelId": "g_dev_001",
                    "groupName": "研发技术群",
                    "callType": "video",
                    "callerName": "王总监",
                    "inviteUids": ["u_bob"],
                },
            )
            assert resp_create.status == 200
            created = await resp_create.json()
            assert created["created"] is True
            room_id = created["room"]["roomId"]
            assert created["livekitToken"]
            assert created["livekitUrl"].endswith("/livekit")
            assert len(rtc.RECENT_GROUP_MESSAGES) == 1
            assert "发起了群视频通话" in rtc.RECENT_GROUP_MESSAGES[-1]["content"]

            # 验证 u_bob 两端同时收到 room.invite 振铃
            inv_phone = await _recv_until_type(ws_bob_phone, "room.invite")
            inv_pc = await _recv_until_type(ws_bob_pc, "room.invite")
            assert inv_phone["roomId"] == room_id
            assert inv_pc["groupName"] == "研发技术群"

            # 4. 同群再次调用 POST /rooms 应幂等合并为同一活跃房间
            resp_idempotent = await client.post(
                "/v1/rtc/rooms",
                headers={"token": "test-token-carol"},
                json={
                    "uid": "u_carol",
                    "channelId": "g_dev_001",
                    "groupName": "研发技术群",
                    "callType": "video",
                    "callerName": "陈产品",
                },
            )
            assert resp_idempotent.status == 200
            idem_data = await resp_idempotent.json()
            assert idem_data["created"] is False
            assert idem_data["room"]["roomId"] == room_id
            assert idem_data["room"]["participantCount"] == 2

            # 5. u_bob 手机端接听加入，PC 端应立刻收到 room.handled (accepted_elsewhere) 自动止铃
            resp_join = await client.post(
                f"/v1/rtc/rooms/{room_id}/join",
                headers={"token": "test-token-bob"},
                json={
                    "uid": "u_bob",
                    "userName": "李工",
                    "connId": hello_bob_phone["connId"],
                },
            )
            assert resp_join.status == 200
            join_data = await resp_join.json()
            assert join_data["room"]["participantCount"] == 3
            handled_pc = await _recv_until_type(ws_bob_pc, "room.handled")
            assert handled_pc["reason"] == "accepted_elsewhere"

            # 6. 查询群聊顶部活跃状态横幅接口
            resp_active = await client.get(
                "/v1/rtc/rooms/active?channel_id=g_dev_001&uid=u_carol",
                headers={"token": "test-token-carol"},
            )
            assert resp_active.status == 200
            active_data = await resp_active.json()
            assert active_data["hasActive"] is True
            assert active_data["room"]["participantCount"] == 3

            # 7. 非主持人静音应返回 403；主持人全员静音下发 room.mute
            resp_mute_denied = await client.post(
                f"/v1/rtc/rooms/{room_id}/mute",
                headers={"token": "test-token-bob"},
                json={"uid": "u_bob", "targetUid": "*"},
            )
            assert resp_mute_denied.status == 403

            resp_mute_ok = await client.post(
                f"/v1/rtc/rooms/{room_id}/mute",
                headers={"token": "test-token-host"},
                json={"uid": "u_host", "targetUid": "*"},
            )
            assert resp_mute_ok.status == 200
            mute_bob = await _recv_until_type(ws_bob_phone, "room.mute")
            mute_carol = await _recv_until_type(ws_carol, "room.mute")
            assert mute_bob["targetUid"] == "*"
            assert mute_carol["byUid"] == "u_host"

            # 8. 群通话期间有人向房内成员发起 1v1 单聊呼叫 -> 互斥返回 call.busy
            ws_outsider = await client.ws_connect("/v1/rtc/ws?uid=u_out&token=test-token-out&device=web")
            await ws_outsider.receive_json()
            await ws_outsider.send_json({"type": "call.invite", "callId": "c_busy_1", "to": "u_bob", "callType": "audio"})
            busy_msg = await _recv_until_type(ws_outsider, "call.busy")
            assert busy_msg["callId"] == "c_busy_1"

            # 9. 主持人点击结束全员通话 -> 房间销毁、广播 room.ended、归档 WuKongIM 群结束摘要
            resp_end = await client.post(
                f"/v1/rtc/rooms/{room_id}/leave",
                headers={"token": "test-token-host"},
                json={"uid": "u_host", "endAll": True},
            )
            assert resp_end.status == 200
            end_data = await resp_end.json()
            assert end_data["closed"] is True
            ended_bob = await _recv_until_type(ws_bob_phone, "room.ended")
            assert ended_bob["roomId"] == room_id
            assert ended_bob["participantTotal"] == 3
            assert any("已结束" in m["content"] and "3人参与" in m["content"] for m in rtc.RECENT_GROUP_MESSAGES)

            # 活跃横幅已清空
            resp_active_after = await client.get(
                "/v1/rtc/rooms/active?channel_id=g_dev_001&uid=u_host",
                headers={"token": "test-token-host"},
            )
            assert (await resp_active_after.json())["hasActive"] is False

            for sock in (ws_host, ws_bob_phone, ws_bob_pc, ws_carol, ws_outsider):
                await sock.close()

    asyncio.run(scenario())


def test_1v1_regression_and_rtc_web_static_serving():
    async def scenario():
        _reset_rtc_state()
        app = rtc.create_app()
        async with TestClient(TestServer(app)) as client:
            # 1. 验证 /rtc-web/ 静态前端可正常访问（HTTP 200）
            resp_web = await client.get("/rtc-web/")
            assert resp_web.status == 200
            html = await resp_web.text()
            assert "IM · 多人音视频会议" in html

            # 2. 验证 /v1/rtc/health 字段完整
            resp_h = await client.get("/v1/rtc/health")
            assert resp_h.status == 200
            h_data = await resp_h.json()
            assert h_data["status"] == "up"
            assert h_data["livekit_configured"] is True
            assert h_data["web_dist_ready"] is True

            # 3. 1v1 呼叫回归测试
            ws_a = await client.ws_connect("/v1/rtc/ws?uid=u_a&token=test-token-a&device=web")
            ws_b = await client.ws_connect("/v1/rtc/ws?uid=u_b&token=test-token-b&device=android")
            await ws_a.receive_json()
            await ws_b.receive_json()

            await ws_a.send_json({"type": "call.invite", "callId": "c_reg_1", "to": "u_b", "callType": "audio"})
            ring = await _recv_until_type(ws_a, "call.ringing")
            inv = await _recv_until_type(ws_b, "call.invite")
            assert ring["callId"] == "c_reg_1"
            assert inv["from"] == "u_a"

            await ws_b.send_json({"type": "call.accept", "callId": "c_reg_1"})
            acc = await _recv_until_type(ws_a, "call.accept")
            assert acc["from"] == "u_b"

            await ws_a.send_json({"type": "call.hangup", "callId": "c_reg_1"})
            hang = await _recv_until_type(ws_b, "call.hangup")
            assert hang["callId"] == "c_reg_1"

            await ws_a.close()
            await ws_b.close()

    asyncio.run(scenario())
