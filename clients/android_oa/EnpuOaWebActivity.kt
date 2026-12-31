package com.test.demo2

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import com.chat.base.config.WKConfig
import com.chat.base.endpoint.EndpointManager
import com.chat.base.endpoint.EndpointSID
import com.chat.base.endpoint.entity.ChatViewMenu
import com.chat.base.utils.WKToastUtils
import com.xinbida.wukongim.entity.WKChannelType

/**
 * 恩普内部通信（方案B · 雾光淡蓝 #4A90E2）Android 原生免登审批工作台与企业组织架构容器
 * - 全屏方案B沉浸式状态栏与紧凑导航顶栏
 * - 原生 WebView 开启 JavaScript + DOMStorage，完整实现 onShowFileChooser 支持手机相册与附件上传
 * - 注入 EnpuAndroidBridge (@JavascriptInterface) 支持 openChat(uid, name) 唤起单聊与 updateBadge(count)
 */
class EnpuOaWebActivity : AppCompatActivity() {

    companion object {
        const val EXTRA_TAB = "enpu_oa_tab"
        const val EXTRA_INSTANCE_ID = "enpu_oa_instance_id"

        private val COLOR_PRIMARY = Color.parseColor("#4A90E2")
        private val COLOR_BG = Color.parseColor("#EFF3F8")

        fun start(context: Context, tab: String = "approval", instanceId: Int = 0) {
            val intent = Intent(context, EnpuOaWebActivity::class.java).apply {
                putExtra(EXTRA_TAB, tab)
                if (instanceId > 0) {
                    putExtra(EXTRA_INSTANCE_ID, instanceId)
                }
                if (context !is Activity) {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
            }
            context.startActivity(intent)
        }
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private lateinit var titleView: TextView
    private lateinit var progressBar: ProgressBar
    private var webView: WebView? = null
    private var filePathCallback: ValueCallback<Array<Uri>>? = null

    private val fileChooserLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val callback = filePathCallback
        filePathCallback = null
        if (callback == null) {
            return@registerForActivityResult
        }
        val uris = extractSelectedUris(result.resultCode, result.data)
        callback.onReceiveValue(uris)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // 方案B 雾光淡蓝沉浸式顶栏配色
        window.statusBarColor = COLOR_PRIMARY
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility =
                window.decorView.systemUiVisibility and View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR.inv()
        }

        val initialTab = intent?.getStringExtra(EXTRA_TAB)?.trim().orEmpty().ifEmpty { "approval" }
        val initialInstanceId = intent?.getIntExtra(EXTRA_INSTANCE_ID, 0) ?: 0

        setContentView(buildRootLayout(initialTab))
        configureWebView()
        loadOaWorkspace(initialTab, initialInstanceId)

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                val wv = webView
                if (wv != null && wv.canGoBack()) {
                    wv.goBack()
                } else {
                    finish()
                }
            }
        })
    }

    private fun dp(value: Int): Int {
        return TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            value.toFloat(),
            resources.displayMetrics
        ).toInt()
    }

    private fun buildRootLayout(initialTab: String): View {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(COLOR_BG)
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
        }

        // 方案B 顶部导航栏
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(COLOR_PRIMARY)
            setPadding(dp(8), 0, dp(8), 0)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(48)
            )
        }

        val backBtn = TextView(this).apply {
            text = "← 返回"
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(6), dp(12), dp(6))
            setOnClickListener {
                val wv = webView
                if (wv != null && wv.canGoBack()) {
                    wv.goBack()
                } else {
                    finish()
                }
            }
        }

        titleView = TextView(this).apply {
            text = if (initialTab == "org") "企业组织架构" else "审批工作台"
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }

        val reloadBtn = TextView(this).apply {
            text = "刷新"
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(6), dp(8), dp(6))
            setOnClickListener {
                webView?.reload()
            }
        }

        val closeBtn = TextView(this).apply {
            text = "关闭"
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            gravity = Gravity.CENTER
            setPadding(dp(8), dp(6), dp(10), dp(6))
            setOnClickListener {
                finish()
            }
        }

        topBar.addView(backBtn)
        topBar.addView(titleView)
        topBar.addView(reloadBtn)
        topBar.addView(closeBtn)
        root.addView(topBar)

        progressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = 0
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(3)
            )
        }
        root.addView(progressBar)

        val webContainer = FrameLayout(this).apply {
            setBackgroundColor(COLOR_BG)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f
            )
        }

        val wv = WebView(this).apply {
            setBackgroundColor(COLOR_BG)
            setLayerType(View.LAYER_TYPE_HARDWARE, null)
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        }
        webView = wv
        webContainer.addView(wv)
        root.addView(webContainer)

        return root
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun configureWebView() {
        val wv = webView ?: return
        wv.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            allowFileAccess = true
            allowContentAccess = true
            useWideViewPort = true
            loadWithOverviewMode = true
            textZoom = 100
            cacheMode = WebSettings.LOAD_DEFAULT
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            javaScriptCanOpenWindowsAutomatically = true
        }

        wv.addJavascriptInterface(EnpuAndroidBridge(), "EnpuAndroidBridge")

        wv.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val url = request?.url?.toString().orEmpty()
                if (url.isEmpty()) return false
                if (url.startsWith("tel:") || url.startsWith("mailto:")) {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                    } catch (_: Throwable) {
                    }
                    return true
                }
                return false
            }
        }

        wv.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                if (newProgress in 1..99) {
                    progressBar.visibility = View.VISIBLE
                    progressBar.progress = newProgress
                } else {
                    progressBar.visibility = View.GONE
                }
            }

            override fun onReceivedTitle(view: WebView?, title: String?) {
                val clean = title?.trim().orEmpty()
                if (clean.isNotEmpty() && !clean.startsWith("http", ignoreCase = true)) {
                    titleView.text = clean
                }
            }

            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                this@EnpuOaWebActivity.filePathCallback?.onReceiveValue(null)
                this@EnpuOaWebActivity.filePathCallback = filePathCallback

                return try {
                    val acceptTypes = fileChooserParams?.acceptTypes
                        ?.filter { !it.isNullOrBlank() }
                        .orEmpty()
                    val allowMultiple =
                        fileChooserParams?.mode == FileChooserParams.MODE_OPEN_MULTIPLE

                    val contentIntent = Intent(Intent.ACTION_GET_CONTENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = if (acceptTypes.size == 1 && acceptTypes[0].contains("/")) {
                            acceptTypes[0]
                        } else {
                            "*/*"
                        }
                        if (acceptTypes.size > 1) {
                            putExtra(Intent.EXTRA_MIME_TYPES, acceptTypes.toTypedArray())
                        }
                        putExtra(Intent.EXTRA_ALLOW_MULTIPLE, allowMultiple)
                    }
                    val chooser = Intent.createChooser(contentIntent, "选择图片或审批附件")
                    fileChooserLauncher.launch(chooser)
                    true
                } catch (_: Throwable) {
                    this@EnpuOaWebActivity.filePathCallback = null
                    false
                }
            }
        }

        // 支持导出 CSV 台账或下载审批附件
        wv.setDownloadListener { url, _, _, _, _ ->
            if (!url.isNullOrBlank()) {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                } catch (_: Throwable) {
                }
            }
        }
    }

    private fun loadOaWorkspace(tab: String, instanceId: Int) {
        val origin = EnpuRtcManager.getApiOrigin()
        val uid = WKConfig.getInstance().uid?.trim().orEmpty()
        val token = WKConfig.getInstance().token?.trim().orEmpty()
        if (origin.isEmpty() || uid.isEmpty() || token.isEmpty()) {
            WKToastUtils.getInstance().showToastNormal("请先登录 IM 账号后再打开工作台")
            finish()
            return
        }

        val normalizedTab = when (tab.lowercase()) {
            "org" -> "org"
            "admin" -> "admin"
            else -> "approval"
        }
        val baseUrl =
            "$origin/oa-web/?embedded=1&tab=${Uri.encode(normalizedTab)}" +
                "&uid=${Uri.encode(uid)}" +
                "&token=${Uri.encode(token)}" +
                "&api=${Uri.encode(origin)}"
        val fullUrl = if (instanceId > 0) "$baseUrl&instance_id=$instanceId" else baseUrl
        webView?.loadUrl(fullUrl)
    }

    private fun extractSelectedUris(resultCode: Int, data: Intent?): Array<Uri>? {
        if (resultCode != Activity.RESULT_OK || data == null) {
            return null
        }
        val resultList = mutableListOf<Uri>()
        data.data?.let { resultList.add(it) }
        val clip = data.clipData
        if (clip != null) {
            for (i in 0 until clip.itemCount) {
                clip.getItemAt(i)?.uri?.let { uri ->
                    if (!resultList.contains(uri)) {
                        resultList.add(uri)
                    }
                }
            }
        }
        return if (resultList.isEmpty()) null else resultList.toTypedArray()
    }

    inner class EnpuAndroidBridge {
        @JavascriptInterface
        fun openChat(uid: String?, name: String?) {
            val targetUid = uid?.trim().orEmpty()
            if (targetUid.isEmpty()) return
            mainHandler.post {
                val myUid = WKConfig.getInstance().uid?.trim().orEmpty()
                if (targetUid == myUid) {
                    WKToastUtils.getInstance().showToastNormal("不能向自己发起单聊")
                    return@post
                }
                try {
                    EndpointManager.getInstance().invoke(
                        EndpointSID.chatView,
                        ChatViewMenu(
                            this@EnpuOaWebActivity,
                            targetUid,
                            WKChannelType.PERSONAL,
                            0L,
                            false
                        )
                    )
                    finish()
                } catch (_: Throwable) {
                    WKToastUtils.getInstance().showToastNormal("打开会话失败，请稍后重试")
                }
            }
        }

        @JavascriptInterface
        fun updateBadge(count: Int) {
            EnpuOaManager.updateBadgeCount(count)
        }
    }

    override fun onDestroy() {
        filePathCallback?.onReceiveValue(null)
        filePathCallback = null
        webView?.let { wv ->
            try {
                (wv.parent as? ViewGroup)?.removeView(wv)
                wv.stopLoading()
                wv.webChromeClient = null
                wv.destroy()
            } catch (_: Throwable) {
            }
        }
        webView = null
        super.onDestroy()
    }
}
