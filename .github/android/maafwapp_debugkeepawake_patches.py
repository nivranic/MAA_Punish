"""调试档与「调试中，禁锁屏」：App 侧持锁控制器、AIDL 88、设置链路与快捷面板开关。

远程侧逐位写后读回，返回实际生效位；这台 ROM 会回滚 adb shell 写的 system 亮度，
所以失败是预期分支，只在对应位上体现。屏保窗口盖出/撤掉时由同一个控制器持锁/放锁。
"""

KOTLIN = "app/src/main/java/com/aliothmoon/maafw/"

DEBUG_KEEP_AWAKE_PATCHES = (
    (
        "app/src/main/aidl/com/aliothmoon/maafw/RemoteService.aidl",
        "    String hotReloadResource() = 87;\n}",
        "    String hotReloadResource() = 87;\n"
        "\n"
        "    /** 调试档：bit0=深色模式, bit1=关自动亮度, bit2=亮度最低, bit3=直驱供电（仅充电时尝试）；返回实际生效的位掩码 */\n"
        "    int applyDeviceProfile(int flags) = 88;\n"
        "}",
    ),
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
        KOTLIN + "settings/AppSettings.kt",
        '    @PrefKey(default = "false")\n'
        '    val screenSaverEnabled: String = "false",\n',
        '    @PrefKey(default = "false")\n'
        '    val screenSaverEnabled: String = "false",\n'
        "\n"
        "    /**\n"
        "     * 「调试中，禁锁屏」：USB 调试会话存在时持一块亮屏锁并推一次调试档；\n"
        "     * app 进程结束不还原任何系统设置\n"
        "     */\n"
        '    @PrefKey(default = "false")\n'
        '    val debugKeepAwake: String = "false",\n',
    ),
    (
        KOTLIN + "settings/AppSettingsGateway.kt",
        "    val screenSaverEnabled: StateFlow<Boolean>\n"
        "    suspend fun setScreenSaverEnabled(enabled: Boolean)\n",
        "    val screenSaverEnabled: StateFlow<Boolean>\n"
        "    suspend fun setScreenSaverEnabled(enabled: Boolean)\n"
        "\n"
        "    /** 「调试中，禁锁屏」；只在 USB 调试会话存在时真正持锁 */\n"
        "    val debugKeepAwake: StateFlow<Boolean>\n"
        "    suspend fun setDebugKeepAwake(enabled: Boolean)\n",
    ),
    (
        KOTLIN + "settings/AppSettingsManager.kt",
        "    private val _screenSaverEnabled = MutableStateFlow(defaults.screenSaverEnabled.toBoolean())\n"
        "    override val screenSaverEnabled: StateFlow<Boolean> = _screenSaverEnabled.asStateFlow()\n",
        "    private val _screenSaverEnabled = MutableStateFlow(defaults.screenSaverEnabled.toBoolean())\n"
        "    override val screenSaverEnabled: StateFlow<Boolean> = _screenSaverEnabled.asStateFlow()\n"
        "\n"
        "    private val _debugKeepAwake = MutableStateFlow(defaults.debugKeepAwake.toBoolean())\n"
        "    override val debugKeepAwake: StateFlow<Boolean> = _debugKeepAwake.asStateFlow()\n",
    ),
    (
        KOTLIN + "settings/AppSettingsManager.kt",
        "                _screenSaverEnabled.value = s.screenSaverEnabled.toBoolean()\n",
        "                _screenSaverEnabled.value = s.screenSaverEnabled.toBoolean()\n"
        "                _debugKeepAwake.value = s.debugKeepAwake.toBoolean()\n",
    ),
    (
        KOTLIN + "settings/AppSettingsManager.kt",
        "                    screenSaverEnabled to AppSettings::screenSaverEnabled,\n",
        "                    screenSaverEnabled to AppSettings::screenSaverEnabled,\n"
        "                    debugKeepAwake to AppSettings::debugKeepAwake,\n",
    ),
    (
        KOTLIN + "settings/AppSettingsManager.kt",
        "    override suspend fun setScreenSaverEnabled(enabled: Boolean): Unit = with(AppSettingsSchema) {\n"
        "        context.dataStore.edit { it[screenSaverEnabled] = enabled.toString() }\n"
        "    }\n",
        "    override suspend fun setScreenSaverEnabled(enabled: Boolean): Unit = with(AppSettingsSchema) {\n"
        "        context.dataStore.edit { it[screenSaverEnabled] = enabled.toString() }\n"
        "    }\n"
        "\n"
        "    override suspend fun setDebugKeepAwake(enabled: Boolean): Unit = with(AppSettingsSchema) {\n"
        "        context.dataStore.edit { it[debugKeepAwake] = enabled.toString() }\n"
        "    }\n",
    ),
    (
        KOTLIN + "session/SessionContracts.kt",
        "    val overlayControlMode: OverlayControlMode = OverlayControlMode.FLOAT_BALL,\n"
        "    val screenSaverEnabled: Boolean = false,\n",
        "    val overlayControlMode: OverlayControlMode = OverlayControlMode.FLOAT_BALL,\n"
        "    val screenSaverEnabled: Boolean = false,\n"
        "    /** 「调试中，禁锁屏」的持久开关；只在 USB 调试会话存在时真正持锁 */\n"
        "    val debugKeepAwake: Boolean = false,\n"
        "    /** 当前是否存在 USB 调试会话；决定「调试中，禁锁屏」能不能点 */\n"
        "    val usbDebugSessionActive: Boolean = false,\n",
    ),
    (
        KOTLIN + "session/SessionContracts.kt",
        "    data class SetScreenSaverEnabled(val enabled: Boolean) : SessionIntent\n",
        "    data class SetScreenSaverEnabled(val enabled: Boolean) : SessionIntent\n"
        "\n"
        "    /** 调试中禁锁屏 + 推一次调试档；没有 USB 调试会话时不真正持锁 */\n"
        "    data class SetDebugKeepAwake(val enabled: Boolean) : SessionIntent\n",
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
        "        .combine(piInstall.state) { base, install -> base.copy(piInstallState = install) }\n",
        "        .combine(piInstall.state) { base, install -> base.copy(piInstallState = install) }\n"
        "        .combine(usbLease) { base, lease -> base.copy(usbDebugSessionActive = lease != null) }\n"
        "        .combine(debugKeepAwake?.usbDebugConnected ?: MutableStateFlow(false)) { base, usb ->\n"
        "            base.copy(usbDebugSessionActive = base.usbDebugSessionActive || usb)\n"
        "        }\n",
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
        KOTLIN + "session/SessionViewModel.kt",
        "            is SessionIntent.SetScreenSaverEnabled ->\n"
        "                appSettings.setScreenSaverEnabled(intent.enabled)\n"
        "\n"
        "            is SessionIntent.SetHotReloadEnabled ->\n",
        "            is SessionIntent.SetScreenSaverEnabled ->\n"
        "                appSettings.setScreenSaverEnabled(intent.enabled)\n"
        "\n"
        "            is SessionIntent.SetDebugKeepAwake -> {\n"
        "                appSettings.setDebugKeepAwake(intent.enabled)\n"
        "                // UI 已按 USB 会话禁用；这里再兜一道，防外部直接发 Intent 把锁挂上\n"
        "                if (intent.enabled && (usbLease.value != null || debugKeepAwake?.usbDebugConnected?.value == true)) {\n"
        "                    debugKeepAwake?.arm(DebugKeepAwakeController.SOURCE_USB_DEBUG)\n"
        "                } else {\n"
        "                    debugKeepAwake?.disarm(DebugKeepAwakeController.SOURCE_USB_DEBUG)\n"
        "                }\n"
        "            }\n"
        "\n"
        "            is SessionIntent.SetHotReloadEnabled ->\n",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "            screenSaverEnabled = settings.screenSaverEnabled,\n"
        "            hotReloadEnabled = settings.quick.hotReloadEnabled,\n",
        "            screenSaverEnabled = settings.screenSaverEnabled,\n"
        "            debugKeepAwake = settings.debugKeepAwake,\n"
        "            hotReloadEnabled = settings.quick.hotReloadEnabled,\n",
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
        "                GroupLabel(stringResource(R.string.quick_settings_title))\n"
        "                if (state.runMode == RunMode.BACKGROUND) {\n",
        "                GroupLabel(stringResource(R.string.quick_settings_title))\n"
        "                SettingToggleRow(\n"
        "                    icon = Icons.Outlined.Lock,\n"
        "                    label = stringResource(R.string.quick_setting_debug_keep_awake),\n"
        "                    checked = state.debugKeepAwake,\n"
        "                    onCheckedChange = { onIntent(SessionIntent.SetDebugKeepAwake(it)) },\n"
        "                    enabled = state.usbDebugSessionActive,\n"
        "                )\n"
        "                if (state.runMode == RunMode.BACKGROUND) {\n",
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
        "import android.os.Build\n"
        "import android.provider.Settings\n"
        "import com.aliothmoon.maafw.devsession.DevSessionCoordinator\n",
        "import android.os.Build\n"
        "import android.provider.Settings\n"
        "import com.aliothmoon.maafw.device.DebugKeepAwakeController\n"
        "import com.aliothmoon.maafw.devsession.DevSessionCoordinator\n",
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
        KOTLIN + "di/CoreModule.kt",
        "import com.aliothmoon.maafw.settings.search.SettingSearchNavigator\n"
        "import com.aliothmoon.maafw.devsession.DevSessionCoordinator\n",
        "import com.aliothmoon.maafw.settings.search.SettingSearchNavigator\n"
        "import com.aliothmoon.maafw.device.DebugKeepAwakeController\n"
        "import com.aliothmoon.maafw.devsession.DevSessionCoordinator\n",
    ),
    (
        KOTLIN + "di/CoreModule.kt",
        "    single { DevSessionCoordinator(get(named<AppCoroutineScope>())) }\n",
        "    single { DevSessionCoordinator(get(named<AppCoroutineScope>())) }\n"
        "    // 屏保与快捷面板共用同一份来源计数；调试档每个进程只推一次\n"
        "    single { DebugKeepAwakeController(androidContext(), get(), get(named<AppCoroutineScope>())) }\n",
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
    (
        "app/src/test/java/com/aliothmoon/maafw/privileged/FakePrivilegedService.kt",
        "    override fun asBinder(): IBinder? = null\n"
        '    override fun devReload(requestJson: String?): String = """{"operation_id":"","phase":"rejected","reason":"maintenance_not_supported_by_fake"}"""\n',
        "    override fun asBinder(): IBinder? = null\n"
        '    override fun devReload(requestJson: String?): String = """{"operation_id":"","phase":"rejected","reason":"maintenance_not_supported_by_fake"}"""\n'
        '    override fun hotReloadResource(): String = ""\n'
        "\n"
        "    /** 调试档请求；默认原样回报生效位，测试可覆写 */\n"
        "    var deviceProfileResult: (Int) -> Int = { it }\n"
        "\n"
        "    override fun applyDeviceProfile(flags: Int): Int = deviceProfileResult(flags)\n",
    ),
)

PATCHES = DEBUG_KEEP_AWAKE_PATCHES
