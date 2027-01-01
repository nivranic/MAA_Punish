"""固定 66ba63e MaaFwApp 的精确文本锚点；升级上游时需重新审查与运行真实 Kotlin 测试。

锚点规则：每条补丁只锚上游原文，同一位置只允许一条补丁；多个功能要往同一处插内容时
合并成一条（如 AIDL 的 94/95/96、RemoteServiceImpl 的 devReload/hotReloadResource、
设置链路的 hotReloadEnabled/debugKeepAwake），不让后一条补丁锚在前一条插入的文本上。
"""

from maafwapp_debugkeepawake_patches import PATCHES as DEBUG_KEEP_AWAKE_PATCHES

KOTLIN = "app/src/main/java/com/aliothmoon/maafw/"

# (相对路径, 原文, 替换文)。通用构建保持原语义，独立包由 DI 的 policy 限定渠道。
PATCHES = (
    (
        "build-logic/convention/src/main/kotlin/com/aliothmoon/maafw/gradle/AndroidApplicationConventionPlugin.kt",
        'private const val BASE_APPLICATION_ID = "com.aliothmoon.maafw"',
        'private const val BASE_APPLICATION_ID = "com.overflow65537.maafw"',
    ),
    (
        KOTLIN + "update/UpdateContracts.kt",
        "enum class UpdateChannel {\n    STABLE,\n    BETA,\n}",
        "enum class UpdateChannel {\n    STABLE,\n    BETA,\n    IQOO16,\n}",
    ),
    (
        KOTLIN + "update/UpdateVersion.kt",
        "    UpdateChannel.BETA -> true\n}",
        "    UpdateChannel.BETA -> true\n    UpdateChannel.IQOO16 -> true\n}",
    ),
    (
        KOTLIN + "update/UpdateService.kt",
        "    clients: Collection<UpdateSourceClient>,\n",
        "    clients: Collection<UpdateSourceClient>,\n    private val iqoo16Client: UpdateSourceClient? = null,\n    private val updatePolicy: UpdateChannelPolicy = UpdateChannelPolicy(),\n",
    ),
    (
        KOTLIN + "update/UpdateService.kt",
        '        val source = request.source\n        Timber.tag("UpdateCheck").i(',
        '        val selected = updatePolicy.check(request)\n        val source = selected.source\n        Timber.tag("UpdateCheck").i(',
    ),
    (
        KOTLIN + "update/UpdateService.kt",
        "return clientsBySource.getValue(source).check(request)",
        """return if (selected.channel == UpdateChannel.IQOO16) {
            iqoo16Client?.check(selected)
                ?: UpdateCheckResult.SourceFailed(source, UpdateCheckFailure.MISSING_CONFIGURATION)
        } else {
            clientsBySource.getValue(source).check(selected)
        }""",
    ),
    (
        KOTLIN + "update/UpdateService.kt",
        '''        Timber.tag("UpdateResolve").i("source=%s channel=%s", request.source, request.channel)
        return clientsBySource.getValue(request.source).resolve(request)''',
        '''        val selected = updatePolicy.resolve(request)
        Timber.tag("UpdateResolve").i("source=%s channel=%s", selected.source, selected.channel)
        return if (selected.channel == UpdateChannel.IQOO16) {
            iqoo16Client?.resolve(selected)
                ?: UpdateResolveResult.Failed(selected.source, UpdateCheckFailure.MISSING_CONFIGURATION)
        } else {
            clientsBySource.getValue(selected.source).resolve(selected)
        }''',
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/di/UpdateModule.kt",
        "import com.aliothmoon.maafw.update.GitHubUpdateClient\n",
        "import com.aliothmoon.maafw.update.GitHubUpdateClient\nimport com.aliothmoon.maafw.update.Iqoo16StaticUpdateClient\n",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/di/UpdateModule.kt",
        "    single { GitHubReleasesApi(get()) }\n",
        "    single { GitHubReleasesApi(get()) }\n    single { Iqoo16StaticUpdateClient(get()) }\n",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/di/UpdateModule.kt",
        "                get<GitHubUpdateClient>(),\n            ),\n",
        "                get<GitHubUpdateClient>(),\n            ),\n            iqoo16Client = get<Iqoo16StaticUpdateClient>(),\n            updatePolicy = get(),\n",
    ),
    (
        KOTLIN + "settings/SettingsViewModel.kt",
        "import com.aliothmoon.maafw.update.UpdateSource\n",
        "import com.aliothmoon.maafw.update.UpdateSource\nimport com.aliothmoon.maafw.update.UpdateChannelPolicy\n",
    ),
    (
        KOTLIN + "settings/SettingsViewModel.kt",
        "            updateSource = source,\n            mirrorchyanCdk = cdk,",
        "            updateSource = updatePolicy.effectiveSource(channel, source),\n            mirrorchyanCdk = updatePolicy.cdk(cdk),",
    ),
    (
        KOTLIN + "settings/SettingsViewModel.kt",
        "                appSettings.setUpdateChannel(intent.channel)\n            }",
        '''                beginUpdateSelectionChange()
                try {
                    val channel = updatePolicy.channel(intent.channel)
                    appSettings.setUpdateChannel(channel)
                    appSettings.updateChannel.first { it == channel }
                } finally {
                    updateOperation.update { it.copy(checking = false) }
                }
            }''',
    ),
    (
        KOTLIN + "settings/SettingsViewModel.kt",
        "                appSettings.setUpdateSource(intent.source)\n            }",
        '''                beginUpdateSelectionChange()
                try {
                    val source = updatePolicy.source(intent.source)
                    appSettings.setUpdateSource(source)
                    appSettings.updateSource.first { it == source }
                } finally {
                    updateOperation.update { it.copy(checking = false) }
                }
            }''',
    ),
    (
        KOTLIN + "settings/SettingsViewModel.kt",
        "    private fun updateSettingsLocked(): Boolean = updateOperation.value.downloading",
        '''    private fun updateSettingsLocked(): Boolean =
        updateOperation.value.downloading || updateOperation.value.checking

    private fun beginUpdateSelectionChange() {
        updateOperation.update {
            it.copy(checking = true, checkResult = null, updatePrompt = null, errorMessage = null, errorPrompt = null)
        }
    }''',
    ),
    (
        KOTLIN + "settings/SettingsViewModel.kt",
        "        val source = appSettings.updateSource.value\n        val cdk = appSettings.mirrorchyanCdk.value",
        "        val source = updatePolicy.effectiveSource(appSettings.updateChannel.value, appSettings.updateSource.value)\n        val cdk = updatePolicy.cdk(appSettings.mirrorchyanCdk.value)",
    ),
    (
        KOTLIN + "ui/home/UpdateSection.kt",
        "import androidx.compose.foundation.layout.Arrangement\n",
        "import androidx.compose.foundation.layout.Arrangement\nimport androidx.compose.foundation.layout.FlowRow\n",
    ),
    (
        KOTLIN + "ui/home/UpdateSection.kt",
        "    val settingsEnabled = !update.downloading\n",
        "    val settingsEnabled = !update.downloading && !update.checking\n",
    ),
    (
        KOTLIN + "ui/home/UpdateSection.kt",
        '''                label = source.updateSourceLabel(),
                selected = update.updateSource == source,
                enabled = settingsEnabled,''',
        '''                label = source.updateSourceLabel(),
                selected = update.updateSource == source,
                enabled = settingsEnabled && update.channel != UpdateChannel.IQOO16,''',
    ),
    (
        KOTLIN + "ui/home/UpdateSection.kt",
        '''        UpdateRowLabel(stringResource(R.string.settings_update_channel))
        Spacer(Modifier.weight(1f))
        listOf(
            UpdateChannel.STABLE to stringResource(R.string.settings_update_channel_stable),
            UpdateChannel.BETA to stringResource(R.string.settings_update_channel_beta),
        ).forEach { (channel, label) ->
            MaaChoiceChip(
                label = label,
                selected = update.channel == channel,
                enabled = settingsEnabled,
                role = Role.RadioButton,
                onClick = { onSettingsIntent(SettingsIntent.SetUpdateChannel(channel)) },
            )
        }''',
        '''        UpdateRowLabel(stringResource(R.string.settings_update_channel))
        FlowRow(
            modifier = Modifier.weight(1f),
            horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xs, Alignment.End),
            verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Spacing.xs),
        ) {
            (if (update.iqoo16Only) listOf(
                UpdateChannel.IQOO16 to stringResource(R.string.settings_update_channel_iqoo16),
            ) else listOf(
                UpdateChannel.STABLE to stringResource(R.string.settings_update_channel_stable),
                UpdateChannel.BETA to stringResource(R.string.settings_update_channel_beta),
                UpdateChannel.IQOO16 to stringResource(R.string.settings_update_channel_iqoo16),
            )).forEach { (channel, label) ->
                MaaChoiceChip(
                    label = label,
                    selected = update.channel == channel,
                    enabled = settingsEnabled,
                    role = Role.RadioButton,
                    onClick = { onSettingsIntent(SettingsIntent.SetUpdateChannel(channel)) },
                )
            }
        }''',
    ),
    (
        "app/src/main/res/values/strings.xml",
        '    <string name="settings_update_channel_beta">公测版</string>\n',
        '    <string name="settings_update_channel_beta">公测版</string>\n    <string name="settings_update_channel_iqoo16" translatable="false">iQOO 16 适配版</string>\n',
    ),
    (
        KOTLIN + "project/PiInstaller.kt",
        "            readRoots(rootsFile).forEach { File(target, it).deleteRecursively() }\n            pruneStaleLogs(target)\n",
        "            readRoots(rootsFile).forEach { File(target, it).deleteRecursively() }\n            pruneStaleLogs(target)\n"
        "            // 重解包=新基线生效：旧热更清单描述的覆盖已被新基线吸收/移除，留着会让首页\n"
        "            // 资源版本一直显示过期热更号（ResourceVersion 读 base_pi_version+次数）；\n"
        "            // 热更流程再推时会重写清单。wipe 路径整体删除已天然覆盖。\n"
        '            File(target, "hotfix.manifest.json").delete()\n',
    ),
)

