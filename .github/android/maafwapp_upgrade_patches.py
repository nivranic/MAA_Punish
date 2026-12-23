"""66ba63e / MaaFramework v6.0.0 re-anchored fork patches.
The original patch lists stay next to their feature code; entries whose
upstream text changed are removed by exact old-anchor identity and replaced
by the reviewed versions below. Keep this module ASCII-independent: all
source text is UTF-8 and the generated anchors are byte-exact.
"""

MAIN_DROPPED_OLD = (
    r"""return clientsBySource.getValue(source).check(request)""",
    r"""        Timber.tag("UpdateResolve").i("source=%s channel=%s", request.source, request.channel)
        return clientsBySource.getValue(request.source).resolve(request)""",
    r"""UpdateCheckRequest(
                            source = appSettings.updateSource.value,
                            currentVersion = currentVersion,
                            channel = appSettings.updateChannel.value,
                            abi = abi,
                            mirrorchyanRid = mirrorchyanRid(metadata),
                            githubRepository = metadata?.githubRepository,
                        )""",
    r"""    val errorMessage: UiText? = null,
) {""",
    r"""        Text(
            text = stringResource(R.string.settings_update_auto_download_desc),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
""",
)
MAIN_UPGRADE_PATCHES = (
    (
        'app/src/main/java/com/aliothmoon/maafw/update/UpdateService.kt',
        r"""        return withContext(MaaDispatchers.Default) { clientsBySource.getValue(source).check(request) }
""",
        r"""        return withContext(MaaDispatchers.Default) {
            if (selected.channel == UpdateChannel.IQOO16) {
                iqoo16Client?.check(selected)
                    ?: UpdateCheckResult.SourceFailed(source, UpdateCheckFailure.MISSING_CONFIGURATION)
            } else {
                clientsBySource.getValue(source).check(selected)
            }
        }
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/update/UpdateService.kt',
        r"""        Timber.tag("UpdateResolve").i("source=%s channel=%s", request.source, request.channel)
        return withContext(MaaDispatchers.Default) { clientsBySource.getValue(request.source).resolve(request) }
""",
        r"""        val selected = updatePolicy.resolve(request)
        Timber.tag("UpdateResolve").i("source=%s channel=%s", selected.source, selected.channel)
        return withContext(MaaDispatchers.Default) {
            if (selected.channel == UpdateChannel.IQOO16) {
                iqoo16Client?.resolve(selected)
                    ?: UpdateResolveResult.Failed(selected.source, UpdateCheckFailure.MISSING_CONFIGURATION)
            } else {
                clientsBySource.getValue(selected.source).resolve(selected)
            }
        }
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsContracts.kt',
        r"""    val cdkStatus: CdkStatus = CdkStatus.None,
) {
""",
        r"""    val cdkStatus: CdkStatus = CdkStatus.None,
    val iqoo16Only: Boolean = false,
) {
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/ui/settings/SettingsScreen.kt',
        r"""        SettingSearchTarget(SettingAnchors.AUTO_DOWNLOAD_UPDATE) {
            MaaSettingSwitchRow(
                title = stringResource(R.string.settings_update_auto_download),
                icon = MaaIcons.Download,
                checked = update.autoDownloadUpdate,
                enabled = update.autoCheckUpdate && settingsEnabled,
                onCheckedChange = { onSettingsIntent(SettingsIntent.SetAutoDownloadUpdate(it)) },
            )
        }
    }
}
""",
        r"""        SettingSearchTarget(SettingAnchors.AUTO_DOWNLOAD_UPDATE) {
            MaaSettingSwitchRow(
                title = stringResource(R.string.settings_update_auto_download),
                icon = MaaIcons.Download,
                checked = update.autoDownloadUpdate,
                enabled = update.autoCheckUpdate && settingsEnabled,
                onCheckedChange = { onSettingsIntent(SettingsIntent.SetAutoDownloadUpdate(it)) },
            )
        }
        SettingSearchTarget(SettingAnchors.UPDATE_GH_PROXY) {
            MaaSettingSwitchRow(
                title = stringResource(R.string.settings_update_gh_proxy),
                icon = MaaIcons.Language,
                description = stringResource(R.string.settings_update_gh_proxy_desc),
                checked = update.ghProxyEnabled,
                enabled = settingsEnabled,
                onCheckedChange = { onSettingsIntent(SettingsIntent.SetGhProxyEnabled(it)) },
            )
        }
    }
}
""",
    ),
)

SCREEN_DROPPED_OLD = (
    r"""import com.aliothmoon.maafw.runner.RunnerPhase
import com.aliothmoon.maafw.runner.RunnerPort
import com.aliothmoon.maafw.runner.isBusy
""",
    r"""    private val runnerPort: RunnerPort,
""",
    r"""    private var phaseJob: Job? = null
""",
    r"""    fun setup() {
        scope.launch {
            appSettings.runMode.collect { mode ->
                when (mode) {
                    RunMode.BACKGROUND -> observePhase()
                    RunMode.FOREGROUND -> {
                        stopObservingPhase()
                        hide()
                    }
                }
            }
        }
    }

    // ── 执行态 ──

    private fun observePhase() {
        if (phaseJob != null) return
        phaseJob = scope.launch {
            var previous: RunnerPhase = runnerPort.state.value.phase
            runnerPort.state.collect { state ->
                val current = state.phase
                when {
                    // 开关只管「自动盖」；手动盖上的那次不受它影响
                    !previous.isBusy && current.isBusy ->
                        if (appSettings.screenSaverEnabled.value) show()

                    // 结束就撤，别让用户回来面对一块黑屏还得先滑一下
                    previous.isBusy && !current.isBusy -> hide()
                }
                previous = current
            }
        }
    }

    private fun stopObservingPhase() {
        phaseJob?.cancel()
        phaseJob = null
    }
