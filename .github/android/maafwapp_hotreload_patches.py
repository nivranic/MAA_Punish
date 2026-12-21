"""热重载资源：不动进程、不关游戏，只换 Resource 与 Agent。

快捷面板的「重新加载项目」原本只重载界面，Pipeline 改动要重启 App 才生效；重启会把
游戏随虚拟屏一起带走。这里给它加一条 preserve-display 的路径：停 Tasker、释放
Resource、保留 controller 与虚拟屏，再按上一次 prepare 的 payload 重建 Resource 与
Agent。设置里的开关默认为开，关掉即回到旧行为，便于排查热重载本身的问题。

与 reload / debug 模块共用锚点区域的内容（AIDL 声明、RemoteServiceImpl、
MaaRunner、SessionViewModel 的重载分支）已合并到对应模块的补丁条目；本文件
里的设置项条目也含有 debug 模块的字段，新增字段时直接改这些条目。
"""

KOTLIN = "app/src/main/java/com/aliothmoon/maafw/"

HOTRELOAD_PATCHES = (
    (
        "app/src/main/java/com/aliothmoon/maafw/settings/AppSettings.kt",
        "    val screenSaverEnabled: String = \"fals",
        "    val screenSaverEnabled: String = \"false\",\n"
        "\n"
        "    /**\n"
        "     * 「调试中，禁锁屏」：USB 调试会话存在时持一块亮屏锁并推一次调试档；\n"
        "     * app 进程结束不还原任何系统设置\n"
        "     */\n"
        "    @PrefKey(default = \"false\")\n"
        "    val debugKeepAwake: String = \"false\",\n"
        "\n"
        "    /**\n"
        "     * 「重新加载项目」是否连带热重载 Resource（保留 controller 与虚拟屏）\n"
        "     *\n"
        "     * 默认开：改完 Pipeline 立刻生效，不必重启 App 把游戏带停。关掉即回到只重载界面，\n"
        "     * 排查热重载本身的问题时用\n"
        "     */\n"
        "    @PrefKey(default = \"true\")\n"
        "    val hotReloadEnabled: String = \"tru",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsGateway.kt",
        "    suspend fun setScreenSaver",
        "    suspend fun setScreenSaverEnabled(enabled: Boolean)\n"
        "\n"
        "    /** 「调试中，禁锁屏」；只在 USB 调试会话存在时真正持锁 */\n"
        "    val debugKeepAwake: StateFlow<Boolean>\n"
        "    suspend fun setDebugKeepAwake(enabled: Boolean)\n"
        "\n"
        "    /** 「重新加载项目」是否连带热重载 Resource；关掉只剩界面重载，改动要重启 App 才生效 */\n"
        "    val hotReloadEnabled: StateFlow<Boolean>\n"
        "    suspend fun setHotReload",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt",
        "    override val screenSaverEnabled: StateFlow<Boolean> = _screenSaver",
        "    override val screenSaverEnabled: StateFlow<Boolean> = _screenSaverEnabled.asStateFlow()\n"
        "\n"
        "    private val _debugKeepAwake = MutableStateFlow(defaults.debugKeepAwake.toBoolean())\n"
        "    override val debugKeepAwake: StateFlow<Boolean> = _debugKeepAwake.asStateFlow()\n"
        "\n"
        "    private val _hotReloadEnabled = MutableStateFlow(defaults.hotReloadEnabled.toBoolean())\n"
        "    override val hotReloadEnabled: StateFlow<Boolean> = _hotReload",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt",
        "                _screenSaverEnabled.value = s.screenSaverEnabled.toBoolean()\n"
        "                _",
        "                _screenSaverEnabled.value = s.screenSaverEnabled.toBoolean()\n"
        "                _debugKeepAwake.value = s.debugKeepAwake.toBoolean()\n"
        "                _hotReloadEnabled.value = s.hotReloadEnabled.toBoolean()\n"
        "                _",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt",
        "        context.dataStore.edit { it[screenSaverEnabled] = enabled.toString() }\n"
        "    }\n"
        "\n"
        "    override suspend fun set",
        "        context.dataStore.edit { it[screenSaverEnabled] = enabled.toString() }\n"
        "    }\n"
        "\n"
        "    override suspend fun setDebugKeepAwake(enabled: Boolean): Unit = with(AppSettingsSchema) {\n"
        "        context.dataStore.edit { it[debugKeepAwake] = enabled.toString() }\n"
        "    }\n"
        "\n"
        "    override suspend fun setHotReloadEnabled(enabled: Boolean): Unit = with(AppSettingsSchema) {\n"
        "        context.dataStore.edit { it[hotReloadEnabled] = enabled.toString() }\n"
        "    }\n"
        "\n"
        "    override suspend fun set",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/session/SessionContracts.kt",
        "    val screenSaverEnabled: Boolean = fals",
        "    val screenSaverEnabled: Boolean = false,\n"
        "    /** 「调试中，禁锁屏」的持久开关；只在 USB 调试会话存在时真正持锁 */\n"
        "    val debugKeepAwake: Boolean = false,\n"
        "    /** 当前是否存在 USB 调试会话；决定「调试中，禁锁屏」能不能点 */\n"
        "    val usbDebugSessionActive: Boolean = false,\n"
        "    /** 「重新加载项目」是否连带热重载 Resource；关掉只剩界面重载 */\n"
        "    val hotReloadEnabled: Boolean = tru",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/session/SessionContracts.kt",
        "    data class SetScreenSaverEnabled(val enabled: Boolean) : SessionIntent\n"
        "\n"
        "    /** ",
        "    data class SetScreenSaverEnabled(val enabled: Boolean) : SessionIntent\n"
        "\n"
        "    /** 调试中禁锁屏 + 推一次调试档；没有 USB 调试会话时不真正持锁 */\n"
        "    data class SetDebugKeepAwake(val enabled: Boolean) : SessionIntent\n"
        "\n"
        "    /** 「重新加载项目」是否连带热重载 Resource（保留 controller 与虚拟屏） */\n"
        "    data class SetHotReloadEnabled(val enabled: Boolean) : SessionIntent\n"
        "\n"
        "    /** ",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "    val telemetryEnabled: Boolean = true,\n)",
        "    val telemetryEnabled: Boolean = true,\n"
        "    val hotReloadEnabled: Boolean = true,\n)",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "                appSettings.telemetryEnabled,\n                ::QuickSnapshot,",
        "                appSettings.telemetryEnabled,\n"
        "                appSettings.hotReloadEnabled,\n"
        "                ::QuickSnapshot,",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/session/SessionViewModel.kt",
        "            screenSaverEnabled = settings.screenSaver",
        "            screenSaverEnabled = settings.screenSaverEnabled,\n"
        "            debugKeepAwake = settings.debugKeepAwake,\n"
        "            hotReloadEnabled = settings.quick.hotReload",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/session/SessionViewModel.kt",
        "                appSettings.setScreenSaverEnabled(intent.enabled)\n"
        "\n"
        "            is SessionIntent.Set",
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
        "            is SessionIntent.SetHotReloadEnabled ->\n"
        "                appSettings.setHotReloadEnabled(intent.enabled)\n"
        "\n"
        "            is SessionIntent.Set",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "    private fun pruneManualScreenshots(dir: File) {\n",
        "    /**\n"
        "     * 只换 Resource 与 Agent：controller 与虚拟屏留着，游戏画面不中断\n"
        "     *\n"
        "     * 没 prepare 过、显示环境变了或特权进程不在，就把原因原样报出来——用户据此决定要不要重启 App\n"
        "     */\n"
        "    private suspend fun hotReloadResource() {\n"
        "        val reason = runCatching {\n"
        "            servicePort.callWithTimeout(HOT_RELOAD_TIMEOUT) { it.hotReloadResource() }\n"
        "        }.getOrElse { it.message ?: \"hot_reload_failed\" }\n"
        "        if (reason.isNullOrEmpty()) {\n"
        "            emitEffect(SessionEffect.ShowMessage(uiTextOf(R.string.msg_hot_reload_done)))\n"
        "        } else {\n"
        "            emitEffect(SessionEffect.ShowMessage(uiTextOf(R.string.msg_hot_reload_failed, reason)))\n"
        "        }\n"
        "    }\n"
        "\n"
        "    private fun pruneManualScreenshots(dir: File) {\n",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "        val CLOSE_TARGET_TIMEOUT = 5.seconds\n",
        "        val CLOSE_TARGET_TIMEOUT = 5.seconds\n"
        "        /** 热重载要重建 Resource 并重拉 python agent */\n"
        "        val HOT_RELOAD_TIMEOUT = 120.seconds\n",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/ui/tasks/TasksRunnerBar.kt",
        "GroupLabel(stringResource(R.string.quick_settings_title)",
        "SettingToggleRow(\n"
        "                    icon = Icons.Outlined.Refresh,\n"
        "                    label = stringResource(R.string.settings_hot_reload),\n"
        "                    checked = state.hotReloadEnabled,\n"
        "                    onCheckedChange = { onIntent(SessionIntent.SetHotReloadEnabled(it)) },\n"
        "                )\n"
        "\n"
        "                GroupLabel(stringResource(R.string.quick_settings_title))\n"
        "                SettingToggleRow(\n"
        "                    icon = Icons.Outlined.Lock,\n"
        "                    label = stringResource(R.string.quick_setting_debug_keep_awake),\n"
        "                    checked = state.debugKeepAwake,\n"
        "                    onCheckedChange = { onIntent(SessionIntent.SetDebugKeepAwake(it)) },\n"
        "                    enabled = state.usbDebugSessionActive,\n"
        "                ",
    ),
    (
        KOTLIN + "remote/MaaRunner.kt",
        "        const val DESTROY_TIMEOUT_MILLIS = 15_000L\n",
        "        const val DESTROY_TIMEOUT_MILLIS = 15_000L\n"
        "\n"
        "        /** 热重载要重建 Resource 并把 python agent 拉起来，冷启动有几秒 */\n"
        "        const val HOT_RELOAD_TIMEOUT_MILLIS = 120_000L\n",
    ),
    (
        "app/src/main/res/values/strings.xml",
        '<string name="quick_setting_close_app_after_task">任务自动结束时关闭目标应用</string>',
        '<string name="quick_setting_close_app_after_task">任务自动结束时关闭目标应用</string>\n'
        '    <string name="settings_hot_reload">重新加载时保留游戏（热重载 Pipeline）</string>\n'
        '    <string name="msg_hot_reload_done">已热重载：Pipeline 与 Agent 已更新，游戏未中断</string>\n'
        '    <string name="msg_hot_reload_failed">未热重载：%1$s（本次改动要重启 App 才生效）</string>',
    ),
)