# USB development sessions are opt-in through a foreground App + authorized
# USB CLI. Keep the protocol separate from the privileged service heartbeat.
PATCHES += (
    (
        KOTLIN + "MaaFwApp.kt",
        "import com.aliothmoon.maafw.constant.AppPaths\n",
        "import com.aliothmoon.maafw.constant.AppPaths\nimport com.aliothmoon.maafw.devsession.DevSessionCoordinator\nimport com.aliothmoon.maafw.devsession.DevReloadCoordinator\nimport com.aliothmoon.maafw.devsession.DevReloadMailboxBridge\n",
    ),
    (
        KOTLIN + "MaaFwApp.kt",
        "        koin.get<ScreenSaverOverlayManager>().setup()\n",
        "        koin.get<ScreenSaverOverlayManager>().setup()\n        koin.get<DevSessionCoordinator>().setup()\n",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/di/CoreModule.kt",
        "import com.aliothmoon.maafw.settings.search.SettingSearchNavigator",
        "import com.aliothmoon.maafw.settings.search.SettingSearchNavigator\n"
        "import com.aliothmoon.maafw.device.DebugKeepAwakeController\n"
        "import com.aliothmoon.maafw.devsession.DevSessionCoordinator\n"
        "import com.aliothmoon.maafw.devsession.DevReloadCoordinator\n"
        "import com.aliothmoon.maafw.devsession.DevReloadMailboxBridge",
    ),
    (
        "app/src/main/java/com/aliothmoon/maafw/di/CoreModule.kt",
        "    single { SettingSearchNavigator() }\n"
        "    single",
        "    single { SettingSearchNavigator() }\n"
        "    single { DevSessionCoordinator(get(named<AppCoroutineScope>())) }\n"
        "    // 屏保与快捷面板共用同一份来源计数；调试档每个进程只推一次\n"
        "    single { DebugKeepAwakeController(androidContext(), get(), get(named<AppCoroutineScope>())) }\n"
        "    single { DevReloadCoordinator(androidContext(), get(named<AppCoroutineScope>()), get(), get(), get(), get(), get(), get(), get()) }\n"
        "    single { DevReloadMailboxBridge(get(), get(), get(named<AppCoroutineScope>())) }\n"
        "    single",
    ),
)

