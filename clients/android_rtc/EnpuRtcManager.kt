package com.test.demo2

import android.app.Activity
import android.app.AlertDialog
import android.app.Application
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.util.Log
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.app.NotificationCompat
import com.chat.base.config.WKApiConfig
import com.chat.base.config.WKConfig
import com.chat.base.config.WKConstants
import com.chat.base.endpoint.EndpointCategory
import com.chat.base.endpoint.EndpointManager
import com.chat.base.endpoint.entity.ChatFunctionMenu
import com.chat.base.msg.IConversationContext
import com.chat.base.utils.ActManagerUtils
import com.chat.base.utils.WKToastUtils
import com.chat.uikit.WKUIKitApplication
import com.test.ts.R
import com.xinbida.wukongim.WKIM
import com.xinbida.wukongim.entity.WKChannel
import com.xinbida.wukongim.entity.WKChannelType
import com.xinbida.wukongim.msgmodel.WKTextContent
import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import org.webrtc.IceCandidate
import org.webrtc.PeerConnection
import org.webrtc.SessionDescription
import java.io.IOException
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

/**
 * 恩普内部通信（方案B · 雾光淡蓝）Android 原生 1v1 WebRTC 信令与呼叫管理器
 * - 负责 OkHttp WebSocket 长连接保活、25 秒 JSON 心跳与指数退避重连
 * - 动态拉取 /v1/rtc/iceservers 临时 TURN/STUN 凭证
 * - 注册单聊「语音通话」「视频通话」功能面板入口及 rtc_is_calling 端点
 * - 管理来电通知、多端已处理静默取消、主叫通话摘要发送
 */
object EnpuRtcManager {

    private const val TAG = "EnpuRtcManager"
    private const val INCOMING_NOTIFY_ID = 9201
    private const val INCOMING_GROUP_NOTIFY_ID = 9202
    private const val GROUP_BANNER_TAG = "enpu_group_rtc_banner"
    private const val PING_INTERVAL_MS = 25_000L
    private const val WATCH_INTERVAL_MS = 8_000L
    private const val RECONNECT_MIN_MS = 2_000L
    private const val RECONNECT_MAX_MS = 15_000L
    private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

    data class GroupRoomSnapshot(
        val roomId: String,
        val channelId: String,
        val groupName: String,
        val callType: String,
        val participantCount: Int
    )

    data class GroupMemberOption(
        val uid: String,
        val name: String,
        val online: Boolean,
        val inRoom: Boolean
    )

    enum class CallState {
        IDLE,
        CALLING,
        INCOMING,
        CONNECTING,
        CONNECTED
    }

    data class ActiveCall(
        val callId: String,
        val peerUid: String,
        val peerName: String,
        val callType: String, // "audio" | "video"
        val isCaller: Boolean,
        @Volatile var state: CallState,
        @Volatile var elapsedSec: Int = 0
    )

    interface CallEventListener {
        fun onCallRinging()
        fun onCallAccepted()
        fun onRemoteOffer(sdp: SessionDescription)
        fun onRemoteAnswer(sdp: SessionDescription)
        fun onRemoteIceCandidate(candidate: IceCandidate)
        fun onCallEnded(reason: String, toastMessage: String?)
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private val lock = Any()

    private var appContext: Application? = null
    @Volatile
    private var initialized = false

    private val httpClient: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(0, TimeUnit.SECONDS)
            .writeTimeout(15, TimeUnit.SECONDS)
            .retryOnConnectionFailure(true)
            .build()
    }

    private var ws: WebSocket? = null
    private var wsUid: String = ""
    private var wsToken: String = ""
    @Volatile
    private var wsOpen = false
    @Volatile
    private var wsConnecting = false
    private var reconnectDelayMs = RECONNECT_MIN_MS

    @Volatile
    private var activeCall: ActiveCall? = null
    @Volatile
    private var activeGroupRoomId: String = ""
    @Volatile
    private var activeGroupChannelId: String = ""
    private val activeRoomsByChannel = ConcurrentHashMap<String, GroupRoomSnapshot>()
    @Volatile
    private var callListener: CallEventListener? = null
    private var summarySentForCallId: String = ""

    // 若信令在 EnpuCallActivity 完成绑定前到达，先缓存待绑定后立即重放
    private var pendingAcceptForCallId: String? = null
    private var pendingOfferForCallId: Pair<String, SessionDescription>? = null
    private var pendingAnswerForCallId: Pair<String, SessionDescription>? = null
    private val pendingCandidates = mutableListOf<Pair<String, IceCandidate>>()

    private val pingRunnable = object : Runnable {
        override fun run() {
            if (wsOpen) {
                sendJson(JSONObject().put("type", "ping"))
                mainHandler.postDelayed(this, PING_INTERVAL_MS)
            }
        }
    }

    private val reconnectRunnable = Runnable {
        ensureConnected()
    }

    private val watchRunnable = object : Runnable {
        override fun run() {
            try {
                ensureConnected()
                syncCurrentGroupChatBanner()
            } catch (_: Throwable) {
            }
            mainHandler.postDelayed(this, WATCH_INTERVAL_MS)
        }
    }

    fun init(application: Application) {
        if (initialized) {
            ensureConnected()
            return
        }
        synchronized(lock) {
            if (initialized) return
            appContext = application
            initialized = true
        }
        registerEndpoints()
        ensureConnected()
        mainHandler.removeCallbacks(watchRunnable)
        mainHandler.postDelayed(watchRunnable, WATCH_INTERVAL_MS)
        Log.i(TAG, "EnpuRtcManager 初始化完成")
    }

    private fun registerEndpoints() {
        val em = EndpointManager.getInstance()

        // 注册单聊「语音通话」与群聊「群语音」入口（sort 98）
        em.setMethod(
            EndpointCategory.chatFunction + "_enpuVoiceCall",
            EndpointCategory.chatFunction,
            98
        ) { obj ->
            val ctx = obj as? IConversationContext ?: return@setMethod null
            val channel = ctx.chatChannelInfo ?: return@setMethod null
            if (channel.channelType != WKChannelType.PERSONAL && channel.channelType != WKChannelType.GROUP) {
                return@setMethod null
            }
            val title = if (channel.channelType == WKChannelType.GROUP) "群语音" else "语音通话"
            ChatFunctionMenu(
                "enpuVoiceCall",
                R.drawable.ic_enpu_voice_call,
                title,
                ChatFunctionMenu.IChatFunctionCLick { conversationContext ->
                    startOutgoingCall(conversationContext, "audio")
                }
            )
        }

        // 注册单聊「视频通话」与群聊「群视频」入口（sort 97）
        em.setMethod(
            EndpointCategory.chatFunction + "_enpuVideoCall",
            EndpointCategory.chatFunction,
            97
        ) { obj ->
            val ctx = obj as? IConversationContext ?: return@setMethod null
            val channel = ctx.chatChannelInfo ?: return@setMethod null
            if (channel.channelType != WKChannelType.PERSONAL && channel.channelType != WKChannelType.GROUP) {
                return@setMethod null
            }
            val title = if (channel.channelType == WKChannelType.GROUP) "群视频" else "视频通话"
            ChatFunctionMenu(
                "enpuVideoCall",
                R.drawable.ic_enpu_video_call,
                title,
                ChatFunctionMenu.IChatFunctionCLick { conversationContext ->
                    startOutgoingCall(conversationContext, "video")
                }
            )
        }

        // 注册通话中状态查询端点（供 TSApplication 与系统模块检查）
        em.setMethod("rtc_is_calling") {
            isInCall()
        }
    }