""",
    r"""    /** 返回是否真的盖上了；没有悬浮窗权限时 addView 会抛，这里吞掉并如实回 false */
    suspend fun show(): Boolean = withContext(Dispatchers.Main.immediate) {""",
    r"""        ScreenSaverOverlayManager(
            context = androidContext(),
            runnerPort = get(),""",
    r"""        // 只有确实是本轮盖上的才登记撤销：用户自己手动盖的那份不归这一轮管
        if (!screenSaver.show()) {""",
    r"""        return EngageResult.Engaged(Release { screenSaver.hide() })
""",
    r"""interface RunScreenSaver {
    /** 返回是否确实由本次调用盖上 */
    suspend fun show(): Boolean
    suspend fun hide()
}""",
    r"""            override suspend fun show(): Boolean = manager.show()
            override suspend fun hide() = manager.hide()""",
    r"""        override suspend fun show(): Boolean {
""",
    r"""        override suspend fun hide() {
""",
    r"""            islandReady,
        ) { state, status, _, _ -> state to status }.collectLatest { (state, status) ->
            if (!state.phase.isBusy) {""",
    r"""    private fun startAsForeground(notification: Notification): Boolean {
        try {
            SpecialUseFgsGate.startForeground(this, NOTIFICATION_ID, notification)
            return true
        } catch (e: SecurityException) {
            // 预检放行但系统仍拒（如 appop 为 FOREGROUND）；AOSP 抛出前已清 fgRequired，
            // stopSelf 不会触发 ForegroundServiceDidNotStartInTimeException
            Timber.w(e, "RunForegroundService: startForeground denied, run without FGS")
            foregroundDenied = true
            stopSelf()
            return false
        }
    }""",
)
SCREEN_UPGRADE_PATCHES = (
    (
        'app/src/main/java/com/aliothmoon/maafw/overlay/screensaver/ScreenSaverOverlayManager.kt',
        r"""import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
""",
        r"""import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.launch
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/overlay/screensaver/ScreenSaverOverlayManager.kt',
        r"""class ScreenSaverOverlayManager(
    private val context: Context,
    private val focusDispatcher: FocusDispatcher,
""",
        r"""class ScreenSaverOverlayManager(
    private val context: Context,
    private val devSession: DevSessionCoordinator,
    private val focusDispatcher: FocusDispatcher,
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/overlay/screensaver/ScreenSaverOverlayManager.kt',
        r"""    private var logJob: Job? = null
""",
        r"""    private var logJob: Job? = null
    private val ownership = ScreenSaverOwnership()
    private var setupDone = false
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/overlay/screensaver/ScreenSaverOverlayManager.kt',
        r"""    /**
     * 运行期的自动盖与撤归 `ScreenSaverHook`，这里只管切到前台模式时撤掉。
     * 原先在这里跟着 phase 盖撤，与挂载物两头各管：关屏那轮照样盖上，收尾还没走到就先撤了
     */
    fun setup() {
        scope.launch {
            appSettings.runMode.collect { mode ->
                if (mode == RunMode.FOREGROUND) hide()
            }
        }
    }
""",
        r"""    fun setup() {
        if (setupDone) return
        setupDone = true
        scope.launch {
            var previousUsbSession: String? = null
            // Lease identity is stable across heartbeats. Neither opening the
            // app again nor renewing a lease reopens a dismissed screen saver.
            combine(appSettings.runMode, devSession.lease) { mode, lease ->
                mode to lease?.sessionId
            }.collect { (mode, sessionId) ->
                ownership.setUsbSession(sessionId)
                val newSession = sessionId != null && previousUsbSession != sessionId
                previousUsbSession = sessionId
                if (newSession && !RunForegroundService.startForDevSession(context)) {
                    devSession.closeCurrent(sessionId!!, "foreground_service_denied")
                    ownership.setUsbSession(null)
                    reconcileWindow()
                    return@collect
                }
                if (mode != RunMode.BACKGROUND) {
                    ownership.clearForUnsupportedMode()
                    hideWindow()
                    sessionId?.let { devSession.setScreenSaverStatus(it, "foreground_mode_unsupported") }
                } else if (sessionId != null) {
                    val status = when {
                        ownership.usbSuppressed -> "suppressed"
                        !Settings.canDrawOverlays(context) -> "permission_missing"
                        acquire(ScreenSaverOwner.Usb(sessionId)) != ScreenSaverShow.FAILED -> "active"
                        else -> "window_failed"
                    }
                    devSession.setScreenSaverStatus(sessionId, status)
                    reconcileWindow()
                } else {
                    reconcileWindow()
                }
            }
        }
    }

    // Task ownership is produced only by ScreenSaverHook, keyed by executionId.
    // A second phase observer would reopen user dismissals and race hook release.
    suspend fun acquireRun(executionId: String): ScreenSaverShow = acquire(ScreenSaverOwner.Run(executionId))

    suspend fun releaseRun(executionId: String) = withContext(Dispatchers.Main.immediate) {
        ownership.release(ScreenSaverOwner.Run(executionId))
        reconcileWindow()
    }

    private suspend fun reconcileWindow() {
        if (!ownership.shouldShow) hideWindow()
    }

    // The USB status describes its automatic trigger, not every shared owner:
    // a later explicit manual/run request can display the window while USB
    // automatic reopening remains suppressed for this lease.
    private suspend fun dismissByUser() = withContext(Dispatchers.Main.immediate) {
        ownership.dismissByUser()
        hideWindow()
        devSession.lease.value?.let { devSession.setScreenSaverStatus(it.sessionId, "suppressed") }
    }

""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/overlay/screensaver/ScreenSaverOverlayManager.kt',
        r"""    /** 没有悬浮窗权限时 addView 会抛，这里吞掉并如实回 [ScreenSaverShow.FAILED] */
    suspend fun show(): ScreenSaverShow = withContext(Dispatchers.Main.immediate) {
        if (_isShowing.value) return@withContext ScreenSaverShow.ALREADY_SHOWN
        if (appSettings.runMode.value != RunMode.BACKGROUND) {
            Timber.w("Not in background mode; ignoring screen-saver show request")
            return@withContext ScreenSaverShow.FAILED
        }
""",
        r"""    /** Existing UI entry: a manual owner survives task completion and unplug. */
    suspend fun show(): ScreenSaverShow = acquire(ScreenSaverOwner.Manual)

    /** Unkeyed upstream hide: releases only the manual owner; task/USB keep their keys. */
    suspend fun hide() {
        withContext(Dispatchers.Main.immediate) {
            ownership.release(ScreenSaverOwner.Manual)
            reconcileWindow()
        }
    }

    private suspend fun acquire(owner: ScreenSaverOwner): ScreenSaverShow = withContext(Dispatchers.Main.immediate) {
        if (appSettings.runMode.value != RunMode.BACKGROUND) return@withContext ScreenSaverShow.FAILED
        if (!ownership.acquire(owner)) return@withContext ScreenSaverShow.FAILED
        if (showWindow()) return@withContext ScreenSaverShow.SHOWN
        ownership.release(owner)
        ScreenSaverShow.FAILED
    }

    /** Window result only; ownership is acquired separately before this call. */
    private suspend fun showWindow(): Boolean = withContext(Dispatchers.Main.immediate) {
        if (_isShowing.value) return@withContext true
        if (appSettings.runMode.value != RunMode.BACKGROUND) {
            Timber.w("Not in background mode; ignoring screen-saver show request")
            return@withContext false
        }
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/overlay/screensaver/ScreenSaverOverlayManager.kt',
        r"""        if (_isShowing.value) ScreenSaverShow.SHOWN else ScreenSaverShow.FAILED
""",
        r"""        _isShowing.value
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/di/OverlayModule.kt',
        r"""        ScreenSaverOverlayManager(
            context = androidContext(),
            focusDispatcher = get(),
""",
        r"""        ScreenSaverOverlayManager(
            context = androidContext(),
            devSession = get(),
            focusDispatcher = get(),
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/di/RunnerModule.kt',
        r"""            override suspend fun show(): ScreenSaverShow = manager.show()
            override suspend fun hide() = manager.hide()
""",
        r"""            // Runner serializes executions; one active-run owner is enough.
            override suspend fun show(): ScreenSaverShow = manager.show()
            override suspend fun hide() = manager.hide()
            override suspend fun show(executionId: String): ScreenSaverShow = manager.acquireRun(executionId)
            override suspend fun hide(executionId: String) = manager.releaseRun(executionId)
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/runner/EnvironmentHooks.kt',
        r"""        return when (screenSaver.show()) {
            ScreenSaverShow.SHOWN -> EngageResult.Engaged(Release { screenSaver.hide() })
""",
        r"""        return when (screenSaver.show(ctx.executionId)) {
            ScreenSaverShow.SHOWN -> EngageResult.Engaged(Release { screenSaver.hide(ctx.executionId) })
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/runner/EnvironmentHooks.kt',
        r"""interface RunScreenSaver {
    suspend fun show(): ScreenSaverShow
    suspend fun hide()
}
""",
        r"""interface RunScreenSaver {
    suspend fun show(): ScreenSaverShow
    suspend fun hide()

    /**
     * Mine dev-session ownership: key automatic run acquisitions by execution.
     * Implementations that only support the upstream single-owner model keep
     * the default delegation; the overlay manager overrides both.
     */
    suspend fun show(executionId: String): ScreenSaverShow = show()
    suspend fun hide(executionId: String) = hide()
}
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/service/RunForegroundService.kt',
        r"""        combine(
            runnerPort.state,
            recorder.liveUpdateStatus,
            appSettings.liveBackend,
            islandReady,
            notificationFactory.styleChanges,
        ) { state, status, _, _, _ -> state to status }.collectLatest { (state, status) ->
            if (!state.phase.isBusy) {
""",
        r"""        combine(
            runnerPort.state,
            recorder.liveUpdateStatus,
            appSettings.liveBackend,
            combine(
                islandReady,
                notificationFactory.styleChanges,
                devSession.lease,
                devSession.status,
            ) { _, _, _, _ -> Unit },
        ) { state, status, _, _ -> state to status }.collectLatest { (state, status) ->
            if (!shouldKeepAlive(state)) {
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/service/RunForegroundService.kt',
        r"""    private fun startAsForeground(notification: Notification): Boolean {
        try {
            SpecialUseFgsGate.startForeground(this, NOTIFICATION_ID, notification)
            return true
        } catch (e: RuntimeException) {
            // 预检放行但系统仍拒：appop 为 FOREGROUND 抛 SecurityException，12+ 后台重建抛
            // ForegroundServiceStartNotAllowedException（IllegalStateException）。AOSP 抛出前已清 fgRequired，
            // stopSelf 不会触发 ForegroundServiceDidNotStartInTimeException
            Timber.w(e, "RunForegroundService: startForeground denied, run without FGS")
            foregroundDenied = true
            stopSelf()
            return false
        }
    }
""",
        r"""    private fun startAsForeground(notification: Notification): Boolean =
        startForegroundWithDenialHandling(
            sdkInt = Build.VERSION.SDK_INT,
            start = { SpecialUseFgsGate.startForeground(this, NOTIFICATION_ID, notification) },
            onDenied = { error ->
                // 预检放行但系统仍拒：appop 为 FOREGROUND 抛 SecurityException，12+ 后台重建抛
                // ForegroundServiceStartNotAllowedException。AOSP 抛出前已清 fgRequired，
                // stopSelf 不会触发 ForegroundServiceDidNotStartInTimeException
                Timber.w(error, "RunForegroundService: startForeground denied, run without FGS")
                foregroundDenied = true
                devSession.lease.value?.let { lease ->
                    devSession.closeCurrent(lease.sessionId, "foreground_service_denied")
                }
                stopSelf()
            },
        )
""",
    ),
)

RELOAD_DROPPED_OLD = (
    r"""    override fun destroy() {
        if (!destroyed.compareAndSet(false, true)) return""",
    r"""        val payload = RunPlanPayload(
            resourcePaths = plan.resourceBundlePaths().map { File(piRoot, it).absolutePath },
            screenWidth = width,
            screenHeight = height,
            displayMode = mode.displayMode,
            tasks = plan.tasks.map {
                RuntimeTaskPayload(
                    taskName = it.taskName,
                    entry = it.entry,
                    pipelineOverrides = it.pipelineOverrides,
                )
            },
            agents = plan.agents.map { AgentPayload(it.childExec, it.childArgs) },
            apkPath = apkPath,
            nativeLibraryDir = nativeLibraryDir,
            piEnv = plan.piEnv,
        )""",
    r"""            return registerAgentSinks()?.let { PrepareFailure(it) }""",
    r"""    override fun setVirtualDisplayMode(mode: Int): Boolean = when (mode) {
        DisplayMode.PRIMARY -> {
            GameFpsMonitor.stop()
            VirtualDisplayManager.stop()
            virtualDisplayMode.set(mode)
            true
        }

        DisplayMode.BACKGROUND -> {
            PrimaryDisplayManager.stop()
            virtualDisplayMode.set(mode)
            true
        }

        else -> false
    }""",
    r"""    override fun setVirtualDisplayResolution(width: Int, height: Int, dpi: Int) {
        VirtualDisplayManager.setResolution(width, height, dpi)
    }""",
    r"""        if (!gate.tryLock()) {
            return RunLaunchResult.Blocked""",
    r"""    override suspend fun start(plan: RunPlan, executionId: String): RunnerCommandResult {
        if (_state.value.phase.isBusy) {
            return RunnerCommandResult.Rejected(uiTextOf(R.string.msg_reject_already_running))
        }
        _state.value = RunnerState(
            phase = RunnerPhase.Preparing,
            activeExecution = ActiveExecution(
                executionId = executionId,
                runConfigurationId = plan.runConfigurationId,
                currentTaskName = null,
                completedTaskCount = 0,
                totalTaskCount = plan.tasks.size,
                taskResults = emptyList(),
                taskLabels = plan.taskLabelMap(),
            ),
            latestResult = null,
        )

        return withContext(MaaDispatchers.IO) {
            try {
                connectFailure()?.let { (reason, error) ->
                    return@withContext failPreparation(reason, executionId, error)
                }
                val rejection = launchOnService(plan, executionId)
                if (rejection != null) return@withContext failPreparation(rejection, executionId)
                // Stop 可能在 Preparing 窗口里已经把 phase 打成 Stopping，甚至 onFinished 已收回 Idle
                // 无条件写成 Running 会把停止意图丢掉，任务继续跑到结束
                val accepted = _state.updateAndGet { current ->
                    if (current.phase == RunnerPhase.Preparing) {
                        current.copy(phase = RunnerPhase.Running)
                    } else {
                        current
                    }
                }
                if (accepted.phase == RunnerPhase.Idle) {
                    RunnerCommandResult.Rejected(
                        accepted.latestResult.let { result ->
                            (result as? ExecutionResult.Failed)?.reason
                                ?: uiTextOf(R.string.msg_fail_default)
                        },
                    )
                } else {
                    RunnerCommandResult.Accepted
                }
            } catch (cancellation: CancellationException) {
                failPreparation(uiTextOf(R.string.msg_fail_default), executionId)
                throw cancellation
            } catch (throwable: Throwable) {
                Timber.e(throwable, "Failed to start run")
                failPreparation(
                    throwable.remoteAccessMessageOrNull()
                        ?: uiTextFromFramework(throwable.message ?: throwable.javaClass.simpleName),
                    executionId,
                    error = throwable,
                )
            }
        }
    }

""",
    r"""    private fun prepareAndStart(
""",
    r"""        if (shouldRetryStop(executionId)) {
            runCatching { service.stopRun() }
                .onFailure { Timber.w(it, "Failed to retry stop after run start") }
        }
        return null
    }

    private fun shouldRetryStop(executionId: String): Boolean {
        val current = _state.value
        return current.phase == RunnerPhase.Stopping &&
            current.activeExecution?.executionId == executionId
    }""",
    r"""        // 环境性开关，不作为拒跑理由：设不上只是不存图，下一轮再试
        runCatching { service.setSaveOnError(saveOnError()) }
            .onFailure { Timber.w(it, "setSaveOnError failed") }
        runCatching { service.setTextInputSink(textInputSink()) }
            .onFailure { Timber.w(it, "setTextInputSink failed") }
        val mode = runMode()
        if (!service.setVirtualDisplayMode(mode.displayMode)) {
            return uiTextOf(R.string.msg_reject_switch_display_mode, mode)
        }
        // 主屏模式不建屏也不设分辨率：尺寸是设备当下的物理尺寸，由特权进程侧的采集器供数
        val (width, height) = if (mode == RunMode.BACKGROUND) {
            val preset = resolutionPreset()
            preset.resolution.also { (w, h) ->
                service.setVirtualDisplayResolution(w, h, preset.dpi)
            }
        } else {
            DisplayResolution(0, 0)
        }
        if (service.startVirtualDisplay() == DefaultDisplayConfig.DISPLAY_NONE) {""",
)
RELOAD_UPGRADE_PATCHES = (
    (
        'app/src/main/java/com/aliothmoon/maafw/remote/RemoteServiceImpl.kt',
        r"""    override fun destroy() {
        destroyed.set(true)
        ProcessExit.exit("destroy requested") {
""",
        r"""    override fun destroy() = destroyRemote(force = false)

    private fun destroyRemote(force: Boolean) {
        synchronized(devServiceLock) {
            if (!force && runner.isDevMaintaining()) return
            if (!destroyed.compareAndSet(false, true)) return
        }
        ProcessExit.exit("destroy requested") {
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/runner/MaaFrameworkRunnerPort.kt',
        r"""        val payload = RunPlanPayload(
            resourcePaths = plan.resourceBundlePaths().map { File(piRoot, it).absolutePath },
            screenWidth = width,
            screenHeight = height,
            displayMode = mode.displayMode,
            tasks = plan.tasks.map {
                RuntimeTaskPayload(
                    taskName = it.taskName,
                    entry = it.entry,
                    pipelineOverrides = it.pipelineOverrides,
                )
            },
            agents = plan.agents.map { AgentPayload(it.childExec, it.childArgs) },
            apkPath = apkPath,
            nativeLibraryDir = nativeLibraryDir,
            // 便携式布局下 PI_USER_DATA_DIR 即 agent 工作目录（PI 解包根）；plan 未显式指定时在此补齐
            piEnv = if (plan.agents.isEmpty()) {
                plan.piEnv
            } else {
                mapOf(PiAgentEnv.USER_DATA_DIR_KEY to piRoot.absolutePath) + plan.piEnv
            },
        )
""",
        r"""        val payload = plan.runtimePayload(piRoot, width, height, mode.displayMode, apkPath, nativeLibraryDir, auditBinding?.lease, auditBinding?.run)
        val payloadJson = runPlanWireJson.encodeToString(payload)
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/remote/MaaRunner.kt',
        r"""            return registerAgentSinks()?.let { PrepareFailure.of(PrepareFailureCode.AGENT_SINKS, it) }
""",
        r"""            val sinkFailure = registerAgentSinks()?.let { PrepareFailure.of(PrepareFailureCode.AGENT_SINKS, it) }
            if (sinkFailure == null) devLastPayload = payload
            return sinkFailure
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/remote/RemoteServiceImpl.kt',
        r"""    override fun setVirtualDisplayMode(mode: Int): Boolean = synchronized(DisplayLifecycle.lock) {
        when (mode) {
            DisplayMode.PRIMARY -> {
                virtualDisplayMode.set(mode)
                stopBackgroundDisplay()
                true
            }

            DisplayMode.BACKGROUND -> {
                PrimaryDisplayManager.stop()
                virtualDisplayMode.set(mode)
                true
            }

            else -> false
        }
    }
""",
        r"""    override fun setVirtualDisplayMode(mode: Int): Boolean = devDisplayMutation(false) {
        synchronized(DisplayLifecycle.lock) {
            when (mode) {
                DisplayMode.PRIMARY -> {
                    virtualDisplayMode.set(mode)
                    stopBackgroundDisplay()
                    true
                }

                DisplayMode.BACKGROUND -> {
                    PrimaryDisplayManager.stop()
                    virtualDisplayMode.set(mode)
                    true
                }

                else -> false
            }
        }
    }
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/remote/RemoteServiceImpl.kt',
        r"""    override fun setVirtualDisplayResolution(width: Int, height: Int, dpi: Int) = synchronized(DisplayLifecycle.lock) {
        VirtualDisplayManager.setResolution(width, height, dpi)
        syncUserActivityKeepAlive()
    }
""",
        r"""    override fun setVirtualDisplayResolution(width: Int, height: Int, dpi: Int) = devDisplayMutation(Unit) {
        synchronized(DisplayLifecycle.lock) {
            VirtualDisplayManager.setResolution(width, height, dpi)
            syncUserActivityKeepAlive()
        }
    }
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/runner/RunLauncher.kt',
        r"""        } else if (!gate.tryLock()) {
            return RunLaunchResult.Blocked(uiTextOf(R.string.msg_launch_in_progress), BlockSource.Busy)
""",
        r"""        } else if (com.aliothmoon.maafw.devsession.DevReloadGuard.busy.value || !gate.tryLock()) {
            return RunLaunchResult.Blocked(uiTextOf(R.string.msg_launch_in_progress), BlockSource.Busy)
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/runner/MaaFrameworkRunnerPort.kt',
        r"""    override suspend fun start(plan: RunPlan, executionId: String): RunnerCommandResult {
        if (_state.value.phase.isBusy) {
            return RunnerCommandResult.Rejected(uiTextOf(R.string.msg_reject_already_running))
        }
        _state.value = RunnerState(
            phase = RunnerPhase.Preparing,
            activeExecution = ActiveExecution(
                executionId = executionId,
                runConfigurationId = plan.runConfigurationId,
                currentTaskName = null,
                completedTaskCount = 0,
                totalTaskCount = plan.tasks.size,
                taskResults = emptyList(),
                taskLabels = plan.taskLabelMap(),
            ),
            latestResult = null,
        )

        return withContext(MaaDispatchers.IO) {
            try {
                connectFailure()?.let { (reason, error) ->
                    return@withContext failPreparation(reason, executionId, error)
                }
                val rejection = launchOnService(plan, executionId)
                if (rejection != null) return@withContext failPreparation(rejection, executionId)
                // Stop 可能在 Preparing 窗口里已经把 phase 打成 Stopping，甚至 onFinished 已收回 Idle
                // 无条件写成 Running 会把停止意图丢掉，任务继续跑到结束
                val accepted = _state.updateAndGet { current ->
                    if (current.phase == RunnerPhase.Preparing) {
                        current.copy(phase = RunnerPhase.Running)
                    } else {
                        current
                    }
                }
                if (accepted.phase == RunnerPhase.Idle) {
                    RunnerCommandResult.Rejected(
                        accepted.latestResult.let { result ->
                            (result as? ExecutionResult.Failed)?.reason
                                ?: uiTextOf(R.string.msg_fail_default)
                        },
                    )
                } else {
                    RunnerCommandResult.Accepted
                }
            } catch (cancellation: CancellationException) {
                failPreparation(uiTextOf(R.string.msg_fail_default), executionId)
                throw cancellation
            } catch (stuck: RemoteCallStuckException) {
                Timber.e(stuck, "Privileged process stuck during start")
                failPreparation(uiTextOf(R.string.msg_fail_privileged_stuck), executionId, error = stuck)
            } catch (throwable: Throwable) {
                Timber.e(throwable, "Failed to start run")
                failPreparation(
                    throwable.remoteAccessMessageOrNull()
                        ?: uiTextFromFramework(throwable.message ?: throwable.javaClass.simpleName),
                    executionId,
                    error = throwable,
                )
            }
        }
    }
""",
        r"""    override suspend fun start(plan: RunPlan, executionId: String): RunnerCommandResult {
        val preparation = Any()
        val auditBinding = devRunCommandGate.withLock {
            if (_state.value.phase.isBusy || pendingPreparation.get() != null) {
                return RunnerCommandResult.Rejected(uiTextOf(R.string.msg_reject_already_running))
            }
            val binding = devSessionLease.value?.takeIf { it.auditLogging }?.let {
                val evidence = devAuditEvidence
                    ?: return RunnerCommandResult.Rejected(uiTextOf(R.string.msg_reject_service_rejected))
                val run = evidence.binding(it, executionId, com.aliothmoon.maafw.devsession.DevAuditEvidence.newNonce())
                    ?: return RunnerCommandResult.Rejected(uiTextOf(R.string.msg_reject_service_rejected))
                DevAuditRunGuard(it, executionId, run, evidence)
            }
            devLastAuditRun = binding
            pendingPreparation.set(preparation)
            _state.value = RunnerState(
                phase = RunnerPhase.Preparing,
                activeExecution = ActiveExecution(
                    executionId = executionId,
                    runConfigurationId = plan.runConfigurationId,
                    currentTaskName = null,
                    completedTaskCount = 0,
                    totalTaskCount = plan.tasks.size,
                    taskResults = emptyList(),
                    taskLabels = plan.taskLabelMap(),
                ),
                latestResult = null,
            )
            binding
        }
        // Catch outside withContext: cancellation can happen before IO is entered.
        return try {
            auditBinding?.let(::watchDevAuditLease)
            withContext(MaaDispatchers.IO) {
                if (!canPrepare(executionId)) {
                    return@withContext failPreparation(uiTextOf(R.string.msg_reject_service_rejected), executionId, auditBinding = auditBinding)
                }
                connectFailure()?.let { (reason, error) ->
                    return@withContext failPreparation(reason, executionId, error, auditBinding)
                }
                val rejection = if (canPrepare(executionId)) launchOnService(plan, executionId, auditBinding)
                    else uiTextOf(R.string.msg_reject_service_rejected)
                if (rejection != null) return@withContext failPreparation(rejection, executionId, auditBinding = auditBinding)
                val accepted = _state.updateAndGet { current ->
                    if (current.phase == RunnerPhase.Preparing && current.activeExecution?.executionId == executionId) {
                        current.copy(phase = RunnerPhase.Running)
                    } else {
                        current
                    }
                }
                if (accepted.phase == RunnerPhase.Idle) {
                    RunnerCommandResult.Rejected(
                        accepted.latestResult.let { result ->
                            (result as? ExecutionResult.Failed)?.reason ?: uiTextOf(R.string.msg_fail_default)
                        },
                    )
                } else {
                    RunnerCommandResult.Accepted
                }
            }
        } catch (cancellation: CancellationException) {
            stopAfterFailedAuditStart(auditBinding)
            failPreparation(uiTextOf(R.string.msg_fail_default), executionId, auditBinding = auditBinding)
            throw cancellation
        } catch (stuck: RemoteCallStuckException) {
            stopAfterFailedAuditStart(auditBinding)
            Timber.e(stuck, "Privileged process stuck during start")
            failPreparation(uiTextOf(R.string.msg_fail_privileged_stuck), executionId, error = stuck, auditBinding = auditBinding)
        } catch (throwable: Throwable) {
            stopAfterFailedAuditStart(auditBinding)
            Timber.e(throwable, "Failed to start run")
            failPreparation(
                throwable.remoteAccessMessageOrNull()
                    ?: uiTextFromFramework(throwable.message ?: throwable.javaClass.simpleName),
                executionId,
                error = throwable,
                auditBinding = auditBinding,
            )
        } finally {
            pendingPreparation.compareAndSet(preparation, null)
        }
    }

""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/runner/MaaFrameworkRunnerPort.kt',
        r"""        if (shouldRetryStop(executionId)) {
            runCatching { service.stopRun() }
                .onFailure { Timber.w(it, "Failed to retry stop after run start") }
        }
        return null
    }

    private suspend fun <R> RemoteService.bounded(
        call: String,
        timeoutMs: Long = DISPLAY_CALL_TIMEOUT_MS,
        block: (RemoteService) -> R,
    ): R = servicePort.callOrRestart(this, call, timeoutMs, block)

    private fun shouldRetryStop(executionId: String): Boolean {
        val current = _state.value
        return current.phase == RunnerPhase.Stopping &&
            current.activeExecution?.executionId == executionId
    }
""",
        r"""        null
        }
    }

    private suspend fun <R> RemoteService.bounded(
        call: String,
        timeoutMs: Long = DISPLAY_CALL_TIMEOUT_MS,
        block: (RemoteService) -> R,
    ): R = servicePort.callOrRestart(this, call, timeoutMs, block)

    private suspend fun canPrepare(executionId: String): Boolean {
        kotlinx.coroutines.currentCoroutineContext().ensureActive()
        val current = _state.value
        return current.phase == RunnerPhase.Preparing && current.activeExecution?.executionId == executionId
    }
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/runner/MaaFrameworkRunnerPort.kt',
        r"""        // 环境性开关，不作为拒跑理由：设不上只是不存图，下一轮再试
        runCatching { service.setSaveOnError(saveOnError()) }
            .onFailure { Timber.w(it, "setSaveOnError failed") }
        runCatching { service.setTextInputSink(textInputSink()) }
            .onFailure { Timber.w(it, "setTextInputSink failed") }
        val mode = runMode()
        if (!service.bounded("setVirtualDisplayMode") { it.setVirtualDisplayMode(mode.displayMode) }) {
            return uiTextOf(R.string.msg_reject_switch_display_mode, mode)
        }
        // 主屏模式不建屏也不设分辨率：尺寸是设备当下的物理尺寸，由特权进程侧的采集器供数
        val (width, height) = if (mode == RunMode.BACKGROUND) {
            val preset = resolutionPreset()
            preset.resolution.also { (w, h) ->
                // 屏还在时改分辨率会重建采集，同样可能卡在 native 收尾
                service.bounded("setVirtualDisplayResolution") { it.setVirtualDisplayResolution(w, h, preset.dpi) }
            }
        } else {
            DisplayResolution(0, 0)
        }
        if (service.bounded("startVirtualDisplay", START_DISPLAY_TIMEOUT_MS) { it.startVirtualDisplay() } == DefaultDisplayConfig.DISPLAY_NONE) {
""",
        r"""        if (!canPrepare(executionId)) return uiTextOf(R.string.msg_reject_service_rejected)
        // 环境性开关，不作为拒跑理由：设不上只是不存图，下一轮再试
        runCatching { service.setSaveOnError(saveOnError()) }
            .onFailure { Timber.w(it, "setSaveOnError failed") }
        if (!canPrepare(executionId)) return uiTextOf(R.string.msg_reject_service_rejected)
        runCatching { service.setTextInputSink(textInputSink()) }
            .onFailure { Timber.w(it, "setTextInputSink failed") }
        if (!canPrepare(executionId)) return uiTextOf(R.string.msg_reject_service_rejected)
        val mode = runMode()
        if (!service.bounded("setVirtualDisplayMode") { it.setVirtualDisplayMode(mode.displayMode) }) {
            return uiTextOf(R.string.msg_reject_switch_display_mode, mode)
        }
        if (!canPrepare(executionId)) return uiTextOf(R.string.msg_reject_service_rejected)
        // 主屏模式不建屏也不设分辨率：尺寸是设备当下的物理尺寸，由特权进程侧的采集器供数
        val (width, height) = if (mode == RunMode.BACKGROUND) {
            val preset = resolutionPreset()
            preset.resolution.also { (w, h) ->
                // 屏还在时改分辨率会重建采集，同样可能卡在 native 收尾
                service.bounded("setVirtualDisplayResolution") { it.setVirtualDisplayResolution(w, h, preset.dpi) }
            }
        } else {
            DisplayResolution(0, 0)
        }
        if (!canPrepare(executionId)) return uiTextOf(R.string.msg_reject_service_rejected)
        if (service.bounded("startVirtualDisplay", START_DISPLAY_TIMEOUT_MS) { it.startVirtualDisplay() } == DefaultDisplayConfig.DISPLAY_NONE) {
""",
    ),
)

RECOVERY_DROPPED_OLD = (
    r"""            is RunnerEvent.Marker -> return null
""",
    r"""            TASK_SUCCEEDED -> Composed(
                RunLogKind.Success,
                withElapsed(uiTextOf(R.string.run_log_task_succeeded, context.taskLabel(details)), atMillis),
            )

            TASK_FAILED -> Composed(
                RunLogKind.Error,
                withElapsed(uiTextOf(R.string.run_log_task_failed, context.taskLabel(details)), atMillis),
                event.details,
            )
""",
    r"""        } finally {
            synchronized(lifecycleLock) {
                running = false
                stopRequested = false
            }
            // agent 输出按窗口攒批，晚于终局到 app 就进不了这一轮的日志。比如 go-service 在任务开始时
""",
)
RECOVERY_UPGRADE_PATCHES = (
    (
        'app/src/main/java/com/aliothmoon/maafw/runner/RunLogComposer.kt',
        r"""            is RunnerEvent.TaskFinished -> stoppedTaskEntry(event, atMillis) ?: return null
""",
        r"""            is RunnerEvent.TaskFinished -> stoppedTaskEntry(event, atMillis) ?: run {
                if (event.cancelled) {
                    taskStartedAt = null
                    return null
                }
                // MaaRunner's effective result may downgrade native success after
                // recovery history inspection. Keep v6 task marks and elapsed time.
                val label = context.taskLabel(null)
                Composed(
                    if (event.success) RunLogKind.Success else RunLogKind.Error,
                    withElapsed(uiTextOf(
                        if (event.success) R.string.run_log_task_succeeded else R.string.run_log_task_failed,
                        label,
                    ), atMillis),
                    task = RunLogTaskMark(
                        if (event.success) RunLogTaskEdge.Succeeded else RunLogTaskEdge.Failed,
                        label,
                    ),
                )
            }
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/runner/RunLogComposer.kt',
        r"""            TASK_SUCCEEDED, TASK_FAILED -> {
                val label = context.taskLabel(details)
                when {
                    details?.int("status") == MaaStatus.CANCELLED -> {
                        pendingStop = PendingStop(label, event.details)
                        return null
                    }

                    event.message == TASK_SUCCEEDED -> Composed(
                        RunLogKind.Success,
                        withElapsed(uiTextOf(R.string.run_log_task_succeeded, label), atMillis),
                        task = RunLogTaskMark(RunLogTaskEdge.Succeeded, label),
                    )

                    else -> Composed(
                        RunLogKind.Error,
                        withElapsed(uiTextOf(R.string.run_log_task_failed, label), atMillis),
                        event.details,
                        RunLogTaskMark(RunLogTaskEdge.Failed, label),
                    )
                }
            }
""",
        r"""            TASK_SUCCEEDED, TASK_FAILED -> {
                val label = context.taskLabel(details)
                if (details?.int("status") == MaaStatus.CANCELLED) {
                    pendingStop = PendingStop(label, event.details)
                    return null
                }
                // Native success may include graceful failure cleanup. The ordered
                // TaskFinished event carries the owner's effective result.
                null
    }
""",
    ),
    (
        'app/src/test/java/com/aliothmoon/maafw/runner/RunLogComposerTest.kt',
        '        assertEquals(\n            RunLogTaskMark(RunLogTaskEdge.Succeeded, "启动应用"),\n            callback("Tasker.Task.Succeeded", """{"entry":"Start"}""")?.task,\n        )\n        callback("Tasker.Task.Starting", """{"entry":"Start"}""")\n        assertEquals(\n            RunLogTaskMark(RunLogTaskEdge.Failed, "启动应用"),\n            callback("Tasker.Task.Failed", """{"entry":"Start"}""")?.task,\n        )\n',
        '        assertEquals(\n            RunLogTaskMark(RunLogTaskEdge.Succeeded, "启动应用"),\n            compose(RunnerEvent.TaskFinished(0, true))?.task,\n        )\n        callback("Tasker.Task.Starting", """{"entry":"Start"}""")\n        assertEquals(\n            RunLogTaskMark(RunLogTaskEdge.Failed, "启动应用"),\n            compose(RunnerEvent.TaskFinished(0, false))?.task,\n        )\n',
    ),
    (
        'app/src/test/java/com/aliothmoon/maafw/runner/RunLogComposerTest.kt',
        '    fun `a finish marker without a stopped callback adds no line`() {\n        assertNull(compose(RunnerEvent.TaskFinished(0, success = false, cancelled = true)))\n        callback("Tasker.Task.Succeeded", """{"status":3000}""")\n        assertNull(compose(RunnerEvent.TaskFinished(0, success = true)))\n    }\n',
        '    fun `a finish marker without a stopped callback uses the effective result`() {\n        assertNull(compose(RunnerEvent.TaskFinished(0, success = false, cancelled = true)))\n        assertNull(callback("Tasker.Task.Succeeded", """{"status":3000}"""))\n        assertEquals(RunLogKind.Success, compose(RunnerEvent.TaskFinished(0, success = true))?.kind)\n    }\n',
    ),
    (
        'app/src/test/java/com/aliothmoon/maafw/runner/RunLogComposerTest.kt',
        '    fun `terminal statuses other than cancelled keep the message name`() {\n        assertEquals(RunLogKind.Success, callback("Tasker.Task.Succeeded", """{"status":3000}""")?.kind)\n        assertEquals(RunLogKind.Error, callback("Tasker.Task.Failed", """{"status":4000}""")?.kind)\n    }\n',
        '    fun `terminal statuses other than cancelled keep the effective message name`() {\n        assertNull(callback("Tasker.Task.Succeeded", """{"status":3000}"""))\n        assertNull(callback("Tasker.Task.Failed", """{"status":4000}"""))\n        assertEquals(\n            UiText.Resource(R.string.run_log_task_succeeded, listOf("启动应用")),\n            compose(RunnerEvent.TaskFinished(0, true))?.text,\n        )\n        val failed = compose(RunnerEvent.TaskFinished(0, false))?.text\n        assertEquals(UiText.Resource(R.string.run_log_task_failed, listOf("启动应用")), failed)\n    }\n',
    ),
    (
        'app/src/test/java/com/aliothmoon/maafw/runner/RunLogRecorderTest.kt',
        '        runner.emit(RunnerEvent.Callback("Tasker.Task.Succeeded", """{"entry":"Sanity"}"""), taskLabel = "清体力")\n        settleRunLog()\n',
        r"""        runner.emit(RunnerEvent.TaskFinished(0, true), taskLabel = "清体力")
        settleRunLog()
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/remote/MaaRunner.kt',
        r"""        } finally {
            runCatching { awaitTaskerStopped() }
                .onFailure { Ln.w("MaaRunner: waiting for tasker to stop aborted: $it") }
            synchronized(lifecycleLock) {
                running = false
                stopRequested = false
            }
            runCatching(onRunFinished)
                .onFailure { Ln.w("MaaRunner: onRunFinished failed: ${it.message}") }
            // agent 输出按窗口攒批，晚于终局到 app 就进不了这一轮的日志。比如 go-service 在任务开始时
            // 查出分辨率不对，先打警告再 PostStop，警告还攒在批里这一轮就收尾了。同一线程先交，顺序不会乱
            agents.forEach { runCatching { it.session.flushOutput() } }
""",
        r"""        } finally {
            // A returned Wait is not the Running barrier. Keep the original handles and
            // busy owner until this native tasker actually stops; interruption is not cleanup.
            val recoveryCleanup = recoveryAbortRuntime?.let { (lib, handle) ->
                com.aliothmoon.maafw.maa.RecoveryNativeStopBarrier.awaitStopped(
                    ownsRuntime = {
                        synchronized(lifecycleLock) {
                            running && recoveryHistoryOwner === historyOwner && tasker == handle
                        }
                    },
                    nativeRunning = { lib.MaaTaskerRunning(handle) },
                )
            }
            if (recoveryCleanup?.stopped == false) {
                Ln.w("MaaRunner: recovery cleanup unconfirmed; retaining runtime and handles")
                if (recoveryCleanup.interrupted) Thread.currentThread().interrupt()
                return
            }
            runCatching { awaitTaskerStopped() }
                .onFailure { Ln.w("MaaRunner: waiting for tasker to stop aborted: $it") }
            synchronized(lifecycleLock) {
                if (recoveryHistoryOwner !== historyOwner) return
                if (recoveryCleanup?.stopped == true) {
                    // The barrier already observed native Running == 0; this is the later
                    // acknowledgement time under the final owner lock, not another query.
                    reason += "; native_running_observed=false; native_idle_observed_at_ns=${System.nanoTime()}"
                }
                running = false
                if (recoveryCleanup?.stopped == true) {
                    reason += "; runner_running_cleared_at_ns=${System.nanoTime()}"
                }
                stopRequested = false
                recoveryHistoryOwner = null
            }
            runCatching(onRunFinished)
                .onFailure { Ln.w("MaaRunner: onRunFinished failed: ${it.message}") }
            // agent 输出按窗口攒批，晚于终局到 app 就进不了这一轮的日志。比如 go-service 在任务开始时
            // 查出分辨率不对，先打警告再 PostStop，警告还攒在批里这一轮就收尾了。同一线程先交，顺序不会乱
            agents.forEach { runCatching { it.session.flushOutput() } }
""",
    ),
)

DEBUG_DROPPED_OLD = (
    r"""    private val welcomeResolver: WelcomeResolver,
) : ViewModel() {

    private val privilegedState: Flow<PrivilegedSnapshot> = combine(
""",
    r"""private fun SettingToggleRow(
    icon: ImageVector,
    label: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable { onCheckedChange(!checked) }
            .padding(vertical = MaaDesignTokens.Spacing.xs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.md),
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            modifier = Modifier.size(MaaDesignTokens.IconSize.sm),
            tint = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Text(
            text = label,
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.weight(1f),
        )
        CompositionLocalProvider(LocalMinimumInteractiveComponentSize provides Dp.Unspecified) {
            MaaCheckbox(
                checked = checked,
                onCheckedChange = onCheckedChange,
                modifier = Modifier.size(CompactCheckboxSize),
            )
        }
    }
}
""",
)
DEBUG_UPGRADE_PATCHES = (
    (
        'app/src/main/java/com/aliothmoon/maafw/session/SessionViewModel.kt',
        r"""    private val welcomeResolver: WelcomeResolver,
) : ViewModel() {
""",
        r"""    private val welcomeResolver: WelcomeResolver,
    /**
     * USB 调试会话；VM 测试替身可以不给（null 即「没有会话」）。
     * 只有存在租约时「调试中，禁锁屏」才允许真正持锁
     */
    private val devSession: DevSessionCoordinator? = null,
    /** 调试档控制器；null 时（旧测试替身）只保留设置持久化 */
    private val debugKeepAwake: DebugKeepAwakeController? = null,
) : ViewModel() {

    /** USB 调试租约；没有注入 DevSessionCoordinator 时恒为 null */
    private val usbLease: StateFlow<DevSessionLease?> =
        devSession?.lease ?: MutableStateFlow<DevSessionLease?>(null)
""",
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/ui/tasks/TasksRunnerBar.kt',
        r"""private fun SettingToggleRow(
    icon: ImageVector,
    label: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .maaClickable { onCheckedChange(!checked) }
            .padding(vertical = MaaDesignTokens.Spacing.xs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.md),
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            modifier = Modifier.size(MaaDesignTokens.IconSize.sm),
            tint = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Text(
            text = label,
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.weight(1f),
        )
        CompositionLocalProvider(LocalMinimumInteractiveComponentSize provides Dp.Unspecified) {
            MaaCheckbox(
                checked = checked,
                onCheckedChange = onCheckedChange,
                modifier = Modifier.size(CompactCheckboxSize),
            )
        }
    }
}
""",
        r"""private fun SettingToggleRow(
    icon: ImageVector,
    label: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    enabled: Boolean = true,
) {
    val contentAlpha = if (enabled) 1f else 0.38f
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .maaClickable(enabled = enabled) { onCheckedChange(!checked) }
            .padding(vertical = MaaDesignTokens.Spacing.xs),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.md),
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            modifier = Modifier.size(MaaDesignTokens.IconSize.sm),
            tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = contentAlpha),
        )
        Text(
            text = label,
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.weight(1f),
            color = MaterialTheme.colorScheme.onSurface.copy(alpha = contentAlpha),
        )
        CompositionLocalProvider(LocalMinimumInteractiveComponentSize provides Dp.Unspecified) {
            MaaCheckbox(
                checked = checked,
                onCheckedChange = onCheckedChange,
                enabled = enabled,
                modifier = Modifier.size(CompactCheckboxSize),
            )
        }
    }
}
""",
    ),
)


def without_old(patches, dropped):
    """Drop replaced baseline entries by their exact (path-independent) old text."""
    removed = set(dropped)
    return tuple(patch for patch in patches if patch[1] not in removed)
