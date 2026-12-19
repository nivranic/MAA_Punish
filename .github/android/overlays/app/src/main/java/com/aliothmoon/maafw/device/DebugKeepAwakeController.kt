package com.aliothmoon.maafw.device

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.PowerManager
import com.aliothmoon.maafw.privileged.PrivilegedServicePort
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import timber.log.Timber
import java.util.concurrent.atomic.AtomicBoolean

/** 调试档位；与 `RemoteService.applyDeviceProfile` 的位掩码一一对应 */
object DebugDeviceProfile {
    const val DARK_MODE = 1 shl 0
    const val DISABLE_AUTO_BRIGHTNESS = 1 shl 1
    const val MIN_BRIGHTNESS = 1 shl 2
    const val DIRECT_CHARGE = 1 shl 3
    const val ALL = DARK_MODE or DISABLE_AUTO_BRIGHTNESS or MIN_BRIGHTNESS or DIRECT_CHARGE
}

/** 持锁动作的抽象；生产实现包着 Android WakeLock，JVM 单测换计数 fake */
internal interface DebugKeepAwakeLock {
    val isHeld: Boolean
    fun acquire()
    fun release()
}

private class PowerManagerWakeLock(private val delegate: PowerManager.WakeLock) : DebugKeepAwakeLock {
    override val isHeld: Boolean get() = delegate.isHeld
    override fun acquire() = delegate.acquire()
    override fun release() = delegate.release()
}

/**
 * 来源集合与计数：首个来源 arm 才上锁，最后一个来源 disarm 才放锁
 *
 * 不碰 Android API，单测直接跑；集合按插入序保存，日志里能看出是谁还压着锁
 */
internal class DebugKeepAwakeSources {
    private val owners = LinkedHashSet<String>()

    /** @return 这次调用是否让来源数从 0 变成 1 */
    fun arm(source: String): Boolean = synchronized(this) {
        val added = owners.add(source)
        added && owners.size == 1
    }

    /** @return 这次调用是否让来源数从 1 变成 0 */
    fun disarm(source: String): Boolean = synchronized(this) {
        val removed = owners.remove(source)
        removed && owners.isEmpty()
    }
}

/**
 * 调试档的 App 侧控制器：持一块亮屏锁，并在每个进程第一次持锁时把设备档位推给特权进程
 *
 * 用来源计数而不是单个布尔：屏保与快捷面板各自持有、各自释放，谁也不会把另一方还需要的锁放掉。
 * 系统设置由特权进程逐位写后读回（见 `RemoteServiceImpl.applyDeviceProfile`），这里只负责
 * 「什么时候尝试一次」；任何失败都只记日志，不向上抛。
 */
