"""调试档与「调试中，禁锁屏」：App 侧持锁控制器、AIDL 88、设置链路与快捷面板开关。

远程侧逐位写后读回，返回实际生效位；这台 ROM 会回滚 adb shell 写的 system 亮度，
所以失败是预期分支，只在对应位上体现。屏保窗口盖出/撤掉时由同一个控制器持锁/放锁。

与前序模块共用锚点区域的声明类改动（AIDL 88、CoreModule 的 import/DI、设置与
Session 字段、AppSettingsManager、TasksRunnerBar、ScreenSaver 的 import、
FakePrivilegedService 的 stub）已合并到对应模块的补丁条目；本文件保留
RemoteServiceImpl 与其余独立位置的调试档实现。
"""

KOTLIN = "app/src/main/java/com/aliothmoon/maafw/"

DEBUG_KEEP_AWAKE_PATCHES = (
    (
        KOTLIN + "remote/RemoteServiceImpl.kt",
        "import com.aliothmoon.maafw.constant.DefaultDisplayConfig\n"
        "import com.aliothmoon.maafw.constant.DisplayMode\n"
        "import com.aliothmoon.maafw.maa.MaaFrameworkLoader\n",
        "import com.aliothmoon.maafw.constant.DefaultDisplayConfig\n"
        "import com.aliothmoon.maafw.constant.DisplayMode\n"
        "import com.aliothmoon.maafw.device.DebugDeviceProfile\n"
        "import com.aliothmoon.maafw.maa.MaaFrameworkLoader\n",
    ),
    (
        KOTLIN + "remote/RemoteServiceImpl.kt",
        "import com.aliothmoon.maafw.third.wrappers.ServiceManager\n"
        "import com.aliothmoon.maafw.third.Workarounds\n"
        "import android.graphics.Bitmap\n"
        "import android.view.Surface\n"
        "import android.os.Process\n"
        "import android.provider.Settings\n",
        "import com.aliothmoon.maafw.third.wrappers.ServiceManager\n"
        "import com.aliothmoon.maafw.third.Workarounds\n"
        "import android.app.UiModeManager\n"
        "import android.content.Intent\n"
        "import android.content.IntentFilter\n"
        "import android.graphics.Bitmap\n"
        "import android.os.BatteryManager\n"
        "import android.view.Surface\n"
        "import android.os.Process\n"
        "import android.provider.Settings\n",
    ),
    (
        KOTLIN + "remote/RemoteServiceImpl.kt",
        "    override fun setPackageNetworkingEnabled(packageName: String?, enabled: Boolean): Boolean {\n",
        "    /**\n"
        "     * 调试档：逐位独立执行并读回，只把真正生效的位报回去\n"
        "     *\n"
        "     * 这台 ROM 会把 adb shell 写的 system 亮度/超时回滚（实测读回原值），所以每一位都必须\n"
        "     * 写后读回；任何一位失败或读回不符只影响该位，不向 App 抛异常\n"
        "     */\n"
        "    override fun applyDeviceProfile(flags: Int): Int {\n"
        "        var applied = 0\n"
        "        if (flags and DebugDeviceProfile.DARK_MODE != 0 && applyDarkMode()) {\n"
        "            applied = applied or DebugDeviceProfile.DARK_MODE\n"
        "        }\n"
        "        if (flags and DebugDeviceProfile.DISABLE_AUTO_BRIGHTNESS != 0 && applyAutoBrightnessOff()) {\n"
        "            applied = applied or DebugDeviceProfile.DISABLE_AUTO_BRIGHTNESS\n"
        "        }\n"
        "        if (flags and DebugDeviceProfile.MIN_BRIGHTNESS != 0 && applyMinBrightness()) {\n"
        "            applied = applied or DebugDeviceProfile.MIN_BRIGHTNESS\n"
        "        }\n"
        "        if (flags and DebugDeviceProfile.DIRECT_CHARGE != 0 && applyDirectCharge()) {\n"
        "            applied = applied or DebugDeviceProfile.DIRECT_CHARGE\n"
        "        }\n"
        '        Ln.i("$TAG: applyDeviceProfile(flags=$flags) applied=$applied")\n'
        "        return applied\n"
        "    }\n"
        "\n"
        "    /** 深色模式走 UiModeManager；uid 2000 也未必有 MODIFY_DAY_NIGHT_MODE，拿不到就按失败返回 */\n"
        '    @Suppress("DEPRECATION")\n'
        "    private fun applyDarkMode(): Boolean = try {\n"
        "        val manager = FakeContext.get().getSystemService(UiModeManager::class.java)\n"
        "        if (manager == null) {\n"
        '            Ln.w("$TAG: UiModeManager unavailable")\n'
        "            false\n"
        "        } else {\n"
        "            manager.setNightMode(UiModeManager.MODE_NIGHT_YES)\n"
        "            val applied = manager.nightMode == UiModeManager.MODE_NIGHT_YES\n"
        '            if (!applied) Ln.w("$TAG: night mode rolled back, current=${manager.nightMode}")\n'
        "            applied\n"
        "        }\n"
        "    } catch (e: Exception) {\n"
        '        Ln.w("$TAG: setNightMode failed: ${e.message}")\n'
        "        false\n"
        "    }\n"
        "\n"
        "    /** 自动亮度是 system 设置；写后读回，被 ROM 回滚就不置位 */\n"
        "    private fun applyAutoBrightnessOff(): Boolean = try {\n"
        "        val resolver = FakeContext.get().contentResolver\n"
        "        Settings.System.putInt(\n"
        "            resolver,\n"
        "            Settings.System.SCREEN_BRIGHTNESS_MODE,\n"
        "            Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL,\n"
        "        )\n"
        "        val applied = Settings.System.getInt(\n"
        "            resolver,\n"
        "            Settings.System.SCREEN_BRIGHTNESS_MODE,\n"
        "            -1,\n"
        "        ) == Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL\n"
        '        if (!applied) Ln.w("$TAG: auto brightness setting rolled back")\n'
        "        applied\n"
        "    } catch (e: Exception) {\n"
        '        Ln.w("$TAG: disable auto brightness failed: ${e.message}")\n'
        "        false\n"
        "    }\n"
        "\n"
        "    /** 亮度写 1（最低）；同样读回验证 */\n"
        "    private fun applyMinBrightness(): Boolean = try {\n"
        "        val resolver = FakeContext.get().contentResolver\n"
        "        Settings.System.putInt(resolver, Settings.System.SCREEN_BRIGHTNESS, 1)\n"
        "        val applied = Settings.System.getInt(\n"
        "            resolver,\n"
        "            Settings.System.SCREEN_BRIGHTNESS,\n"
        "            -1,\n"
        "        ) == 1\n"
        '        if (!applied) Ln.w("$TAG: min brightness setting rolled back")\n'
        "        applied\n"
        "    } catch (e: Exception) {\n"
        '        Ln.w("$TAG: set min brightness failed: ${e.message}")\n'
        "        false\n"
        "    }\n"
        "\n"
        "    /**\n"
        "     * 直驱供电没有公开 API；只在充电时试一个 global key，读回验证。\n"
        "     * 除 [DIRECT_CHARGE_KEY] 外不改任何系统开关，更不碰 `gamecube_force_bypass_mode`\n"
        "     */\n"
        "    private fun applyDirectCharge(): Boolean = try {\n"
        "        val context = FakeContext.get()\n"
        "        if (!isCharging(context)) {\n"
        '            Ln.i("$TAG: direct charge skipped, device is not charging")\n'
        "            false\n"
        "        } else {\n"
        "            val resolver = context.contentResolver\n"
        "            Settings.Global.putInt(resolver, DIRECT_CHARGE_KEY, 1)\n"
        "            val applied = Settings.Global.getInt(resolver, DIRECT_CHARGE_KEY, 0) == 1\n"
        '            if (!applied) Ln.w("$TAG: direct charge setting rolled back")\n'
        "            applied\n"
        "        }\n"
        "    } catch (e: Exception) {\n"
        '        Ln.w("$TAG: enable direct charge failed: ${e.message}")\n'
        "        false\n"
        "    }\n"
        "\n"
        "    /** 与 ACTION_BATTERY_CHANGED 的 plugged 同一语义：插着电就试；拿不到广播时退回 BatteryManager */\n"
        "    private fun isCharging(context: android.content.Context): Boolean {\n"
        "        val sticky = runCatching {\n"
        "            context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))\n"
        "        }.getOrNull()\n"
        "        if (sticky != null) return sticky.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0\n"
        "        return context.getSystemService(BatteryManager::class.java)?.isCharging == true\n"
        "    }\n"
        "\n"
        "    override fun setPackageNetworkingEnabled(packageName: String?, enabled: Boolean): Boolean {\n",
    ),
    (
        KOTLIN + "remote/RemoteServiceImpl.kt",
        "        const val PREVIEW_SHUTDOWN_TIMEOUT_MS = 1_000L\n    }\n",
        "        const val PREVIEW_SHUTDOWN_TIMEOUT_MS = 1_000L\n"
        "\n"
        "        /** 直驱供电语义未验证的 global key；只写这一个，不碰别的系统开关 */\n"
        '        const val DIRECT_CHARGE_KEY = "settings_battery_charge_director_game_cube"\n'
        "    }\n",
    ),
    (
        KOTLIN + "settings/AppSettingsManager.kt",
        "                    screenSaverEnabled to AppSettings::screenSaverEnabled,\n",
        "                    screenSaverEnabled to AppSettings::screenSaverEnabled,\n"
        "                    debugKeepAwake to AppSettings::debugKeepAwake,\n",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "import com.aliothmoon.maafw.config.withPasswordFieldsMarked\n"
        "import com.aliothmoon.maafw.config.withSecretFields\n"
        "import com.aliothmoon.maafw.R\n",
        "import com.aliothmoon.maafw.config.withPasswordFieldsMarked\n"
        "import com.aliothmoon.maafw.config.withSecretFields\n"
        "import com.aliothmoon.maafw.device.DebugKeepAwakeController\n"
        "import com.aliothmoon.maafw.devsession.DevSessionCoordinator\n"
        "import com.aliothmoon.maafw.devsession.DevSessionLease\n"
        "import com.aliothmoon.maafw.R\n",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "    val saveOnError: Boolean = true,\n"
        "    val themeStyle: ThemeStyle = ThemeStyle.DEFAULT,\n"
        "    val quick: QuickSnapshot = QuickSnapshot(),\n",
        "    val saveOnError: Boolean = true,\n"
        "    val themeStyle: ThemeStyle = ThemeStyle.DEFAULT,\n"
        "    val debugKeepAwake: Boolean = false,\n"
        "    val quick: QuickSnapshot = QuickSnapshot(),\n",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "    private val welcomeResolver: WelcomeResolver,\n"
        ") : ViewModel() {\n"
        "\n"
        "    private val privilegedState: Flow<PrivilegedSnapshot> = combine(\n",
        "    private val welcomeResolver: WelcomeResolver,\n"
        "    /**\n"
        "     * USB 调试会话；VM 测试替身可以不给（null 即「没有会话」）。\n"
        "     * 只有存在租约时「调试中，禁锁屏」才允许真正持锁\n"
        "     */\n"
        "    private val devSession: DevSessionCoordinator? = null,\n"
        "    /** 调试档控制器；null 时（旧测试替身）只保留设置持久化 */\n"
        "    private val debugKeepAwake: DebugKeepAwakeController? = null,\n"
        ") : ViewModel() {\n"
        "\n"
        "    /** USB 调试租约；没有注入 DevSessionCoordinator 时恒为 null */\n"
        "    private val usbLease: StateFlow<DevSessionLease?> =\n"
        "        devSession?.lease ?: MutableStateFlow<DevSessionLease?>(null)\n"
        "\n"
        "    private val privilegedState: Flow<PrivilegedSnapshot> = combine(\n",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "    }.combine(appSettings.saveOnError) { snapshot, save ->\n"
        "        snapshot.copy(saveOnError = save)\n"
        "    }.combine(\n",
        "    }.combine(appSettings.saveOnError) { snapshot, save ->\n"
        "        snapshot.copy(saveOnError = save)\n"
        "    }.combine(appSettings.debugKeepAwake) { snapshot, keepAwake ->\n"
        "        snapshot.copy(debugKeepAwake = keepAwake)\n"
        "    }.combine(\n",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "                }\n"
        "        }\n"
        "    }\n"
        "\n"
        "    fun onIntent(intent: SessionIntent) {\n",
        "                }\n"
        "        }\n"
        "\n"
        "        // 调试档只在 USB 调试会话存在时生效：掉线/会话结束后自动放开亮屏锁，\n"
        "        // 免得设置还开着但已经没人用它常亮。设置本身保留，重新连上会自动再持锁。\n"
        "        viewModelScope.launch {\n"
        "            combine(\n"
        "                appSettings.debugKeepAwake,\n"
        "                usbLease,\n"
        "                debugKeepAwake?.usbDebugConnected ?: MutableStateFlow(false),\n"
        "            ) { enabled, lease, usb ->\n"
        "                enabled && (lease != null || usb)\n"
        "            }.distinctUntilChanged().collect { active ->\n"
        "                if (active) {\n"
        "                    debugKeepAwake?.arm(DebugKeepAwakeController.SOURCE_USB_DEBUG)\n"
        "                } else {\n"
        "                    debugKeepAwake?.disarm(DebugKeepAwakeController.SOURCE_USB_DEBUG)\n"
        "                }\n"
        "            }\n"
        "        }\n"
        "    }\n"
        "\n"
        "    fun onIntent(intent: SessionIntent) {\n",
    ),
    (
        KOTLIN + "ui/tasks/TasksRunnerBar.kt",
        "import androidx.compose.material.icons.outlined.Layers\n"
        "import androidx.compose.material.icons.outlined.MoreVert\n",
        "import androidx.compose.material.icons.outlined.Layers\n"
        "import androidx.compose.material.icons.outlined.Lock\n"
        "import androidx.compose.material.icons.outlined.MoreVert\n",
    ),
    (
        KOTLIN + "ui/tasks/TasksRunnerBar.kt",
        "private fun SettingToggleRow(\n"
        "    icon: ImageVector,\n"
        "    label: String,\n"
        "    checked: Boolean,\n"
        "    onCheckedChange: (Boolean) -> Unit,\n"
        ") {\n"
        "    Row(\n"
        "        modifier = Modifier\n"
        "            .fillMaxWidth()\n"
        "            .clickable { onCheckedChange(!checked) }\n"
        "            .padding(vertical = MaaDesignTokens.Spacing.xs),\n"
        "        verticalAlignment = Alignment.CenterVertically,\n"
        "        horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.md),\n"
        "    ) {\n"
        "        Icon(\n"
        "            imageVector = icon,\n"
        "            contentDescription = null,\n"
        "            modifier = Modifier.size(MaaDesignTokens.IconSize.sm),\n"
        "            tint = MaterialTheme.colorScheme.onSurfaceVariant,\n"
        "        )\n"
        "        Text(\n"
        "            text = label,\n"
        "            style = MaterialTheme.typography.bodyMedium,\n"
        "            modifier = Modifier.weight(1f),\n"
        "        )\n"
        "        CompositionLocalProvider(LocalMinimumInteractiveComponentSize provides Dp.Unspecified) {\n"
        "            MaaCheckbox(\n"
        "                checked = checked,\n"
        "                onCheckedChange = onCheckedChange,\n"
        "                modifier = Modifier.size(CompactCheckboxSize),\n"
        "            )\n"
        "        }\n"
        "    }\n"
        "}\n",
        "private fun SettingToggleRow(\n"
        "    icon: ImageVector,\n"
        "    label: String,\n"
        "    checked: Boolean,\n"
        "    onCheckedChange: (Boolean) -> Unit,\n"
        "    enabled: Boolean = true,\n"
        ") {\n"
        "    val contentAlpha = if (enabled) 1f else 0.38f\n"
        "    Row(\n"
        "        modifier = Modifier\n"
        "            .fillMaxWidth()\n"
        "            .clickable(enabled = enabled) { onCheckedChange(!checked) }\n"
        "            .padding(vertical = MaaDesignTokens.Spacing.xs),\n"
        "        verticalAlignment = Alignment.CenterVertically,\n"
        "        horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.md),\n"
        "    ) {\n"
        "        Icon(\n"
        "            imageVector = icon,\n"
        "            contentDescription = null,\n"
        "            modifier = Modifier.size(MaaDesignTokens.IconSize.sm),\n"
        "            tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = contentAlpha),\n"
        "        )\n"
        "        Text(\n"
        "            text = label,\n"
        "            style = MaterialTheme.typography.bodyMedium,\n"
        "            modifier = Modifier.weight(1f),\n"
        "            color = MaterialTheme.colorScheme.onSurface.copy(alpha = contentAlpha),\n"
        "        )\n"
        "        CompositionLocalProvider(LocalMinimumInteractiveComponentSize provides Dp.Unspecified) {\n"
        "            MaaCheckbox(\n"
        "                checked = checked,\n"
        "                onCheckedChange = onCheckedChange,\n"
        "                enabled = enabled,\n"
        "                modifier = Modifier.size(CompactCheckboxSize),\n"
        "            )\n"
        "        }\n"
        "    }\n"
        "}\n",
    ),
    (
        KOTLIN + "overlay/screensaver/ScreenSaverOverlayManager.kt",
        "    private val focusDispatcher: FocusDispatcher,\n"
        "    private val appSettings: AppSettingsGateway,\n"
        ") {\n",
        "    private val focusDispatcher: FocusDispatcher,\n"
        "    private val appSettings: AppSettingsGateway,\n"
        "    private val debugKeepAwake: DebugKeepAwakeController,\n"
        ") {\n",
    ),
    (
        KOTLIN + "overlay/screensaver/ScreenSaverOverlayManager.kt",
        "                _isShowing.value = true\n"
        '                Timber.d("Screen saver shown")\n',
        "                _isShowing.value = true\n"
        "                // 屏保窗口是黑的，全靠窗口 flag 撑着；调试档的亮屏锁也在这里补一份，\n"
        "                // 防止某些 ROM 把 FLAG_KEEP_SCREEN_ON 当成只对前台窗口有效\n"
        "                debugKeepAwake.arm(DebugKeepAwakeController.SOURCE_SCREEN_SAVER)\n"
        '                Timber.d("Screen saver shown")\n',
    ),
    (
        KOTLIN + "overlay/screensaver/ScreenSaverOverlayManager.kt",
        "        runCatching { windowManager.removeView(view) }\n"
        '            .onSuccess { Timber.d("Screen saver dismissed") }\n'
        '            .onFailure { Timber.e(it, "Failed to remove screen saver") }\n'
        "    }\n",
        "        runCatching { windowManager.removeView(view) }\n"
        '            .onSuccess { Timber.d("Screen saver dismissed") }\n'
        '            .onFailure { Timber.e(it, "Failed to remove screen saver") }\n'
        "        debugKeepAwake.disarm(DebugKeepAwakeController.SOURCE_SCREEN_SAVER)\n"
        "    }\n",
    ),
    (
        KOTLIN + "di/OverlayModule.kt",
        "            focusDispatcher = get(),\n"
        "            appSettings = get(),\n"
        "        )\n",
        "            focusDispatcher = get(),\n"
        "            appSettings = get(),\n"
        "            debugKeepAwake = get(),\n"
        "        )\n",
    ),
    (
        "app/src/main/res/values/strings.xml",
        '    <string name="quick_settings_title">自动设置</string>\n',
        '    <string name="quick_settings_title">自动设置</string>\n'
        '    <string name="quick_setting_debug_keep_awake">调试中，禁锁屏</string>\n',
    ),
    (
        "app/src/main/res/values-en/strings.xml",
        '    <string name="quick_settings_title">Automation</string>\n',
        '    <string name="quick_settings_title">Automation</string>\n'
        '    <string name="quick_setting_debug_keep_awake">Debug: keep screen unlocked</string>\n',
    ),
    (
        "app/src/test/java/com/aliothmoon/maafw/settings/FakeAppSettingsGateway.kt",
        "    override val screenSaverEnabled = MutableStateFlow(false)\n"
        "\n"
        "    override suspend fun setScreenSaverEnabled(enabled: Boolean) {\n"
        "        screenSaverEnabled.value = enabled\n"
        "    }\n",
        "    override val screenSaverEnabled = MutableStateFlow(false)\n"
        "\n"
        "    override suspend fun setScreenSaverEnabled(enabled: Boolean) {\n"
        "        screenSaverEnabled.value = enabled\n"
        "    }\n"
        "\n"
        "    override val hotReloadEnabled = MutableStateFlow(true)\n"
        "\n"
        "    override suspend fun setHotReloadEnabled(enabled: Boolean) {\n"
        "        hotReloadEnabled.value = enabled\n"
        "    }\n"
        "\n"
        "    override val debugKeepAwake = MutableStateFlow(false)\n"
        "\n"
        "    override suspend fun setDebugKeepAwake(enabled: Boolean) {\n"
        "        debugKeepAwake.value = enabled\n"
        "    }\n",
    ),
)

PATCHES = DEBUG_KEEP_AWAKE_PATCHES

from maafwapp_upgrade_patches import DEBUG_DROPPED_OLD, DEBUG_UPGRADE_PATCHES, without_old

PATCHES = without_old(PATCHES, DEBUG_DROPPED_OLD) + DEBUG_UPGRADE_PATCHES
