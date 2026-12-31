#!/usr/bin/env python3
"""恩普内部通信（方案B · 雾光淡蓝）Android 客户端定制补丁脚本（含后台保活、高优先级通知与原生 1v1 WebRTC 音视频通话）"""
import json
import os
import re
import sys
from pathlib import Path
from PIL import Image, ImageDraw
from svg_utils import render_svg_rgba

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
RTC_SRC_DIR = SCRIPT_DIR / "android_rtc"
OA_SRC_DIR = SCRIPT_DIR / "android_oa"
SRC = Path(os.environ.get("ENPU_SRC_DIR", "src"))
ASSETS = Path(os.environ.get("ENPU_ASSETS_DIR", "builder/brand"))
API_URL = os.environ.get("ENPU_API_URL", "").strip().rstrip("/")
if not API_URL:
    raise SystemExit("错误：请通过环境变量 ENPU_API_URL 指定服务端 API 地址（如 https://api.im.enpu.com）")
if API_URL.endswith("/v1"):
    API_URL = API_URL[:-3]


def load_release_meta() -> tuple[str, int]:
    """从仓库单一权威版本源 RELEASE.json 读取语义化版本号与构建号"""
    rel_file = SCRIPT_DIR.parent / "RELEASE.json"
    if rel_file.is_file():
        try:
            data = json.loads(rel_file.read_text(encoding="utf-8"))
            ver = str(data.get("current_version") or "1.4.0").strip().lstrip("v")
            code = int(data.get("version_code") or 5)
            return ver, code
        except Exception:
            pass
    return "1.4.0", 5


RELEASE_VERSION, RELEASE_VERSION_CODE = load_release_meta()


def write_lf(path: Path, text: str) -> None:
    """以 UTF-8 与 LF 换行符写入文本文件"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text.replace("\r\n", "\n"))

KEEPALIVE_SERVICE_KT = """package com.test.demo2

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.text.TextUtils
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.chat.base.config.WKConfig
import com.chat.uikit.TabActivity
import com.chat.uikit.WKUIKitApplication
import com.test.ts.R

/**
 * 恩普内部通信后台消息通道保活前台服务
 * 防止无厂商离线推送通道时，国产系统在切后台/锁屏后冻结 TCP 5100 长连接
 */
class EnpuKeepAliveService : Service() {

    companion object {
        private const val CHANNEL_ID = "enpu_keepalive_v1"
        private const val NOTIFY_ID = 9001

        fun start(context: Context) {
            if (TextUtils.isEmpty(WKConfig.getInstance().token)) {
                return
            }
            try {
                val intent = Intent(context.applicationContext, EnpuKeepAliveService::class.java)
                ContextCompat.startForegroundService(context.applicationContext, intent)
            } catch (_: Throwable) {
            }
        }

        fun stop(context: Context) {
            try {
                val intent = Intent(context.applicationContext, EnpuKeepAliveService::class.java)
                context.applicationContext.stopService(intent)
            } catch (_: Throwable) {
            }
        }
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private var networkCallback: ConnectivityManager.NetworkCallback? = null
    private val logoutWatcher = object : Runnable {
        override fun run() {
            if (TextUtils.isEmpty(WKConfig.getInstance().token)) {
                stopSelf()
                return
            }
            mainHandler.postDelayed(this, 60_000L)
        }
    }

    override fun onCreate() {
        super.onCreate()
        registerNetworkWatcher()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (TextUtils.isEmpty(WKConfig.getInstance().token)) {
            stopSelf()
            return START_NOT_STICKY
        }
        try {
            ensureChannel()
            val launchIntent = Intent(this, TabActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            }
            val pendingIntent = PendingIntent.getActivity(
                this,
                NOTIFY_ID,
                launchIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val notification = NotificationCompat.Builder(this, CHANNEL_ID)
                .setSmallIcon(R.mipmap.ic_logo)
                .setContentTitle("IM")
                .setContentText("消息实时接收服务运行中")
                .setContentIntent(pendingIntent)
                .setOngoing(true)
                .setSilent(true)
                .setPriority(NotificationCompat.PRIORITY_LOW)
                .build()

            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(NOTIFY_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            } else {
                startForeground(NOTIFY_ID, notification)
            }
        } catch (_: Throwable) {
            stopSelf()
            return START_NOT_STICKY
        }

        mainHandler.removeCallbacks(logoutWatcher)
        mainHandler.postDelayed(logoutWatcher, 60_000L)
        return START_STICKY
    }

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(NotificationManager::class.java) ?: return
            val channel = NotificationChannel(
                CHANNEL_ID,
                "消息后台在线服务",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "保持消息实时接收，静音不打扰"
                setShowBadge(false)
                enableVibration(false)
                setSound(null, null)
            }
            nm.createNotificationChannel(channel)
        }
    }

