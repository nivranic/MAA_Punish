"""热重载资源：不动进程、不关游戏，只换 Resource 与 Agent。

快捷面板的「重新加载项目」原本只重载界面，Pipeline 改动要重启 App 才生效；重启会把
游戏随虚拟屏一起带走。这里给它加一条 preserve-display 的路径：停 Tasker、释放
Resource、保留 controller 与虚拟屏，再按上一次 prepare 的 payload 重建 Resource 与
Agent。设置里的开关默认为开，关掉即回到旧行为，便于排查热重载本身的问题。
"""

KOTLIN = "app/src/main/java/com/aliothmoon/maafw/"

HOTRELOAD_PATCHES = (
    (
        "app/src/main/aidl/com/aliothmoon/maafw/RemoteService.aidl",
        "    String devReload(String requestJson) = 86;\n}",
        '    String devReload(String requestJson) = 86;\n'
        "\n"
        "    /**\n"
        "     * 只重载 Resource 与 Agent，保留 controller 与虚拟屏：游戏画面不会中断\n"
        "     *\n"
        "     * 返回空串表示已完成；否则是没做的原因（没 prepare 过、正在跑、显示环境变了）\n"
        "     */\n"
        "    String hotReloadResource() = 87;\n"
        "}",
    ),
    (
        KOTLIN + "settings/AppSettings.kt",
        '    val screenSaverEnabled: String = "false",\n',
        '    val screenSaverEnabled: String = "false",\n'
        "\n"
        "    /**\n"
        '     * 「重新加载项目」是否连带热重载 Resource（保留 controller 与虚拟屏）\n'
        "     *\n"
        "     * 默认开：改完 Pipeline 立刻生效，不必重启 App 把游戏带停。关掉即回到只重载界面，\n"
        "     * 排查热重载本身的问题时用\n"
        "     */\n"
        '    @PrefKey(default = "true")\n'
        '    val hotReloadEnabled: String = "true",\n',
    ),
    (
        KOTLIN + "settings/AppSettingsGateway.kt",
        "    val screenSaverEnabled: StateFlow<Boolean>\n"
        "    suspend fun setScreenSaverEnabled(enabled: Boolean)\n",
        "    val screenSaverEnabled: StateFlow<Boolean>\n"
        "    suspend fun setScreenSaverEnabled(enabled: Boolean)\n"
        "\n"
        "    /** 「重新加载项目」是否连带热重载 Resource；关掉只剩界面重载，改动要重启 App 才生效 */\n"
        "    val hotReloadEnabled: StateFlow<Boolean>\n"
        "    suspend fun setHotReloadEnabled(enabled: Boolean)\n",
    ),
    (
        KOTLIN + "settings/AppSettingsManager.kt",
        "    override val screenSaverEnabled: StateFlow<Boolean> = _screenSaverEnabled.asStateFlow()\n",
        "    override val screenSaverEnabled: StateFlow<Boolean> = _screenSaverEnabled.asStateFlow()\n"
        "\n"
        "    private val _hotReloadEnabled = MutableStateFlow(defaults.hotReloadEnabled.toBoolean())\n"
        "    override val hotReloadEnabled: StateFlow<Boolean> = _hotReloadEnabled.asStateFlow()\n",
    ),
    (
        KOTLIN + "settings/AppSettingsManager.kt",
        "                _screenSaverEnabled.value = s.screenSaverEnabled.toBoolean()\n",
        "                _screenSaverEnabled.value = s.screenSaverEnabled.toBoolean()\n"
        "                _hotReloadEnabled.value = s.hotReloadEnabled.toBoolean()\n",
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
        "    override suspend fun setHotReloadEnabled(enabled: Boolean): Unit = with(AppSettingsSchema) {\n"
        "        context.dataStore.edit { it[hotReloadEnabled] = enabled.toString() }\n"
        "    }\n",
    ),
    (
        KOTLIN + "session/SessionContracts.kt",
        "    val screenSaverEnabled: Boolean = false,\n",
        "    val screenSaverEnabled: Boolean = false,\n"
        "    /** 「重新加载项目」是否连带热重载 Resource；关掉只剩界面重载 */\n"
        "    val hotReloadEnabled: Boolean = true,\n",
    ),
    (
        KOTLIN + "session/SessionContracts.kt",
        "    data class SetScreenSaverEnabled(val enabled: Boolean) : SessionIntent\n",
        "    data class SetScreenSaverEnabled(val enabled: Boolean) : SessionIntent\n"
        "\n"
        "    /** 「重新加载项目」是否连带热重载 Resource（保留 controller 与虚拟屏） */\n"
        "    data class SetHotReloadEnabled(val enabled: Boolean) : SessionIntent\n",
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
        KOTLIN + "session/SessionViewModel.kt",
        "            screenSaverEnabled = settings.screenSaverEnabled,\n",
        "            screenSaverEnabled = settings.screenSaverEnabled,\n"
        "            hotReloadEnabled = settings.quick.hotReloadEnabled,\n",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "            is SessionIntent.SetScreenSaverEnabled ->\n"
        "                appSettings.setScreenSaverEnabled(intent.enabled)\n",
        "            is SessionIntent.SetScreenSaverEnabled ->\n"
        "                appSettings.setScreenSaverEnabled(intent.enabled)\n"
        "\n"
        "            is SessionIntent.SetHotReloadEnabled ->\n"
        "                appSettings.setHotReloadEnabled(intent.enabled)\n",
    ),
    (
        KOTLIN + "session/SessionViewModel.kt",
        "            SessionIntent.ReloadProject -> guardedInstall {\n"
        "                projectRepository.reload()\n"
        "            }",
        "            SessionIntent.ReloadProject -> guardedInstall {\n"
        "                projectRepository.reload()\n"
        "                if (appSettings.hotReloadEnabled.value) hotReloadResource()\n"
        "            }",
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
        KOTLIN + "ui/tasks/TasksRunnerBar.kt",
        "                GroupLabel(stringResource(R.string.quick_settings_title))\n",
        "                SettingToggleRow(\n"
        "                    icon = Icons.Outlined.Refresh,\n"
        "                    label = stringResource(R.string.settings_hot_reload),\n"
        "                    checked = state.hotReloadEnabled,\n"
        "                    onCheckedChange = { onIntent(SessionIntent.SetHotReloadEnabled(it)) },\n"
        "                )\n"
        "\n"
        "                GroupLabel(stringResource(R.string.quick_settings_title))\n",
    ),
    (
        KOTLIN + "remote/RemoteServiceImpl.kt",
        "    override fun isRunning(): Boolean = runner.isRunning()\n",
        "    override fun isRunning(): Boolean = runner.isRunning()\n"
        "\n"
        "    /** 只换 Resource 与 Agent；controller 与虚拟屏保留，游戏不中断 */\n"
        "    override fun hotReloadResource(): String = devDisplayMutation(\"display_busy\") {\n"
        "        runner.hotReloadResource().orEmpty()\n"
        "    }\n",
    ),
    (
        KOTLIN + "remote/MaaRunner.kt",
        '        val failed = prepare(lib, payload)\n'
        '        return if (failed == null) null else "resource_or_agent_prepare_failed"\n'
        "    }\n",
        '        val failed = prepare(lib, payload)\n'
        '        return if (failed == null) null else "resource_or_agent_prepare_failed"\n'
        "    }\n"
        "\n"
        "    /**\n"
        "     * 只换 Resource 与 Agent，保留 controller 与虚拟屏：游戏画面不会中断\n"
        "     *\n"
        "     * 拒绝条件与 [devPrepare] 同一套——没 prepare 过、正在跑、显示环境变了都直接返回原因，\n"
        "     * 调用方据此退化成「重启 App」并在界面上说清楚为什么没做\n"
        "     */\n"
        "    fun hotReloadResource(): String? {\n"
        '        val lib = MaaFrameworkLoader.library ?: return "framework_not_loaded"\n'
        "        synchronized(lifecycleLock) {\n"
        '            if (running) return "running"\n'
        '            if (devMaintenance.isBusy()) return "maintenance_busy"\n'
        "        }\n"
        '        val payload = devLastPayload ?: return "display_not_previously_prepared"\n'
        '        val ctrl = synchronized(lifecycleLock) { controller } ?: return "controller_missing"\n'
        '        if (lib.MaaControllerConnected(ctrl).toInt() == 0) return "controller_disconnected"\n'
        "        val display = if (payload.displayMode == DisplayMode.PRIMARY) PrimaryDisplayManager.DISPLAY_ID\n"
        "            else VirtualDisplayManager.getDisplayId()\n"
        "        if (display == DefaultDisplayConfig.DISPLAY_NONE || display != boundDisplayId) {\n"
        '            return "display_environment_changed"\n'
        "        }\n"
        "        return runCatching {\n"
        "            worker.submit(java.util.concurrent.Callable {\n"
        "                // releaseResource 会连 tasker 与 agent 一起收掉，prepare 再从盘上重建\n"
        "                synchronized(lifecycleLock) { releaseResource(lib) }\n"
        "                prepare(lib, payload)?.detail\n"
        "            }).get(HOT_RELOAD_TIMEOUT_MILLIS, TimeUnit.MILLISECONDS)\n"
        '        }.getOrElse { "hot_reload_failed: ${it.message}" }\n'
        "    }\n",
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