# Standalone policy is injected only for the distinct iQOO package.
PATCHES += (
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '''    private val clockMillis: () -> Long = { System.nanoTime() / 1_000_000 },
''',
        '''    private val clockMillis: () -> Long = { System.nanoTime() / 1_000_000 },
    private val updatePolicy: UpdateChannelPolicy = UpdateChannelPolicy(),
''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '    private val updateOperation = MutableStateFlow(UpdatePanelState())',
        '''    private val initialUpdatePanel = UpdatePanelState(
        iqoo16Only = updatePolicy.iqoo16Only,
        channel = updatePolicy.channel(com.aliothmoon.maafw.update.UpdateChannel.STABLE),
        updateSource = updatePolicy.source(UpdateSource.MIRRORCHYAN),
    )
    private val updateOperation = MutableStateFlow(initialUpdatePanel)''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '''            channel = channel,
''',
        '''            channel = updatePolicy.channel(channel),
''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '        initialValue = SettingsUiState(),',
        '        initialValue = SettingsUiState(update = initialUpdatePanel),',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '                appSettings.setMirrorchyanCdk(intent.cdk)',
        '                appSettings.setMirrorchyanCdk(updatePolicy.cdk(intent.cdk))',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '''UpdateCheckRequest(
                            source = appSettings.updateSource.value,
                            currentVersion = currentVersion,
                            channel = appSettings.updateChannel.value,
                            abi = abi,
                            mirrorchyanRid = mirrorchyanRid(metadata),
                            githubRepository = metadata?.githubRepository,
                        )''',
        '''updatePolicy.check(UpdateCheckRequest(
                            source = appSettings.updateSource.value,
                            currentVersion = currentVersion,
                            channel = appSettings.updateChannel.value,
                            abi = abi,
                            mirrorchyanRid = mirrorchyanRid(metadata),
                            githubRepository = metadata?.githubRepository,
                        ))''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '''UpdateCheckRequest(
                source = appSettings.updateSource.value,
                currentVersion = currentVersion,
                channel = appSettings.updateChannel.value,
                abi = abi,
                mirrorchyanRid = mirrorchyanRid(metadata),
                githubRepository = metadata.githubRepository,
            )''',
        '''updatePolicy.check(UpdateCheckRequest(
                source = appSettings.updateSource.value,
                currentVersion = currentVersion,
                channel = appSettings.updateChannel.value,
                abi = abi,
                mirrorchyanRid = mirrorchyanRid(metadata),
                githubRepository = metadata.githubRepository,
            ))''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '''UpdateCheckRequest(
                source = appSettings.updateSource.value,
                currentVersion = currentVersion,
                channel = appSettings.updateChannel.value,
                abi = abi,
                mirrorchyanRid = mirrorchyanRid(metadata),
                githubRepository = metadata?.githubRepository,
            )''',
        '''updatePolicy.check(UpdateCheckRequest(
                source = appSettings.updateSource.value,
                currentVersion = currentVersion,
                channel = appSettings.updateChannel.value,
                abi = abi,
                mirrorchyanRid = mirrorchyanRid(metadata),
                githubRepository = metadata?.githubRepository,
            ))''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '''UpdateResolveRequest(
                    source = source,
                    channel = appSettings.updateChannel.value,
                    abi = abi,
                    currentVersion = currentVersion,
                    mirrorchyanRid = mirrorchyanRid(metadata),
                    mirrorchyanCdk = cdk.takeIf(String::isNotBlank),
                    githubRepository = metadata?.githubRepository,
                )''',
        '''updatePolicy.resolve(UpdateResolveRequest(
                    source = source,
                    channel = appSettings.updateChannel.value,
                    abi = abi,
                    currentVersion = currentVersion,
                    mirrorchyanRid = mirrorchyanRid(metadata),
                    mirrorchyanCdk = cdk.takeIf(String::isNotBlank),
                    githubRepository = metadata?.githubRepository,
                ))''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsContracts.kt',
        '''    val errorMessage: UiText? = null,
) {''',
        '''    val errorMessage: UiText? = null,
    val iqoo16Only: Boolean = false,
) {''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        '''import com.aliothmoon.maafw.update.UpdateChannel
''',
        '''import com.aliothmoon.maafw.update.UpdateChannel
import com.aliothmoon.maafw.update.UpdateChannelPolicy
''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        '''import kotlinx.coroutines.flow.first
''',
        '''import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        'class AppSettingsManager(private val context: Context) : AppSettingsGateway {',
        '''class AppSettingsManager(
    private val context: Context,
    private val updatePolicy: UpdateChannelPolicy = UpdateChannelPolicy(),
) : AppSettingsGateway {''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        '''    val settings: Flow<AppSettings> = with(AppSettingsSchema) { context.dataStore.flow }

    private val defaults = AppSettings()''',
        '''    val settings: Flow<AppSettings> = with(AppSettingsSchema) { context.dataStore.flow }
        .map { it.forUpdatePolicy(updatePolicy) }

    private val defaults = AppSettings().forUpdatePolicy(updatePolicy)''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        'it[updateChannel] = channel.name',
        'it[updateChannel] = updatePolicy.channel(channel).name',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        'it[updateSource] = source.name',
        'it[updateSource] = updatePolicy.source(source).name',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        'it[mirrorchyanCdk] = cdk.trim()',
        'it[mirrorchyanCdk] = updatePolicy.cdk(cdk.trim())',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        '            PORTABLE_SETTINGS.forEach { (key, _) -> values[key.name]?.let { prefs[key] = it } }',
        '''            PORTABLE_SETTINGS.forEach { (key, _) -> values[key.name]?.let { prefs[key] = it } }
            if (updatePolicy.iqoo16Only) {
                prefs[AppSettingsSchema.updateChannel] = UpdateChannel.IQOO16.name
                prefs[AppSettingsSchema.updateSource] = UpdateSource.GITHUB.name
                prefs[AppSettingsSchema.mirrorchyanCdk] = ""
            }''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/di/CoreModule.kt',
        '''import com.aliothmoon.maafw.settings.AppSettingsManager
''',
        '''import com.aliothmoon.maafw.settings.AppSettingsManager
import com.aliothmoon.maafw.update.IQOO16_APPLICATION_ID
import com.aliothmoon.maafw.update.UpdateChannelPolicy
''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/di/CoreModule.kt',
        '    single { AppSettingsManager(androidContext()) }',
        '''    single { UpdateChannelPolicy(BuildConfig.APPLICATION_ID == IQOO16_APPLICATION_ID) }
    single { AppSettingsManager(androidContext(), get()) }''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/di/ViewModelModule.kt',
        '''            apkInstaller = get(),
''',
        '''            apkInstaller = get(),
            updatePolicy = get(),
''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/ui/home/UpdateSection.kt',
        '        UpdateSource.entries.forEach { source ->',
        '        (if (update.iqoo16Only) listOf(UpdateSource.GITHUB) else UpdateSource.entries).forEach { source ->',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/ui/home/UpdateSection.kt',
        '''        IconButton(
            onClick = { mirrorInfoVisible = true },
            modifier = Modifier.size(MaaDesignTokens.IconContainer.sm),
        ) {
            Icon(
                imageVector = Icons.Outlined.Info,
                contentDescription = stringResource(R.string.settings_update_mirror_about),
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.size(MaaDesignTokens.IconSize.sm),
            )
        }
''',
        '''        if (!update.iqoo16Only) {
            IconButton(
                onClick = { mirrorInfoVisible = true },
                modifier = Modifier.size(MaaDesignTokens.IconContainer.sm),
            ) {
                Icon(
                    imageVector = Icons.Outlined.Info,
                    contentDescription = stringResource(R.string.settings_update_mirror_about),
                    tint = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.size(MaaDesignTokens.IconSize.sm),
                )
            }
        }
''',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/ui/home/UpdateSection.kt',
        '    if (mirrorInfoVisible) {',
        '    if (mirrorInfoVisible && !update.iqoo16Only) {',
    ),
)

