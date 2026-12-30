package com.test.demo2

import android.app.Activity
import android.app.AlertDialog
import android.app.Application
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.text.TextUtils
import android.util.Log
import android.webkit.WebSettings
import com.chat.base.utils.WKToastUtils
import com.chat.base.config.WKConfig
import com.chat.base.endpoint.EndpointCategory
import com.chat.base.endpoint.EndpointManager
import com.chat.base.endpoint.entity.BaseEndpoint
import com.chat.base.endpoint.entity.ChatFunctionMenu
import com.chat.base.endpoint.entity.ContactsMenu
import com.chat.base.endpoint.entity.PersonalInfoMenu
import com.chat.base.msg.IConversationContext
import com.chat.base.utils.ActManagerUtils
import com.test.ts.R
import com.xinbida.wukongim.WKIM
import com.xinbida.wukongim.entity.WKMsg
import okhttp3.Call
import okhttp3.Callback
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit
import java.util.regex.Pattern

/**
 * 恩普内部通信（方案B · 雾光淡蓝）Android 原生企业审批与组织架构入口管理器
 * - 在个人中心（EndpointCategory.personalCenter -> PersonalInfoMenu）注册「审批工作台」「企业组织架构」
 * - 在通讯录顶部（EndpointCategory.mailList -> ContactsMenu）注册「企业组织架构」「审批工作台」
 * - 在聊天功能面板（EndpointCategory.chatFunction -> ChatFunctionMenu）注册快捷入口（支持在「审批通知」会话一键直达最新审批单）
 * - 实时监听 u_enpu_approval 新消息自动同步待办红点角标
 */
object EnpuOaManager {

    private const val TAG = "EnpuOaManager"
    private const val APPROVAL_BOT_UID = "u_enpu_approval"
    private const val MSG_LISTENER_KEY = "enpu_oa_new_msg_listener"
    private val OA_INST_PATTERN = Pattern.compile("#OA_INST:(\\d+)#")

    private val mainHandler = Handler(Looper.getMainLooper())
    private var appContext: Application? = null
    @Volatile
    private var initialized = false
    @Volatile
    private var pendingBadge: Int = 0
    @Volatile
    private var latestNotifiedInstanceId: Int = 0
    @Volatile
    private var autoUpdateChecked = false

