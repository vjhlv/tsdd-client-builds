package com.test.demo2

import android.app.Application
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.text.TextUtils
import android.util.Log
import androidx.core.app.NotificationCompat
import com.chat.base.config.WKApiConfig
import com.chat.base.config.WKConfig
import com.chat.base.config.WKConstants
import com.chat.base.endpoint.EndpointCategory
import com.chat.base.endpoint.EndpointManager
import com.chat.base.endpoint.entity.ChatFunctionMenu
import com.chat.base.msg.IConversationContext
import com.chat.base.utils.WKToastUtils
import com.test.ts.R
import com.xinbida.wukongim.WKIM
import com.xinbida.wukongim.entity.WKChannel
import com.xinbida.wukongim.entity.WKChannelType
import com.xinbida.wukongim.msgmodel.WKTextContent
import okhttp3.Call
import okhttp3.Callback
import okhttp3.OkHttpClient
import okhttp3.Request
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
    private const val PING_INTERVAL_MS = 25_000L
    private const val WATCH_INTERVAL_MS = 8_000L
    private const val RECONNECT_MIN_MS = 2_000L
    private const val RECONNECT_MAX_MS = 15_000L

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

        // 注册单聊「语音通话」入口（sort 98），非单聊返回 null 自动隐藏
        em.setMethod(
            EndpointCategory.chatFunction + "_enpuVoiceCall",
            EndpointCategory.chatFunction,
            98
        ) { obj ->
            val ctx = obj as? IConversationContext ?: return@setMethod null
            val channel = ctx.chatChannelInfo ?: return@setMethod null
            if (channel.channelType != WKChannelType.PERSONAL) {
                return@setMethod null
            }
            ChatFunctionMenu(
                "enpuVoiceCall",
                R.drawable.ic_enpu_voice_call,
                "语音通话",
                ChatFunctionMenu.IChatFunctionCLick { conversationContext ->
                    startOutgoingCall(conversationContext, "audio")
                }
            )
        }

        // 注册单聊「视频通话」入口（sort 97），非单聊返回 null 自动隐藏
        em.setMethod(
            EndpointCategory.chatFunction + "_enpuVideoCall",
            EndpointCategory.chatFunction,
            97
        ) { obj ->
            val ctx = obj as? IConversationContext ?: return@setMethod null
            val channel = ctx.chatChannelInfo ?: return@setMethod null
            if (channel.channelType != WKChannelType.PERSONAL) {
                return@setMethod null
            }
            ChatFunctionMenu(
                "enpuVideoCall",
                R.drawable.ic_enpu_video_call,
                "视频通话",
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

    fun isInCall(): Boolean = activeCall != null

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
        if (channel == null || channel.channelType != WKChannelType.PERSONAL) {
            showToast("当前仅支持单聊语音/视频通话")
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