from maafwapp_screensaver_patches import PATCHES as SCREENSAVER_PATCHES

PATCHES += SCREENSAVER_PATCHES

from maafwapp_reload_patches import RELOAD_PATCHES

PATCHES += RELOAD_PATCHES

from maafwapp_recovery_patches import RECOVERY_PATCHES

PATCHES += RECOVERY_PATCHES

from maafwapp_purchase_patches import PURCHASE_PATCHES

PATCHES += PURCHASE_PATCHES

from maafwapp_evidence_patches import EVIDENCE_PATCHES

PATCHES += EVIDENCE_PATCHES

from maafwapp_hotreload_patches import HOTRELOAD_PATCHES

PATCHES += HOTRELOAD_PATCHES

PATCHES += (
    (
        KOTLIN + "MaaFwApp.kt",
        "    fun postCreate(koin: Koin) {\n",
        "    fun postCreate(koin: Koin) {\n        koin.get<DevReloadCoordinator>().setup()\n        koin.get<DevReloadMailboxBridge>().setup()\n",
    ),
)

# 首页概览：版本行区分为 App 版本与资源版本（资源版本读 pi/hotfix.manifest.json，
# 由本仓热更新流程写入；实现见 overlays 的 ResourceVersion.kt）。
PATCHES += (
    (
        "app/src/main/res/values/strings.xml",
        '<string name="settings_version">版本</string>',
        '<string name="settings_version">App版本</string>\n    <string name="settings_version_resource">资源版本</string>',
    ),
    (
        "app/src/main/res/values-en/strings.xml",
        '<string name="settings_version">Version</string>',
        '<string name="settings_version">App version</string>\n    <string name="settings_version_resource">Resource version</string>',
    ),
    (
        KOTLIN + "ui/home/HomeScreen.kt",
        "        MaaInfoRow(stringResource(R.string.settings_version), BuildConfig.VERSION_NAME)",
        "        MaaInfoRow(stringResource(R.string.settings_version), BuildConfig.VERSION_NAME)\n"
        "        MaaInfoRow(stringResource(R.string.settings_version_resource), resourceVersionLabel(context))",
    ),
)