    private fun registerNetworkWatcher() {
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return
            val cb = object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    mainHandler.postDelayed({
                        if (!TextUtils.isEmpty(WKConfig.getInstance().token)) {
                            try {
                                WKUIKitApplication.getInstance().startChat()
                            } catch (_: Throwable) {
                            }
                            try {
                                EnpuRtcManager.ensureConnected()
                            } catch (_: Throwable) {
                            }
                        }
                    }, 800L)
                }
            }
            cm.registerDefaultNetworkCallback(cb)
            networkCallback = cb
        } catch (_: Throwable) {
        }
    }

    override fun onDestroy() {
        mainHandler.removeCallbacksAndMessages(null)
        try {
            val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
            networkCallback?.let { cm?.unregisterNetworkCallback(it) }
        } catch (_: Throwable) {
        }
        networkCallback = null
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
"""


def replace_xml_color(text: str, name: str, value: str) -> str:
    pattern = re.compile(rf'(<color\s+name="{re.escape(name)}"[^>]*>)([^<]*)(</color>)')
    return pattern.sub(rf"\g<1>{value}\g<3>", text)


def make_circle_icon(img: Image.Image, size: int) -> Image.Image:
    big = size * 4
    resized = img.resize((big, big), Image.LANCZOS).convert("RGBA")
    mask = Image.new("L", (big, big), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, big - 1, big - 1), fill=255)
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    out.paste(resized, (0, 0), mask)
    return out.resize((size, size), Image.LANCZOS)


def patch_api_and_gradle():
    ts_app = SRC / "app/src/main/java/com/test/demo2/TSApplication.kt"
    text = ts_app.read_text(encoding="utf-8").replace("\r\n", "\n")
    old_init = "\n".join([
        "    private fun initApi() {",
        '        val apiURL = WKSharedPreferencesUtil.getInstance().getSP("api_base_url")',
        "        if (TextUtils.isEmpty(apiURL)) {",
        '//            apiURL = ""',
        "//            WKApiConfig.initBaseURL(apiURL)",
        '            throw IllegalStateException("api_base_url 未设置，请先配置接口地址")',
        "        } else {",
        "            WKApiConfig.initBaseURLIncludeIP(apiURL)",
        "        }",
        "    }",
    ])
    new_init = "\n".join([
        "    private fun initApi() {",
        '        var apiURL = WKSharedPreferencesUtil.getInstance().getSP("api_base_url")',
        "        if (TextUtils.isEmpty(apiURL)) {",
        f'            apiURL = "{API_URL}"',
        "            WKApiConfig.initBaseURL(apiURL)",
        "        } else {",
        "            WKApiConfig.initBaseURLIncludeIP(apiURL.trimEnd('/'))",
        "        }",
        "    }",
    ])
    assert old_init in text, "未找到 TSApplication.kt 中的 initApi() 代码块"
    ts_app.write_text(text.replace(old_init, new_init, 1), encoding="utf-8")

    gradle_file = SRC / "app/build.gradle"
    g = gradle_file.read_text(encoding="utf-8").replace("\r\n", "\n")
    # 固定 namespace 为 com.test.ts 以兼容全部既有 R/DataBinding 引用，同时允许 applicationId 切换为正式包名 com.enpu.im
    g, ns_cnt = re.subn(r"\bnamespace\s+appId\b", 'namespace "com.test.ts"', g, count=1)
    assert ns_cnt == 1, "未匹配到 app/build.gradle 中的 namespace appId"
    signing_block = "\n".join([
        "android {",
        "    signingConfigs {",
        "        release {",
        "            storeFile rootProject.file('tsdd-release.jks')",
        "            storePassword 'tsdd123456'",
        "            keyAlias 'tsdd'",
        "            keyPassword 'tsdd123456'",
        "            v1SigningEnabled true",
        "            v2SigningEnabled true",
        "        }",
        "    }",
    ])
    assert "android {" in g, "未找到 app/build.gradle 中的 android {"
    g = g.replace("android {", signing_block, 1)

    # 从 RELEASE.json 自动同步版本号（versionCode / versionName）
    g, vc_cnt = re.subn(r"\bversionCode\s+\d+\b", f"versionCode {RELEASE_VERSION_CODE}", g, count=1)
    assert vc_cnt == 1, "未匹配到 app/build.gradle 中的 versionCode"
    g, vn_cnt = re.subn(r'\bversionName\s+"[^"]+"', f'versionName "{RELEASE_VERSION}"', g, count=1)
    assert vn_cnt == 1, '未匹配到 app/build.gradle 中的 versionName'

    # 注入 WebRTC 与 OkHttp 依赖
    rtc_deps = (
        "dependencies {\n"
        "    implementation 'io.github.webrtc-sdk:android:125.6422.07'\n"
        "    implementation 'com.squareup.okhttp3:okhttp:4.12.0'\n"
    )
    assert "dependencies {\n" in g, "未找到 app/build.gradle 中的 dependencies {"
    if "io.github.webrtc-sdk:android:125.6422.07" not in g:
        g = g.replace("dependencies {\n", rtc_deps, 1)

    release_pattern = re.compile(
        r"(release\s*\{[\s\S]*?)minifyEnabled\s+true([\s\S]*?)shrinkResources\s+true([\s\S]*?)//\s*signingConfig\s+signingConfigs\.release",
        re.MULTILINE,
    )
    g_new, count = release_pattern.subn(
        r"\1minifyEnabled false\2shrinkResources false\3signingConfig signingConfigs.release",
        g,
        count=1,
    )
    assert count == 1, "未匹配到 app/build.gradle 中的 release buildType"
    g_new = g_new.replace("proguard-android.txt", "proguard-android-optimize.txt")
    assert "io.github.webrtc-sdk:android:125.6422.07" in g_new, "WebRTC 依赖注入校验失败"
    assert "com.squareup.okhttp3:okhttp:4.12.0" in g_new, "OkHttp 依赖注入校验失败"
    write_lf(gradle_file, g_new)
    print(f"[Android] API ({API_URL})、v{RELEASE_VERSION} (code={RELEASE_VERSION_CODE})、WebRTC 依赖与签名配置完成")


def patch_background_push_and_keepalive():
    # 1. WKBaseApplication.java: 默认禁止切后台断连
    base_app = SRC / "wkbase/src/main/java/com/chat/base/WKBaseApplication.java"
    ba = base_app.read_text(encoding="utf-8")
    assert "public boolean disconnect = true;" in ba, "WKBaseApplication.java 未找到 disconnect = true"
    base_app.write_text(ba.replace("public boolean disconnect = true;", "public boolean disconnect = false;", 1), encoding="utf-8")

    # 2. WKConstants.java: 升级消息与通话通知渠道 ID（绕过 Android 8+ 旧渠道低优先级缓存）
    consts = SRC / "wkbase/src/main/java/com/chat/base/config/WKConstants.java"
    ct = consts.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert '"wk_new_msg_notification"' in ct, "WKConstants.java 未找到 newMsgChannelID"
    assert '"wk_new_rtc_notification"' in ct, "WKConstants.java 未找到 newRTCChannelID"
    ct = ct.replace('"wk_new_msg_notification"', '"enpu_msg_high_v2"', 1)
    ct = ct.replace('"wk_new_rtc_notification"', '"enpu_rtc_high_v2"', 1)
    write_lf(consts, ct)

    # 3. 写入前台保活服务 EnpuKeepAliveService.kt
    svc_file = SRC / "app/src/main/java/com/test/demo2/EnpuKeepAliveService.kt"
    write_lf(svc_file, KEEPALIVE_SERVICE_KT)

    # 4. AndroidManifest.xml 补齐 Android 14 FOREGROUND_SERVICE_DATA_SYNC / USE_FULL_SCREEN_INTENT / REQUEST_DELETE_PACKAGES 权限与组件声明
    manifest = SRC / "app/src/main/AndroidManifest.xml"
    mf = manifest.read_text(encoding="utf-8").replace("\r\n", "\n")
    if "REQUEST_DELETE_PACKAGES" not in mf:
        mf = mf.replace(
            '<uses-permission android:name="android.permission.REQUEST_INSTALL_PACKAGES" />',
            '<uses-permission android:name="android.permission.REQUEST_INSTALL_PACKAGES" />\n'
            '    <uses-permission android:name="android.permission.REQUEST_DELETE_PACKAGES" />',
            1,
        )
    if '<package android:name="com.test.ts" />' not in mf:
        mf = mf.replace(
            '<package android:name="com.tencent.mm" />',
            '<package android:name="com.tencent.mm" />\n        <package android:name="com.test.ts" />',
            1,
        )
    if "FOREGROUND_SERVICE_DATA_SYNC" not in mf:
        mf = mf.replace(
            '<uses-permission android:name="android.permission.FOREGROUND_SERVICE" />',
            '<uses-permission android:name="android.permission.FOREGROUND_SERVICE" />\n'
            '    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_DATA_SYNC" />\n'
            '    <uses-permission android:name="android.permission.WAKE_LOCK" />\n'
            '    <uses-permission android:name="android.permission.USE_FULL_SCREEN_INTENT" />',
            1,
        )
    if "EnpuKeepAliveService" not in mf:
        service_decl = (
            '        <service\n'
            '            android:name="com.test.demo2.EnpuKeepAliveService"\n'
            '            android:enabled="true"\n'
            '            android:exported="false"\n'
            '            android:foregroundServiceType="dataSync" />\n'
            '    </application>'
        )
        assert "</application>" in mf, "AndroidManifest.xml 未找到 </application>"
        mf = mf.replace("</application>", service_decl, 1)
    if "EnpuCallActivity" not in mf:
        call_activity_decl = (
            '        <activity\n'
            '            android:name="com.test.demo2.EnpuCallActivity"\n'
            '            android:exported="false"\n'
            '            android:launchMode="singleTop"\n'
            '            android:screenOrientation="portrait"\n'
            '            android:showOnLockScreen="true"\n'
            '            android:turnScreenOn="true" />\n'
            '    </application>'
        )
        assert "</application>" in mf, "AndroidManifest.xml 未找到 </application>"
        mf = mf.replace("</application>", call_activity_decl, 1)
    if "EnpuGroupCallActivity" not in mf:
        group_call_activity_decl = (
            '        <activity\n'
            '            android:name="com.test.demo2.EnpuGroupCallActivity"\n'
            '            android:exported="false"\n'
            '            android:launchMode="singleTop"\n'
            '            android:configChanges="orientation|screenSize|keyboardHidden"\n'
            '            android:showOnLockScreen="true"\n'
            '            android:turnScreenOn="true" />\n'
            '    </application>'
        )
        assert "</application>" in mf, "AndroidManifest.xml 未找到 </application>"
        mf = mf.replace("</application>", group_call_activity_decl, 1)
    if "EnpuOaWebActivity" not in mf:
        oa_activity_decl = (
            '        <activity\n'
            '            android:name="com.test.demo2.EnpuOaWebActivity"\n'
            '            android:exported="false"\n'
            '            android:configChanges="orientation|screenSize|keyboardHidden"\n'
            '            android:windowSoftInputMode="adjustResize" />\n'
            '    </application>'
        )
        assert "</application>" in mf, "AndroidManifest.xml 未找到 </application>"
        mf = mf.replace("</application>", oa_activity_decl, 1)
    assert "com.test.demo2.EnpuCallActivity" in mf, "AndroidManifest.xml 未注册 EnpuCallActivity"
    assert "com.test.demo2.EnpuGroupCallActivity" in mf, "AndroidManifest.xml 未注册 EnpuGroupCallActivity"
    assert "com.test.demo2.EnpuOaWebActivity" in mf, "AndroidManifest.xml 未注册 EnpuOaWebActivity"
    write_lf(manifest, mf)

    # 5. TSApplication.kt: 禁止 onBack 断连与注销监听、启动保活与 RTC/OA 模块、升级消息/通话通知渠道为 IMPORTANCE_HIGH + 锁屏公开
    ts_app = SRC / "app/src/main/java/com/test/demo2/TSApplication.kt"
    ts = ts_app.read_text(encoding="utf-8").replace("\r\n", "\n")

    # 5a. initAll() 中初始化 EnpuRtcManager 与 EnpuOaManager
    old_init_all_tail = "        addAppFrontBack()\n        addListener()"
    new_init_all_tail = (
        "        addAppFrontBack()\n"
        "        addListener()\n"
        "        EnpuRtcManager.init(this)\n"
        "        EnpuOaManager.init(this)"
    )
    assert old_init_all_tail in ts, "TSApplication.kt 未找到 initAll() 尾部调用"
    ts = ts.replace(old_init_all_tail, new_init_all_tail, 1)

    # 5b. onActivityResumed 中进入主页后自动拉起前台保活服务并确保 RTC 信令与 OA 待办角标同步，并一次性引导卸载旧版 com.test.ts
    old_resumed = """            override fun onActivityResumed(p0: Activity) {
                ActManagerUtils.getInstance().currentActivity = p0
            }"""
    new_resumed = """            private var legacyAppChecked = false

            override fun onActivityResumed(p0: Activity) {
                ActManagerUtils.getInstance().currentActivity = p0
                if (!TextUtils.isEmpty(WKConfig.getInstance().token) && p0.javaClass.name.endsWith("TabActivity")) {
                    EnpuKeepAliveService.start(this@TSApplication)
                    EnpuRtcManager.ensureConnected()
                    EnpuOaManager.refreshBadgeFromServer()
                }
                if (!legacyAppChecked && packageName != "com.test.ts" && (p0.javaClass.name.endsWith("MainActivity") || p0.javaClass.name.endsWith("TabActivity"))) {
                    legacyAppChecked = true
                    val hasLegacy = try {
                        packageManager.getPackageInfo("com.test.ts", 0)
                        true
                    } catch (_: Throwable) {
                        false
                    }
                    if (hasLegacy) {
                        android.os.Handler(android.os.Looper.getMainLooper()).postDelayed({
                            try {
                                if (!p0.isFinishing && !p0.isDestroyed) {
                                    android.app.AlertDialog.Builder(p0)
                                        .setTitle("升级完成：请卸载旧版")
                                        .setMessage("新版「IM」已安装就绪！检测到手机中仍保留旧版「恩普内部通信」，请点击下方按钮卸载旧版，避免桌面出现两个图标或重复收到消息通知。")
                                        .setPositiveButton("一键卸载旧版") { _, _ ->
                                            try {
                                                val delIntent = android.content.Intent(
                                                    android.content.Intent.ACTION_DELETE,
                                                    android.net.Uri.parse("package:com.test.ts")
                                                )
                                                p0.startActivity(delIntent)
                                            } catch (_: Throwable) {
                                            }
                                        }
                                        .setNegativeButton("稍后", null)
                                        .show()
                                }
                            } catch (_: Throwable) {
                            }
                        }, 400L)
                    }
                }
            }"""
    assert old_resumed in ts, "TSApplication.kt 未找到 onActivityResumed"
    ts = ts.replace(old_resumed, new_resumed, 1)

    # 5c. onFront 追加保活启动、RTC 重连与 OA 角标同步；onBack 彻底移除 stopConn() 与 removeListener()
    old_front_back = re.compile(
        r"override fun onFront\(\) \{[\s\S]*?override fun onBack\(\) \{[\s\S]*?putLong\(\"lock_start_time\", WKTimeUtils\.getInstance\(\)\.currentSeconds\)\s*\}",
        re.MULTILINE,
    )
    new_front_back = """override fun onFront() {
                if (!TextUtils.isEmpty(WKConfig.getInstance().token)) {
                    WKIMUtils.getInstance().initIMListener()
                    WKUIKitApplication.getInstance().startChat()
                    UserModel.getInstance().getOnlineUsers()
                    EnpuKeepAliveService.start(this@TSApplication)
                    EnpuRtcManager.ensureConnected()
                    EnpuOaManager.refreshBadgeFromServer()
                }
            }

            override fun onBack() {
                WKUIKitApplication.getInstance().chattingChannelID = ""
                if (!TextUtils.isEmpty(WKConfig.getInstance().token)) {
                    WKUIKitApplication.getInstance().startChat()
                }
                WKSharedPreferencesUtil.getInstance()
                    .putLong("lock_start_time", WKTimeUtils.getInstance().currentSeconds)
            }"""
    ts, cnt_fb = old_front_back.subn(new_front_back, ts, count=1)
    assert cnt_fb == 1, "TSApplication.kt 未匹配到 onFront/onBack 回调块"

    # 5d. createNotificationChannel 升级为 IMPORTANCE_HIGH + 锁屏可见 + 震动
    old_ch = """            val importance = NotificationManager.IMPORTANCE_DEFAULT
            val channel = NotificationChannel(WKConstants.newMsgChannelID, name, importance)
            channel.description = description
            channel.enableVibration(true) //是否有震动"""
    new_ch = """            val importance = NotificationManager.IMPORTANCE_HIGH
            val channel = NotificationChannel(WKConstants.newMsgChannelID, name, importance)
            channel.description = description
            channel.lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            channel.enableVibration(true)
            channel.vibrationPattern = longArrayOf(0, 250, 150, 250)"""
    assert old_ch in ts, "TSApplication.kt 未找到 createNotificationChannel IMPORTANCE_DEFAULT"
    ts = ts.replace(old_ch, new_ch, 1)

    # 5e. createNotificationRTCChannel 升级为 IMPORTANCE_HIGH + 锁屏可见
    old_rtc_ch = """            val importance = NotificationManager.IMPORTANCE_DEFAULT
            val channel = NotificationChannel(WKConstants.newRTCChannelID, name, importance)
            channel.description = description
            channel.enableVibration(true)"""
    new_rtc_ch = """            val importance = NotificationManager.IMPORTANCE_HIGH
            val channel = NotificationChannel(WKConstants.newRTCChannelID, name, importance)
            channel.description = description
            channel.lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            channel.enableVibration(true)"""
    assert old_rtc_ch in ts, "TSApplication.kt 未找到 createNotificationRTCChannel IMPORTANCE_DEFAULT"
    ts = ts.replace(old_rtc_ch, new_rtc_ch, 1)
    write_lf(ts_app, ts)

    # 6. PushNotificationHelper.kt: MESSAGE 渠道升级为 IMPORTANCE_HIGH + VISIBILITY_PUBLIC + 震动
    helper = SRC / "wkuikit/src/main/java/com/chat/uikit/utils/PushNotificationHelper.kt"
    hp = helper.read_text(encoding="utf-8").replace("\r\n", "\n")
    old_msg_ch = """    private val MESSAGE = NotificationCompatUtil.Channel(
        channelId = WKConstants.newMsgChannelID,
        name = WKBaseApplication.getInstance().context.getString(R.string.new_msg_notification),
        importance = NotificationManager.IMPORTANCE_DEFAULT,
        sound = Uri.parse("android.resource://" + WKBaseApplication.getInstance().context.packageName + "/" + R.raw.newmsg)
    )"""
    new_msg_ch = """    private val MESSAGE = NotificationCompatUtil.Channel(
        channelId = WKConstants.newMsgChannelID,
        name = WKBaseApplication.getInstance().context.getString(R.string.new_msg_notification),
        importance = NotificationManager.IMPORTANCE_HIGH,
        lockScreenVisibility = NotificationCompat.VISIBILITY_PUBLIC,
        vibrate = longArrayOf(0, 250, 150, 250),
        sound = Uri.parse("android.resource://" + WKBaseApplication.getInstance().context.packageName + "/" + R.raw.newmsg)
    )"""
    assert old_msg_ch in hp, "PushNotificationHelper.kt 未找到 MESSAGE 渠道定义"
    helper.write_text(hp.replace(old_msg_ch, new_msg_ch, 1), encoding="utf-8")

    # 7. NotificationCompatUtil.kt: 补全锁屏可见性、修正 PendingIntent 标志、仅通话用 fullScreenIntent
    ncu = SRC / "wkbase/src/main/java/com/chat/base/utils/NotificationCompatUtil.kt"
    nc = ncu.read_text(encoding="utf-8").replace("\r\n", "\n")
    nc = nc.replace(
        "PendingIntent.getActivity(context, 0, intent, PendingIntent.FLAG_IMMUTABLE)",
        "PendingIntent.getActivity(context, 0, intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)",
    )
    nc = nc.replace(
        "if(NotificationManager.IMPORTANCE_HIGH == channel.importance) builder.setFullScreenIntent(pendingIntent, false)",
        "if(NotificationManager.IMPORTANCE_HIGH == channel.importance && channel.channelId == com.chat.base.config.WKConstants.newRTCChannelID) builder.setFullScreenIntent(pendingIntent, false)",
    )
    old_create_ch = "            notificationChannel.vibrationPattern = channel.vibrate  // 震动模式"
    new_create_ch = (
        "            notificationChannel.lockscreenVisibility = channel.lockScreenVisibility\n"
        "            if (channel.vibrate != null) notificationChannel.enableVibration(true)\n"
        "            notificationChannel.vibrationPattern = channel.vibrate  // 震动模式"
    )
    assert old_create_ch in nc, "NotificationCompatUtil.kt 未找到 createChannel 震动行"
    nc = nc.replace(old_create_ch, new_create_ch, 1)
    ncu.write_text(nc, encoding="utf-8")

    # 8. WKIMUtils.java: 修复 channel == null 漏通知、setting 空安全及按会话分 ID 展示通知
    im_utils = SRC / "wkuikit/src/main/java/com/chat/uikit/chat/manager/WKIMUtils.java"
    iu = im_utils.read_text(encoding="utf-8").replace("\r\n", "\n")

    old_ch_check = "if (channel != null && channel.mute == 0) {"
    assert old_ch_check in iu, "WKIMUtils.java 未找到 channel != null && channel.mute == 0"
    iu = iu.replace(old_ch_check, "if (channel == null || channel.mute == 0) {", 1)

    old_notice_guard = """        int msgNotice = WKConfig.getInstance().getUserInfo().setting.new_msg_notice;
        if (msgNotice == 0) {
            return;
        }"""
    new_notice_guard = """        UserInfoSetting userSetting = WKConfig.getInstance().getUserInfo() != null ? WKConfig.getInstance().getUserInfo().setting : null;
        if (userSetting != null && userSetting.new_msg_notice == 0) {
            return;
        }"""
    assert old_notice_guard in iu, "WKIMUtils.java 未找到 showNotification new_msg_notice 判断"
    iu = iu.replace(old_notice_guard, new_notice_guard, 1)

    old_title = "String showTitle = TextUtils.isEmpty(channel.channelRemark) ? channel.channelName : channel.channelRemark;"
    new_title = 'String showTitle = (channel != null && !TextUtils.isEmpty(channel.channelRemark)) ? channel.channelRemark : ((channel != null && !TextUtils.isEmpty(channel.channelName)) ? channel.channelName : "IM");'
    assert old_title in iu, "WKIMUtils.java 未找到 showTitle 定义"
    iu = iu.replace(old_title, new_title, 1)

    old_notify = "PushNotificationHelper.INSTANCE.notifyMessage(WKUIKitApplication.getInstance().getContext(), 1, showTitle, showContent);"
    new_notify = """int notifyId = (channel != null && !TextUtils.isEmpty(channel.channelID)) ? (Math.abs(channel.channelID.hashCode() % 100000) + 100) : 1;
        PushNotificationHelper.INSTANCE.notifyMessage(WKUIKitApplication.getInstance().getContext(), notifyId, showTitle, showContent);"""
    assert old_notify in iu, "WKIMUtils.java 未找到 notifyMessage 调用"
    iu = iu.replace(old_notify, new_notify, 1)

    im_utils.write_text(iu, encoding="utf-8")

    # 9. DownloadApkUtils.java: 修复语义化版本号去点转整数比较（例如 1.5.16 -> 1516 > 1.6.0 -> 160）的隐患
    dl_utils = SRC / "wkbase/src/main/java/com/chat/base/utils/DownloadApkUtils.java"
    if dl_utils.exists():
        du = dl_utils.read_text(encoding="utf-8").replace("\r\n", "\n")
        old_ver_cmp = re.compile(
            r"int appVersionCode = Integer\.valueOf\(pkgInfo\.versionName\.replaceAll\([^)]+\)\);\s*"
            r"int netVersion = Integer\.valueOf\(version\.replaceAll\([^)]+\)\.trim\(\)\);\s*"
            r"if \(netVersion >= appVersionCode\) \{",
            re.MULTILINE,
        )
        new_ver_cmp = (
            "if (pkgInfo != null && pkgInfo.versionName != null && version != null "
            "&& pkgInfo.versionName.trim().equals(version.trim())) {"
        )
        du2, cnt_du = old_ver_cmp.subn(new_ver_cmp, du, count=1)
        if cnt_du == 1:
            write_lf(dl_utils, du2)
    print("[Android] 后台不断连、前台保活服务与高优先级横幅通知补丁全部应用完成！")


def patch_strings_and_colors():
    zh_str = SRC / "app/src/main/res/values/strings.xml"
    t = zh_str.read_text(encoding="utf-8")
    t = re.sub(r'(<string\s+name="app_name"[^>]*>)[^<]*(</string>)', r"\g<1>IM\g<2>", t)
    t = re.sub(r'(<string\s+name="app_slogan"[^>]*>)[^<]*(</string>)', r"\g<1>安全高效的企业内部通信平台\g<2>", t)
    zh_str.write_text(t, encoding="utf-8")

    en_str = SRC / "app/src/main/res/values-en/strings.xml"
    if en_str.exists():
        te = en_str.read_text(encoding="utf-8")
        te = re.sub(r'(<string\s+name="app_name"[^>]*>)[^<]*(</string>)', r"\g<1>IM\g<2>", te)
        te = re.sub(r'(<string\s+name="app_slogan"[^>]*>)[^<]*(</string>)', r"\g<1>Secure &amp; Efficient Enterprise Messaging\g<2>", te)
        en_str.write_text(te, encoding="utf-8")

    replaced_files = 0
    for f in SRC.rglob("strings.xml"):
        c = f.read_text(encoding="utf-8", errors="ignore")
        c2 = (
            c.replace("唐僧叨叨", "IM")
             .replace("WuKong ID", "IM号")
             .replace("悟空ID", "IM号")
             .replace("悟空 ID", "IM号")
             .replace("叨叨号", "IM号")
        )
        if c2 != c:
            f.write_text(c2, encoding="utf-8")
            replaced_files += 1

    theme_java = SRC / "wkbase/src/main/java/com/chat/base/ui/Theme.java"
    tj = theme_java.read_text(encoding="utf-8")
    tj2 = re.sub(r"0x[fF]{2}[fF]65835", "0xFF4A90E2", tj)
    tj2 = re.sub(r"0x95[fF]65835", "0x954A90E2", tj2)
    assert tj2 != tj, "Theme.java 中未匹配到原始主色 0xFFf65835"
    theme_java.write_text(tj2, encoding="utf-8")

    light_map = {
        "colorAccent": "#4A90E2",
        "colorAccentUn": "#954A90E2",
        "colorAccentDisabled": "#A9CCF2",
        "color_text_select_cursor": "#954A90E2",
        "chat_send_bg_normal": "#DCEBFB",
        "chat_send_bg_select": "#C2DCF7",
        "send_text_color": "#172A3E",
        "homeColor": "#EFF3F8",
        "screen_bg": "#EFF3F8",
        "lineColor": "#DCE6F0",
    }
    dark_map = {
        "colorAccent": "#5B9FF0",
        "colorAccentUn": "#955B9FF0",
        "colorAccentDisabled": "#2B4B72",
        "color_text_select_cursor": "#955B9FF0",
        "chat_send_bg_normal": "#234A7A",
        "chat_send_bg_select": "#2D5B94",
        "send_text_color": "#EEF5FD",
        "homeColor": "#111824",
        "screen_bg": "#111824",
        "lineColor": "#253244",
    }
    for f in SRC.rglob("color*.xml"):
        if "res/values" not in f.as_posix():
            continue
        is_night = "values-night" in f.as_posix()
        cmap = dark_map if is_night else light_map
        txt = f.read_text(encoding="utf-8", errors="ignore")
        orig = txt
        for k, v in cmap.items():
            txt = replace_xml_color(txt, k, v)
        if not is_night:
            txt = re.sub(r"#[fF]65835", "#4A90E2", txt)
            txt = re.sub(r"#95[fF]65835", "#954A90E2", txt)
        if txt != orig:
            f.write_text(txt, encoding="utf-8")
            print(f"[Android] 已更新色板: {f}")

    print(f"[Android] 文案与配色替换完成 (strings.xml 更新 {replaced_files} 处)")


def patch_icons():
    fullbleed = render_svg_rgba(ASSETS / "enpu-logo-fullbleed.svg", 1024)
    rounded = render_svg_rgba(ASSETS / "enpu-logo-rounded.svg", 1024)

    densities = {
        "mipmap-mdpi": 48,
        "mipmap-hdpi": 72,
        "mipmap-xhdpi": 96,
        "mipmap-xxhdpi": 144,
        "mipmap-xxxhdpi": 192,
    }
    for folder, px in densities.items():
        d = SRC / "app/src/main/res" / folder
        if d.exists():
            fullbleed.resize((px, px), Image.LANCZOS).save(d / "ic_logo.webp", format="WEBP", quality=95)
            make_circle_icon(fullbleed, px).save(d / "ic_logo_round.webp", format="WEBP", quality=95)
            print(f"[Android] 已替换启动图标: {d}/ic_logo*.webp ({px}x{px})")

    wklogin_res = SRC / "wklogin/src/main/res"
    if wklogin_res.exists():
        for img_file in wklogin_res.rglob("*"):
            if img_file.suffix.lower() in (".png", ".webp") and ("logo" in img_file.stem.lower()):
                try:
                    with Image.open(img_file) as im:
                        w, h = im.size
                    fmt = "WEBP" if img_file.suffix.lower() == ".webp" else "PNG"
                    rounded.resize((w, h), Image.LANCZOS).save(img_file, format=fmt)
                    print(f"[Android] 已替换登录页 Logo: {img_file} ({w}x{h})")
                except Exception as e:
                    print(f"[Android] 跳过 {img_file}: {e}")


def make_rtc_rounded_bg(big: int) -> Image.Image:
    """绘制方案B（#4A90E2 雾光淡蓝）圆角图标底图"""
    grad = Image.new("RGBA", (big, big), (74, 144, 226, 255))
    gdraw = ImageDraw.Draw(grad)
    top_rgb = (91, 159, 240)
    bot_rgb = (59, 126, 208)
    for y in range(big):
        t = y / max(big - 1, 1)
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * t)
        gdraw.line([(0, y), (big - 1, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (big, big), 0)
    mdraw = ImageDraw.Draw(mask)
    radius = int(big * 0.24)
    mdraw.rounded_rectangle((0, 0, big - 1, big - 1), radius=radius, fill=255)

    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    out.paste(grad, (0, 0), mask)
    return out


def draw_voice_call_icon(size: int = 120) -> Image.Image:
    """使用 Pillow 绘制清晰的方案B（#4A90E2）圆角语音通话图标"""
    big = size * 4
    img = make_rtc_rounded_bg(big)

    # 在透明层绘制标准电话听筒（底部弧形连接左右两侧向内收口的听筒/话筒），再旋转 -45 度
    layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = big // 2, big // 2
    white = (255, 255, 255, 255)

    # 弧形手柄主体（向下弯曲，开口朝上）
    arc_box = (
        int(big * 0.19),
        int(big * 0.08),
        int(big * 0.81),
        int(big * 0.70),
    )
    d.arc(arc_box, start=25, end=155, fill=white, width=int(big * 0.115))

    # 左右两侧向内弯曲的听筒与话筒圆角块（位于弧线两端内侧）
    ear_w = int(big * 0.155)
    ear_h = int(big * 0.165)
    ear_r = int(big * 0.048)
    d.rounded_rectangle(
        (int(big * 0.21), int(big * 0.42), int(big * 0.21) + ear_w, int(big * 0.42) + ear_h),
        radius=ear_r,
        fill=white,
    )
    d.rounded_rectangle(
        (int(big * 0.79) - ear_w, int(big * 0.42), int(big * 0.79), int(big * 0.42) + ear_h),
        radius=ear_r,
        fill=white,
    )

    # 顺时针旋转 45 度，得到经典的左下弧线、右上开口电话听筒
    rotated = layer.rotate(-45, resample=Image.BICUBIC, center=(cx, cy))
    img.alpha_composite(rotated)
    return img.resize((size, size), Image.LANCZOS)


def draw_video_call_icon(size: int = 120) -> Image.Image:
    """使用 Pillow 绘制清晰的方案B（#4A90E2）圆角视频通话图标"""
    big = size * 4
    img = make_rtc_rounded_bg(big)
    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)

    # 左侧圆角摄像机机身
    body_box = (
        int(big * 0.18),
        int(big * 0.30),
        int(big * 0.63),
        int(big * 0.70),
    )
    d.rounded_rectangle(body_box, radius=int(big * 0.085), fill=white)

    # 右侧简洁梯形镜头
    lens_poly = [
        (int(big * 0.655), int(big * 0.435)),
        (int(big * 0.82), int(big * 0.33)),
        (int(big * 0.82), int(big * 0.67)),
        (int(big * 0.655), int(big * 0.565)),
    ]
    d.polygon(lens_poly, fill=white)

    return img.resize((size, size), Image.LANCZOS)


def patch_webrtc_rtc():
    """复制 Android 原生 WebRTC 通话源码并生成方案B 功能面板图标"""
    target_dir = SRC / "app/src/main/java/com/test/demo2"
    target_dir.mkdir(parents=True, exist_ok=True)
    for filename in ("EnpuRtcManager.kt", "EnpuCallActivity.kt", "EnpuGroupCallActivity.kt"):
        src_file = RTC_SRC_DIR / filename
        assert src_file.exists(), f"未找到 WebRTC 源码文件: {src_file}"
        dst_file = target_dir / filename
        write_lf(dst_file, src_file.read_text(encoding="utf-8"))
        print(f"[Android] 已写入 WebRTC 源码: {dst_file}")

    drawable_dir = SRC / "app/src/main/res/drawable-xxhdpi"
    drawable_dir.mkdir(parents=True, exist_ok=True)
    voice_icon = drawable_dir / "ic_enpu_voice_call.png"
    video_icon = drawable_dir / "ic_enpu_video_call.png"
    draw_voice_call_icon(120).save(voice_icon, format="PNG")
    draw_video_call_icon(120).save(video_icon, format="PNG")
    assert voice_icon.exists() and voice_icon.stat().st_size > 200, "语音通话图标生成失败"
    assert video_icon.exists() and video_icon.stat().st_size > 200, "视频通话图标生成失败"
    print(f"[Android] 已生成方案B 通话图标: {voice_icon.name}, {video_icon.name}")


def draw_oa_approval_icon(size: int = 120) -> Image.Image:
    """使用 Pillow 绘制清晰的方案B（#4A90E2）圆角审批工作台图标（剪贴板 + 对勾）"""
    big = size * 4
    img = make_rtc_rounded_bg(big)
    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    theme_blue = (66, 134, 214, 255)

    # 白色圆角单据面板
    board_box = (int(big * 0.24), int(big * 0.24), int(big * 0.76), int(big * 0.80))
    d.rounded_rectangle(board_box, radius=int(big * 0.065), fill=white)

    # 顶部夹子突起
    clip_box = (int(big * 0.38), int(big * 0.17), int(big * 0.62), int(big * 0.28))
    d.rounded_rectangle(clip_box, radius=int(big * 0.045), fill=white)
    inner_clip = (int(big * 0.43), int(big * 0.205), int(big * 0.57), int(big * 0.245))
    d.rounded_rectangle(inner_clip, radius=int(big * 0.02), fill=theme_blue)

    # 中部方案B蓝色审批通过对勾
    stroke_w = int(big * 0.065)
    p1 = (int(big * 0.36), int(big * 0.53))
    p2 = (int(big * 0.46), int(big * 0.63))
    p3 = (int(big * 0.65), int(big * 0.42))
    d.line([p1, p2, p3], fill=theme_blue, width=stroke_w, joint="curve")

    return img.resize((size, size), Image.LANCZOS)


def draw_oa_org_icon(size: int = 120) -> Image.Image:
    """使用 Pillow 绘制清晰的方案B（#4A90E2）圆角企业组织架构图标（三级树形节点）"""
    big = size * 4
    img = make_rtc_rounded_bg(big)
    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)

    lw = int(big * 0.055)
    # 连接干线
    d.line([(int(big * 0.50), int(big * 0.35)), (int(big * 0.50), int(big * 0.52))], fill=white, width=lw)
    d.line([(int(big * 0.30), int(big * 0.52)), (int(big * 0.70), int(big * 0.52))], fill=white, width=lw)
    d.line([(int(big * 0.30), int(big * 0.52)), (int(big * 0.30), int(big * 0.64))], fill=white, width=lw)
    d.line([(int(big * 0.70), int(big * 0.52)), (int(big * 0.70), int(big * 0.64))], fill=white, width=lw)

    # 顶层组织节点与两个下级部门节点
    r = int(big * 0.04)
    d.rounded_rectangle((int(big * 0.37), int(big * 0.20), int(big * 0.63), int(big * 0.36)), radius=r, fill=white)
    d.rounded_rectangle((int(big * 0.18), int(big * 0.63), int(big * 0.42), int(big * 0.79)), radius=r, fill=white)
    d.rounded_rectangle((int(big * 0.58), int(big * 0.63), int(big * 0.82), int(big * 0.79)), radius=r, fill=white)

    return img.resize((size, size), Image.LANCZOS)