    private val httpClient: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(10, TimeUnit.SECONDS)
            .writeTimeout(10, TimeUnit.SECONDS)
            .build()
    }

    fun init(application: Application) {
        if (initialized) {
            refreshBadgeFromServer()
            return
        }
        synchronized(this) {
            if (initialized) return
            appContext = application
            initialized = true
        }
        registerEndpoints()
        registerImMessageWatcher()
        refreshBadgeFromServer()
        mainHandler.postDelayed({ checkAppUpdate(manual = false) }, 3500L)
        scheduleWebViewPrewarm(application)
        Log.i(TAG, "EnpuOaManager 初始化完成")
    }

    private fun scheduleWebViewPrewarm(application: Application) {
        // 延迟 2 秒后在主线程消息队列空闲时预热系统 Chromium WebView 共享内核，消除首次打开工作台冷启动卡顿
        mainHandler.postDelayed({
            try {
                Looper.myQueue().addIdleHandler {
                    try {
                        WebSettings.getDefaultUserAgent(application)
                    } catch (_: Throwable) {
                    }
                    false
                }
            } catch (_: Throwable) {
            }
        }, 2000L)
    }

    private fun getInstalledVersionInfo(): Pair<String, Int> {
        val ctx = appContext ?: return Pair("1.0.0", 1)
        return try {
            val pi = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
            val vName = pi.versionName?.trim().takeUnless { it.isNullOrEmpty() } ?: "1.0.0"
            val vCode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                pi.longVersionCode.toInt()
            } else {
                @Suppress("DEPRECATION")
                pi.versionCode
            }
            Pair(vName, vCode)
        } catch (_: Throwable) {
            Pair("1.0.0", 1)
        }
    }

    fun checkAppUpdate(manual: Boolean = false) {
        if (!manual && autoUpdateChecked) return
        val origin = EnpuRtcManager.getApiOrigin()
        if (origin.isEmpty()) {
            if (manual) {
                mainHandler.post { WKToastUtils.getInstance().showToastNormal("当前未连接服务端") }
            }
            return
        }
        autoUpdateChecked = true
        val (curVer, curCode) = getInstalledVersionInfo()
        val url = "$origin/v1/oa/releases/check?platform=android&current_version=${Uri.encode(curVer)}&version_code=$curCode"
        val req = Request.Builder().url(url).get().build()

        httpClient.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                if (manual) {
                    mainHandler.post { WKToastUtils.getInstance().showToastNormal("检查更新失败，请稍后重试") }
                }
            }

            override fun onResponse(call: Call, response: Response) {
                try {
                    response.use { resp ->
                        if (!resp.isSuccessful) {
                            if (manual) {
                                mainHandler.post { WKToastUtils.getInstance().showToastNormal("暂未获取到版本信息") }
                            }
                            return
                        }
                        val body = resp.body?.string().orEmpty()
                        if (body.isEmpty()) return
                        val obj = JSONObject(body)
                        val hasUpdate = obj.optBoolean("has_update", false)
                        val latestVer = obj.optString("latest_version", curVer)
                        val title = obj.optString("title", "新版本已发布")
                        val isForce = obj.optBoolean("is_force", false)
                        val downloadUrl = obj.optString("download_url", obj.optString("portal_url", ""))
                        val notesArr = obj.optJSONArray("notes")
                        val notesBuilder = StringBuilder()
                        notesBuilder.append("当前版本：v").append(curVer).append(" → 最新版本：v").append(latestVer).append("\n\n")
                        if (notesArr != null) {
                            for (i in 0 until notesArr.length()) {
                                val line = notesArr.optString(i, "").trim()
                                if (line.isNotEmpty()) {
                                    notesBuilder.append("• ").append(line).append("\n")
                                }
                            }
                        }

                        mainHandler.post {
                            if (!hasUpdate) {
                                if (manual) {
                                    WKToastUtils.getInstance().showToastNormal("当前已是最新版本 v$curVer")
                                }
                                return@post
                            }
                            // 自动检查时非强制更新交由原生 TabActivity (/v1/common/appversion) 统一提示一次，避免双重弹窗
                            if (!manual && !isForce) {
                                return@post
                            }
                            val act = try {
                                ActManagerUtils.getInstance().currentActivity as? Activity
                            } catch (_: Throwable) {
                                null
                            }
                            if (act == null || act.isFinishing) return@post

                            val builder = AlertDialog.Builder(act)
                                .setTitle("发现新版本 v$latestVer · $title")
                                .setMessage(notesBuilder.toString().trim())
                                .setCancelable(!isForce)
                                .setPositiveButton("立即下载升级") { _, _ ->
                                    if (downloadUrl.isNotEmpty()) {
                                        try {
                                            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(downloadUrl))
                                            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                                            act.startActivity(intent)
                                        } catch (_: Throwable) {
                                            WKToastUtils.getInstance().showToastNormal("请前往浏览器打开下载中心升级")
                                        }
                                    }
                                }
                            if (!isForce) {
                                builder.setNegativeButton("稍后提醒", null)
                            }
                            builder.show()
                        }
                    }
                } catch (_: Throwable) {
                }
            }
        })
    }

    private fun resolveLaunchContext(preferred: Context? = null): Context? {
        if (preferred != null) return preferred
        val cur = try {
            ActManagerUtils.getInstance().currentActivity
        } catch (_: Throwable) {
            null
        }
        return cur ?: appContext
    }

    fun openWorkspace(context: Context? = null, tab: String = "approval", instanceId: Int = 0) {
        val ctx = resolveLaunchContext(context) ?: return
        EnpuOaWebActivity.start(ctx, tab = tab, instanceId = instanceId)
    }

    fun updateBadgeCount(count: Int) {
        val safe = if (count < 0) 0 else count
        if (pendingBadge == safe) return
        pendingBadge = safe
        mainHandler.post {
            try {
                EndpointManager.getInstance().invokes<Any>(EndpointCategory.wkRefreshMailList, null)
            } catch (_: Throwable) {
            }
        }
    }

    fun refreshBadgeFromServer() {
        val uid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        val origin = EnpuRtcManager.getApiOrigin()
        if (uid.isEmpty() || token.isEmpty() || origin.isEmpty()) {
            updateBadgeCount(0)
            return
        }
        fetchBadgeFromEndpoint(origin, uid, token, primaryPath = "/v1/oa/auth/badges", allowFallback = true)
    }

    private fun fetchBadgeFromEndpoint(
        origin: String,
        uid: String,
        token: String,
        primaryPath: String,
        allowFallback: Boolean
    ) {
        val req = Request.Builder()
            .url("$origin$primaryPath?uid=${Uri.encode(uid)}")
            .header("token", token)
            .header("Authorization", "Bearer $token")
            .header("X-OA-UID", uid)
            .get()
            .build()

        httpClient.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                // 离线或弱网下静默忽略
            }

            override fun onResponse(call: Call, response: Response) {
                try {
                    response.use { resp ->
                        if (resp.code == 404 && allowFallback) {
                            fetchBadgeFromEndpoint(origin, uid, token, "/v1/oa/auth/me", allowFallback = false)
                            return
                        }
                        if (!resp.isSuccessful) return
                        val bodyStr = resp.body?.string().orEmpty()
                        if (bodyStr.isEmpty()) return
                        val root = JSONObject(bodyStr)
                        val badges = root.optJSONObject("badges")
                        val count = badges?.optInt(
                            "total_attention",
                            badges.optInt("pending_todo", 0)
                        ) ?: 0
                        updateBadgeCount(count)
                    }
                } catch (_: Throwable) {
                }
            }
        })
    }

    private fun registerEndpoints() {
        val em = EndpointManager.getInstance()

        // 1. 个人中心（我的页面）菜单：审批工作台 & 企业组织架构
        em.setMethod(
            "enpu_personal_oa_approval",
            EndpointCategory.personalCenter,
            95
        ) {
            val label = if (pendingBadge > 0) "审批工作台 ($pendingBadge)" else "审批工作台"
            PersonalInfoMenu(
                R.drawable.ic_enpu_oa_approval,
                label,
                PersonalInfoMenu.IPersonalInfoMenuClick {
                    openWorkspace(tab = "approval")
                }
            ).apply {
                setIsNewVersionIv(pendingBadge > 0)
            }
        }

        em.setMethod(
            "enpu_personal_oa_org",
            EndpointCategory.personalCenter,
            94
        ) {
            PersonalInfoMenu(
                R.drawable.ic_enpu_oa_org,
                "企业组织架构",
                PersonalInfoMenu.IPersonalInfoMenuClick {
                    openWorkspace(tab = "org")
                }
            )
        }

        em.setMethod(
            "enpu_personal_check_update",
            EndpointCategory.personalCenter,
            93
        ) {
            val (curVer, _) = getInstalledVersionInfo()
            PersonalInfoMenu(
                R.drawable.ic_enpu_oa_approval,
                "版本与检查更新 (v$curVer)",
                PersonalInfoMenu.IPersonalInfoMenuClick {
                    checkAppUpdate(manual = true)
                }
            )
        }

        // 2. 通讯录顶部固定入口：企业组织架构 & 审批工作台
        em.setMethod(
            "enpu_contacts_oa_org",
            EndpointCategory.mailList,
            99
        ) {
            ContactsMenu(
                "enpu_contacts_oa_org",
                R.drawable.ic_enpu_oa_org,
                "企业组织架构",
                BaseEndpoint.IMenuClick {
                    openWorkspace(tab = "org")
                }
            )
        }

        em.setMethod(
            "enpu_contacts_oa_approval",
            EndpointCategory.mailList,
            98
        ) {
            ContactsMenu(
                "enpu_contacts_oa_approval",
                R.drawable.ic_enpu_oa_approval,
                "审批工作台",
                BaseEndpoint.IMenuClick {
                    openWorkspace(tab = "approval")
                }
            ).apply {
                badgeNum = pendingBadge
                showRedDot = pendingBadge > 0
            }
        }

        // 3. 聊天输入框「+」功能面板：审批工作台 & 企业组织架构
        em.setMethod(
            EndpointCategory.chatFunction + "_enpuOaApproval",
            EndpointCategory.chatFunction,
            96
        ) { obj ->
            val ctx = obj as? IConversationContext ?: return@setMethod null
            val ch = ctx.chatChannelInfo
            val isBotChat = ch != null && ch.channelID == APPROVAL_BOT_UID
            val targetInst = if (isBotChat) latestNotifiedInstanceId else 0
            ChatFunctionMenu(
                "enpuOaApproval",
                R.drawable.ic_enpu_oa_approval,
                if (isBotChat && targetInst > 0) "查看最新审批" else "审批工作台",
                ChatFunctionMenu.IChatFunctionCLick { conversationContext ->
                    openWorkspace(
                        context = conversationContext.chatActivity,
                        tab = "approval",
                        instanceId = if (isBotChat) latestNotifiedInstanceId else 0
                    )
                }
            )
        }

        em.setMethod(
            EndpointCategory.chatFunction + "_enpuOaOrg",
            EndpointCategory.chatFunction,
            95
        ) {
            ChatFunctionMenu(
                "enpuOaOrg",
                R.drawable.ic_enpu_oa_org,
                "企业组织架构",
                ChatFunctionMenu.IChatFunctionCLick { conversationContext ->
                    openWorkspace(
                        context = conversationContext.chatActivity,
                        tab = "org"
                    )
                }
            )
        }
    }

    private fun registerImMessageWatcher() {
        try {
            WKIM.getInstance().msgManager.addOnNewMsgListener(MSG_LISTENER_KEY) { msgList ->
                if (msgList.isNullOrEmpty()) return@addOnNewMsgListener
                var shouldRefresh = false
                for (msg: WKMsg in msgList) {
                    val fromBot = msg.fromUID == APPROVAL_BOT_UID || msg.channelID == APPROVAL_BOT_UID
                    val rawContent = msg.content ?: msg.baseContentMsgModel?.displayContent.orEmpty()
                    if (fromBot || rawContent.contains("#OA_INST:")) {
                        shouldRefresh = true
                        val m = OA_INST_PATTERN.matcher(rawContent)
                        if (m.find()) {
                            val parsed = m.group(1)?.toIntOrNull() ?: 0
                            if (parsed > 0) {
                                latestNotifiedInstanceId = parsed
                            }
                        }
                    }
                }
                if (shouldRefresh && !TextUtils.isEmpty(WKConfig.getInstance().token)) {
                    refreshBadgeFromServer()
                }
            }
        } catch (e: Throwable) {
            Log.w(TAG, "注册审批消息监听器失败: ${e.message}")
        }
    }
}