    fun isInCall(): Boolean = activeCall != null || activeGroupRoomId.isNotEmpty()

    fun markEnteredGroupRoom(roomId: String, channelId: String) {
        activeGroupRoomId = roomId
        activeGroupChannelId = channelId
        removeGroupBannerFromCurrentActivity()
    }

    fun markLeftGroupRoom(roomId: String) {
        if (activeGroupRoomId == roomId) {
            activeGroupRoomId = ""
            activeGroupChannelId = ""
        }
        mainHandler.postDelayed({ syncCurrentGroupChatBanner() }, 400L)
    }

    fun getDisplayNameForBridge(): String = getMyDisplayName()

    fun getActiveCall(callId: String? = null): ActiveCall? {
        val current = activeCall ?: return null
        if (callId != null && current.callId != callId) return null
        return current
    }

    /**
     * 动态从 WKApiConfig.baseUrl 推导服务端 Origin（去除末尾 /v1/ 或 /）
     */
    fun getApiOrigin(): String {
        var raw = WKApiConfig.baseUrl?.trim().orEmpty()
        if (raw.isEmpty()) return ""
        while (raw.endsWith("/")) {
            raw = raw.dropLast(1)
        }
        if (raw.endsWith("/v1", ignoreCase = true)) {
            raw = raw.dropLast(3)
        }
        while (raw.endsWith("/")) {
            raw = raw.dropLast(1)
        }
        return raw
    }

    private fun buildWsUrl(uid: String, token: String): String {
        val origin = getApiOrigin()
        if (origin.isEmpty()) return ""
        val wsOrigin = when {
            origin.startsWith("https://", ignoreCase = true) -> "wss://" + origin.substring(8)
            origin.startsWith("http://", ignoreCase = true) -> "ws://" + origin.substring(7)
            else -> origin
        }
        return "$wsOrigin/v1/rtc/ws?uid=${Uri.encode(uid)}&token=${Uri.encode(token)}&device=android"
    }

    private fun buildIceServersUrl(uid: String): String {
        val origin = getApiOrigin()
        if (origin.isEmpty()) return ""
        return "$origin/v1/rtc/iceservers?uid=${Uri.encode(uid)}"
    }

    fun ensureConnected() {
        val uid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        if (uid.isEmpty() || token.isEmpty()) {
            closeSocket()
            if (activeCall != null) {
                endActiveCallLocally("logout", null)
            }
            return
        }

        synchronized(lock) {
            if ((wsOpen || wsConnecting) && wsUid == uid && wsToken == token && ws != null) {
                return
            }
        }
        connectSocket(uid, token)
    }

    private fun closeSocket() {
        mainHandler.removeCallbacks(pingRunnable)
        mainHandler.removeCallbacks(reconnectRunnable)
        val oldWs: WebSocket?
        synchronized(lock) {
            oldWs = ws
            ws = null
            wsOpen = false
            wsConnecting = false
            wsUid = ""
            wsToken = ""
        }
        try {
            oldWs?.close(1000, "client_close")
        } catch (_: Throwable) {
        }
    }