def patch_enpu_oa():
    """复制 Android 原生审批工作台与组织架构源码并生成方案B 入口图标"""
    target_dir = SRC / "app/src/main/java/com/test/demo2"
    target_dir.mkdir(parents=True, exist_ok=True)
    for filename in ("EnpuOaWebActivity.kt", "EnpuOaManager.kt"):
        src_file = OA_SRC_DIR / filename
        assert src_file.exists(), f"未找到 Android OA 源码文件: {src_file}"
        dst_file = target_dir / filename
        write_lf(dst_file, src_file.read_text(encoding="utf-8"))
        print(f"[Android] 已写入 OA 源码: {dst_file}")

    drawable_dir = SRC / "app/src/main/res/drawable-xxhdpi"
    drawable_dir.mkdir(parents=True, exist_ok=True)
    approval_icon = drawable_dir / "ic_enpu_oa_approval.png"
    org_icon = drawable_dir / "ic_enpu_oa_org.png"
    draw_oa_approval_icon(120).save(approval_icon, format="PNG")
    draw_oa_org_icon(120).save(org_icon, format="PNG")
    assert approval_icon.exists() and approval_icon.stat().st_size > 200, "审批工作台图标生成失败"
    assert org_icon.exists() and org_icon.stat().st_size > 200, "组织架构图标生成失败"
    print(f"[Android] 已生成方案B OA 图标: {approval_icon.name}, {org_icon.name}")


