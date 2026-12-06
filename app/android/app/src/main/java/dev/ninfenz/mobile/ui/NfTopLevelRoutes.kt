package dev.ninfenz.mobile.ui

import androidx.compose.runtime.Composable
import dev.ninfenz.mobile.ui.screens.CreateScreen
import dev.ninfenz.mobile.ui.screens.DeliverScreen
import dev.ninfenz.mobile.ui.screens.LibraryHomeScreen
import dev.ninfenz.mobile.ui.screens.MeScreen
import dev.ninfenz.mobile.ui.screens.WorkflowHubScreen
import dev.ninfenz.mobile.ui.shell.Detail
import dev.ninfenz.mobile.ui.shell.TopDestination

/** 顶层面（库/工作台/创作/交付/我的）路由，原 NfMobileApp.topLevelContent 内联 when。 */
@Composable
internal fun NfTopLevelContent(host: NfShellHost) {
    // 模式隐藏了当前目的地（例如进程死亡恢复出 FLOW 但已是 QUICK）时回落库页，
    // 避免渲染一个导航上已不可达的界面。
    when (dev.ninfenz.mobile.ui.shell.ModePolicy.fallback(host.appMode, host.shell.destination)) {
        TopDestination.QUICK -> NfQuickDetail(host, topLevel = true)
        TopDestination.LIBRARY -> NfLibraryDestination(host)
        TopDestination.FLOW -> NfFlowDestination(host)
        TopDestination.CREATE -> NfCreateDestination(host)
        TopDestination.DELIVER -> NfDeliverDestination(host)
        TopDestination.ME -> NfMeDestination(host)
    }
}

@Composable
private fun NfLibraryDestination(host: NfShellHost) {
    LibraryHomeScreen(
        packs = host.packs.packs,
        projects = host.projects,
        errors = host.packs.errors + host.projectErrors,
        seedState = host.seedState,
        seeding = host.seeding,
        seedNotice = host.seedNotice,
        onSeedNoticeShown = { host.seedNotice = null },
        onSeed = host::runSeed,
        onImport = {
            host.quickPasteImport = false
            host.open(Detail.Import)
        },
        onQuickPaste = {
            host.quickPasteImport = true
            host.open(Detail.Import)
        },
        onQuickDraft = { host.open(Detail.Quick) },
        onOpenRecent = { id ->
            host.projects.firstOrNull { it.project.id == id }?.let { host.open(Detail.Project(id)) }
                ?: host.open(Detail.Quick)
        },
        onTemplates = { host.open(Detail.Templates) },
        onIntent = { host.runIntent(it) },
        onDailyText = { text ->
            ImportSeed.put(text)
            host.quickPasteImport = false
            host.open(Detail.Import)
        },
        onNewProject = { host.open(Detail.NewProject) },
        onOpenPack = { host.open(Detail.Pack(it.id, it.version)) },
        onOpenProject = { host.open(Detail.Project(it.project.id)) },
        onOpenFlow = { host.open(Detail.Flow(it.project.id)) },
        onSearch = { host.open(Detail.Search) },
        onPackCenter = { host.open(Detail.PackCenter) },
        onSettings = { host.open(Detail.Settings) },
        onCommands = { host.showCommands = true },
        archived = host.archivedProjects,
        onRestoreArchive = { file -> host.restoreArchive(file) },
        refreshing = host.refreshing,
        onRefresh = { host.refresh() }
    )
}

@Composable
private fun NfFlowDestination(host: NfShellHost) {
    WorkflowHubScreen(
        projects = host.projects,
        onOpenProject = { host.open(Detail.Project(it.project.id)) },
        onAuthor = { host.open(Detail.Author(it.project.id)) },
        onDelivery = { host.open(Detail.Delivery(it.project.id)) },
        onNewProject = { host.open(Detail.NewProject) },
        onImport = {
            host.quickPasteImport = false
            host.open(Detail.Import)
        }
    )
}

@Composable
private fun NfCreateDestination(host: NfShellHost) {
    CreateScreen(
        projects = host.projects,
        packs = host.packs.packs,
        onImport = { host.open(Detail.Import) },
        onCreateProject = { host.open(Detail.NewProject) },
        onOpenProject = { host.open(Detail.Project(it.project.id)) },
        onGoLibrary = { host.select(TopDestination.LIBRARY) },
        onLoadSample = host::runSeed
    )
}

@Composable
private fun NfDeliverDestination(host: NfShellHost) {
    DeliverScreen(
        projects = host.projects,
        onOpenProject = { host.open(Detail.Project(it.project.id)) },
        onOpenDelivery = { host.open(Detail.Delivery(it.project.id)) },
        onGoCreate = { host.select(TopDestination.CREATE) },
        onPackUpdate = { host.open(Detail.PackCenter) },
        onCcos = { host.open(Detail.Ccos) }
    )
}

@Composable
private fun NfMeDestination(host: NfShellHost) {
    MeScreen(
        themeMode = host.themeMode,
        onThemeMode = host.onThemeMode,
        languageMode = host.languageMode,
        onLanguageMode = host.onLanguageMode,
        dynamicColor = host.dynamicColor,
        onDynamicColor = host.onDynamicColor,
        storageText = host.storageText,
        nativeReady = host.nativeReady,
        abi = host.abi,
        onSettings = { host.open(Detail.Settings) },
        onAbout = { host.showAbout = true },
        onPro = { host.open(Detail.Pro) },
        onExportCenter = { host.open(Detail.ExportCenter) },
        onLibrary = { host.open(Detail.UnifiedLibrary) },
        onPortable = { host.open(Detail.Portable) }
    )
}