    private fun connectSocket(uid: String, token: String) {
        val url = buildWsUrl(uid, token)
        if (url.isEmpty()) {
            return
        }
        closeSocket()
        synchronized(lock) {
            wsUid = uid
            wsToken = token
            wsConnecting = true
            wsOpen = false
        }

        val request = Request.Builder()
            .url(url)
            .header("token", token)
            .build()

        val socket = httpClient.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                synchronized(lock) {
                    if (ws !== webSocket) return
                    wsConnecting = false
                    wsOpen = true
                    reconnectDelayMs = RECONNECT_MIN_MS
                }
                mainHandler.removeCallbacks(reconnectRunnable)
                mainHandler.removeCallbacks(pingRunnable)
                mainHandler.postDelayed(pingRunnable, PING_INTERVAL_MS)
                Log.i(TAG, "RTC 信令 WebSocket 已连接 uid=$uid")
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                try {
                    val json = JSONObject(text)
                    handleSignal(json)
                } catch (e: Throwable) {
                    Log.w(TAG, "解析信令 JSON 失败: ${e.message}")
                }
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                try {
                    webSocket.close(1000, null)
                } catch (_: Throwable) {
                }
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                handleSocketDisconnected(webSocket)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                Log.w(TAG, "RTC 信令连接断开: ${t.message}")
                handleSocketDisconnected(webSocket)
            }
        })

        synchronized(lock) {
            ws = socket
        }
    }

    private fun handleSocketDisconnected(webSocket: WebSocket) {
        var shouldReconnect = false
        val delay: Long
        synchronized(lock) {
            if (ws !== webSocket) return
            ws = null
            wsOpen = false
            wsConnecting = false
            delay = reconnectDelayMs
            reconnectDelayMs = (reconnectDelayMs * 1.6).toLong().coerceAtMost(RECONNECT_MAX_MS)
            shouldReconnect = !TextUtils.isEmpty(WKConfig.getInstance().uid) &&
                !TextUtils.isEmpty(WKConfig.getInstance().token)
        }
        mainHandler.removeCallbacks(pingRunnable)
        if (shouldReconnect) {
            mainHandler.removeCallbacks(reconnectRunnable)
            mainHandler.postDelayed(reconnectRunnable, delay)
        }
    }

    fun sendJson(payload: JSONObject): Boolean {
        val socket = synchronized(lock) { if (wsOpen) ws else null } ?: return false
        return try {
            socket.send(payload.toString())
        } catch (_: Throwable) {
            false
        }
    }

    /**
     * 动态向服务端拉取 STUN/TURN 凭证，永不硬编码地址或密钥
     */
    fun fetchIceServers(callback: (List<PeerConnection.IceServer>) -> Unit) {
        val uid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        val url = buildIceServersUrl(uid)
        if (url.isEmpty() || token.isEmpty()) {
            callback(emptyList())
            return
        }

        val req = Request.Builder()
            .url(url)
            .header("token", token)
            .get()
            .build()

        httpClient.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                Log.w(TAG, "拉取 ICE 凭证失败: ${e.message}")
                callback(emptyList())
            }

            override fun onResponse(call: Call, response: Response) {
                val list = mutableListOf<PeerConnection.IceServer>()
                try {
                    response.use { resp ->
                        if (resp.isSuccessful) {
                            val bodyStr = resp.body?.string().orEmpty()
                            if (bodyStr.isNotEmpty()) {
                                val root = JSONObject(bodyStr)
                                val arr = root.optJSONArray("iceServers") ?: JSONArray()
                                for (i in 0 until arr.length()) {
                                    val item = arr.optJSONObject(i) ?: continue
                                    val urlsList = mutableListOf<String>()
                                    val urlsAny = item.opt("urls")
                                    when (urlsAny) {
                                        is JSONArray -> {
                                            for (j in 0 until urlsAny.length()) {
                                                val u = urlsAny.optString(j, "").trim()
                                                if (u.isNotEmpty()) urlsList.add(u)
                                            }
                                        }
                                        is String -> {
                                            val u = urlsAny.trim()
                                            if (u.isNotEmpty()) urlsList.add(u)
                                        }
                                    }
                                    if (urlsList.isEmpty()) continue
                                    val username = if (item.isNull("username")) "" else item.optString("username", "").trim()
                                    val credential = if (item.isNull("credential")) "" else item.optString("credential", "").trim()
                                    val builder = PeerConnection.IceServer.builder(urlsList)
                                    if (username.isNotEmpty()) {
                                        builder.setUsername(username)
                                    }
                                    if (credential.isNotEmpty()) {
                                        builder.setPassword(credential)
                                    }
                                    list.add(builder.createIceServer())
                                }
                            }
                        }
                    }
                } catch (e: Throwable) {
                    Log.w(TAG, "解析 ICE 凭证失败: ${e.message}")
                }
                callback(list)
            }
        })
    }

    private fun resolvePeerName(peerUid: String, fallbackName: String? = null): String {
        try {
            val ch = WKIM.getInstance().channelManager.getChannel(peerUid, WKChannelType.PERSONAL)
            if (ch != null) {
                if (!TextUtils.isEmpty(ch.channelRemark)) return ch.channelRemark
                if (!TextUtils.isEmpty(ch.channelName)) return ch.channelName
            }
        } catch (_: Throwable) {
        }
        if (!fallbackName.isNullOrBlank()) return fallbackName
        return peerUid
    }

    private fun getMyDisplayName(): String {
        val infoName = try {
            WKConfig.getInstance().userInfo?.name
        } catch (_: Throwable) {
            null
        }
        if (!infoName.isNullOrBlank()) return infoName
        val userName = WKConfig.getInstance().userName
        if (!userName.isNullOrBlank()) return userName
        return WKConfig.getInstance().uid?.takeIf { it.isNotBlank() } ?: "同事"
    }

    /**
     * 主叫从单聊面板发起语音/视频通话
     */
    fun startOutgoingCall(ctx: IConversationContext, callType: String) {
        ensureConnected()
        if (isInCall()) {
            showToast("当前正在通话中")
            return
        }
        val channel = ctx.chatChannelInfo
        if (channel == null) {
            return
        }
        if (channel.channelType == WKChannelType.GROUP) {
            startGroupOutgoingCall(ctx, callType)
            return
        }
        if (channel.channelType != WKChannelType.PERSONAL) {
            showToast("当前会话暂不支持音视频通话")
            return
        }
        val myUid = WKConfig.getInstance().uid?.trim().orEmpty()
        if (channel.channelID == myUid) {
            showToast("不能给自己拨打电话")
            return
        }
        if (!wsOpen) {
            showToast("通话信令正在重连，请稍后再试")
            ensureConnected()
            return
        }

        val normalizedType = if (callType == "video") "video" else "audio"
        val callId = "call_${System.currentTimeMillis()}_${UUID.randomUUID().toString().replace("-", "").take(8)}"
        val peerName = when {
            !TextUtils.isEmpty(channel.channelRemark) -> channel.channelRemark
            !TextUtils.isEmpty(channel.channelName) -> channel.channelName
            else -> resolvePeerName(channel.channelID)
        }

        synchronized(lock) {
            clearPendingBuffersLocked()
            summarySentForCallId = ""
            activeCall = ActiveCall(
                callId = callId,
                peerUid = channel.channelID,
                peerName = peerName,
                callType = normalizedType,
                isCaller = true,
                state = CallState.CALLING
            )
        }

        val hostContext: Context = ctx.chatActivity ?: appContext ?: return
        launchCallActivity(hostContext, callId, channel.channelID, peerName, normalizedType, isCaller = true)
    }

    /**
     * 由主叫 EnpuCallActivity 在权限就绪后发送 call.invite
     */
    fun sendInvite(callId: String): Boolean {
        val call = getActiveCall(callId) ?: return false
        val payload = JSONObject()
            .put("type", "call.invite")
            .put("callId", call.callId)
            .put("to", call.peerUid)
            .put("callType", call.callType)
            .put("callerName", getMyDisplayName())
            .put("callerAvatar", "")
        return sendJson(payload)
    }

    fun sendAccept(callId: String): Boolean {
        val call = getActiveCall(callId) ?: return false
        call.state = CallState.CONNECTING
        cancelIncomingNotification()
        val payload = JSONObject()
            .put("type", "call.accept")
            .put("callId", call.callId)
            .put("to", call.peerUid)
        return sendJson(payload)
    }

    fun sendOffer(callId: String, sdp: SessionDescription): Boolean {
        val call = getActiveCall(callId) ?: return false
        val sdpJson = JSONObject()
            .put("type", sdp.type.canonicalForm())
            .put("sdp", sdp.description)
        val payload = JSONObject()
            .put("type", "call.offer")
            .put("callId", call.callId)
            .put("to", call.peerUid)
            .put("sdp", sdpJson)
        return sendJson(payload)
    }

    fun sendAnswer(callId: String, sdp: SessionDescription): Boolean {
        val call = getActiveCall(callId) ?: return false
        val sdpJson = JSONObject()
            .put("type", sdp.type.canonicalForm())
            .put("sdp", sdp.description)
        val payload = JSONObject()
            .put("type", "call.answer")
            .put("callId", call.callId)
            .put("to", call.peerUid)
            .put("sdp", sdpJson)
        return sendJson(payload)
    }

    fun sendIceCandidate(callId: String, candidate: IceCandidate): Boolean {
        val call = getActiveCall(callId) ?: return false
        val candJson = JSONObject()
            .put("candidate", candidate.sdp)
            .put("sdpMid", candidate.sdpMid ?: "")
            .put("sdpMLineIndex", candidate.sdpMLineIndex)
        val payload = JSONObject()
            .put("type", "call.ice")
            .put("callId", call.callId)
            .put("to", call.peerUid)
            .put("candidate", candJson)
        return sendJson(payload)
    }

    fun updateCallConnected(callId: String) {
        val call = getActiveCall(callId) ?: return
        call.state = CallState.CONNECTED
        cancelIncomingNotification()
    }

    fun updateCallElapsed(callId: String, elapsedSec: Int) {
        val call = getActiveCall(callId) ?: return
        call.elapsedSec = elapsedSec
    }

    /**
     * 被叫拒接通话
     */
    fun rejectCall(callId: String, reason: String = "rejected") {
        val call = getActiveCall(callId) ?: return
        cancelIncomingNotification()
        sendJson(
            JSONObject()
                .put("type", "call.reject")
                .put("callId", call.callId)
                .put("to", call.peerUid)
                .put("reason", reason)
        )
        clearActiveCall(callId)
    }

    /**
     * 本地挂断或取消通话（仅主叫发送单聊摘要消息）
     */
    fun hangupCall(callId: String, reason: String = "hangup", sendSummary: Boolean = true) {
        val call = getActiveCall(callId) ?: return
        cancelIncomingNotification()
        when {
            call.state == CallState.CALLING && call.isCaller -> {
                sendJson(
                    JSONObject()
                        .put("type", "call.cancel")
                        .put("callId", call.callId)
                        .put("to", call.peerUid)
                )
                if (sendSummary) {
                    sendCallerSummary(call.callId, call.peerUid, call.callType, "已取消")
                }
            }
            call.state == CallState.INCOMING && !call.isCaller -> {
                sendJson(
                    JSONObject()
                        .put("type", "call.reject")
                        .put("callId", call.callId)
                        .put("to", call.peerUid)
                        .put("reason", reason)
                )
            }
            else -> {
                sendJson(
                    JSONObject()
                        .put("type", "call.hangup")
                        .put("callId", call.callId)
                        .put("to", call.peerUid)
                        .put("reason", reason)
                )
                if (sendSummary && call.isCaller) {
                    val label = if (call.elapsedSec > 0) {
                        "通话时长 ${formatDuration(call.elapsedSec)}"
                    } else {
                        "已结束"
                    }
                    sendCallerSummary(call.callId, call.peerUid, call.callType, label)
                }
            }
        }
        clearActiveCall(callId)
    }

    /**
     * 取消未发送邀请前的本地呼叫（例如主叫拒绝麦克风权限时）
     */
    fun abortUninvitedCall(callId: String) {
        clearActiveCall(callId)
    }

    fun attachListener(callId: String, listener: CallEventListener): Boolean {
        var replayAccept = false
        var replayOffer: SessionDescription? = null
        var replayAnswer: SessionDescription? = null
        val replayCands = mutableListOf<IceCandidate>()

        synchronized(lock) {
            val current = activeCall
            if (current == null || current.callId != callId) {
                return false
            }
            callListener = listener
            if (pendingAcceptForCallId == callId) {
                replayAccept = true
                pendingAcceptForCallId = null
            }
            val pOffer = pendingOfferForCallId
            if (pOffer != null && pOffer.first == callId) {
                replayOffer = pOffer.second
                pendingOfferForCallId = null
            }
            val pAnswer = pendingAnswerForCallId
            if (pAnswer != null && pAnswer.first == callId) {
                replayAnswer = pAnswer.second
                pendingAnswerForCallId = null
            }
            val it = pendingCandidates.iterator()
            while (it.hasNext()) {
                val pair = it.next()
                if (pair.first == callId) {
                    replayCands.add(pair.second)
                    it.remove()
                }
            }
        }

        if (replayAccept) {
            listener.onCallAccepted()
        }
        replayOffer?.let { listener.onRemoteOffer(it) }
        replayAnswer?.let { listener.onRemoteAnswer(it) }
        for (c in replayCands) {
            listener.onRemoteIceCandidate(c)
        }
        return true
    }

    fun detachListener(listener: CallEventListener) {
        synchronized(lock) {
            if (callListener === listener) {
                callListener = null
            }
        }
    }

    private fun clearActiveCall(callId: String) {
        synchronized(lock) {
            if (activeCall?.callId == callId) {
                activeCall = null
                clearPendingBuffersLocked()
            }
        }
    }

    private fun clearPendingBuffersLocked() {
        pendingAcceptForCallId = null
        pendingOfferForCallId = null
        pendingAnswerForCallId = null
        pendingCandidates.clear()
    }

    private fun handleSignal(msg: JSONObject) {
        val type = msg.optString("type", "")
        val callId = msg.optString("callId", "")

        if (type == "hello" || type == "pong") {
            return
        }

        // 多人群通话信令处理
        if (type == "room.invite") {
            val roomId = msg.optString("roomId", "").trim()
            val channelId = msg.optString("channelId", "").trim()
            if (roomId.isEmpty() || isInCall()) return
            val groupName = msg.optString("groupName", "群聊通话").ifBlank { "群聊通话" }
            val callType = if (msg.optString("callType") == "video") "video" else "audio"
            val fromName = msg.optString("fromName", msg.optString("from", "同事")).ifBlank { "同事" }
            val participantCount = msg.optInt("participantCount", 1)
            activeRoomsByChannel[channelId] = GroupRoomSnapshot(roomId, channelId, groupName, callType, participantCount)
            mainHandler.post {
                showGroupIncomingNotification(roomId, channelId, groupName, fromName, callType, participantCount)
                appContext?.let { ctx ->
                    EnpuGroupCallActivity.start(
                        ctx,
                        roomId = roomId,
                        channelId = channelId,
                        groupName = groupName,
                        callType = callType,
                        isIncoming = true,
                        callerName = fromName,
                        participantCount = participantCount
                    )
                }
            }
            return
        }

        if (type == "room.handled" || type == "room.cancel" || type == "room.timeout") {
            val roomId = msg.optString("roomId", "").trim()
            cancelGroupIncomingNotification()
            EnpuGroupCallActivity.activeInstance?.dismissIfRinging(roomId)
            return
        }

        if (type == "room.state") {
            val channelId = msg.optString("channelId", "").trim()
            val active = msg.optBoolean("active", false)
            val roomObj = msg.optJSONObject("room")
            if (channelId.isNotEmpty()) {
                if (active && roomObj != null) {
                    activeRoomsByChannel[channelId] = GroupRoomSnapshot(
                        roomId = roomObj.optString("roomId", ""),
                        channelId = channelId,
                        groupName = roomObj.optString("groupName", "群聊通话"),
                        callType = if (roomObj.optString("callType") == "video") "video" else "audio",
                        participantCount = roomObj.optInt("participantCount", 1)
                    )
                } else {
                    activeRoomsByChannel.remove(channelId)
                }
                mainHandler.post { renderGroupBannerIfApplicable(channelId) }
            }
            return
        }

        if (type == "room.ended") {
            val roomId = msg.optString("roomId", "").trim()
            val channelId = msg.optString("channelId", "").trim()
            cancelGroupIncomingNotification()
            EnpuGroupCallActivity.activeInstance?.dismissIfRinging(roomId)
            if (channelId.isNotEmpty()) {
                activeRoomsByChannel.remove(channelId)
                mainHandler.post { removeGroupBannerFromCurrentActivity() }
            }
            return
        }

        if (type == "call.invite") {
            val fromUid = msg.optString("from", "").trim()
            if (callId.isEmpty() || fromUid.isEmpty()) return
            if (isInCall()) {
                sendJson(
                    JSONObject()
                        .put("type", "call.reject")
                        .put("callId", callId)
                        .put("to", fromUid)
                        .put("reason", "busy")
                )
                return
            }
            val callType = if (msg.optString("callType") == "video") "video" else "audio"
            val fromName = if (msg.isNull("fromName")) "" else msg.optString("fromName", "")
            val peerName = resolvePeerName(fromUid, fromName)
            synchronized(lock) {
                clearPendingBuffersLocked()
                summarySentForCallId = ""
                activeCall = ActiveCall(
                    callId = callId,
                    peerUid = fromUid,
                    peerName = peerName,
                    callType = callType,
                    isCaller = false,
                    state = CallState.INCOMING
                )
            }
            mainHandler.post {
                showIncomingNotification(callId, fromUid, peerName, callType)
                appContext?.let { ctx ->
                    launchCallActivity(ctx, callId, fromUid, peerName, callType, isCaller = false)
                }
            }
            return
        }

        val current = activeCall ?: return
        if (callId.isNotEmpty() && callId != current.callId) {
            return
        }

        when (type) {
            "call.ringing" -> {
                callListener?.onCallRinging()
            }

            "call.offline" -> {
                if (current.isCaller) {
                    sendCallerSummary(current.callId, current.peerUid, current.callType, "对方暂不在线")
                }
                endActiveCallLocally("offline", "对方当前不在线")
            }

            "call.busy" -> {
                if (current.isCaller) {
                    sendCallerSummary(current.callId, current.peerUid, current.callType, "对方忙线中")
                }
                endActiveCallLocally("busy", "对方正在通话中")
            }

            "call.timeout" -> {
                if (current.isCaller) {
                    sendCallerSummary(current.callId, current.peerUid, current.callType, "无人接听")
                }
                endActiveCallLocally("timeout", "对方无人接听")
            }

            "call.reject" -> {
                if (current.isCaller) {
                    sendCallerSummary(current.callId, current.peerUid, current.callType, "对方已拒绝")
                }
                endActiveCallLocally("reject", "对方已拒绝通话")
            }

            "call.cancel" -> {
                endActiveCallLocally("cancel", "对方已取消呼叫")
            }

            "call.handled" -> {
                // 其他终端已接听或拒接，静默关闭本地振铃与通知
                endActiveCallLocally("handled", null)
            }

            "call.hangup" -> {
                if (current.isCaller) {
                    val label = if (current.elapsedSec > 0) {
                        "通话时长 ${formatDuration(current.elapsedSec)}"
                    } else {
                        "已挂断"
                    }
                    sendCallerSummary(current.callId, current.peerUid, current.callType, label)
                }
                endActiveCallLocally("hangup", "通话已结束")
            }

            "call.accept" -> {
                if (!current.isCaller) return
                current.state = CallState.CONNECTING
                val listener = synchronized(lock) {
                    val l = callListener
                    if (l == null) {
                        pendingAcceptForCallId = current.callId
                    }
                    l
                }
                listener?.onCallAccepted()
            }

            "call.offer" -> {
                val sdpObj = msg.optJSONObject("sdp") ?: return
                val sdpStr = sdpObj.optString("sdp", "")
                if (sdpStr.isEmpty()) return
                val sdpTypeStr = sdpObj.optString("type", "offer")
                val sdpType = try {
                    SessionDescription.Type.fromCanonicalForm(sdpTypeStr.lowercase())
                } catch (_: Throwable) {
                    SessionDescription.Type.OFFER
                }
                val sdp = SessionDescription(sdpType, sdpStr)
                val listener = synchronized(lock) {
                    val l = callListener
                    if (l == null) {
                        pendingOfferForCallId = current.callId to sdp
                    }
                    l
                }
                listener?.onRemoteOffer(sdp)
            }

            "call.answer" -> {
                val sdpObj = msg.optJSONObject("sdp") ?: return
                val sdpStr = sdpObj.optString("sdp", "")
                if (sdpStr.isEmpty()) return
                val sdpTypeStr = sdpObj.optString("type", "answer")
                val sdpType = try {
                    SessionDescription.Type.fromCanonicalForm(sdpTypeStr.lowercase())
                } catch (_: Throwable) {
                    SessionDescription.Type.ANSWER
                }
                val sdp = SessionDescription(sdpType, sdpStr)
                val listener = synchronized(lock) {
                    val l = callListener
                    if (l == null) {
                        pendingAnswerForCallId = current.callId to sdp
                    }
                    l
                }
                listener?.onRemoteAnswer(sdp)
            }

            "call.ice" -> {
                val candObj = msg.optJSONObject("candidate") ?: return
                val candStr = if (candObj.isNull("candidate")) "" else candObj.optString("candidate", "")
                if (candStr.isEmpty()) return
                val sdpMid = if (candObj.isNull("sdpMid")) "" else candObj.optString("sdpMid", "")
                val sdpMLineIndex = candObj.optInt("sdpMLineIndex", 0)
                val candidate = IceCandidate(sdpMid, sdpMLineIndex, candStr)
                val listener = synchronized(lock) {
                    val l = callListener
                    if (l == null) {
                        pendingCandidates.add(current.callId to candidate)
                    }
                    l
                }
                listener?.onRemoteIceCandidate(candidate)
            }
        }
    }

    private fun endActiveCallLocally(reason: String, toastMessage: String?) {
        cancelIncomingNotification()
        val listener: CallEventListener?
        synchronized(lock) {
            activeCall = null
            clearPendingBuffersLocked()
            listener = callListener
        }
        if (listener != null) {
            listener.onCallEnded(reason, toastMessage)
        } else if (!toastMessage.isNullOrBlank()) {
            showToast(toastMessage)
        }
    }

    private fun launchCallActivity(
        context: Context,
        callId: String,
        peerUid: String,
        peerName: String,
        callType: String,
        isCaller: Boolean
    ) {
        try {
            val intent = buildCallIntent(context, callId, peerUid, peerName, callType, isCaller)
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            context.startActivity(intent)
        } catch (e: Throwable) {
            Log.w(TAG, "拉起 EnpuCallActivity 失败: ${e.message}")
        }
    }

    private fun buildCallIntent(
        context: Context,
        callId: String,
        peerUid: String,
        peerName: String,
        callType: String,
        isCaller: Boolean
    ): Intent {
        return Intent(context, EnpuCallActivity::class.java).apply {
            putExtra(EnpuCallActivity.EXTRA_CALL_ID, callId)
            putExtra(EnpuCallActivity.EXTRA_PEER_UID, peerUid)
            putExtra(EnpuCallActivity.EXTRA_PEER_NAME, peerName)
            putExtra(EnpuCallActivity.EXTRA_CALL_TYPE, callType)
            putExtra(EnpuCallActivity.EXTRA_IS_CALLER, isCaller)
        }
    }

    private fun showIncomingNotification(
        callId: String,
        peerUid: String,
        peerName: String,
        callType: String
    ) {
        val ctx = appContext ?: return
        try {
            val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val existing = nm.getNotificationChannel(WKConstants.newRTCChannelID)
                if (existing == null) {
                    val ch = NotificationChannel(
                        WKConstants.newRTCChannelID,
                        "音视频通话来电",
                        NotificationManager.IMPORTANCE_HIGH
                    ).apply {
                        description = "恩普内部通信语音与视频通话来电提醒"
                        lockscreenVisibility = Notification.VISIBILITY_PUBLIC
                        enableVibration(true)
                        vibrationPattern = longArrayOf(0, 600, 400, 600)
                        setSound(
                            Uri.parse("${ContentResolver.SCHEME_ANDROID_RESOURCE}://${ctx.packageName}/${R.raw.newrtc}"),
                            Notification.AUDIO_ATTRIBUTES_DEFAULT
                        )
                    }
                    nm.createNotificationChannel(ch)
                }
            }

            val intent = buildCallIntent(ctx, callId, peerUid, peerName, callType, isCaller = false).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            }
            val pi = PendingIntent.getActivity(
                ctx,
                INCOMING_NOTIFY_ID,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val title = if (callType == "video") "视频通话来电" else "语音通话来电"
            val body = "$peerName 邀请您进行${if (callType == "video") "视频" else "语音"}通话"

            val notification = NotificationCompat.Builder(ctx, WKConstants.newRTCChannelID)
                .setSmallIcon(R.mipmap.ic_logo)
                .setContentTitle(title)
                .setContentText(body)
                .setCategory(NotificationCompat.CATEGORY_CALL)
                .setPriority(NotificationCompat.PRIORITY_MAX)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setOngoing(true)
                .setAutoCancel(true)
                .setContentIntent(pi)
                .setFullScreenIntent(pi, true)
                .build()

            nm.notify(INCOMING_NOTIFY_ID, notification)
        } catch (e: Throwable) {
            Log.w(TAG, "展示来电通知失败: ${e.message}")
        }
    }

    fun cancelIncomingNotification() {
        val ctx = appContext ?: return
        try {
            val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
            nm?.cancel(INCOMING_NOTIFY_ID)
        } catch (_: Throwable) {
        }
    }

    fun cancelGroupIncomingNotification() {
        val ctx = appContext ?: return
        try {
            val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
            nm?.cancel(INCOMING_GROUP_NOTIFY_ID)
        } catch (_: Throwable) {
        }
    }

    private fun showGroupIncomingNotification(
        roomId: String,
        channelId: String,
        groupName: String,
        fromName: String,
        callType: String,
        participantCount: Int
    ) {
        val ctx = appContext ?: return
        try {
            val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
            val intent = EnpuGroupCallActivity.buildIntent(
                ctx,
                roomId = roomId,
                channelId = channelId,
                groupName = groupName,
                callType = callType,
                isIncoming = true,
                callerName = fromName,
                participantCount = participantCount
            ).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            }
            val pi = PendingIntent.getActivity(
                ctx,
                INCOMING_GROUP_NOTIFY_ID,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val title = if (callType == "video") "群视频通话来电" else "群语音通话来电"
            val body = "$fromName 邀请您加入「$groupName」通话"
            val notification = NotificationCompat.Builder(ctx, WKConstants.newRTCChannelID)
                .setSmallIcon(R.mipmap.ic_logo)
                .setContentTitle(title)
                .setContentText(body)
                .setCategory(NotificationCompat.CATEGORY_CALL)
                .setPriority(NotificationCompat.PRIORITY_MAX)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setOngoing(true)
                .setAutoCancel(true)
                .setContentIntent(pi)
                .setFullScreenIntent(pi, true)
                .build()
            nm.notify(INCOMING_GROUP_NOTIFY_ID, notification)
        } catch (_: Throwable) {
        }
    }

    fun rejectGroupInvite(roomId: String) {
        val origin = getApiOrigin()
        val uid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        if (origin.isEmpty() || uid.isEmpty() || token.isEmpty() || roomId.isEmpty()) return
        val body = JSONObject().put("uid", uid).put("reason", "rejected").toString().toRequestBody(JSON_MEDIA_TYPE)
        val req = Request.Builder()
            .url("$origin/v1/rtc/rooms/${Uri.encode(roomId)}/reject")
            .header("token", token)
            .header("X-RTC-UID", uid)
            .post(body)
            .build()
        httpClient.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {}
            override fun onResponse(call: Call, response: Response) {
                response.close()
            }
        })
    }

    /**
     * 群聊发起多人语音/视频通话：先查是否已有进行中房间，否则打开原生多选群成员对话框
     */
    private fun startGroupOutgoingCall(ctx: IConversationContext, callType: String) {
        val channel = ctx.chatChannelInfo ?: return
        val groupNo = channel.channelID?.trim().orEmpty()
        if (groupNo.isEmpty()) return
        val groupName = when {
            !TextUtils.isEmpty(channel.channelRemark) -> channel.channelRemark
            !TextUtils.isEmpty(channel.channelName) -> channel.channelName
            else -> "群聊 ${groupNo.take(8)}"
        }
        val normalizedType = if (callType == "video") "video" else "audio"
        val origin = getApiOrigin()
        val uid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        if (origin.isEmpty() || uid.isEmpty() || token.isEmpty()) {
            showToast("请先登录恩普账号")
            return
        }

        val activeReq = Request.Builder()
            .url("$origin/v1/rtc/rooms/active?channel_id=${Uri.encode(groupNo)}&uid=${Uri.encode(uid)}")
            .header("token", token)
            .header("X-RTC-UID", uid)
            .get()
            .build()

        httpClient.newCall(activeReq).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                mainHandler.post { openNativeGroupMemberPicker(groupNo, groupName, normalizedType) }
            }

            override fun onResponse(call: Call, response: Response) {
                var existing: GroupRoomSnapshot? = null
                try {
                    response.use { resp ->
                        if (resp.isSuccessful) {
                            val obj = JSONObject(resp.body?.string().orEmpty())
                            if (obj.optBoolean("hasActive", false)) {
                                val r = obj.optJSONObject("room")
                                if (r != null && r.optString("roomId").isNotEmpty()) {
                                    existing = GroupRoomSnapshot(
                                        roomId = r.optString("roomId"),
                                        channelId = groupNo,
                                        groupName = r.optString("groupName", groupName),
                                        callType = if (r.optString("callType") == "video") "video" else "audio",
                                        participantCount = r.optInt("participantCount", 1)
                                    )
                                }
                            }
                        }
                    }
                } catch (_: Throwable) {
                }

                mainHandler.post {
                    val activeSnap = existing
                    if (activeSnap != null) {
                        val act = ActManagerUtils.getInstance().currentActivity as? Activity ?: return@post
                        AlertDialog.Builder(act)
                            .setTitle("群通话进行中")
                            .setMessage("当前群聊正在进行${if (activeSnap.callType == "video") "视频" else "语音"}通话（${activeSnap.participantCount}人），是否立即加入？")
                            .setPositiveButton("立即加入") { _, _ ->
                                EnpuGroupCallActivity.start(
                                    act,
                                    roomId = activeSnap.roomId,
                                    channelId = activeSnap.channelId,
                                    groupName = activeSnap.groupName,
                                    callType = activeSnap.callType,
                                    isIncoming = false,
                                    participantCount = activeSnap.participantCount
                                )
                            }
                            .setNegativeButton("取消", null)
                            .show()
                    } else {
                        openNativeGroupMemberPicker(groupNo, groupName, normalizedType)
                    }
                }
            }
        })
    }

    private fun openNativeGroupMemberPicker(groupNo: String, groupName: String, callType: String) {
        val act = ActManagerUtils.getInstance().currentActivity as? Activity
        if (act == null || act.isFinishing) {
            showToast("请在群聊界面发起通话")
            return
        }
        val myUid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        val origin = getApiOrigin()

        // 1. 先加载本地缓存群成员
        val merged = LinkedHashMap<String, GroupMemberOption>()
        try {
            val localMembers = WKIM.getInstance().channelMembersManager.getMembers(groupNo, WKChannelType.GROUP)
            if (localMembers != null) {
                for (m in localMembers) {
                    val mUid = m.memberUID?.trim().orEmpty()
                    if (mUid.isEmpty() || mUid == myUid || m.isDeleted == 1) continue
                    val mName = when {
                        !TextUtils.isEmpty(m.memberRemark) -> m.memberRemark
                        !TextUtils.isEmpty(m.memberName) -> m.memberName
                        else -> mUid
                    }
                    merged[mUid] = GroupMemberOption(mUid, mName, online = false, inRoom = false)
                }
            }
        } catch (_: Throwable) {
        }

        // 2. 向服务端拉取在线状态后渲染原生多选框
        val req = Request.Builder()
            .url("$origin/v1/rtc/groups/${Uri.encode(groupNo)}/members?uid=${Uri.encode(myUid)}")
            .header("token", token)
            .header("X-RTC-UID", myUid)
            .get()
            .build()

        httpClient.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                mainHandler.post { showGroupPickerDialog(act, groupNo, groupName, callType, merged.values.toList()) }
            }

            override fun onResponse(call: Call, response: Response) {
                try {
                    response.use { resp ->
                        if (resp.isSuccessful) {
                            val root = JSONObject(resp.body?.string().orEmpty())
                            val arr = root.optJSONArray("members") ?: JSONArray()
                            for (i in 0 until arr.length()) {
                                val item = arr.optJSONObject(i) ?: continue
                                val mUid = item.optString("uid", "").trim()
                                if (mUid.isEmpty() || mUid == myUid) continue
                                val prev = merged[mUid]
                                merged[mUid] = GroupMemberOption(
                                    uid = mUid,
                                    name = item.optString("name", prev?.name ?: mUid),
                                    online = item.optBoolean("online", false),
                                    inRoom = item.optBoolean("inRoom", false)
                                )
                            }
                        }
                    }
                } catch (_: Throwable) {
                }
                val sorted = merged.values.sortedWith(compareByDescending<GroupMemberOption> { it.online }.thenBy { it.name })
                mainHandler.post { showGroupPickerDialog(act, groupNo, groupName, callType, sorted) }
            }
        })
    }

    private fun showGroupPickerDialog(
        act: Activity,
        groupNo: String,
        groupName: String,
        callType: String,
        members: List<GroupMemberOption>
    ) {
        if (act.isFinishing) return
        val selected = LinkedHashSet<String>()
        members.filter { it.online && !it.inRoom }.take(12).forEach { selected.add(it.uid) }

        val density = act.resources.displayMetrics.density
        fun dp(v: Int) = (v * density).toInt()

        val root = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(12), dp(16), dp(8))
        }

        val searchRow = LinearLayout(act).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val searchInput = EditText(act).apply {
            hint = "搜索群成员姓名..."
            setSingleLine(true)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        val selectAllBtn = TextView(act).apply {
            text = "全选"
            setTextColor(Color.parseColor("#4A90E2"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            typeface = Typeface.DEFAULT_BOLD
            setPadding(dp(12), dp(8), dp(4), dp(8))
        }
        searchRow.addView(searchInput)
        searchRow.addView(selectAllBtn)
        root.addView(searchRow)

        val scroll = ScrollView(act).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(300)
            )
        }
        val listBox = LinearLayout(act).apply {
            orientation = LinearLayout.VERTICAL
        }
        scroll.addView(listBox)
        root.addView(scroll)

        fun renderList(filterKw: String) {
            listBox.removeAllViews()
            val kw = filterKw.trim().lowercase()
            val filtered = members.filter {
                kw.isEmpty() || it.name.lowercase().contains(kw) || it.uid.lowercase().contains(kw)
            }
            if (filtered.isEmpty()) {
                val emptyTv = TextView(act).apply {
                    text = "暂无其他群成员（点击发起可直接创建房间）"
                    setTextColor(Color.parseColor("#64748B"))
                    setPadding(dp(8), dp(24), dp(8), dp(24))
                    gravity = Gravity.CENTER
                }
                listBox.addView(emptyTv)
                return
            }
            for (m in filtered) {
                val cb = CheckBox(act).apply {
                    val statusTag = when {
                        m.inRoom -> " [通话中]"
                        m.online -> " · 在线"
                        else -> " · 离线"
                    }
                    text = "${m.name}$statusTag"
                    isChecked = selected.contains(m.uid) || m.inRoom
                    isEnabled = !m.inRoom
                    setPadding(dp(6), dp(10), dp(6), dp(10))
                    setOnCheckedChangeListener { _, isChecked ->
                        if (isChecked) selected.add(m.uid) else selected.remove(m.uid)
                    }
                }
                listBox.addView(cb)
            }
        }

        selectAllBtn.setOnClickListener {
            val selectable = members.filter { !it.inRoom }
            if (selected.size >= selectable.size && selectable.isNotEmpty()) {
                selected.clear()
                selectAllBtn.text = "全选"
            } else {
                selected.clear()
                selectable.take(24).forEach { selected.add(it.uid) }
                selectAllBtn.text = "清空"
            }
            renderList(searchInput.text?.toString().orEmpty())
        }

        searchInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                renderList(s?.toString().orEmpty())
            }
            override fun afterTextChanged(s: Editable?) {}
        })

        renderList("")

        val typeLabel = if (callType == "video") "群视频" else "群语音"
        AlertDialog.Builder(act)
            .setTitle("发起$typeLabel · $groupName")
            .setView(root)
            .setPositiveButton("发起通话") { _, _ ->
                createAndOpenGroupRoom(act, groupNo, groupName, callType, selected.toList())
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun createAndOpenGroupRoom(
        context: Context,
        groupNo: String,
        groupName: String,
        callType: String,
        inviteUids: List<String>
    ) {
        val origin = getApiOrigin()
        val uid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        if (origin.isEmpty() || uid.isEmpty() || token.isEmpty()) return

        val invitesArr = JSONArray()
        inviteUids.forEach { invitesArr.put(it) }
        val payload = JSONObject()
            .put("uid", uid)
            .put("channelId", groupNo)
            .put("groupName", groupName)
            .put("callType", callType)
            .put("callerName", getMyDisplayName())
            .put("inviteUids", invitesArr)

        val req = Request.Builder()
            .url("$origin/v1/rtc/rooms")
            .header("token", token)
            .header("X-RTC-UID", uid)
            .post(payload.toString().toRequestBody(JSON_MEDIA_TYPE))
            .build()

        httpClient.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                showToast("发起群通话失败，请检查网络")
            }

            override fun onResponse(call: Call, response: Response) {
                try {
                    response.use { resp ->
                        val bodyStr = resp.body?.string().orEmpty()
                        if (!resp.isSuccessful) {
                            val errMsg = try {
                                JSONObject(bodyStr).optString("msg", "发起群通话失败")
                            } catch (_: Throwable) {
                                "发起群通话失败"
                            }
                            showToast(errMsg)
                            return
                        }
                        val root = JSONObject(bodyStr)
                        val room = root.optJSONObject("room") ?: return
                        val rid = room.optString("roomId", "")
                        val count = room.optInt("participantCount", 1)
                        if (rid.isEmpty()) return
                        activeRoomsByChannel[groupNo] = GroupRoomSnapshot(rid, groupNo, groupName, callType, count)
                        mainHandler.post {
                            EnpuGroupCallActivity.start(
                                context,
                                roomId = rid,
                                channelId = groupNo,
                                groupName = groupName,
                                callType = callType,
                                isIncoming = false,
                                participantCount = count
                            )
                        }
                    }
                } catch (_: Throwable) {
                    showToast("创建群通话房间异常")
                }
            }
        })
    }

    /**
     * 检测前台是否在群聊会话中，实时拉取并展示顶部「正在通话中 · 点击加入」横幅
     */
    private fun syncCurrentGroupChatBanner() {
        val chattingId = try {
            WKUIKitApplication.getInstance().chattingChannelID?.trim().orEmpty()
        } catch (_: Throwable) {
            ""
        }
        if (chattingId.isEmpty() || activeGroupRoomId.isNotEmpty()) {
            mainHandler.post { removeGroupBannerFromCurrentActivity() }
            return
        }
        val groupChannel = try {
            WKIM.getInstance().channelManager.getChannel(chattingId, WKChannelType.GROUP)
        } catch (_: Throwable) {
            null
        }
        if (groupChannel == null) {
            mainHandler.post { removeGroupBannerFromCurrentActivity() }
            return
        }

        val origin = getApiOrigin()
        val uid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        if (origin.isEmpty() || uid.isEmpty() || token.isEmpty()) return

        val req = Request.Builder()
            .url("$origin/v1/rtc/rooms/active?channel_id=${Uri.encode(chattingId)}&uid=${Uri.encode(uid)}")
            .header("token", token)
            .header("X-RTC-UID", uid)
            .get()
            .build()

        httpClient.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {}
            override fun onResponse(call: Call, response: Response) {
                try {
                    response.use { resp ->
                        if (!resp.isSuccessful) return
                        val obj = JSONObject(resp.body?.string().orEmpty())
                        if (obj.optBoolean("hasActive", false)) {
                            val r = obj.optJSONObject("room")
                            if (r != null && r.optString("roomId").isNotEmpty()) {
                                activeRoomsByChannel[chattingId] = GroupRoomSnapshot(
                                    roomId = r.optString("roomId"),
                                    channelId = chattingId,
                                    groupName = r.optString("groupName", groupChannel.channelName ?: "群聊通话"),
                                    callType = if (r.optString("callType") == "video") "video" else "audio",
                                    participantCount = r.optInt("participantCount", 1)
                                )
                            }
                        } else {
                            activeRoomsByChannel.remove(chattingId)
                        }
                        mainHandler.post { renderGroupBannerIfApplicable(chattingId) }
                    }
                } catch (_: Throwable) {
                }
            }
        })
    }

    private fun renderGroupBannerIfApplicable(channelId: String) {
        val act = try {
            ActManagerUtils.getInstance().currentActivity as? Activity
        } catch (_: Throwable) {
            null
        } ?: return
        if (act.isFinishing || act is EnpuGroupCallActivity || act is EnpuCallActivity) return
        val chattingId = try {
            WKUIKitApplication.getInstance().chattingChannelID?.trim().orEmpty()
        } catch (_: Throwable) {
            ""
        }
        val snap = activeRoomsByChannel[channelId]
        if (chattingId != channelId || snap == null || activeGroupRoomId.isNotEmpty()) {
            removeGroupBannerFromCurrentActivity()
            return
        }

        val contentRoot = act.findViewById<ViewGroup>(android.R.id.content) ?: return
        val existing = contentRoot.findViewWithTag<View>(GROUP_BANNER_TAG)
        if (existing != null) {
            contentRoot.removeView(existing)
        }

        val density = act.resources.displayMetrics.density
        fun dp(v: Int) = (v * density).toInt()

        val bar = LinearLayout(act).apply {
            tag = GROUP_BANNER_TAG
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), dp(9), dp(12), dp(9))
            background = GradientDrawable().apply {
                setColor(Color.parseColor("#4A90E2"))
                cornerRadius = dp(22).toFloat()
            }
            elevation = dp(6).toFloat()
            val lp = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.CENTER_HORIZONTAL
            ).apply {
                topMargin = dp(84)
            }
            layoutParams = lp

            val label = TextView(act).apply {
                val typeTxt = if (snap.callType == "video") "视频" else "语音"
                text = "🔊 群${typeTxt}通话进行中（${snap.participantCount}人）"
                setTextColor(Color.WHITE)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
                typeface = Typeface.DEFAULT_BOLD
            }
            val joinBtn = TextView(act).apply {
                text = "加入"
                setTextColor(Color.parseColor("#2B6CB0"))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
                typeface = Typeface.DEFAULT_BOLD
                setPadding(dp(10), dp(4), dp(10), dp(4))
                background = GradientDrawable().apply {
                    setColor(Color.WHITE)
                    cornerRadius = dp(14).toFloat()
                }
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply {
                    leftMargin = dp(10)
                }
            }
            addView(label)
            addView(joinBtn)
            setOnClickListener {
                EnpuGroupCallActivity.start(
                    act,
                    roomId = snap.roomId,
                    channelId = snap.channelId,
                    groupName = snap.groupName,
                    callType = snap.callType,
                    isIncoming = false,
                    participantCount = snap.participantCount
                )
            }
        }
        contentRoot.addView(bar)
    }

    private fun removeGroupBannerFromCurrentActivity() {
        val act = try {
            ActManagerUtils.getInstance().currentActivity as? Activity
        } catch (_: Throwable) {
            null
        } ?: return
        val contentRoot = act.findViewById<ViewGroup>(android.R.id.content) ?: return
        val existing = contentRoot.findViewWithTag<View>(GROUP_BANNER_TAG)
        if (existing != null) {
            contentRoot.removeView(existing)
        }
    }

    /**
     * 仅主叫向单聊会话写入一条标准文本通话摘要（与 Web / 桌面端格式 100% 一致）
     */
    private fun sendCallerSummary(callId: String, peerUid: String, callType: String, detail: String) {
        if (callId.isEmpty() || peerUid.isEmpty()) return
        synchronized(lock) {
            if (summarySentForCallId == callId) return
            summarySentForCallId = callId
        }
        val prefix = if (callType == "video") "[视频通话]" else "[语音通话]"
        val text = "$prefix $detail"
        mainHandler.post {
            try {
                val channel = WKIM.getInstance().channelManager.getChannel(peerUid, WKChannelType.PERSONAL)
                    ?: WKChannel(peerUid, WKChannelType.PERSONAL)
                WKIM.getInstance().msgManager.send(WKTextContent(text), channel)
            } catch (e: Throwable) {
                Log.w(TAG, "发送通话摘要消息失败: ${e.message}")
            }
        }
    }

    fun formatDuration(sec: Int): String {
        val safeSec = if (sec < 0) 0 else sec
        val m = safeSec / 60
        val s = safeSec % 60
        return String.format("%02d:%02d", m, s)
    }

    private fun showToast(msg: String) {
        mainHandler.post {
            try {
                WKToastUtils.getInstance().showToastNormal(msg)
            } catch (_: Throwable) {
            }
        }
    }
}