# 全屏预览退出时把屏幕转回竖屏：上游只还原 requestedOrientation（通常是 UNSPECIFIED），
# 那只是解除应用锁定方向，手机平放且自动旋转开着时系统保持最后一次方向，退出后界面一直横着。
PATCHES += (
    (
        KOTLIN + "ui/tasks/TasksPreviewSection.kt",
        '''    // 虚拟屏是横的，竖着看只有中间一条；退出时还原用户原本的方向设置
    DisposableEffect(activity) {
        val original = activity?.requestedOrientation
        if (activity?.resources?.configuration?.orientation != Configuration.ORIENTATION_LANDSCAPE) {
            activity?.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        }
        onDispose { if (original != null) activity.requestedOrientation = original }
    }
''',
        '''    // 虚拟屏是横的，竖着看只有中间一条；退出时先把屏幕转回竖屏，再还原方向设置
    DisposableEffect(activity) {
        val original = activity?.requestedOrientation
        val enteredLandscape =
            activity?.resources?.configuration?.orientation == Configuration.ORIENTATION_LANDSCAPE
        if (PreviewOrientationRestore.forceLandscapeOnEnter(enteredLandscape)) {
            activity?.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        }
        onDispose {
            val target = activity
            if (target != null) {
                val restore = PreviewOrientationRestore.exitSequence(
                    enteredLandscape = enteredLandscape,
                    original = original ?: ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED,
                )
                target.requestedOrientation = restore.first
                val delayed = restore.second
                // 只还原成 UNSPECIFIED 不会把屏幕转回来，所以先强制竖屏，延迟后才交还方向控制
                if (delayed != null && delayed != restore.first) {
                    target.window?.decorView?.postDelayed({
                        target.requestedOrientation = delayed
                    }, PreviewOrientationRestore.RESTORE_DELAY_MS)
                }
            }
        }
    }
''',
    ),
)


