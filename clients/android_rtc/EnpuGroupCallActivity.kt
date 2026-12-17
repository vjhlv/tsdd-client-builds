package com.test.demo2

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.Ringtone
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import com.chat.base.config.WKConfig
import com.chat.base.utils.WKToastUtils

/**
 * 恩普内部通信（方案B · 雾光淡蓝 #4A90E2）Android 原生多人语音/视频会议室容器
 * - 支持锁屏亮屏原生群来电全屏振铃（拒绝/接听）
 * - 接听或主叫进入后自动配置 AudioManager.MODE_IN_COMMUNICATION 与扬声器/听筒原生切换
 * - 内嵌硬件加速 WebView 渲染统一 LiveKit SFU 九宫格/主讲人/屏幕共享观看界面，自动放行 WebRTC 音视频采集权限
 */
class EnpuGroupCallActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_ROOM_ID = "enpu_group_room_id"
        const val EXTRA_CHANNEL_ID = "enpu_group_channel_id"
        const val EXTRA_GROUP_NAME = "enpu_group_name"
        const val EXTRA_CALL_TYPE = "enpu_group_call_type"
        const val EXTRA_IS_INCOMING = "enpu_group_is_incoming"
        const val EXTRA_CALLER_NAME = "enpu_group_caller_name"
        const val EXTRA_PARTICIPANT_COUNT = "enpu_group_participant_count"

        private const val REQ_MEDIA_PERMS = 9521

        @Volatile
        var activeInstance: EnpuGroupCallActivity? = null

        fun buildIntent(
            context: Context,
            roomId: String,
            channelId: String,
            groupName: String,
            callType: String,
            isIncoming: Boolean,
            callerName: String = "",
            participantCount: Int = 1
        ): Intent {
            return Intent(context, EnpuGroupCallActivity::class.java).apply {
                putExtra(EXTRA_ROOM_ID, roomId)
                putExtra(EXTRA_CHANNEL_ID, channelId)
                putExtra(EXTRA_GROUP_NAME, groupName)
                putExtra(EXTRA_CALL_TYPE, callType)
                putExtra(EXTRA_IS_INCOMING, isIncoming)
                putExtra(EXTRA_CALLER_NAME, callerName)
                putExtra(EXTRA_PARTICIPANT_COUNT, participantCount)
            }
        }

        fun start(
            context: Context,
            roomId: String,
            channelId: String,
            groupName: String,
            callType: String,
            isIncoming: Boolean,
            callerName: String = "",
            participantCount: Int = 1
        ) {
            val intent = buildIntent(
                context,
                roomId,
                channelId,
                groupName,
                callType,
                isIncoming,
                callerName,
                participantCount
            )
            if (context !is Activity) {
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            intent.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
            context.startActivity(intent)
        }
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private var roomId: String = ""
    private var channelId: String = ""
    private var groupName: String = ""
    private var callType: String = "audio"
    private var isIncoming: Boolean = false
    private var callerName: String = ""
    private var participantCount: Int = 1
    private var inRoomMode: Boolean = false

    private var rootFrame: FrameLayout? = null
    private var ringingLayer: View? = null
    private var webView: WebView? = null
    private var ringtone: Ringtone? = null
    private var vibrator: Vibrator? = null
    private var audioManager: AudioManager? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        activeInstance = this

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        }
        window.addFlags(
            WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON or
                @Suppress("DEPRECATION") WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
                @Suppress("DEPRECATION") WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
        )
        window.statusBarColor = Color.parseColor("#0D1520")
        window.navigationBarColor = Color.parseColor("#0D1520")

        roomId = intent?.getStringExtra(EXTRA_ROOM_ID).orEmpty().trim()
        channelId = intent?.getStringExtra(EXTRA_CHANNEL_ID).orEmpty().trim()
        groupName = intent?.getStringExtra(EXTRA_GROUP_NAME).orEmpty().ifBlank { "群聊通话" }
        callType = if (intent?.getStringExtra(EXTRA_CALL_TYPE) == "video") "video" else "audio"
        isIncoming = intent?.getBooleanExtra(EXTRA_IS_INCOMING, false) ?: false
        callerName = intent?.getStringExtra(EXTRA_CALLER_NAME).orEmpty().ifBlank { "同事" }
        participantCount = intent?.getIntExtra(EXTRA_PARTICIPANT_COUNT, 1) ?: 1

        if (roomId.isEmpty()) {
            finish()
            return
        }

        audioManager = getSystemService(Context.AUDIO_SERVICE) as? AudioManager

        val container = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor("#0D1520"))
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
        }
        rootFrame = container
        setContentView(container)

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (inRoomMode) {
                    WKToastUtils.getInstance().showToastNormal("请点击底部红色离开按钮退出通话")
                } else {
                    rejectAndFinish()
                }
            }
        })

        if (isIncoming) {
            showRingingUi()
            startRinging()
        } else {
            EnpuRtcManager.markEnteredGroupRoom(roomId, channelId)
            requestPermissionsAndEnterRoom()
        }
    }

    fun dismissIfRinging(targetRoomId: String) {
        mainHandler.post {
            if (!inRoomMode && (targetRoomId.isEmpty() || targetRoomId == roomId)) {
                stopRinging()
                finish()
            }
        }
    }

    private fun dp(v: Int): Int {
        return TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            v.toFloat(),
            resources.displayMetrics
        ).toInt()
    }

    private fun showRingingUi() {
        val root = rootFrame ?: return
        val layer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setBackgroundColor(Color.parseColor("#111D2E"))
            setPadding(dp(28), dp(72), dp(28), dp(48))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        }

        val badge = TextView(this).apply {
            text = if (callType == "video") "恩普群视频通话邀请" else "恩普群语音通话邀请"
            setTextColor(Color.parseColor("#93C5FD"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setPadding(dp(14), dp(6), dp(14), dp(6))
            background = GradientDrawable().apply {
                setColor(Color.parseColor("#223855"))
                cornerRadius = dp(20).toFloat()
            }
        }
        layer.addView(badge)

        val avatar = TextView(this).apply {
            text = groupName.take(1)
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 34f)
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.parseColor("#4A90E2"))
            }
            layoutParams = LinearLayout.LayoutParams(dp(96), dp(96)).apply {
                topMargin = dp(42)
            }
        }
        layer.addView(avatar)

        val titleTv = TextView(this).apply {
            text = groupName
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 22f)
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = dp(20)
            }
        }
        layer.addView(titleTv)

        val subTv = TextView(this).apply {
            val typeLabel = if (callType == "video") "视频" else "语音"
            text = "$callerName 邀请您加入群${typeLabel}通话（当前 ${participantCount} 人）"
            setTextColor(Color.parseColor("#CBD5E1"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = dp(10)
            }
        }
        layer.addView(subTv)

        val spacer = View(this).apply {
            layoutParams = LinearLayout.LayoutParams(1, 0, 1f)
        }
        layer.addView(spacer)

        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            )
        }

        val rejectBtn = buildCircleAction("拒绝", Color.parseColor("#EF4444")) {
            rejectAndFinish()
        }
        val acceptBtn = buildCircleAction("接听", Color.parseColor("#22C55E")) {
            stopRinging()
            EnpuRtcManager.cancelGroupIncomingNotification()
            EnpuRtcManager.markEnteredGroupRoom(roomId, channelId)
            requestPermissionsAndEnterRoom()
        }

        val gap = View(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(64), 1)
        }
        btnRow.addView(rejectBtn)
        btnRow.addView(gap)
        btnRow.addView(acceptBtn)
        layer.addView(btnRow)

        ringingLayer = layer
        root.addView(layer)
    }

    private fun buildCircleAction(label: String, bgColor: Int, onClick: () -> Unit): LinearLayout {
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            val circle = TextView(this@EnpuGroupCallActivity).apply {
                text = if (label == "接听") "接听" else "挂断"
                setTextColor(Color.WHITE)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
                typeface = Typeface.DEFAULT_BOLD
                gravity = Gravity.CENTER
                background = GradientDrawable().apply {
                    shape = GradientDrawable.OVAL
                    setColor(bgColor)
                }
                layoutParams = LinearLayout.LayoutParams(dp(68), dp(68))
                setOnClickListener { onClick() }
            }
            val caption = TextView(this@EnpuGroupCallActivity).apply {
                text = label
                setTextColor(Color.parseColor("#E2E8F0"))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply {
                    topMargin = dp(10)
                }
            }
            addView(circle)
            addView(caption)
        }
    }

    private fun rejectAndFinish() {
        stopRinging()
        EnpuRtcManager.cancelGroupIncomingNotification()
        EnpuRtcManager.rejectGroupInvite(roomId)
        finish()
    }

    private fun startRinging() {
        try {
            val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
            ringtone = RingtoneManager.getRingtone(applicationContext, uri)?.apply {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                    isLooping = true
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
                    audioAttributes = AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build()
                }
                play()
            }
        } catch (_: Throwable) {
        }
        try {
            @Suppress("DEPRECATION")
            vibrator = getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
            val pattern = longArrayOf(0, 500, 600, 500)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                vibrator?.vibrate(VibrationEffect.createWaveform(pattern, 0))
            } else {
                @Suppress("DEPRECATION")
                vibrator?.vibrate(pattern, 0)
            }
        } catch (_: Throwable) {
        }
    }

    private fun stopRinging() {
        try {
            ringtone?.stop()
        } catch (_: Throwable) {
        }
        ringtone = null
        try {
            vibrator?.cancel()
        } catch (_: Throwable) {
        }
        vibrator = null
    }

    private fun requestPermissionsAndEnterRoom() {
        val needed = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (callType == "video") {
            needed.add(Manifest.permission.CAMERA)
        }
        val missing = needed.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isEmpty()) {
            enterWebRtcRoom()
        } else {
            ActivityCompat.requestPermissions(this, missing.toTypedArray(), REQ_MEDIA_PERMS)
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_MEDIA_PERMS) {
            val micGranted = ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.RECORD_AUDIO
            ) == PackageManager.PERMISSION_GRANTED
            if (!micGranted) {
                WKToastUtils.getInstance().showToastNormal("未授权麦克风，将以听讲模式加入通话")
            }
            enterWebRtcRoom()
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun enterWebRtcRoom() {
        if (inRoomMode) return
        inRoomMode = true
        stopRinging()
        EnpuRtcManager.cancelGroupIncomingNotification()

        ringingLayer?.let { rootFrame?.removeView(it) }
        ringingLayer = null

        configureCommunicationAudio(speakerOn = true)

        val origin = EnpuRtcManager.getApiOrigin()
        val uid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        val myName = EnpuRtcManager.getDisplayNameForBridge()

        val roomUrl = "$origin/rtc-web/?room_id=${Uri.encode(roomId)}" +
            "&channel_id=${Uri.encode(channelId)}" +
            "&call_type=${Uri.encode(callType)}" +
            "&uid=${Uri.encode(uid)}" +
            "&token=${Uri.encode(token)}" +
            "&name=${Uri.encode(myName)}" +
            "&api=${Uri.encode(origin)}" +
            "&platform=android&embedded=1"

        val wv = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#0D1520"))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                databaseEnabled = true
                mediaPlaybackRequiresUserGesture = false
                useWideViewPort = true
                loadWithOverviewMode = true
                cacheMode = WebSettings.LOAD_DEFAULT
                mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            }
            addJavascriptInterface(EnpuRtcAndroidBridge(), "EnpuRtcAndroidBridge")
            webViewClient = WebViewClient()
            webChromeClient = object : WebChromeClient() {
                override fun onPermissionRequest(request: PermissionRequest?) {
                    mainHandler.post {
                        try {
                            request?.grant(request.resources)
                        } catch (_: Throwable) {
                        }
                    }
                }
            }
        }
        webView = wv
        rootFrame?.addView(wv)
        wv.loadUrl(roomUrl)
    }

    private fun configureCommunicationAudio(speakerOn: Boolean) {
        try {
            val am = audioManager ?: return
            am.mode = AudioManager.MODE_IN_COMMUNICATION
            @Suppress("DEPRECATION")
            am.isSpeakerphoneOn = speakerOn
        } catch (_: Throwable) {
        }
    }

    private fun restoreAudioMode() {
        try {
            val am = audioManager ?: return
            @Suppress("DEPRECATION")
            am.isSpeakerphoneOn = false
            am.mode = AudioManager.MODE_NORMAL
        } catch (_: Throwable) {
        }
    }

    private inner class EnpuRtcAndroidBridge {
        @JavascriptInterface
        fun setSpeakerphone(on: Boolean) {
            mainHandler.post {
                configureCommunicationAudio(on)
            }
        }

        @JavascriptInterface
        fun leaveRoom() {
            mainHandler.post {
                EnpuRtcManager.markLeftGroupRoom(roomId)
                finish()
            }
        }

        @JavascriptInterface
        fun onRoomStateChanged(count: Int) {
            participantCount = count
        }
    }

    override fun onDestroy() {
        stopRinging()
        restoreAudioMode()
        EnpuRtcManager.markLeftGroupRoom(roomId)
        webView?.let { wv ->
            try {
                wv.loadUrl("about:blank")
                wv.removeJavascriptInterface("EnpuRtcAndroidBridge")
                (wv.parent as? ViewGroup)?.removeView(wv)
                wv.destroy()
            } catch (_: Throwable) {
            }
        }
        webView = null
        if (activeInstance === this) {
            activeInstance = null
        }
        super.onDestroy()
    }
}
