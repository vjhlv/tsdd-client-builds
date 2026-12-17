package com.test.demo2

import android.Manifest
import android.app.KeyguardManager
import android.content.ContentResolver
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.util.Log
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import com.chat.base.utils.WKToastUtils
import com.test.ts.R
import org.webrtc.AudioSource
import org.webrtc.AudioTrack
import org.webrtc.Camera1Enumerator
import org.webrtc.Camera2Enumerator
import org.webrtc.CameraVideoCapturer
import org.webrtc.DataChannel
import org.webrtc.DefaultVideoDecoderFactory
import org.webrtc.DefaultVideoEncoderFactory
import org.webrtc.EglBase
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RendererCommon
import org.webrtc.RtpReceiver
import org.webrtc.RtpTransceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.SurfaceTextureHelper
import org.webrtc.SurfaceViewRenderer
import org.webrtc.VideoSource
import org.webrtc.VideoTrack
import org.webrtc.audio.JavaAudioDeviceModule
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 恩普内部通信（方案B · 雾光淡蓝）原生 1v1 音视频通话页面
 * - 纯 Kotlin 动态构建 UI，零 XML 布局依赖
 * - 支持锁屏亮屏唤醒、动态权限申请、Unified Plan WebRTC 音视频协商、
 *   pendingCandidates 缓存、静音、免提/听筒切换、前后镜头翻转、振铃音效与通话计时
 */
class EnpuCallActivity : AppCompatActivity(), EnpuRtcManager.CallEventListener {

    companion object {
        private const val TAG = "EnpuCallActivity"
        private const val REQ_CODE_CALL_PERMISSIONS = 20261

        const val EXTRA_CALL_ID = "enpu_call_id"
        const val EXTRA_PEER_UID = "enpu_peer_uid"
        const val EXTRA_PEER_NAME = "enpu_peer_name"
        const val EXTRA_CALL_TYPE = "enpu_call_type"
        const val EXTRA_IS_CALLER = "enpu_is_caller"

        private val COLOR_BG_DEEP = Color.parseColor("#15253A")
        private val COLOR_BG_TOP = Color.parseColor("#1E3554")
        private val COLOR_BG_BOTTOM = Color.parseColor("#0D1827")
        private val COLOR_PRIMARY = Color.parseColor("#4A90E2")
        private val COLOR_ACCEPT = Color.parseColor("#22C55E")
        private val COLOR_HANGUP = Color.parseColor("#EF4444")
        private val COLOR_CTRL_OFF = Color.parseColor("#33FFFFFF")
        private val COLOR_TEXT_SUB = Color.parseColor("#B8D0EE")

        @Volatile
        private var webrtcFactoryInitialized = false
    }

    private var callId: String = ""
    private var peerUid: String = ""
    private var peerName: String = ""
    private var callType: String = "audio"
    private var isCaller: Boolean = false

    private val mainHandler = Handler(Looper.getMainLooper())
    private val rtcExecutor = Executors.newSingleThreadExecutor()
    private val isReleased = AtomicBoolean(false)

    // UI 组件
    private lateinit var rootLayout: FrameLayout
    private lateinit var remoteRenderer: SurfaceViewRenderer
    private lateinit var localRenderer: SurfaceViewRenderer
    private lateinit var infoContainer: LinearLayout
    private lateinit var avatarView: TextView
    private lateinit var nameView: TextView
    private lateinit var statusView: TextView
    private lateinit var incomingControls: LinearLayout
    private lateinit var activeControls: LinearLayout
    private lateinit var muteBtnCircle: TextView
    private lateinit var muteBtnLabel: TextView
    private lateinit var speakerBtnCircle: TextView
    private lateinit var speakerBtnLabel: TextView
    private var switchCamWrapper: LinearLayout? = null
    private lateinit var hangupBtnLabel: TextView

    // 通话与媒体状态
    private var isMuted = false
    private var isSpeakerOn = false
    private var isFrontCamera = true
    private var isConnected = false
    private var elapsedSec = 0
    private var remoteVideoAttached = false
    private var pendingAcceptPermission = false

    // WebRTC 对象（仅在 rtcExecutor 串行访问）
    private var eglBase: EglBase? = null
    private var audioDeviceModule: JavaAudioDeviceModule? = null
    private var peerConnectionFactory: PeerConnectionFactory? = null
    private var peerConnection: PeerConnection? = null
    private var audioSource: AudioSource? = null
    private var localAudioTrack: AudioTrack? = null
    private var videoSource: VideoSource? = null
    private var localVideoTrack: VideoTrack? = null
    private var remoteVideoTrack: VideoTrack? = null
    private var videoCapturer: CameraVideoCapturer? = null
    private var surfaceTextureHelper: SurfaceTextureHelper? = null
    private var isRemoteDescriptionSet = false
    private val pendingCandidates = mutableListOf<IceCandidate>()
    private var deferredOffer: SessionDescription? = null
    private var localRenderersReady = false

    // 音频路由与振铃
    private var audioManager: AudioManager? = null
    private var savedAudioMode: Int = AudioManager.MODE_NORMAL
    private var savedSpeakerphoneOn: Boolean = false
    private var audioFocusRequest: AudioFocusRequest? = null
    private var ringPlayer: MediaPlayer? = null

