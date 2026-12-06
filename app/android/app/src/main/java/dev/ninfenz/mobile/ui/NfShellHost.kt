package dev.ninfenz.mobile.ui

import android.content.Context
import android.net.Uri
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import dev.ninfenz.mobile.MainActivity
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.data.AppPrefs
import dev.ninfenz.mobile.data.CommandHistoryStore
import dev.ninfenz.mobile.data.CreateProjectResult
import dev.ninfenz.mobile.data.ProjectDraftProjector
import dev.ninfenz.mobile.data.DraftStore
import dev.ninfenz.mobile.data.IntentRouter
import dev.ninfenz.mobile.data.LanguageMode
import dev.ninfenz.mobile.data.LibraryStore
import dev.ninfenz.mobile.data.PackEntry
import dev.ninfenz.mobile.data.PackSnapshot
import dev.ninfenz.mobile.data.PackSpecCatalog
import dev.ninfenz.mobile.data.PackStore
import dev.ninfenz.mobile.data.ProjectArchiver
import dev.ninfenz.mobile.data.ProjectCreator
import dev.ninfenz.mobile.data.ProjectPaths
import dev.ninfenz.mobile.data.LinkedDraftResolver
import dev.ninfenz.mobile.data.ProjectEntry
import dev.ninfenz.mobile.data.ProjectPackageImporter
import dev.ninfenz.mobile.data.RecentProjectShortcuts
import dev.ninfenz.mobile.data.RecentProjectStore
import dev.ninfenz.mobile.data.SampleSeeder
import dev.ninfenz.mobile.data.SeedResult
import dev.ninfenz.mobile.data.ThemeMode
import dev.ninfenz.mobile.data.UriIo
import dev.ninfenz.mobile.model.ProjectSort
import dev.ninfenz.mobile.model.ProjectSorter
import dev.ninfenz.mobile.share.SharePayload
import dev.ninfenz.mobile.ui.shell.Detail
import dev.ninfenz.mobile.ui.shell.ShellState
import dev.ninfenz.mobile.ui.shell.TopDestination
import dev.ninfenz.mobile.util.orNullLogged
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 应用外壳运行时宿主：集中持有 NfMobileApp 的界面状态、导航与后台动作，
 * 让壳层/路由 Composable 只保留结构；行为与拆分前一致。
 */