# 预览面换面竞态：项目重载（previewResolution 先空后回）会连着建两块 SurfaceView，
# 先建那块晚一拍才销毁；它的 surfaceDestroyed 不能把后建那块刚接上的预览面解绑，
# 否则预览从此一直是黑的，只能靠再进一次全屏预览换面才恢复。
# 销毁回调带上被销毁的那块 Surface，只有当前上报过的那块才解绑。
PATCHES += (
    (
        KOTLIN + "ui/components/MaaPreviewSurface.kt",
        """    onSurfaceCreated: () -> Unit,
    onSurfaceAvailable: (Surface) -> Unit,
    onSurfaceDestroyed: () -> Unit,
""",
        """    onSurfaceCreated: () -> Unit,
    onSurfaceAvailable: (Surface) -> Unit,
    /** 传入刚销毁的那块 Surface：换面时旧面的销毁回调可能晚于新面的上报，得认得出是谁 */
    onSurfaceDestroyed: (Surface) -> Unit,
""",
    ),
    (
        KOTLIN + "ui/components/MaaPreviewSurface.kt",
        """                                override fun surfaceDestroyed(holder: SurfaceHolder) {
                                    currentDestroyed()
                                }
""",
        """                                override fun surfaceDestroyed(holder: SurfaceHolder) {
                                    currentDestroyed(holder.surface)
                                }
""",
    ),
    (
        KOTLIN + "ui/tasks/TasksPreviewSection.kt",
        """                onSurfaceDestroyed = {
                    lastSentSurface = null
                    currentDestroyed()
                },
""",
        """                onSurfaceDestroyed = { surface ->
                    // 项目重载会连着建两块 SurfaceView，先建那块晚一拍才销毁：它的销毁回调
                    // 不能把后建那块刚接上的预览面解绑，否则预览从此一直是黑的
                    if (lastSentSurface === surface) {
                        lastSentSurface = null
                        currentDestroyed()
                    }
                },
""",
    ),
)