def patch_internal_ca_security_config():
    """若 ASSETS/enpu-internal-ca.crt 存在，自动写入 Android Network Security Config 信任该企业内网根证书"""
    ca_file = ASSETS / "enpu-internal-ca.crt"
    if not ca_file.is_file():
        print("[Android] 未检测到 enpu-internal-ca.crt，跳过内网根证书注入")
        return

    raw_dir = SRC / "app/src/main/res/raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    ca_dst = raw_dir / "enpu_internal_ca.crt"
    write_lf(ca_dst, ca_file.read_text(encoding="utf-8"))

    xml_dir = SRC / "app/src/main/res/xml"
    xml_dir.mkdir(parents=True, exist_ok=True)
    nsc_xml = """<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <base-config cleartextTrafficPermitted="false">
        <trust-anchors>
            <certificates src="@raw/enpu_internal_ca" />
            <certificates src="system" />
            <certificates src="user" />
        </trust-anchors>
    </base-config>
</network-security-config>
"""
    write_lf(xml_dir / "enpu_network_security_config.xml", nsc_xml)

    manifest = SRC / "app/src/main/AndroidManifest.xml"
    mf = manifest.read_text(encoding="utf-8").replace("\r\n", "\n")
    if "android:networkSecurityConfig=" in mf:
        mf = re.sub(
            r'android:networkSecurityConfig="[^"]*"',
            'android:networkSecurityConfig="@xml/enpu_network_security_config"',
            mf,
            count=1,
        )
    else:
        assert "<application" in mf, "AndroidManifest.xml 未找到 <application"
        mf = mf.replace(
            "<application",
            '<application\n        android:networkSecurityConfig="@xml/enpu_network_security_config"',
            1,
        )
    write_lf(manifest, mf)
    print("[Android] 已注入 enpu_internal_ca.crt 与 enpu_network_security_config.xml")


if __name__ == "__main__":
    patch_api_and_gradle()
    patch_internal_ca_security_config()
    patch_background_push_and_keepalive()
    patch_webrtc_rtc()
    patch_enpu_oa()
    patch_strings_and_colors()
    patch_icons()
    print("[Android] 方案B + 后台消息实时推送 + 原生 1v1 WebRTC 音视频通话 + 企业审批与组织架构补丁全部应用成功！")