    private val durationRunnable = object : Runnable {
        override fun run() {
            if (!isConnected || isReleased.get()) return
            elapsedSec += 1
            EnpuRtcManager.updateCallElapsed(callId, elapsedSec)
            statusView.text = EnpuRtcManager.formatDuration(elapsedSec)
            mainHandler.postDelayed(this, 1000L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setupWindowFlags()
        supportActionBar?.hide()

        callId = intent.getStringExtra(EXTRA_CALL_ID).orEmpty()
        peerUid = intent.getStringExtra(EXTRA_PEER_UID).orEmpty()
        peerName = intent.getStringExtra(EXTRA_PEER_NAME).orEmpty().ifBlank { peerUid }
        callType = if (intent.getStringExtra(EXTRA_CALL_TYPE) == "video") "video" else "audio"
        isCaller = intent.getBooleanExtra(EXTRA_IS_CALLER, false)
        isSpeakerOn = (callType == "video")

        if (callId.isEmpty() || EnpuRtcManager.getActiveCall(callId) == null) {
            finish()
            return
        }

        audioManager = getSystemService(Context.AUDIO_SERVICE) as? AudioManager
        savedAudioMode = audioManager?.mode ?: AudioManager.MODE_NORMAL
        @Suppress("DEPRECATION")
        savedSpeakerphoneOn = audioManager?.isSpeakerphoneOn ?: false

        buildUi()
        setupBackPressGuard()

        // 绑定信令监听器（如通话在启动瞬间已被取消/他端处理则立即退出）
        if (!EnpuRtcManager.attachListener(callId, this)) {
            finish()
            return
        }

        if (isCaller) {
            statusView.text = "正在等待对方接听..."
            showActiveControlMode(isCallingStage = true)
            checkAndStartCallerFlow()
        } else {
            statusView.text = if (callType == "video") "邀请您进行视频通话" else "邀请您进行语音通话"
            showIncomingControlMode()
            startRingtone(isIncoming = true)
        }
    }

    private fun setupWindowFlags() {
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
            try {
                val km = getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
                km?.requestDismissKeyguard(this, null)
            } catch (_: Throwable) {
            }
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(
                WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
                    WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON or
                    WindowManager.LayoutParams.FLAG_DISMISS_KEYGUARD
            )
        }
        window.statusBarColor = COLOR_BG_TOP
        window.navigationBarColor = COLOR_BG_BOTTOM
    }

    private fun setupBackPressGuard() {
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                showToast("请点击挂断按钮结束通话")
            }
        })
    }

    private fun buildUi() {
        rootLayout = FrameLayout(this).apply {
            background = GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM,
                intArrayOf(COLOR_BG_TOP, COLOR_BG_DEEP, COLOR_BG_BOTTOM)
            )
            fitsSystemWindows = true
        }

        // 1. 远端全屏视频渲染层
        remoteRenderer = SurfaceViewRenderer(this).apply {
            visibility = View.GONE
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        }
        rootLayout.addView(remoteRenderer)

        // 2. 本地右上角小窗视频渲染层（setZOrderMediaOverlay 保证叠加在远端画面上方）
        localRenderer = SurfaceViewRenderer(this).apply {
            visibility = View.GONE
            setZOrderMediaOverlay(true)
            layoutParams = FrameLayout.LayoutParams(dp(108), dp(156)).apply {
                gravity = Gravity.TOP or Gravity.END
                topMargin = dp(52)
                marginEnd = dp(16)
            }
        }
        rootLayout.addView(localRenderer)

        // 3. 顶部/中部通话信息区（头像、姓名、状态/计时器）
        infoContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
                topMargin = dp(96)
            }
            setPadding(dp(24), 0, dp(24), 0)
        }

        val initialChar = peerName.trim().firstOrNull()?.uppercaseChar()?.toString() ?: "恩"
        avatarView = TextView(this).apply {
            text = initialChar
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 36f)
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(COLOR_PRIMARY)
                setStroke(dp(3), Color.parseColor("#66FFFFFF"))
            }
            layoutParams = LinearLayout.LayoutParams(dp(96), dp(96))
        }
        infoContainer.addView(avatarView)

        nameView = TextView(this).apply {
            text = peerName
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 24f)
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = dp(18)
            }
        }
        infoContainer.addView(nameView)

        val callBadge = TextView(this).apply {
            text = if (callType == "video") "恩普安全视频通话" else "恩普安全语音通话"
            setTextColor(Color.parseColor("#8AB4E8"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = dp(6)
            }
        }
        infoContainer.addView(callBadge)

        statusView = TextView(this).apply {
            text = ""
            setTextColor(COLOR_TEXT_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = dp(12)
            }
        }
        infoContainer.addView(statusView)
        rootLayout.addView(infoContainer)

        // 4. 底部操作栏容器
        val bottomContainer = FrameLayout(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                gravity = Gravity.BOTTOM
                bottomMargin = dp(44)
            }
            setPadding(dp(24), dp(16), dp(24), dp(8))
        }

        // 4a. 被叫来电操作栏（拒绝 / 接听）
        incomingControls = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT
            )
            visibility = View.GONE
        }

        val rejectBtn = createRoundActionButton(
            symbol = "挂断",
            label = "拒绝",
            bgColor = COLOR_HANGUP,
            sizeDp = 72
        ) {
            stopRingtone()
            EnpuRtcManager.rejectCall(callId, "rejected")
            releaseAndFinish()
        }
        val acceptBtn = createRoundActionButton(
            symbol = "接听",
            label = "接听",
            bgColor = COLOR_ACCEPT,
            sizeDp = 72
        ) {
            onAcceptClicked()
        }
        incomingControls.addView(rejectBtn.first, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        incomingControls.addView(acceptBtn.first, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        bottomContainer.addView(incomingControls)

        // 4b. 呼叫中/通话中操作栏（静音 / 免提 / 翻转镜头 + 挂断）
        activeControls = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT
            )
            visibility = View.GONE
        }

        val togglesRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                bottomMargin = dp(28)
            }
        }

        val muteBtn = createRoundActionButton(
            symbol = "麦",
            label = "静音",
            bgColor = COLOR_CTRL_OFF,
            sizeDp = 58
        ) {
            toggleMute()
        }
        muteBtnCircle = muteBtn.second
        muteBtnLabel = muteBtn.third
        togglesRow.addView(muteBtn.first, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))

        val speakerBtn = createRoundActionButton(
            symbol = if (isSpeakerOn) "免提" else "听筒",
            label = if (isSpeakerOn) "免提" else "听筒",
            bgColor = if (isSpeakerOn) COLOR_PRIMARY else COLOR_CTRL_OFF,
            sizeDp = 58
        ) {
            toggleSpeaker()
        }
        speakerBtnCircle = speakerBtn.second
        speakerBtnLabel = speakerBtn.third
        togglesRow.addView(speakerBtn.first, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))

        if (callType == "video") {
            val switchBtn = createRoundActionButton(
                symbol = "翻转",
                label = "翻转镜头",
                bgColor = COLOR_CTRL_OFF,
                sizeDp = 58
            ) {
                switchCamera()
            }
            switchCamWrapper = switchBtn.first
            togglesRow.addView(switchBtn.first, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        }
        activeControls.addView(togglesRow)

        val hangupBtn = createRoundActionButton(
            symbol = "挂断",
            label = "挂断",
            bgColor = COLOR_HANGUP,
            sizeDp = 72
        ) {
            stopRingtone()
            EnpuRtcManager.hangupCall(callId, "hangup", sendSummary = true)
            releaseAndFinish()
        }
        hangupBtnLabel = hangupBtn.third
        activeControls.addView(hangupBtn.first)

        bottomContainer.addView(activeControls)
        rootLayout.addView(bottomContainer)
        setContentView(rootLayout)
    }

    private fun createRoundActionButton(
        symbol: String,
        label: String,
        bgColor: Int,
        sizeDp: Int,
        onClick: () -> Unit
    ): Triple<LinearLayout, TextView, TextView> {
        val wrapper = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
        }
        val circle = TextView(this).apply {
            text = symbol
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, if (sizeDp >= 70) 16f else 14f)
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            background = makeCircleDrawable(bgColor)
            layoutParams = LinearLayout.LayoutParams(dp(sizeDp), dp(sizeDp))
            setOnClickListener { onClick() }
        }
        val tvLabel = TextView(this).apply {
            text = label
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = dp(8)
            }
        }
        wrapper.addView(circle)
        wrapper.addView(tvLabel)
        return Triple(wrapper, circle, tvLabel)
    }

    private fun makeCircleDrawable(color: Int): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(color)
        }
    }

    private fun showIncomingControlMode() {
        incomingControls.visibility = View.VISIBLE
        activeControls.visibility = View.GONE
    }

    private fun showActiveControlMode(isCallingStage: Boolean) {
        incomingControls.visibility = View.GONE
        activeControls.visibility = View.VISIBLE
        hangupBtnLabel.text = if (isCallingStage) "取消" else "挂断"
    }

    private fun updateVideoHeaderLayout(inVideoConnected: Boolean) {
        val lp = infoContainer.layoutParams as FrameLayout.LayoutParams
        if (inVideoConnected) {
            avatarView.visibility = View.GONE
            lp.topMargin = dp(20)
            infoContainer.gravity = Gravity.START
            nameView.gravity = Gravity.START
            statusView.gravity = Gravity.START
        } else {
            avatarView.visibility = View.VISIBLE
            lp.topMargin = dp(96)
            infoContainer.gravity = Gravity.CENTER_HORIZONTAL
            nameView.gravity = Gravity.CENTER
            statusView.gravity = Gravity.CENTER
        }
        infoContainer.layoutParams = lp
    }

    private fun requiredPermissions(): Array<String> {
        return if (callType == "video") {
            arrayOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.CAMERA)
        } else {
            arrayOf(Manifest.permission.RECORD_AUDIO)
        }
    }

    private fun missingPermissions(): List<String> {
        return requiredPermissions().filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }
    }

    private fun hasPermission(permission: String): Boolean {
        return ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED
    }

    private fun checkAndStartCallerFlow() {
        val missing = missingPermissions()
        if (missing.isEmpty()) {
            startCallerAfterPermission()
        } else {
            ActivityCompat.requestPermissions(this, missing.toTypedArray(), REQ_CODE_CALL_PERMISSIONS)
        }
    }

    private fun onAcceptClicked() {
        stopRingtone()
        EnpuRtcManager.cancelIncomingNotification()
        val missing = missingPermissions()
        if (missing.isEmpty()) {
            startCalleeAcceptFlow()
        } else {
            pendingAcceptPermission = true
            ActivityCompat.requestPermissions(this, missing.toTypedArray(), REQ_CODE_CALL_PERMISSIONS)
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQ_CODE_CALL_PERMISSIONS) return

        val audioGranted = hasPermission(Manifest.permission.RECORD_AUDIO)
        if (!audioGranted) {
            showToast("需要麦克风权限才能进行通话")
            if (isCaller) {
                EnpuRtcManager.abortUninvitedCall(callId)
            } else {
                EnpuRtcManager.rejectCall(callId, "media_denied")
            }
            releaseAndFinish()
            return
        }

        if (callType == "video" && !hasPermission(Manifest.permission.CAMERA)) {
            showToast("未授予摄像头权限，将仅开启麦克风参与通话")
        }

        if (isCaller) {
            startCallerAfterPermission()
        } else if (pendingAcceptPermission) {
            pendingAcceptPermission = false
            startCalleeAcceptFlow()
        }
    }

    private fun startCallerAfterPermission() {
        if (isReleased.get()) return
        val allowVideo = callType == "video" && hasPermission(Manifest.permission.CAMERA)
        rtcExecutor.execute {
            if (isReleased.get()) return@execute
            try {
                initWebRtcCoreLocked(enableVideo = allowVideo)
            } catch (e: Throwable) {
                Log.e(TAG, "初始化本地媒体失败: ${e.message}", e)
                runOnUiThread {
                    showToast("初始化音视频设备失败")
                    EnpuRtcManager.abortUninvitedCall(callId)
                    releaseAndFinish()
                }
                return@execute
            }

            val sent = EnpuRtcManager.sendInvite(callId)
            runOnUiThread {
                if (!sent) {
                    showToast("呼叫发送失败，请检查网络连接")
                    EnpuRtcManager.abortUninvitedCall(callId)
                    releaseAndFinish()
                } else {
                    startRingtone(isIncoming = false)
                }
            }
        }
    }

    private fun startCalleeAcceptFlow() {
        if (isReleased.get()) return
        showActiveControlMode(isCallingStage = false)
        statusView.text = "正在建立连接..."
        configureCallAudioMode()

        val allowVideo = callType == "video" && hasPermission(Manifest.permission.CAMERA)
        EnpuRtcManager.fetchIceServers { iceServers ->
            rtcExecutor.execute {
                if (isReleased.get()) return@execute
                try {
                    initWebRtcCoreLocked(enableVideo = allowVideo)
                    createPeerConnectionLocked(iceServers)
                    val ok = EnpuRtcManager.sendAccept(callId)
                    if (!ok) {
                        runOnUiThread {
                            showToast("接听失败，信令连接已断开")
                            EnpuRtcManager.hangupCall(callId, "accept_send_failed", sendSummary = false)
                            releaseAndFinish()
                        }
                        return@execute
                    }
                    // 若 Offer 已提前到达，立即进入应答协商
                    val queuedOffer = deferredOffer
                    if (queuedOffer != null) {
                        deferredOffer = null
                        handleRemoteOfferLocked(queuedOffer)
                    }
                } catch (e: Throwable) {
                    Log.e(TAG, "被叫建连失败: ${e.message}", e)
                    runOnUiThread {
                        showToast("建立通话连接失败")
                        EnpuRtcManager.hangupCall(callId, "setup_failed", sendSummary = false)
                        releaseAndFinish()
                    }
                }
            }
        }
    }

    private fun initWebRtcCoreLocked(enableVideo: Boolean) {
        if (peerConnectionFactory != null) return
        if (!webrtcFactoryInitialized) {
            val initOptions = PeerConnectionFactory.InitializationOptions.builder(applicationContext)
                .setEnableInternalTracer(false)
                .createInitializationOptions()
            PeerConnectionFactory.initialize(initOptions)
            webrtcFactoryInitialized = true
        }

        val egl = EglBase.create()
        eglBase = egl

        val adm = JavaAudioDeviceModule.builder(applicationContext)
            .createAudioDeviceModule()
        audioDeviceModule = adm

        val encoderFactory = DefaultVideoEncoderFactory(egl.eglBaseContext, true, true)
        val decoderFactory = DefaultVideoDecoderFactory(egl.eglBaseContext)

        val factory = PeerConnectionFactory.builder()
            .setAudioDeviceModule(adm)
            .setVideoEncoderFactory(encoderFactory)
            .setVideoDecoderFactory(decoderFactory)
            .createPeerConnectionFactory()
        peerConnectionFactory = factory

        // 初始化渲染器（在主线程同步完成 init，确保在 startCapture / addSink 之前就绪）
        if (callType == "video" && !localRenderersReady) {
            localRenderersReady = true
            val latch = CountDownLatch(1)
            runOnUiThread {
                try {
                    if (!isReleased.get()) {
                        remoteRenderer.init(egl.eglBaseContext, null)
                        remoteRenderer.setScalingType(RendererCommon.ScalingType.SCALE_ASPECT_FILL)
                        remoteRenderer.setEnableHardwareScaler(true)
                        remoteRenderer.setMirror(false)

                        localRenderer.init(egl.eglBaseContext, null)
                        localRenderer.setScalingType(RendererCommon.ScalingType.SCALE_ASPECT_FILL)
                        localRenderer.setEnableHardwareScaler(true)
                        localRenderer.setMirror(isFrontCamera)
                        localRenderer.setZOrderMediaOverlay(true)
                    }
                } catch (e: Throwable) {
                    Log.w(TAG, "初始化视频渲染视图异常: ${e.message}")
                } finally {
                    latch.countDown()
                }
            }
            try {
                latch.await(1500L, TimeUnit.MILLISECONDS)
            } catch (_: InterruptedException) {
            }
        }

        // 创建本地音频轨道
        val aSource = factory.createAudioSource(MediaConstraints())
        audioSource = aSource
        val aTrack = factory.createAudioTrack("ARDAMSa0", aSource)
        aTrack.setEnabled(!isMuted)
        localAudioTrack = aTrack

        // 创建本地视频轨道（使用 Camera2Enumerator，兼容不支持设备回退 Camera1Enumerator）
        if (enableVideo) {
            val capturer = createCameraCapturer()
            if (capturer != null) {
                videoCapturer = capturer
                val helper = SurfaceTextureHelper.create("EnpuCaptureThread", egl.eglBaseContext)
                surfaceTextureHelper = helper
                val vSource = factory.createVideoSource(capturer.isScreencast)
                videoSource = vSource
                capturer.initialize(helper, applicationContext, vSource.capturerObserver)
                try {
                    capturer.startCapture(1280, 720, 24)
                } catch (_: Throwable) {
                    try {
                        capturer.startCapture(640, 480, 24)
                    } catch (_: Throwable) {
                    }
                }
                val vTrack = factory.createVideoTrack("ARDAMSv0", vSource)
                vTrack.setEnabled(true)
                vTrack.addSink(localRenderer)
                localVideoTrack = vTrack
                runOnUiThread {
                    if (!isReleased.get()) {
                        localRenderer.visibility = View.VISIBLE
                    }
                }
            } else {
                runOnUiThread {
                    switchCamWrapper?.visibility = View.GONE
                    showToast("未检测到可用摄像头，将以语音方式继续")
                }
            }
        }
    }

    private fun createCameraCapturer(): CameraVideoCapturer? {
        val enumerator = if (Camera2Enumerator.isSupported(this)) {
            Camera2Enumerator(this)
        } else {
            Camera1Enumerator(false)
        }
        val names = enumerator.deviceNames
        // 优先选择前置摄像头
        for (name in names) {
            if (enumerator.isFrontFacing(name)) {
                val capturer = enumerator.createCapturer(name, null)
                if (capturer != null) {
                    isFrontCamera = true
                    return capturer
                }
            }
        }
        for (name in names) {
            val capturer = enumerator.createCapturer(name, null)
            if (capturer != null) {
                isFrontCamera = enumerator.isFrontFacing(name)
                return capturer
            }
        }
        return null
    }

    private fun createPeerConnectionLocked(iceServers: List<PeerConnection.IceServer>) {
        if (peerConnection != null) return
        val factory = peerConnectionFactory ?: return

        isRemoteDescriptionSet = false
        val rtcConfig = PeerConnection.RTCConfiguration(iceServers).apply {
            // 铁律 1：强制启用 UNIFIED_PLAN
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
            continualGatheringPolicy = PeerConnection.ContinualGatheringPolicy.GATHER_CONTINUALLY
        }

        val pc = factory.createPeerConnection(rtcConfig, object : PeerConnection.Observer {
            override fun onSignalingChange(newState: PeerConnection.SignalingState?) {}

            override fun onIceConnectionChange(newState: PeerConnection.IceConnectionState?) {
                Log.i(TAG, "ICE 状态变更: $newState")
                when (newState) {
                    PeerConnection.IceConnectionState.CONNECTED,
                    PeerConnection.IceConnectionState.COMPLETED -> {
                        markConnected()
                    }
                    PeerConnection.IceConnectionState.FAILED -> {
                        runOnUiThread {
                            if (!isReleased.get()) {
                                statusView.text = "媒体连接失败，请检查网络"
                            }
                        }
                    }
                    else -> {}
                }
            }

            override fun onIceConnectionReceivingChange(receiving: Boolean) {}

            override fun onIceGatheringChange(newState: PeerConnection.IceGatheringState?) {}

            override fun onIceCandidate(candidate: IceCandidate?) {
                if (candidate != null && !isReleased.get()) {
                    EnpuRtcManager.sendIceCandidate(callId, candidate)
                }
            }

            override fun onIceCandidatesRemoved(candidates: Array<out IceCandidate>?) {}

            override fun onAddStream(stream: MediaStream?) {}

            override fun onRemoveStream(stream: MediaStream?) {}

            override fun onDataChannel(dataChannel: DataChannel?) {}

            override fun onRenegotiationNeeded() {}

            override fun onAddTrack(receiver: RtpReceiver?, mediaStreams: Array<out MediaStream>?) {
                val track = receiver?.track() ?: return
                attachRemoteTrack(track)
            }

            override fun onTrack(transceiver: RtpTransceiver?) {
                val track = transceiver?.receiver?.track() ?: return
                attachRemoteTrack(track)
            }
        }) ?: throw IllegalStateException("createPeerConnection 返回空")

        peerConnection = pc

        val streamIds = listOf("enpu_stream")
        localAudioTrack?.let { pc.addTrack(it, streamIds) }
        localVideoTrack?.let { pc.addTrack(it, streamIds) }
    }

    private fun attachRemoteTrack(track: org.webrtc.MediaStreamTrack) {
        if (isReleased.get()) return
        if (track is VideoTrack) {
            rtcExecutor.execute {
                if (isReleased.get()) return@execute
                if (remoteVideoTrack !== track) {
                    try {
                        remoteVideoTrack?.removeSink(remoteRenderer)
                    } catch (_: Throwable) {
                    }
                    remoteVideoTrack = track
                    track.setEnabled(true)
                    track.addSink(remoteRenderer)
                    remoteVideoAttached = true
                    runOnUiThread {
                        if (!isReleased.get()) {
                            remoteRenderer.visibility = View.VISIBLE
                            updateVideoHeaderLayout(inVideoConnected = true)
                        }
                    }
                }
            }
        }
        markConnected()
    }

    private fun buildSdpConstraints(): MediaConstraints {
        return MediaConstraints().apply {
            mandatory.add(MediaConstraints.KeyValuePair("OfferToReceiveAudio", "true"))
            mandatory.add(
                MediaConstraints.KeyValuePair(
                    "OfferToReceiveVideo",
                    if (callType == "video") "true" else "false"
                )
            )
        }
    }

    /**
     * 铁律 2：在 setRemoteDescription 成功后立即刷新所有缓存的 pendingCandidates
     */
    private fun flushPendingCandidatesLocked() {
        val pc = peerConnection ?: return
        if (!isRemoteDescriptionSet) return
        if (pendingCandidates.isEmpty()) return
        val copy = pendingCandidates.toList()
        pendingCandidates.clear()
        for (cand in copy) {
            try {
                pc.addIceCandidate(cand)
            } catch (e: Throwable) {
                Log.w(TAG, "回放 ICE 候选失败: ${e.message}")
            }
        }
    }

    private fun handleRemoteOfferLocked(offer: SessionDescription) {
        val pc = peerConnection
        if (pc == null) {
            deferredOffer = offer
            return
        }
        pc.setRemoteDescription(object : SimpleSdpObserver("setRemoteOffer") {
            override fun onSetSuccess() {
                rtcExecutor.execute {
                    if (isReleased.get()) return@execute
                    isRemoteDescriptionSet = true
                    flushPendingCandidatesLocked()
                    pc.createAnswer(object : SimpleSdpObserver("createAnswer") {
                        override fun onCreateSuccess(answer: SessionDescription?) {
                            if (answer == null || isReleased.get()) return
                            rtcExecutor.execute {
                                if (isReleased.get()) return@execute
                                pc.setLocalDescription(object : SimpleSdpObserver("setLocalAnswer") {
                                    override fun onSetSuccess() {
                                        EnpuRtcManager.sendAnswer(callId, answer)
                                    }

                                    override fun onSetFailure(error: String?) {
                                        failNegotiation("设置应答失败")
                                    }
                                }, answer)
                            }
                        }

                        override fun onCreateFailure(error: String?) {
                            failNegotiation("创建通话应答失败")
                        }
                    }, buildSdpConstraints())
                }
            }

            override fun onSetFailure(error: String?) {
                failNegotiation("应答通话协商失败")
            }
        }, offer)
    }

    private fun failNegotiation(toast: String) {
        runOnUiThread {
            if (!isReleased.get()) {
                showToast(toast)
                EnpuRtcManager.hangupCall(callId, "negotiation_failed", sendSummary = true)
                releaseAndFinish()
            }
        }
    }

    private fun markConnected() {
        runOnUiThread {
            if (isConnected || isReleased.get()) return@runOnUiThread
            isConnected = true
            stopRingtone()
            configureCallAudioMode()
            EnpuRtcManager.updateCallConnected(callId)
            showActiveControlMode(isCallingStage = false)
            statusView.text = EnpuRtcManager.formatDuration(elapsedSec)
            if (callType == "video" && remoteVideoAttached) {
                updateVideoHeaderLayout(inVideoConnected = true)
            }
            mainHandler.removeCallbacks(durationRunnable)
            mainHandler.postDelayed(durationRunnable, 1000L)
        }
    }

    // ==================== EnpuRtcManager.CallEventListener ====================

    override fun onCallRinging() {
        runOnUiThread {
            if (!isReleased.get() && !isConnected) {
                statusView.text = "对方手机响铃中..."
            }
        }
    }

    override fun onCallAccepted() {
        runOnUiThread {
            if (isReleased.get()) return@runOnUiThread
            stopRingtone()
            showActiveControlMode(isCallingStage = false)
            statusView.text = "正在建立连接..."
            configureCallAudioMode()
        }

        val allowVideo = callType == "video" && hasPermission(Manifest.permission.CAMERA)
        EnpuRtcManager.fetchIceServers { iceServers ->
            rtcExecutor.execute {
                if (isReleased.get()) return@execute
                try {
                    initWebRtcCoreLocked(enableVideo = allowVideo)
                    createPeerConnectionLocked(iceServers)
                    val pc = peerConnection ?: return@execute
                    pc.createOffer(object : SimpleSdpObserver("createOffer") {
                        override fun onCreateSuccess(offer: SessionDescription?) {
                            if (offer == null || isReleased.get()) return
                            rtcExecutor.execute {
                                if (isReleased.get()) return@execute
                                pc.setLocalDescription(object : SimpleSdpObserver("setLocalOffer") {
                                    override fun onSetSuccess() {
                                        EnpuRtcManager.sendOffer(callId, offer)
                                    }

                                    override fun onSetFailure(error: String?) {
                                        failNegotiation("设置本地会话失败")
                                    }
                                }, offer)
                            }
                        }

                        override fun onCreateFailure(error: String?) {
                            failNegotiation("创建通话协商失败")
                        }
                    }, buildSdpConstraints())
                } catch (e: Throwable) {
                    Log.e(TAG, "主叫创建 Offer 失败: ${e.message}", e)
                    failNegotiation("创建通话协商失败")
                }
            }
        }
    }

    override fun onRemoteOffer(sdp: SessionDescription) {
        rtcExecutor.execute {
            if (isReleased.get()) return@execute
            handleRemoteOfferLocked(sdp)
        }
    }

    override fun onRemoteAnswer(sdp: SessionDescription) {
        rtcExecutor.execute {
            if (isReleased.get()) return@execute
            val pc = peerConnection ?: return@execute
            pc.setRemoteDescription(object : SimpleSdpObserver("setRemoteAnswer") {
                override fun onSetSuccess() {
                    rtcExecutor.execute {
                        if (isReleased.get()) return@execute
                        isRemoteDescriptionSet = true
                        flushPendingCandidatesLocked()
                    }
                }

                override fun onSetFailure(error: String?) {
                    Log.w(TAG, "setRemoteAnswer 失败: $error")
                }
            }, sdp)
        }
    }

    override fun onRemoteIceCandidate(candidate: IceCandidate) {
        rtcExecutor.execute {
            if (isReleased.get()) return@execute
            val pc = peerConnection
            if (pc != null && isRemoteDescriptionSet) {
                try {
                    pc.addIceCandidate(candidate)
                } catch (e: Throwable) {
                    Log.w(TAG, "addIceCandidate 失败: ${e.message}")
                }
            } else {
                pendingCandidates.add(candidate)
            }
        }
    }

    override fun onCallEnded(reason: String, toastMessage: String?) {
        runOnUiThread {
            stopRingtone()
            if (!toastMessage.isNullOrBlank()) {
                showToast(toastMessage)
            }
            releaseAndFinish()
        }
    }

    // ==================== 本地通话控制 ====================

    private fun toggleMute() {
        isMuted = !isMuted
        rtcExecutor.execute {
            try {
                localAudioTrack?.setEnabled(!isMuted)
            } catch (_: Throwable) {
            }
        }
        muteBtnCircle.background = makeCircleDrawable(if (isMuted) COLOR_PRIMARY else COLOR_CTRL_OFF)
        muteBtnCircle.text = if (isMuted) "静音" else "麦"
        muteBtnLabel.text = if (isMuted) "已静音" else "静音"
    }

    private fun toggleSpeaker() {
        isSpeakerOn = !isSpeakerOn
        applySpeakerRouting()
        speakerBtnCircle.background = makeCircleDrawable(if (isSpeakerOn) COLOR_PRIMARY else COLOR_CTRL_OFF)
        speakerBtnCircle.text = if (isSpeakerOn) "免提" else "听筒"
        speakerBtnLabel.text = if (isSpeakerOn) "免提" else "听筒"
    }

    private fun switchCamera() {
        rtcExecutor.execute {
            val capturer = videoCapturer ?: return@execute
            try {
                capturer.switchCamera(object : CameraVideoCapturer.CameraSwitchHandler {
                    override fun onCameraSwitchDone(isFront: Boolean) {
                        isFrontCamera = isFront
                        runOnUiThread {
                            if (!isReleased.get()) {
                                localRenderer.setMirror(isFront)
                            }
                        }
                    }

                    override fun onCameraSwitchError(errorDescription: String?) {
                        runOnUiThread {
                            showToast("切换摄像头失败")
                        }
                    }
                })
            } catch (_: Throwable) {
            }
        }
    }

    // ==================== 音频路由与振铃 ====================

    private fun configureCallAudioMode() {
        val am = audioManager ?: return
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val attrs = AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
                val req = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                    .setAudioAttributes(attrs)
                    .setAcceptsDelayedFocusGain(false)
                    .build()
                audioFocusRequest = req
                am.requestAudioFocus(req)
            } else {
                @Suppress("DEPRECATION")
                am.requestAudioFocus(
                    null,
                    AudioManager.STREAM_VOICE_CALL,
                    AudioManager.AUDIOFOCUS_GAIN_TRANSIENT
                )
            }
            am.mode = AudioManager.MODE_IN_COMMUNICATION
            applySpeakerRouting()
        } catch (e: Throwable) {
            Log.w(TAG, "设置通话音频模式失败: ${e.message}")
        }
    }

    private fun applySpeakerRouting() {
        val am = audioManager ?: return
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val targetType = if (isSpeakerOn) {
                    AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
                } else {
                    AudioDeviceInfo.TYPE_BUILTIN_EARPIECE
                }
                val device = am.availableCommunicationDevices.firstOrNull { it.type == targetType }
                if (device != null) {
                    am.setCommunicationDevice(device)
                }
            }
            @Suppress("DEPRECATION")
            am.isSpeakerphoneOn = isSpeakerOn
        } catch (_: Throwable) {
        }
    }

    private fun restoreAudioMode() {
        val am = audioManager ?: return
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                am.clearCommunicationDevice()
            }
            @Suppress("DEPRECATION")
            am.isSpeakerphoneOn = savedSpeakerphoneOn
            am.mode = savedAudioMode
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                audioFocusRequest?.let { am.abandonAudioFocusRequest(it) }
                audioFocusRequest = null
            } else {
                @Suppress("DEPRECATION")
                am.abandonAudioFocus(null)
            }
        } catch (_: Throwable) {
        }
    }

    private fun startRingtone(isIncoming: Boolean) {
        stopRingtone()
        try {
            val uri = Uri.parse("${ContentResolver.SCHEME_ANDROID_RESOURCE}://$packageName/${R.raw.newrtc}")
            val attrs = AudioAttributes.Builder()
                .setUsage(
                    if (isIncoming) {
                        AudioAttributes.USAGE_NOTIFICATION_RINGTONE
                    } else {
                        AudioAttributes.USAGE_VOICE_COMMUNICATION_SIGNALLING
                    }
                )
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build()
            ringPlayer = MediaPlayer().apply {
                setAudioAttributes(attrs)
                setDataSource(this@EnpuCallActivity, uri)
                isLooping = true
                if (!isIncoming) {
                    setVolume(0.45f, 0.45f)
                }
                prepare()
                start()
            }
        } catch (e: Throwable) {
            Log.w(TAG, "播放振铃音效失败: ${e.message}")
        }
        if (isIncoming) {
            startIncomingVibration()
        }
    }

    private fun stopRingtone() {
        try {
            ringPlayer?.let { mp ->
                if (mp.isPlaying) {
                    mp.stop()
                }
                mp.release()
            }
        } catch (_: Throwable) {
        }
        ringPlayer = null
        stopIncomingVibration()
    }

    private fun getVibrator(): Vibrator? {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val vm = getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as? VibratorManager
                vm?.defaultVibrator
            } else {
                @Suppress("DEPRECATION")
                getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
            }
        } catch (_: Throwable) {
            null
        }
    }

    private fun startIncomingVibration() {
        try {
            val v = getVibrator() ?: return
            val pattern = longArrayOf(0, 600, 1000)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                v.vibrate(VibrationEffect.createWaveform(pattern, 0))
            } else {
                @Suppress("DEPRECATION")
                v.vibrate(pattern, 0)
            }
        } catch (_: Throwable) {
        }
    }

    private fun stopIncomingVibration() {
        try {
            getVibrator()?.cancel()
        } catch (_: Throwable) {
        }
    }

    // ==================== 资源清理 ====================

    private fun releaseAndFinish() {
        releaseResources()
        if (!isFinishing && !isDestroyed) {
            finish()
        }
    }

    private fun releaseResources() {
        if (!isReleased.compareAndSet(false, true)) return
        isConnected = false
        mainHandler.removeCallbacksAndMessages(null)
        stopRingtone()
        EnpuRtcManager.cancelIncomingNotification()
        EnpuRtcManager.detachListener(this)
        restoreAudioMode()

        rtcExecutor.execute {
            try {
                pendingCandidates.clear()
                deferredOffer = null
                try {
                    videoCapturer?.stopCapture()
                } catch (_: Throwable) {
                }
                try {
                    videoCapturer?.dispose()
                } catch (_: Throwable) {
                }
                videoCapturer = null

                try {
                    localVideoTrack?.removeSink(localRenderer)
                } catch (_: Throwable) {
                }
                try {
                    remoteVideoTrack?.removeSink(remoteRenderer)
                } catch (_: Throwable) {
                }
                remoteVideoTrack = null

                try {
                    peerConnection?.close()
                } catch (_: Throwable) {
                }
                try {
                    peerConnection?.dispose()
                } catch (_: Throwable) {
                }
                peerConnection = null

                try {
                    localVideoTrack?.dispose()
                } catch (_: Throwable) {
                }
                localVideoTrack = null

                try {
                    localAudioTrack?.dispose()
                } catch (_: Throwable) {
                }
                localAudioTrack = null

                try {
                    videoSource?.dispose()
                } catch (_: Throwable) {
                }
                videoSource = null

                try {
                    audioSource?.dispose()
                } catch (_: Throwable) {
                }
                audioSource = null

                try {
                    surfaceTextureHelper?.dispose()
                } catch (_: Throwable) {
                }
                surfaceTextureHelper = null

                try {
                    peerConnectionFactory?.dispose()
                } catch (_: Throwable) {
                }
                peerConnectionFactory = null

                try {
                    audioDeviceModule?.release()
                } catch (_: Throwable) {
                }
                audioDeviceModule = null

                runOnUiThread {
                    if (localRenderersReady) {
                        try {
                            localRenderer.release()
                        } catch (_: Throwable) {
                        }
                        try {
                            remoteRenderer.release()
                        } catch (_: Throwable) {
                        }
                        localRenderersReady = false
                    }
                    try {
                        eglBase?.release()
                    } catch (_: Throwable) {
                    }
                    eglBase = null
                }
            } finally {
                rtcExecutor.shutdown()
            }
        }
    }

    override fun onDestroy() {
        if (!isReleased.get() && EnpuRtcManager.getActiveCall(callId) != null) {
            EnpuRtcManager.hangupCall(callId, "activity_destroyed", sendSummary = true)
        }
        releaseResources()
        super.onDestroy()
    }

    private fun dp(value: Int): Int {
        return TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            value.toFloat(),
            resources.displayMetrics
        ).toInt()
    }

    private fun showToast(msg: String) {
        try {
            WKToastUtils.getInstance().showToastNormal(msg)
        } catch (_: Throwable) {
        }
    }

    private open class SimpleSdpObserver(private val tag: String) : SdpObserver {
        override fun onCreateSuccess(sdp: SessionDescription?) {}
        override fun onSetSuccess() {}
        override fun onCreateFailure(error: String?) {
            Log.w(TAG, "$tag onCreateFailure: $error")
        }

        override fun onSetFailure(error: String?) {
            Log.w(TAG, "$tag onSetFailure: $error")
        }
    }
}