internal class NfShellHost(
    val context: Context,
    val scope: CoroutineScope,
    val prefs: AppPrefs
) {
    val library = LibraryStore(context.filesDir)
    val packStore = PackStore(context.filesDir)
    val seeder = SampleSeeder(context, context.filesDir, prefs)
    val projectCreator = ProjectCreator(context.filesDir)
    val commandHistory = CommandHistoryStore(context.filesDir)

    private var shellState: MutableState<ShellState> = mutableStateOf(ShellState())
    private var showCommandsState: MutableState<Boolean> = mutableStateOf(false)
    private var recentCommandsState: MutableState<List<String>> = mutableStateOf(commandHistory.load())

    var shell: ShellState
        get() = shellState.value
        set(value) {
            shellState.value = value
        }

    var showCommands: Boolean
        get() = showCommandsState.value
        set(value) {
            showCommandsState.value = value
        }

    var recentCommands: List<String>
        get() = recentCommandsState.value
        set(value) {
            recentCommandsState.value = value
        }

    var packs by mutableStateOf(PackSnapshot(emptyList(), emptyList()))
    var projects by mutableStateOf<List<ProjectEntry>>(emptyList())
    var archivedProjects by mutableStateOf<List<File>>(emptyList())
    var projectErrors by mutableStateOf<List<String>>(emptyList())
    var seedState by mutableStateOf<SeedResult?>(null)
    var seeding by mutableStateOf(false)

    /** 库面 Snackbar 事件：每次 seed 结束写一条；库页展示后回写 null，Onboarding 仍只读 seedState。 */
    var seedNotice by mutableStateOf<SeedNotice?>(null)
    private var seedSequence = 0
    var refreshing by mutableStateOf(false)
    var sharedPrefill by mutableStateOf<SharePayload?>(null)
    var quickPasteImport by mutableStateOf(false)
    var onboardingDone by mutableStateOf(prefs.onboardingDone)
    var showAbout by mutableStateOf(false)
    var missingPackWarning by mutableStateOf<Pair<String, String>?>(null)
    var storageText by mutableStateOf(context.getString(dev.ninfenz.mobile.R.string.storage_calculating))
    var nativeReady by mutableStateOf(false)
    var creatingProject by mutableStateOf(false)
    var createError by mutableStateOf<String?>(null)
    var demoTried by mutableStateOf(false)
    var abi by mutableStateOf<String?>(null)

    var appMode by mutableStateOf(prefs.appMode)

    /**
     * §7.1 界面模式：切换只改呈现密度/默认动作，不改数据与路由目标；
     * 当前目的地被新模式隐藏时按 ModePolicy 回落，不丢当前明细与选择。
     */
    fun setMode(next: dev.ninfenz.mobile.data.AppMode) {
        appMode = next
        prefs.appMode = next
        // 详情（编辑器/项目/交付）不因模式切换被清掉；只处理被隐藏的顶层目的地。
        if (shell.detail != null) return
        val fallback = dev.ninfenz.mobile.ui.shell.ModePolicy.fallback(next, shell.destination)
        if (fallback != shell.destination) select(fallback)
    }
    var themeMode: ThemeMode = ThemeMode.SYSTEM
    var onThemeMode: (ThemeMode) -> Unit = {}
    var languageMode: LanguageMode = LanguageMode.SYSTEM
    var onLanguageMode: (LanguageMode) -> Unit = {}
    var dynamicColor: Boolean = false
    var onDynamicColor: (Boolean) -> Unit = {}
    var launchProjectImport: () -> Unit = {}

    fun bind(shell: MutableState<ShellState>, showCommands: MutableState<Boolean>) {
        shellState = shell
        showCommandsState = showCommands
    }

    fun refresh() {
        if (refreshing) return
        refreshing = true
        scope.launch {
            // 冷启动时 Pack 索引/项目库可能还没就绪：失败重试一次，仍失败就把原因暴露到
            // projectErrors，而不是静默留空。（「首屏 0 个项目」的根因是库页状态不可观察，
            // 已在 LibraryHomeState 用 Compose State 修复，不靠这里重试掩盖。）
            try {
                loadSnapshot()
            } catch (t: Throwable) {
                kotlinx.coroutines.delay(500)
                runCatching { loadSnapshot() }.onFailure { again ->
                    projectErrors = listOf(
                        again.message ?: again.javaClass.simpleName
                    )
                }
            } finally {
                refreshing = false
            }
        }
    }

    private suspend fun loadSnapshot() {
        val packSnapshot = withContext(Dispatchers.IO) { packStore.scan() }
        val projectSnapshot = withContext(Dispatchers.IO) { library.loadProjects() }
        val size = withContext(Dispatchers.IO) { dirSize(context.filesDir) }
        val diag = runCatching { withContext(Dispatchers.IO) { Core.diagnostics() } }.orNullLogged("NfMobileApp")
        packs = packSnapshot
        projects = projectSnapshot.projects
        RecentProjectShortcuts.publish(context, ProjectSorter.sort(projectSnapshot.projects, ProjectSort.RECENT), MainActivity::class.java)
        archivedProjects = withContext(Dispatchers.IO) { ProjectArchiver.list(context.filesDir) }
        projectErrors = projectSnapshot.errors
        storageText = humanSize(size)
        nativeReady = diag?.nativeReady == true
        abi = diag?.abiVersion
        autoSeedIfNeeded()
    }

    /** 自动补装：升级安装时旧数据还在，onboarding 不会再出现，需要主动比对版本。每次进程只查一次。 */
    private var autoSeedChecked = false

    private fun autoSeedIfNeeded() {
        if (autoSeedChecked || seeding) return
        autoSeedChecked = true
        val expected = seeder.expectedVersion() ?: return
        val installed = runCatching { packStore.scan().packs.any { it.id == "creator-pack" && it.version == expected } }
            .orNullLogged("NfShellHost") ?: return
        if (!installed) runSeed()
    }

    fun runSeed() {
        if (seeding) return
        seeding = true
        scope.launch {
            try {
                val result = seeder.seed()
                seedState = result
                seedSequence += 1
                seedNotice = SeedNotice(seedSequence, result)
            } finally {
                // 协程被取消/异常时也必须复位，否则 CTA 会永久静默无响应。
                seeding = false
            }
            refresh()
        }
    }

    fun runCommand(id: String) {
        showCommands = false
        commandHistory.record(id)
        recentCommands = commandHistory.load()
        when (id) {
            "import" -> open(Detail.Import)
            "inbox" -> open(Detail.Inbox)
            "new_project" -> open(Detail.NewProject)
            "search" -> open(Detail.Search)
            "pack_center" -> open(Detail.PackCenter)
            "pack_update" -> open(Detail.PackUpdate)
            "ccos" -> open(Detail.Ccos)
            "settings" -> open(Detail.Settings)
            "error_codes" -> open(Detail.ErrorCodes)
            "project_import" -> launchProjectImport()
            "quick" -> open(Detail.Quick)
            "library" -> open(Detail.UnifiedLibrary)
            "recipes" -> open(Detail.Recipe)
            "export_center" -> open(Detail.ExportCenter)
            "portable" -> open(Detail.Portable)
            "templates" -> open(Detail.Templates)
            "extensions" -> open(Detail.Extensions)
            "assembly" -> open(Detail.Assembly)
            "design_system" -> open(Detail.DesignSystem)
            "decision_log" -> open(Detail.DecisionLog)
            "pro" -> open(Detail.Pro)
            "about" -> showAbout = true
            "patch" -> open(Detail.Patch())
            "nf_doc_merge" -> open(Detail.NfDocMerge)
        }
    }

    fun createProject(pack: PackEntry, title: String, specRel: String = PackSpecCatalog.MAIN) {
        createProjects(pack, title, listOf(specRel))
    }

    /**
     * 一次创建 1..N 个项目（同一 Pack 内多份 spec 各建一个项目）。
     * 多项目时标题追加 spec 名，便于批装配与导出时区分；任一失败即停下并回显错误。
     */
    fun createProjects(pack: PackEntry, title: String, specRels: List<String>) {
        if (creatingProject) return
        if (specRels.isEmpty()) return
        creatingProject = true
        createError = null
        scope.launch {
            val catalog = PackSpecCatalog.specs(pack.dir).associateBy { it.relPath }
            var firstProjectId: String? = null
            for (rel in specRels) {
                val suffix = if (specRels.size > 1) " · " + (catalog[rel]?.title ?: rel) else ""
                when (val result = projectCreator.create(pack, title + suffix, null, rel)) {
                    is CreateProjectResult.Success -> {
                        if (firstProjectId == null) firstProjectId = result.project.id
                        refresh()
                    }
                    is CreateProjectResult.Failure -> {
                        createError = context.getString(dev.ninfenz.mobile.R.string.error_with_fix, result.code, result.message, result.fix)
                        creatingProject = false
                        return@launch
                    }
                }
            }
            creatingProject = false
            firstProjectId?.let { open(Detail.Project(it)) }
        }
    }

    fun importProject(uri: Uri) {
        scope.launch {
            val result = runCatching {
                val temp = File(File(context.cacheDir, "imports").apply { mkdirs() }, "project.zip")
                withContext(Dispatchers.IO) {
                    UriIo.copyTo(context, uri, temp)
                    ProjectPackageImporter.import(context.filesDir, temp).also { temp.delete() }
                }
            }
            result.onSuccess { imported ->
                if (imported.packId.isNotBlank() && packs.packs.none { it.id == imported.packId && it.version == imported.packVersion }) {
                    missingPackWarning = imported.packId to imported.packVersion
                }
                refresh()
                open(Detail.Project(imported.id))
            }.onFailure {
                toast(context.getString(dev.ninfenz.mobile.R.string.project_package_import_failed, it.message ?: it.javaClass.simpleName))
            }
        }
    }

    fun openProjectImported(id: String, packId: String, packVersion: String) {
        if (packId.isNotBlank() && packs.packs.none { it.id == packId && it.version == packVersion }) {
            missingPackWarning = packId to packVersion
        }
        refresh()
        open(Detail.Project(id))
    }

    fun onBundleImported() {
        refresh()
        select(TopDestination.LIBRARY)
    }

    /**
     * v3 §6.5：旧项目首次「快速编辑」时生成 Draft 投影（读 Spec 结构，不写回项目/Spec）。
     * 返回草稿 id；缺 Pack/规范返回 null（不建半成品草稿）。
     */
    suspend fun createProjectDraft(entry: ProjectEntry): String? = withContext(kotlinx.coroutines.Dispatchers.IO) {
        val project = entry.project
        val pack = packs.packs.firstOrNull {
            it.id == project.refs.basePackId && it.version == project.refs.basePackVersion
        } ?: return@withContext null
        LinkedDraftResolver.resolve(context.filesDir, project.id)?.let { return@withContext it.draftId }
        val raw = project.refs.specPath ?: PackSpecCatalog.MAIN
        val rel = if (raw.startsWith("pack/")) raw.removePrefix("pack/") else raw
        val specFile = File(pack.dir, rel)
        val spec = runCatching {
            kotlinx.serialization.json.Json
                .parseToJsonElement(specFile.readText(Charsets.UTF_8)) as? kotlinx.serialization.json.JsonObject
        }.getOrNull()
        val assemblyFile = ProjectPaths.assemblyMd(context.filesDir, project.id)
        val assembly = assemblyFile.takeIf { it.isFile }?.let { runCatching { it.readText(Charsets.UTF_8) }.getOrNull() }
        if (spec == null && assembly == null) return@withContext null
        val draft = ProjectDraftProjector(DraftStore(context.filesDir))
            .project(project.title, project.id, spec ?: kotlinx.serialization.json.JsonObject(emptyMap()), assembly)
            ?: return@withContext null
        (draft["id"] as? kotlinx.serialization.json.JsonPrimitive)?.content?.trim()
    }

    /**
     * C1 V2：首页一句话 → 本地意图路由 → 动作。
     * 只做「打开哪个面/把这句话交给谁」；不执行写操作、不联网。
     */
    fun runIntent(text: String) {
        val goal = text.trim()
        if (goal.isEmpty()) return
        when (IntentRouter.route(goal).kind) {
            IntentRouter.Kind.CONTINUE -> {
                val recent = runCatching { RecentProjectStore(context.filesDir).load() }.getOrDefault(emptyList())
                val target = recent.firstOrNull()?.let { id -> projects.firstOrNull { it.project.id == id }?.project?.id }
                if (target != null) open(Detail.Project(target)) else open(Detail.Quick)
            }
            IntentRouter.Kind.TEMPLATES -> open(Detail.Templates)
            IntentRouter.Kind.SEARCH -> open(Detail.Search)
            IntentRouter.Kind.EXPORT -> open(Detail.ExportCenter)
            IntentRouter.Kind.IMPORT -> {
                ImportSeed.put(goal)
                quickPasteImport = true
                open(Detail.Import)
            }
            // WRITE / READ / UNKNOWN：把这句话当素材进导入（素材→起稿），不猜别的动作。
            else -> {
                ImportSeed.put(goal)
                quickPasteImport = false
                open(Detail.Import)
            }
        }
    }

    fun open(detail: Detail) {
        shell = shell.open(detail)
    }

    fun select(destination: TopDestination) {
        shell = shell.select(destination)
    }

    fun back() {
        shell = shell.back() ?: shell
    }

    fun backToLibrary() {
        shell = shell.back() ?: shell.select(TopDestination.LIBRARY)
    }

    fun toast(message: String, length: Int = android.widget.Toast.LENGTH_LONG) {
        android.widget.Toast.makeText(context, message, length).show()
    }
}

/**
 * 一次 seed 完成事件（库面 Snackbar 用）：sequence 单调递增，
 * 保证同样的失败结果在「重试」后仍能再次触发提示。
 */
data class SeedNotice(val sequence: Int, val result: SeedResult)

private fun dirSize(dir: File): Long {
    if (!dir.exists()) return 0L
    return dir.walkTopDown().filter { it.isFile }.sumOf { it.length() }
}

private fun humanSize(bytes: Long): String = when {
    bytes < 1024 -> bytes.toString() + " B"
    bytes < 1024 * 1024 -> (bytes / 1024).toString() + " KB"
    else -> String.format(java.util.Locale.US, "%.1f MB", bytes / 1024.0 / 1024.0)
}