class DebugKeepAwakeController internal constructor(
    private val newWakeLock: () -> DebugKeepAwakeLock?,
    private val profileApplier: suspend (Int) -> Int,
    private val scope: CoroutineScope,
    private val profileFlags: Int = DebugDeviceProfile.ALL,
    usbDebugConnected: StateFlow<Boolean>? = null,
) {

    /** 生产构造：接 Android PowerManager 与特权进程服务面；单测走主构造塞 fake */
    constructor(
        context: Context,
        servicePort: PrivilegedServicePort,
        scope: CoroutineScope,
    ) : this(
        newWakeLock = { createWakeLock(context) },
        profileApplier = { flags -> servicePort.useService { it.applyDeviceProfile(flags) } },
        scope = scope,
        usbDebugConnected = UsbDebugConnection.observe(context),
    )

    private val lock = Any()
    private val sources = DebugKeepAwakeSources()
    private val profileApplied = AtomicBoolean(false)

    /**
     * 「USB 连接到电脑且开着 adb」——快捷面板那个开关只在这时为真
     *
     * 取系统那条 sticky 广播而不是看充电状态：这台机器接扩展坞时报 AC 供电，
     * 拿 plugged 类型判会误判成「插着充电器」。
     */
    val usbDebugConnected: StateFlow<Boolean> = usbDebugConnected ?: MutableStateFlow(false)

    private val _isHeld = MutableStateFlow(false)

    /** 当前是否真的拿着亮屏锁；来源还在集合里但 WakeLock 申请失败时是 false */
    val isHeld: StateFlow<Boolean> = _isHeld.asStateFlow()

    /** 只在本对象的锁内读写 */
    private var wakeLock: DebugKeepAwakeLock? = null

    /** 登记一个来源；首个来源生效时上锁，并尝试一次调试档 */
    fun arm(source: String) {
        val first = synchronized(lock) {
            val first = sources.arm(source)
            if (first && !_isHeld.value) {
                val held = runCatching { newWakeLock()?.also { it.acquire() } }
                    .onFailure { Timber.w(it, "DebugKeepAwake: acquire wake lock failed") }
                    .getOrNull()
                wakeLock = held
                _isHeld.value = held?.isHeld == true
            }
            first
        }
        if (first) applyProfileOnce()
    }

    /** 注销一个来源；最后一个来源撤销时放锁，之后再 arm 会重新申请 */
    fun disarm(source: String) {
        synchronized(lock) {
            if (!sources.disarm(source)) return
            if (!_isHeld.value) {
                wakeLock = null
                return
            }
            wakeLock?.let { held ->
                runCatching { held.release() }
                    .onFailure { Timber.w(it, "DebugKeepAwake: release wake lock failed") }
            }
            wakeLock = null
            _isHeld.value = false
        }
    }

    /** 每个进程只推一次；app 进程结束不还原任何系统设置 */
    private fun applyProfileOnce() {
        if (!profileApplied.compareAndSet(false, true)) return
        scope.launch {
            runCatching { profileApplier(profileFlags) }
                .onSuccess { applied ->
                    Timber.i(
                        "DebugKeepAwake: device profile requested=%d applied=%d",
                        profileFlags,
                        applied,
                    )
                }
                .onFailure { Timber.w(it, "DebugKeepAwake: apply device profile failed") }
        }
    }

    companion object {
        const val WAKE_LOCK_TAG = "MaaFw:DebugKeepAwake"

        /** 熄屏挂机（ScreenSaverOverlayManager）持有；窗口撤掉时释放 */
        const val SOURCE_SCREEN_SAVER = "screen-saver"

        /** 快捷面板的「调试中，禁锁屏」持有；USB 调试会话结束后释放 */
        const val SOURCE_USB_DEBUG = "usb-debug"
    }
}

/** 生产 WakeLock：引用计数由 [DebugKeepAwakeController] 自己管，这里关掉系统那层计数 */
private fun createWakeLock(context: Context): DebugKeepAwakeLock? {
    val manager = context.getSystemService(Context.POWER_SERVICE) as? PowerManager ?: return null
    @Suppress("DEPRECATION")
    val delegate = manager.newWakeLock(
        PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ON_AFTER_RELEASE,
        DebugKeepAwakeController.WAKE_LOCK_TAG,
    )
    delegate.setReferenceCounted(false)
    return PowerManagerWakeLock(delegate)
}

/**
 * `android.hardware.usb.action.USB_STATE` 的粘性广播：connected + adb 才算连到电脑
 *
 * 三个常量在隐藏 API 里（`UsbManager.ACTION_USB_STATE` 等），不引 hidden-api 包装，
 * 直接用字面量——广播名与 extra 名是系统稳定契约。
 */
private object UsbDebugConnection {
    private const val ACTION_USB_STATE = "android.hardware.usb.action.USB_STATE"
    private const val EXTRA_CONNECTED = "connected"
    private const val EXTRA_ADB = "adb"

    fun observe(context: Context): StateFlow<Boolean> {
        val app = context.applicationContext
        val state = MutableStateFlow(read(app))
        val receiver = object : android.content.BroadcastReceiver() {
            override fun onReceive(receiverContext: Context?, intent: Intent?) {
                state.value = intent?.let(::parse) ?: false
            }
        }
        runCatching {
            app.registerReceiver(receiver, IntentFilter(ACTION_USB_STATE))
        }.onFailure { Timber.w(it, "DebugKeepAwake: usb state receiver failed") }
        return state.asStateFlow()
    }

    private fun read(context: Context): Boolean = runCatching {
        context.registerReceiver(null, IntentFilter(ACTION_USB_STATE))?.let(::parse) ?: false
    }.getOrDefault(false)

    private fun parse(intent: Intent): Boolean =
        intent.getBooleanExtra(EXTRA_CONNECTED, false) && intent.getBooleanExtra(EXTRA_ADB, false)
}