# GitHub 发布包下载改走 https://gh-proxy.com/（设置页开关；2026-12-01 真机实测 206/0.93s）
_PATCH_GH_PROXY = (
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettings.kt',
        '    @PrefKey(default = "MIRRORCHYAN")\n    val updateSource: String = "MIRRORCHYAN",\n',
        '    @PrefKey(default = "MIRRORCHYAN")\n    val updateSource: String = "MIRRORCHYAN",\n\n    /** GitHub 发布产物下载是否走 `https://gh-proxy.com/` 加速；只影响 github.com 的下载地址，版本清单仍直连 */\n    @PrefKey(default = "false")\n    val updateGhProxy: String = "false",\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsGateway.kt',
        '    val updateSource: StateFlow<UpdateSource>\n    suspend fun setUpdateSource(source: UpdateSource)\n',
        '    val updateSource: StateFlow<UpdateSource>\n    suspend fun setUpdateSource(source: UpdateSource)\n\n    /** GitHub 发布产物下载改走 `https://gh-proxy.com/`；只改下载地址，不改版本清单 */\n    val updateGhProxy: StateFlow<Boolean>\n    suspend fun setUpdateGhProxy(enabled: Boolean)\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        '    private val _updateSource = MutableStateFlow(parseUpdateSource(defaults.updateSource))\n    override val updateSource: StateFlow<UpdateSource> = _updateSource.asStateFlow()\n',
        '    private val _updateSource = MutableStateFlow(parseUpdateSource(defaults.updateSource))\n    override val updateSource: StateFlow<UpdateSource> = _updateSource.asStateFlow()\n\n    private val _updateGhProxy = MutableStateFlow(defaults.updateGhProxy.toBoolean())\n    override val updateGhProxy: StateFlow<Boolean> = _updateGhProxy.asStateFlow()\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        '                _updateSource.value = parseUpdateSource(s.updateSource)\n',
        '                _updateSource.value = parseUpdateSource(s.updateSource)\n                _updateGhProxy.value = s.updateGhProxy.toBoolean()\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        '                    updateSource to AppSettings::updateSource,\n',
        '                    updateSource to AppSettings::updateSource,\n                    updateGhProxy to AppSettings::updateGhProxy,\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/AppSettingsManager.kt',
        '    override suspend fun setAutoDownloadUpdate(enabled: Boolean): Unit = with(AppSettingsSchema) {\n        context.dataStore.edit { it[autoDownloadUpdate] = enabled.toString() }\n    }\n',
        '    override suspend fun setAutoDownloadUpdate(enabled: Boolean): Unit = with(AppSettingsSchema) {\n        context.dataStore.edit { it[autoDownloadUpdate] = enabled.toString() }\n    }\n\n    override suspend fun setUpdateGhProxy(enabled: Boolean): Unit = with(AppSettingsSchema) {\n        context.dataStore.edit { it[updateGhProxy] = enabled.toString() }\n    }\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsContracts.kt',
        '    val updateSource: UpdateSource = UpdateSource.MIRRORCHYAN,\n',
        '    val updateSource: UpdateSource = UpdateSource.MIRRORCHYAN,\n    /** GitHub 发布产物下载是否走 gh-proxy 加速 */\n    val ghProxyEnabled: Boolean = false,\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsContracts.kt',
        '    data class SetAutoDownloadUpdate(val enabled: Boolean) : SettingsIntent\n',
        '    data class SetAutoDownloadUpdate(val enabled: Boolean) : SettingsIntent\n\n    /** GitHub 下载改走 `https://gh-proxy.com/` */\n    data class SetGhProxyEnabled(val enabled: Boolean) : SettingsIntent\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '    }.combine(appSettings.autoDownloadUpdate) { base, autoDownload ->\n        base.copy(autoDownloadUpdate = autoDownload)\n    }\n',
        '    }.combine(appSettings.autoDownloadUpdate) { base, autoDownload ->\n        base.copy(autoDownloadUpdate = autoDownload)\n    }.combine(appSettings.updateGhProxy) { base, ghProxy ->\n        base.copy(ghProxyEnabled = ghProxy)\n    }\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/SettingsViewModel.kt',
        '            is SettingsIntent.SetAutoDownloadUpdate -> viewModelScope.launch {\n                if (updateSettingsLocked()) return@launch\n                appSettings.setAutoDownloadUpdate(intent.enabled)\n            }\n',
        '            is SettingsIntent.SetAutoDownloadUpdate -> viewModelScope.launch {\n                if (updateSettingsLocked()) return@launch\n                appSettings.setAutoDownloadUpdate(intent.enabled)\n            }\n\n            is SettingsIntent.SetGhProxyEnabled -> viewModelScope.launch {\n                if (updateSettingsLocked()) return@launch\n                appSettings.setUpdateGhProxy(intent.enabled)\n            }\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/ui/settings/SettingsScreen.kt',
        '/** 只剩启动自检与自动下载两个开关；源/渠道/CDK 与检查、下载入口在首页的更新卡 */\n',
        '/** 三个开关：启动自检、自动下载、GitHub 下载走 gh-proxy；源/渠道/CDK 与检查、下载入口在首页的更新卡 */\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/ui/settings/SettingsScreen.kt',
        '        Text(\n            text = stringResource(R.string.settings_update_auto_download_desc),\n            style = MaterialTheme.typography.bodySmall,\n            color = MaterialTheme.colorScheme.onSurfaceVariant,\n        )\n    }\n}\n',
        '        Text(\n            text = stringResource(R.string.settings_update_auto_download_desc),\n            style = MaterialTheme.typography.bodySmall,\n            color = MaterialTheme.colorScheme.onSurfaceVariant,\n        )\n        SettingSearchTarget(SettingAnchors.UPDATE_GH_PROXY) {\n            MaaSwitchRow(\n                label = stringResource(R.string.settings_update_gh_proxy),\n                checked = update.ghProxyEnabled,\n                enabled = settingsEnabled,\n                onCheckedChange = { onSettingsIntent(SettingsIntent.SetGhProxyEnabled(it)) },\n            )\n        }\n        Text(\n            text = stringResource(R.string.settings_update_gh_proxy_desc),\n            style = MaterialTheme.typography.bodySmall,\n            color = MaterialTheme.colorScheme.onSurfaceVariant,\n        )\n    }\n}\n',
    ),
    (
        'app/src/test/java/com/aliothmoon/maafw/settings/FakeAppSettingsGateway.kt',
        '    override suspend fun setUpdateSource(source: UpdateSource) {\n        updateSource.value = source\n    }\n',
        '    override suspend fun setUpdateSource(source: UpdateSource) {\n        updateSource.value = source\n    }\n\n    override val updateGhProxy = MutableStateFlow(false)\n\n    override suspend fun setUpdateGhProxy(enabled: Boolean) {\n        updateGhProxy.value = enabled\n    }\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/settings/search/SettingSearch.kt',
        '    const val AUTO_DOWNLOAD_UPDATE = "update.auto_download"\n',
        '    const val AUTO_DOWNLOAD_UPDATE = "update.auto_download"\n    const val UPDATE_GH_PROXY = "update.gh_proxy"\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/di/UpdateModule.kt',
        'import com.aliothmoon.maafw.update.GitHubReleasesApi\n',
        'import com.aliothmoon.maafw.settings.AppSettingsManager\nimport com.aliothmoon.maafw.update.GitHubReleasesApi\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/di/UpdateModule.kt',
        '    single { OkHttpUpdateDownloader(get()) }\n',
        '    single { OkHttpUpdateDownloader(get()) { get<AppSettingsManager>().updateGhProxy.value } }\n',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/update/OkHttpUpdateDownloader.kt',
        'class OkHttpUpdateDownloader(\n    private val helper: HttpClientHelper,\n) {',
        'class OkHttpUpdateDownloader(\n    private val helper: HttpClientHelper,\n    /** 设置页「GitHub 下载走 gh-proxy」开关的实时值；每次下载现读，改设置不必重建单例 */\n    private val ghProxyEnabled: () -> Boolean = { false },\n) {',
    ),
    (
        'app/src/main/java/com/aliothmoon/maafw/update/OkHttpUpdateDownloader.kt',
        '        val url = try {\n            update.downloadUrl.toHttpUrl()\n        } catch (_: IllegalArgumentException) {',
        '        val downloadUrl = if (ghProxyEnabled()) ghProxyUrl(update.downloadUrl) else update.downloadUrl\n        val url = try {\n            downloadUrl.toHttpUrl()\n        } catch (_: IllegalArgumentException) {',
    ),
    (
        'app/src/main/res/values/strings.xml',
        '    <string name="settings_update_auto_download">',
        '    <string name="settings_update_gh_proxy">GitHub 下载走 gh-proxy</string>\n    <string name="settings_update_gh_proxy_desc">开启后 GitHub 发布包改从 https://gh-proxy.com/ 下载；版本清单仍直连</string>\n    <string name="settings_update_auto_download">',
    ),
    (
        'app/src/main/res/values-en/strings.xml',
        '    <string name="settings_update_auto_download">',
        '    <string name="settings_update_gh_proxy">Download GitHub releases via gh-proxy</string>\n    <string name="settings_update_gh_proxy_desc">When on, release packages download through https://gh-proxy.com/; the version manifest still uses the direct endpoint</string>\n    <string name="settings_update_auto_download">',
    ),
)
PATCHES = PATCHES + _PATCH_GH_PROXY
PATCHES += DEBUG_KEEP_AWAKE_PATCHES

# 独立包在 PI profile 里钉了 update.mirrorchyanRid，构建期会写进 BuildConfig；
# 上游测试原先假设该字段为空、只验证项目元数据。按构建实际优先级断言，通用构建仍走元数据。
PATCHES += (
    (
        "app/src/test/java/com/aliothmoon/maafw/settings/SettingsViewModelTest.kt",
        "import com.aliothmoon.maafw.R\n",
        "import com.aliothmoon.maafw.BuildConfig\nimport com.aliothmoon.maafw.R\n",
    ),
    (
        "app/src/test/java/com/aliothmoon/maafw/settings/SettingsViewModelTest.kt",
        '        assertEquals("mirror-rid", verified.single().mirrorchyanRid)\n',
        '''        assertEquals(
            BuildConfig.MAFW_MIRRORCHYAN_RID.ifBlank { "mirror-rid" },
            verified.single().mirrorchyanRid,
        )
''',
    ),
)

from maafwapp_upgrade_patches import MAIN_DROPPED_OLD, MAIN_UPGRADE_PATCHES, without_old

PATCHES = without_old(PATCHES, MAIN_DROPPED_OLD) + MAIN_UPGRADE_PATCHES
