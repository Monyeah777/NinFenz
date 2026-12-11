package dev.ninfenz.mobile.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import dev.ninfenz.mobile.BuildConfig
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.AiBudgetLedger
import dev.ninfenz.mobile.data.AiRouter
import dev.ninfenz.mobile.data.AiStore
import dev.ninfenz.mobile.data.AiSuggestion
import dev.ninfenz.mobile.data.AiTranslate
import dev.ninfenz.mobile.data.DraftEditorSession
import dev.ninfenz.mobile.data.blockId
import dev.ninfenz.mobile.data.textOrNull
import dev.ninfenz.mobile.data.Asset
import dev.ninfenz.mobile.data.AssetStore
import dev.ninfenz.mobile.data.DraftDiff
import dev.ninfenz.mobile.data.DraftStore
import dev.ninfenz.mobile.data.AssetImageResolver
import dev.ninfenz.mobile.data.BilingualPlan
import dev.ninfenz.mobile.data.CapturedSelection
import dev.ninfenz.mobile.data.GuidePrompts
import dev.ninfenz.mobile.data.JobStore
import dev.ninfenz.mobile.data.OutlineCoverageCalculator
import dev.ninfenz.mobile.data.DraftVersion
import dev.ninfenz.mobile.data.MergeResult
import dev.ninfenz.mobile.data.SectionRecompute
import dev.ninfenz.mobile.data.DraftVariant
import dev.ninfenz.mobile.data.EditorRecoveryStore
import dev.ninfenz.mobile.data.QualityIssue
import dev.ninfenz.mobile.data.StyleProfile
import dev.ninfenz.mobile.data.SuggestAction
import dev.ninfenz.mobile.data.SuggestOutcome
import dev.ninfenz.mobile.data.SuggestionDraft
import dev.ninfenz.mobile.data.TextSelection
import dev.ninfenz.mobile.data.SeriesCreator
import dev.ninfenz.mobile.data.SeriesRunner
import dev.ninfenz.mobile.data.SlotFillResult
import dev.ninfenz.mobile.data.SeriesStore
import dev.ninfenz.mobile.data.BatchManifest
import dev.ninfenz.mobile.data.NextBestActions
import dev.ninfenz.mobile.data.StyleStore
import dev.ninfenz.mobile.ui.components.NfEmptyState
import dev.ninfenz.mobile.ui.shell.Detail
import dev.ninfenz.mobile.ui.screens.AssemblyPane
import dev.ninfenz.mobile.ui.screens.BlockEditorScreen
import dev.ninfenz.mobile.ui.screens.AssetPane
import dev.ninfenz.mobile.ui.screens.FindPane
import dev.ninfenz.mobile.ui.screens.FindPaneState
import dev.ninfenz.mobile.ui.screens.FindPaneStateSaver
import dev.ninfenz.mobile.ui.screens.BilingualPane
import dev.ninfenz.mobile.ui.screens.LiveQualityEffect
import dev.ninfenz.mobile.ui.screens.GuidePane
import dev.ninfenz.mobile.ui.screens.QualityPane
import dev.ninfenz.mobile.ui.screens.SeriesPane
import dev.ninfenz.mobile.ui.screens.SuggestPane
import dev.ninfenz.mobile.ui.screens.VersionPane
import dev.ninfenz.mobile.ui.screens.EditorPane
import dev.ninfenz.mobile.ui.screens.OutlinePane
import dev.ninfenz.mobile.ui.screens.VariantPane
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** A4 块编辑器 + A3 大纲板 + B4 变体面板：draft → 本地编辑 → core 收敛。 */
@Composable
internal fun NfEditorDetail(
    host: NfShellHost,
    draftId: String,
    initialBlockId: String? = null
) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    // B8/A5/A10：在线模型只在 online 变体出现；模型池/预算台账读写本机 prefs，离线变体不构造路由器。
    val aiPrefs = remember {
        host.context.getSharedPreferences(AiStore.PREFS_NAME, android.content.Context.MODE_PRIVATE)
    }
    val aiStore = remember { AiStore(aiPrefs) }
    val aiLedger = remember { AiBudgetLedger(aiPrefs) }
    fun aiRouterNow(): AiRouter? {
        // v3 §2.5：手动模式关闭 AI 建议（规则建议仍可用）。
        if (host.prefs.manualMode) return null
        if (!BuildConfig.NF_AI_ENABLED) return null
        val models = aiStore.models()
        if (models.none { it.isConfigured }) return null
        return AiRouter(
            pool = models,
            routes = aiStore.routes(models),
            budget = aiStore.budget(),
            ledger = aiLedger,
            chat = { model, messages ->
                dev.ninfenz.mobile.data.AiClient().chat(model.toConfig(), messages)
            }
        )
    }
    val metaRegistry = remember { dev.ninfenz.mobile.data.MetaRegistry(host.context.filesDir) }
    val metaBlocks = remember(metaRegistry) { dev.ninfenz.mobile.data.MetaCatalog.dailyBlocks(metaRegistry) }
    val metaTransforms = remember(metaRegistry) {
        dev.ninfenz.mobile.data.MetaCatalog.summaries(metaRegistry, "transform").filter { it.active }
    }
    val session = remember(draftId) {
        DraftEditorSession(
            store = DraftStore(host.context.filesDir),
            recovery = EditorRecoveryStore(host.context.filesDir),
            scope = scope,
            commandLog = dev.ninfenz.mobile.data.DraftCommandLog(host.context.filesDir),
            locks = dev.ninfenz.mobile.data.SectionLockStore(host.context.filesDir),
            sectionCache = dev.ninfenz.mobile.data.SectionCacheStore(host.context.filesDir),
            metaRegistry = metaRegistry
        ).also { it.open(draftId) }
    }
    DisposableEffect(session) {
        onDispose { session.close() }
    }
    val state by session.state.collectAsState()
    val current = state
    val editorUiStore = remember(draftId) { dev.ninfenz.mobile.data.EditorUiStateStore(host.context.filesDir) }
    val savedUi = remember(draftId) { editorUiStore.load(draftId) }
    var pane by rememberSaveable(draftId) {
        mutableStateOf(
            savedUi?.pane?.let { raw -> EditorPane.entries.firstOrNull { it.name == raw } } ?: EditorPane.BODY
        )
    }
    var editorScrollIndex by remember(draftId) { mutableStateOf(savedUi?.scrollIndex ?: 0) }
    var outlineBusy by remember { mutableStateOf(false) }
    var outlineNotice by remember { mutableStateOf<String?>(null) }
    var outlineError by remember { mutableStateOf<String?>(null) }
    var variants by remember { mutableStateOf(emptyList<DraftVariant>()) }
    var variantFidelity by remember { mutableStateOf(emptyMap<String, dev.ninfenz.mobile.data.VariantFidelity>()) }
    var outlineAnalysis by remember(draftId) { mutableStateOf<dev.ninfenz.mobile.data.OutlineAnalysis?>(null) }
    var variantBusy by remember { mutableStateOf(false) }
    var variantNotice by remember { mutableStateOf<String?>(null) }
    var variantError by remember { mutableStateOf<String?>(null) }
    var assemblyMarkdown by remember { mutableStateOf<String?>(null) }
    var assemblyBusy by remember { mutableStateOf(false) }
    var assemblyNotice by remember { mutableStateOf<String?>(null) }
    var assemblyError by remember { mutableStateOf<String?>(null) }
    var slotFills by remember { mutableStateOf<SlotFillResult?>(null) }
    var slotEdits by remember(draftId) { mutableStateOf<Map<String, String>>(emptyMap()) }
    var sectionOptions by remember { mutableStateOf(emptyList<Pair<String, String>>()) }
    var sectionRecompute by remember { mutableStateOf<SectionRecompute?>(null) }
    var lockedSections by remember(draftId) { mutableStateOf(session.lockedSections()) }
    val outlineLockStore = remember(draftId) { dev.ninfenz.mobile.data.OutlineLockStore(host.context.filesDir) }
    var outlineLocks by remember(draftId) { mutableStateOf(outlineLockStore.load(draftId)) }
    var sectionStaleHint by remember { mutableStateOf<String?>(null) }
    val exportsDir = remember { File(host.context.filesDir, "exports") }
    val styleStore = remember { StyleStore(host.context.filesDir) }
    val recipeStore = remember { dev.ninfenz.mobile.data.RecipeStore(host.context.filesDir) }
    val jobEvents = remember { dev.ninfenz.mobile.data.JobEventLog(host.context.filesDir) }
    val translationMemory = remember { dev.ninfenz.mobile.data.TranslationMemory(host.context.filesDir) }
    var bilingualMemory by remember { mutableStateOf(emptyMap<String, String>()) }
    var recipeOptions by remember { mutableStateOf(emptyList<Pair<String, String>>()) }
    var styles by remember { mutableStateOf(emptyList<StyleProfile>()) }
    var selectedStyle by remember { mutableStateOf<StyleProfile?>(null) }
    var qualityIssues by remember { mutableStateOf(emptyList<QualityIssue>()) }
    var provenance by remember(draftId) { mutableStateOf<dev.ninfenz.mobile.data.DraftProvenance.Report?>(null) }
    var stylePreview by remember { mutableStateOf<dev.ninfenz.mobile.data.StyleApplyResult?>(null) }
    val qualityIgnoreStore = remember { dev.ninfenz.mobile.data.QualityIgnoreStore(host.context.filesDir) }
    var qualityIgnored by remember { mutableStateOf<Set<String>>(emptySet()) }
    androidx.compose.runtime.LaunchedEffect(draftId) {
        qualityIgnored = withContext(Dispatchers.IO) { qualityIgnoreStore.load(draftId) }
    }
    var qualityBusy by remember { mutableStateOf(false) }
    // B7：记录「上次检查时的正文块」；与当前块内容比较即知结果是否过期。
    var qualityCheckedBlocks by remember { mutableStateOf<List<kotlinx.serialization.json.JsonObject>?>(null) }
    var qualityReviewBusy by remember { mutableStateOf(false) }
    var qualityReviewNote by remember { mutableStateOf<String?>(null) }
    // B7 V2：风格指纹（确定性统计，随正文变化重算）。
    val styleFingerprint = remember(current?.blocks) {
        current?.let { dev.ninfenz.mobile.data.StyleFingerprints.of(it.blocks) }
    }
    var qualityError by remember { mutableStateOf<String?>(null) }
    var qualityNotice by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) {
        styles = withContext(Dispatchers.IO) { styleStore.list() }
    }
    var suggestion by remember { mutableStateOf<SuggestionDraft?>(null) }
    var capturedSelection by remember(draftId) {
        mutableStateOf<CapturedSelection?>(null)
    }
    var findForceOffline by rememberSaveable(draftId) { mutableStateOf(false) }
    var findState by rememberSaveable(draftId, stateSaver = FindPaneStateSaver) { mutableStateOf(FindPaneState()) }
    var crossResults by remember { mutableStateOf<dev.ninfenz.mobile.data.CrossDraftResult?>(null) }
    var crossBusy by remember { mutableStateOf(false) }
    var crossReplaceBusy by remember { mutableStateOf(false) }
    var crossReplaceNotice by remember { mutableStateOf<String?>(null) }
    val crossReplaceService = remember {
        dev.ninfenz.mobile.data.CrossDraftReplaceService(host.context.filesDir)
    }
    var bilingualTargets by remember(draftId) { mutableStateOf<Map<String, String>>(emptyMap()) }
    var bilingualLang by remember { mutableStateOf("en") }
    var bilingualNotice by remember { mutableStateOf<String?>(null) }
    var bilingualError by remember { mutableStateOf<String?>(null) }
    var bilingualBusy by remember { mutableStateOf(false) }
    var guideNotice by remember { mutableStateOf<String?>(null) }
    var guideError by remember { mutableStateOf<String?>(null) }
    var suggestBusy by remember { mutableStateOf(false) }
    var suggestError by remember { mutableStateOf<String?>(null) }
    var suggestNotice by remember { mutableStateOf<String?>(null) }
    var scrollTarget by remember { mutableStateOf<String?>(null) }
    // A12 跨草稿命中：路由带进来的块要等草稿加载出 blocks 后才能滚，先挂起再消费。
    var pendingBlock by remember(draftId) { mutableStateOf(initialBlockId) }
    LaunchedEffect(current) {
        val target = pendingBlock
        if (target != null && current != null && current.blocks.isNotEmpty()) {
            pendingBlock = null
            scrollTarget = target
        }
    }
    var suggestPreset by remember { mutableStateOf<String?>(null) }
    var versionList by remember(draftId) { mutableStateOf(session.versions()) }
    var versionCommands by remember(draftId) {
        mutableStateOf(emptyList<dev.ninfenz.mobile.data.DraftEditorSession.CommandPoint>())
    }
    var versionDiff by remember { mutableStateOf<DraftDiff?>(null) }
    var versionDiffTarget by remember { mutableStateOf<String?>(null) }
    var versionPairDiff by remember { mutableStateOf<DraftDiff?>(null) }
    var versionPairTitle by remember { mutableStateOf<String?>(null) }
    var versionNotice by remember { mutableStateOf<String?>(null) }
    var versionCommandPreview by remember { mutableStateOf<String?>(null) }
    var versionMerge by remember { mutableStateOf<MergeResult?>(null) }
    var versionMergeBusy by remember { mutableStateOf(false) }
    var versionMergeError by remember { mutableStateOf<String?>(null) }
    var versionMergeIds by remember { mutableStateOf<Triple<String?, String, String>?>(null) }
    var versionMergeReplay by remember { mutableStateOf<String?>(null) }
    var versionError by remember { mutableStateOf<String?>(null) }
    val assetStore = remember { AssetStore(host.context.filesDir) }
    var assetList by remember { mutableStateOf(emptyList<Asset>()) }
    var assetNotice by remember { mutableStateOf<String?>(null) }
    var assetError by remember { mutableStateOf<String?>(null) }
    var imageTargetBlock by remember { mutableStateOf<String?>(null) }
    var mergeCandidates by remember {
        mutableStateOf<List<dev.ninfenz.mobile.data.DraftSummary>?>(null)
    }
    var mergeBusy by remember { mutableStateOf(false) }
    var mergeError by remember { mutableStateOf<String?>(null) }
    val guidePrefs = remember { dev.ninfenz.mobile.data.GuidePrefs(host.context) }
    var guideEnabled by remember { mutableStateOf(guidePrefs.enabled()) }
    var guideOpens by remember { mutableStateOf(guidePrefs.opens()) }
    var guideInserts by remember { mutableStateOf(guidePrefs.inserts()) }
    var guideScene by remember { mutableStateOf(guidePrefs.scene()) }
    val imagePicker = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.GetContent()
    ) { uri ->
        if (uri != null) {
            scope.launch {
                val saved = withContext(Dispatchers.IO) {
                    runCatching {
                        val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                        if (bytes == null || bytes.isEmpty()) error("empty")
                        val mime = context.contentResolver.getType(uri) ?: "image/*"
                        val name = uri.lastPathSegment?.substringAfterLast('/') ?: "image"
                        assetStore.putBytes(name, mime, bytes).first
                    }.getOrNull()
                }
                assetError = if (saved == null) context.getString(R.string.assets_image_failed) else null
                if (saved != null) {
                    assetList = withContext(Dispatchers.IO) { assetStore.list() }
                    assetNotice = context.getString(R.string.assets_image_saved, saved.name)
                }
            }
        }
    }
    val seriesStore = remember { SeriesStore(host.context.filesDir) }
    val jobStore = remember { dev.ninfenz.mobile.data.JobStore(host.context.filesDir) }
    val exportJobs = remember { dev.ninfenz.mobile.data.ExportJobRecorder(jobStore) }
    var seriesList by remember { mutableStateOf(emptyList<SeriesStore.Series>()) }
    var seriesBusy by remember { mutableStateOf(false) }
    var seriesTotal by remember { mutableStateOf(0) }
    var seriesDoneCount by remember { mutableStateOf(0) }
    var seriesCancel by remember { mutableStateOf(false) }
    var seriesJobs by remember { mutableStateOf<List<JobStore.Job>>(emptyList()) }
    LaunchedEffect(Unit) {
        seriesJobs = withContext(Dispatchers.IO) { jobStore.list() }
    }
    var seriesNotice by remember { mutableStateOf<String?>(null) }
    var seriesError by remember { mutableStateOf<String?>(null) }
    var seriesImported by remember { mutableStateOf<List<String>>(emptyList()) }
    val seriesCsvPicker = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.GetContent()
    ) { uri ->
        if (uri != null) {
            scope.launch {
                val text = withContext(Dispatchers.IO) {
                    runCatching {
                        context.contentResolver.openInputStream(uri)?.use {
                            it.readBytes().toString(Charsets.UTF_8)
                        }
                    }.getOrNull()
                }
                val labels = text?.let { dev.ninfenz.mobile.data.CsvInput.labels(it) }
                seriesImported = labels.orEmpty()
                seriesError = when {
                    text == null -> context.getString(R.string.series_import_failed, "read")
                    labels == null -> context.getString(R.string.series_import_failed, "CSV")
                    labels.isEmpty() -> context.getString(R.string.series_import_empty)
                    else -> null
                }
            }
        }
    }
    val seriesFilesPicker = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.GetMultipleContents()
    ) { uris ->
        if (uris.isNotEmpty()) {
            val names = uris.map { uri -> uri.lastPathSegment ?: uri.toString() }
            val labels = dev.ninfenz.mobile.data.CsvInput.fileLabels(names)
            seriesImported = labels
            seriesError = if (labels.isEmpty()) {
                context.getString(R.string.series_import_empty)
            } else {
                null
            }
        }
    }

    // D3 V2：大纲覆盖率/均衡按块分片算（每帧 512 块），大稿不在一帧里扫完。
    LaunchedEffect(current?.blocks, current?.outline) {
        val blocks = current?.blocks ?: return@LaunchedEffect
        val items = current?.outline.orEmpty()
        kotlinx.coroutines.delay(120)
        outlineAnalysis = dev.ninfenz.mobile.data.BlockAnalysis.analyze(
            items = items,
            blocks = blocks,
            budget = dev.ninfenz.mobile.data.FrameBudget(
                yieldFrame = { androidx.compose.runtime.withFrameNanos { } }
            )
        )
    }

    // A10 V1：翻译记忆命中（同 source+目标语言、精确匹配），只提示不自动填。
    LaunchedEffect(current?.blocks, bilingualLang, selectedStyle) {
        val blocks = current?.blocks ?: return@LaunchedEffect
        val rows = BilingualPlan.rows(blocks, selectedStyle?.glossary.orEmpty())
        bilingualMemory = withContext(Dispatchers.IO) {
            rows.mapNotNull { row ->
                translationMemory.lookup(row.source, bilingualLang)?.let { row.blockId to it }
            }.toMap()
        }
    }

    // B7 实时提示：面板打开时，正文/风格变化后防抖 800ms 自动检查一次；关掉面板即停。
    LiveQualityEffect(
        enabled = pane == EditorPane.QUALITY,
        key = current?.blocks,
    ) {
        if (!qualityBusy) {
            qualityBusy = true
            val (issues, failed) = session.qualityCheck(selectedStyle)
            qualityIssues = issues
            qualityError = failed
            qualityCheckedBlocks = session.state.value?.blocks
            qualityBusy = false
        }
    }
    // C10 V2：下一最佳动作（纯规则、可解释）；数据取自当前草稿/版本/风格/质量面板。
    val nextBest = remember(current?.blocks?.size, current?.outline?.size, versionList.size,
        qualityIssues.size, selectedStyle) {
        NextBestActions.suggest(
            blocks = current?.blocks?.size ?: 0,
            hasOutline = !current?.outline.isNullOrEmpty(),
            versions = versionList.size,
            styleName = selectedStyle?.name ?: styleStore.list().firstOrNull()?.name,
            qualityIssues = qualityIssues.size
        )
    }
    val deleteBlocked = stringResource(R.string.outline_delete_blocked)
    val savedText = stringResource(R.string.outline_saved)

    if (current == null) {
        NfEmptyState(
            icon = Icons.Filled.Edit,
            title = stringResource(R.string.editor_empty),
            message = stringResource(R.string.editor_empty_hint),
            actionLabel = stringResource(R.string.action_back),
            onAction = { host.back() }
        )
    } else {
        BlockEditorScreen(
            state = current,
            onSelectionCaptured = { captured -> capturedSelection = captured },
            onAgentSelection = { captured ->
                dev.ninfenz.mobile.data.AgentSeed.put(draftId, captured.text)
                host.open(dev.ninfenz.mobile.ui.shell.Detail.Agent)
            },
            onBack = {
                scope.launch {
                    if (current.outlineDirty) session.saveOutline() else session.flush()
                    host.back()
                }
            },
            onUndo = { scope.launch { session.undo() } },
            onRedo = { scope.launch { session.redo() } },
            onInsert = { type, index -> session.insertBlock(type, index) },
            onDelete = { id -> session.deleteBlock(id) },
            onDeleteMany = { ids -> session.deleteBlocks(ids) },
            onMove = { id, target -> session.moveBlock(id, target) },
            onChangeType = { id, type -> session.changeType(id, type) },
            onSetLevel = { id, level -> session.setHeadingLevel(id, level) },
            onSlash = { id, type -> session.slashCommand(id, type) },
            onTextChange = { id, text -> session.setText(id, text) },
            onBeginEdit = { id -> session.beginTextEdit(id) },
            onEndEdit = { session.endTextEdit() },
            onPickImage = { blockId ->
                imageTargetBlock = blockId
                pane = EditorPane.ASSETS
            },
            onContinue = {
                val id = session.appendParagraph()
                scrollTarget = id
                pane = EditorPane.BODY
            },
            guideEnabled = guideEnabled,
            onPasteBlocks = { id, blocks -> session.replaceBlockWithBlocks(id, blocks) },
            metaBlocks = metaBlocks,
            onInsertMeta = { id, index -> session.insertMetaBlock(id, index) },
            onJumpBlock = { target -> scrollTarget = target },
            onMergeDrafts = {
                mergeError = null
                scope.launch {
                    mergeCandidates = withContext(Dispatchers.IO) {
                        dev.ninfenz.mobile.data.DraftCatalog(host.context.filesDir)
                            .recent(30)
                            .filter { it.id != draftId }
                    }
                }
            },
            styleBanned = selectedStyle?.banned.orEmpty(),
            pane = pane,
            onRewriteRequest = { blockId ->
                suggestPreset = blockId
                pane = EditorPane.SUGGEST
            },
            scrollToBlockId = scrollTarget,
            onScrollConsumed = { scrollTarget = null },
            initialScrollIndex = editorScrollIndex,
            onScrollIndexChange = { index ->
                editorScrollIndex = index
                editorUiStore.save(draftId, pane.name, index)
            },
            onPaneChange = { next ->
                pane = next
                editorUiStore.save(draftId, next.name, editorScrollIndex)
                if (next == EditorPane.GUIDE) {
                    guidePrefs.recordOpen()
                    guideOpens = guidePrefs.opens()
                }
                outlineNotice = null
                outlineError = null
                variantNotice = null
                variantError = null
                assemblyNotice = null
                assemblyError = null
                versionNotice = null
                versionError = null
                versionDiff = null
                versionDiffTarget = null
                versionMerge = null
                versionMergeError = null
                guideNotice = null
                guideError = null
                bilingualNotice = null
                bilingualError = null
                if (next == EditorPane.VERSIONS) {
                    versionList = session.versions()
                    versionCommands = session.commandTimeline()
                }
                if (next == EditorPane.SERIES) {
                    scope.launch {
                        seriesList = withContext(Dispatchers.IO) { seriesStore.list() }
                        recipeOptions = withContext(Dispatchers.IO) {
                            recipeStore.list().map { it.id to it.title.ifBlank { it.id } }
                        }
                        seriesNotice = null
                        seriesError = null
                    }
                }
                if (next == EditorPane.ASSETS) {
                    scope.launch {
                        assetList = withContext(Dispatchers.IO) { assetStore.list() }
                        assetNotice = null
                        assetError = null
                    }
                }
            },
            outlinePane = {
                val chapterTemplates = remember {
                    dev.ninfenz.mobile.data.ChapterTemplates.ALL.map { template ->
                        template to template.titleRes.map { context.getString(it) }
                    }
                }
                OutlinePane(
                    coverage = outlineAnalysis?.coverage,
                    chapterTemplates = chapterTemplates,
                    onApplyStyleToSection = { index ->
                        val item = current.outline.getOrNull(index)
                        val profile = selectedStyle
                        when {
                            item == null -> outlineError = context.getString(R.string.outline_style_no_profile)
                            profile == null -> outlineError = context.getString(R.string.outline_style_no_profile)
                            else -> {
                                val changed = session.applyStyleToBlocks(item.blockIds.toSet(), profile)
                                outlineError = null
                                outlineNotice = context.getString(R.string.outline_style_applied, changed)
                            }
                        }
                    },
                    onApplyChapterTemplate = { titles, level ->
                        val added = session.appendChapterSections(titles, level)
                        outlineNotice = if (added > 0) {
                            context.getString(R.string.outline_template_applied, added)
                        } else {
                            context.getString(R.string.outline_template_empty)
                        }
                        outlineError = null
                    },
                    balance = outlineAnalysis?.balance, 
                    items = current.outline,
                    dirty = current.outlineDirty,
                    busy = outlineBusy,
                    notice = outlineNotice,
                    error = outlineError,
                    onApplySuggestion = {
                        scope.launch {
                            outlineBusy = true
                            outlineError = null
                            outlineNotice = null
                            outlineError = session.suggestOutline()
                            outlineBusy = false
                        }
                    },
                    onSave = {
                        scope.launch {
                            outlineBusy = true
                            outlineError = null
                            outlineNotice = null
                            val failed = session.saveOutline()
                            if (failed == null) outlineNotice = savedText else outlineError = failed
                            outlineBusy = false
                        }
                    },
                    onMoveUp = { index -> session.moveOutline(index, -1) },
                    onMoveDown = { index -> session.moveOutline(index, 1) },
                    onRename = { index, title -> session.renameOutline(index, title) },
                    onMerge = { index -> session.mergeOutline(index) },
                    onSplit = { index -> session.splitOutline(index) },
                    onJump = { blockId ->
                        scrollTarget = blockId
                        pane = EditorPane.BODY
                    },
                    onDelete = { index ->
                        if (!session.deleteOutline(index)) {
                            outlineError = deleteBlocked
                        } else {
                            outlineError = null
                            outlineNotice = null
                        }
                    },
                    lockedIds = outlineLocks,
                    onToggleLock = { itemId -> outlineLocks = outlineLockStore.toggle(draftId, itemId) }
                )
            },
            seriesPane = {
                SeriesPane(
                    series = seriesList,
                    busy = seriesBusy,
                    notice = seriesNotice,
                    error = seriesError,
                    progressText = if (seriesBusy && seriesTotal > 0) {
                        context.getString(R.string.series_progress, seriesDoneCount, seriesTotal)
                    } else {
                        null
                    },
                    onPause = { seriesCancel = true },
                    importedLabels = seriesImported,
                    onImportConsumed = { seriesImported = emptyList() },
                    onPickCsv = { seriesCsvPicker.launch("*/*") },
                    onPickFiles = { seriesFilesPicker.launch("text/*") },
                    jobs = seriesJobs,
                    onLoadTimeline = { jobId -> jobEvents.read(jobId) },
                    onResetJob = { jobId ->
                        scope.launch {
                            withContext(Dispatchers.IO) { jobStore.update(jobId, "queued", 0) }
                            seriesJobs = withContext(Dispatchers.IO) { jobStore.list() }
                            seriesNotice = context.getString(R.string.series_job_reset_done, jobId)
                        }
                    },
                    recipes = recipeOptions,
                    onCreate = { title, labels, recipeId ->
                        scope.launch {
                            seriesBusy = true
                            seriesError = null
                            seriesNotice = null
                            val (json, failed) = SeriesCreator().create(title, labels, recipeId)
                            if (json != null) {
                                withContext(Dispatchers.IO) { seriesStore.save(json) }
                                seriesList = withContext(Dispatchers.IO) { seriesStore.list() }
                                seriesNotice = context.getString(
                                    R.string.series_created, title.trim(), labels.size
                                )
                            }
                            seriesError = failed
                            seriesBusy = false
                            seriesJobs = withContext(Dispatchers.IO) { jobStore.list() }
                        }
                    },
                    onRun = { item ->
                        scope.launch {
                            seriesBusy = true
                            seriesError = null
                            seriesNotice = null
                            val jobIds = (item.json["jobs"] as? kotlinx.serialization.json.JsonArray)
                                ?.mapNotNull { job ->
                                    (job as? kotlinx.serialization.json.JsonObject)
                                        ?.get("id")?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }
                                } ?: emptyList()
                            val inputs = (item.json["inputs"] as? kotlinx.serialization.json.JsonArray)
                                ?.mapNotNull { it as? kotlinx.serialization.json.JsonObject }
                                ?.associateBy {
                                    (it["id"] as? kotlinx.serialization.json.JsonPrimitive)?.content.orEmpty()
                                } ?: emptyMap()
                            // B5 MVP：系列带 recipe_id 时，先用配方编译一次 plan/spec，执行时走同一装配链。
                            val seriesRecipeId = (item.json["recipe_id"] as? kotlinx.serialization.json.JsonPrimitive)?.content
                            var compiledPlan: kotlinx.serialization.json.JsonObject? = null
                            var compiledSpec: kotlinx.serialization.json.JsonObject? = null
                            if (!seriesRecipeId.isNullOrBlank()) {
                                val recipe = recipeStore.get(seriesRecipeId)
                                if (recipe == null) {
                                    seriesError = context.getString(R.string.series_recipe_missing, seriesRecipeId)
                                    seriesBusy = false
                                    return@launch
                                }
                                val installed = withContext(Dispatchers.IO) {
                                    dev.ninfenz.mobile.data.PackStore(context.filesDir).scan().packs
                                }
                                val pack = dev.ninfenz.mobile.data.RecipePackResolver.resolve(recipe.json, installed)
                                if (pack == null) {
                                    seriesError = context.getString(R.string.series_recipe_pack_missing, seriesRecipeId)
                                    seriesBusy = false
                                    return@launch
                                }
                                try {
                                    val artifacts = withContext(Dispatchers.IO) {
                                        dev.ninfenz.mobile.data.PackArtifactsLoader.load(pack.dir)
                                    }
                                    compiledPlan = dev.ninfenz.mobile.data.RecipeCompiler()
                                        .compile(recipe.json, artifacts.graph, artifacts.spec)
                                    compiledSpec = artifacts.spec
                                } catch (t: Throwable) {
                                    seriesError = t.message ?: t.javaClass.simpleName
                                    seriesBusy = false
                                    return@launch
                                }
                            }
                            seriesTotal = jobIds.size
                            seriesDoneCount = 0
                            seriesCancel = false
                            val summary = SeriesRunner(jobStore, jobEvents).run(
                                jobIds = jobIds,
                                isCancelled = { seriesCancel },
                                maxJobs = 100,
                                onProgress = { snapshot ->
                                    seriesDoneCount = snapshot.done + snapshot.failed
                                }
                            ) { jobId ->
                                val job = item.json["jobs"]?.let { jobs ->
                                    (jobs as? kotlinx.serialization.json.JsonArray)
                                        ?.mapNotNull { it as? kotlinx.serialization.json.JsonObject }
                                        ?.firstOrNull {
                                            (it["id"] as? kotlinx.serialization.json.JsonPrimitive)?.content == jobId
                                        }
                                }
                                val inputRef = job?.get("input_ref")
                                    ?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }
                                    .orEmpty()
                                val input = inputs[inputRef]
                                val label = (input?.get("label") as? kotlinx.serialization.json.JsonPrimitive)
                                    ?.content ?: jobId
                                val values = (input?.get("values") as? kotlinx.serialization.json.JsonObject)
                                    ?.mapValues { (_, v) ->
                                        (v as? kotlinx.serialization.json.JsonPrimitive)?.content.orEmpty()
                                    } ?: emptyMap()
                                val outDir = File(exportsDir, "series/${item.id}/$jobId")
                                val plan = compiledPlan
                                val spec = compiledSpec
                                val outcome = if (plan != null && spec != null) {
                                    session.exportSeriesInputWith(label, values, outDir, plan, spec)
                                } else {
                                    session.exportSeriesInput(label, values, outDir)
                                }
                                if (outcome.error != null) error(outcome.error)
                                jobStore.addArtifacts(jobId, outcome.files.map { it.absolutePath })
                                outcome.files.forEach { file ->
                                    jobEvents.append(jobId, dev.ninfenz.mobile.data.JobEventLog.ARTIFACT,
                                        "done", 100, file.absolutePath)
                                }
                            }
                            if (!summary.cancelled && !summary.budgetHit) {
                                // B5 V1 整批清单：把这一系列已产出的文件汇总成一份可复验 manifest。
                                val seriesDir = File(exportsDir, "series/${item.id}")
                                val files = jobStore.list()
                                    .flatMap { job ->
                                        (job.json["artifacts"] as? kotlinx.serialization.json.JsonArray)
                                            ?.mapNotNull { element ->
                                                (element as? kotlinx.serialization.json.JsonObject)
                                                    ?.get("path")
                                                    ?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }
                                            }
                                            .orEmpty()
                                    }
                                    .map { File(it) }
                                    .filter { it.isFile }
                                if (files.isNotEmpty()) {
                                    withContext(Dispatchers.IO) {
                                        BatchManifest.write(seriesDir.also { it.mkdirs() }, files)
                                    }
                                }
                            }
                            seriesNotice = if (summary.cancelled) {
                                context.getString(R.string.series_paused, seriesDoneCount, seriesTotal)
                            } else if (summary.budgetHit) {
                                context.getString(R.string.series_budget_hit, seriesDoneCount, seriesTotal)
                            } else {
                                context.getString(
                                    R.string.series_result,
                                    summary.done, summary.failed, summary.skipped
                                )
                            }
                            seriesBusy = false
                            seriesCancel = false
                            seriesJobs = withContext(Dispatchers.IO) { jobStore.list() }
                        }
                    }
                )
            },
            assetsPane = {
                AssetPane(
                    assets = assetList,
                    notice = assetNotice,
                    error = assetError,
                    onSearch = { query ->
                        scope.launch {
                            assetList = withContext(Dispatchers.IO) { assetStore.search(query) }
                        }
                    },
                    isReferenced = { asset -> assetStore.isReferenced(asset.id) },
                    onSetTags = { asset, tags ->
                        scope.launch {
                            withContext(Dispatchers.IO) { assetStore.updateTags(asset.id, tags) }
                            assetList = withContext(Dispatchers.IO) { assetStore.list() }
                            assetError = null
                            assetNotice = context.getString(R.string.assets_tags_saved, tags.joinToString(", "))
                        }
                    },
                    onBulkAddTag = { picked, tag ->
                        scope.launch {
                            withContext(Dispatchers.IO) {
                                picked.forEach { asset ->
                                    assetStore.updateTags(asset.id, (asset.tags + tag).distinct())
                                }
                            }
                            assetList = withContext(Dispatchers.IO) { assetStore.list() }
                            assetError = null
                            assetNotice = context.getString(R.string.assets_bulk_tags_done, tag, picked.size)
                        }
                    },
                    onDelete = { asset ->
                        scope.launch {
                            withContext(Dispatchers.IO) { assetStore.delete(asset.id) }
                            assetList = withContext(Dispatchers.IO) { assetStore.list() }
                            assetError = null
                        }
                    },
                    onSaveCurrent = {
                        scope.launch {
                            val text = current.blocks.joinToString("\n\n") { block ->
                                (block["text"] as? kotlinx.serialization.json.JsonPrimitive)?.content.orEmpty()
                            }.trim()
                            if (text.isEmpty()) {
                                assetError = context.getString(R.string.quick_failed)
                            } else {
                                val (asset, reused) = withContext(Dispatchers.IO) {
                                    assetStore.putText(current.title, text)
                                }
                                assetList = withContext(Dispatchers.IO) { assetStore.list() }
                                assetError = null
                                assetNotice = context.getString(
                                    if (reused) R.string.quick_reused else R.string.assets_saved,
                                    asset.name
                                )
                            }
                        }
                    },
                    onInsert = { asset ->
                        scope.launch {
                            val target = imageTargetBlock
                            val failed = if (asset.kind == "image") {
                                if (target != null) {
                                    session.replaceImageAssetBlock(target, asset, asset.name)
                                } else {
                                    session.insertImageAssetBlock(asset, asset.name)
                                }
                            } else {
                                val text = withContext(Dispatchers.IO) { assetStore.text(asset.id) }.orEmpty()
                                session.insertAssetBlock(asset, text)
                            }
                            assetError = failed
                            if (failed == null && target != null && asset.kind == "image") {
                                imageTargetBlock = null
                                pane = EditorPane.BODY
                            }
                            assetNotice = if (failed == null) {
                                context.getString(
                                    if (target != null && asset.kind == "image") {
                                        R.string.assets_replace_done
                                    } else {
                                        R.string.assets_inserted
                                    },
                                    asset.name
                                )
                            } else {
                                null
                            }
                        }
                    },
                    replaceTarget = imageTargetBlock,
                    onCancelReplace = { imageTargetBlock = null },
                    onPickImage = { imagePicker.launch("image/*") },
                    onEmbedImage = { asset ->
                        scope.launch {
                            val (markdown, failed) = withContext(Dispatchers.IO) {
                                AssetImageResolver.embed(assetStore, asset)
                            }
                            if (markdown != null) {
                                val insertFailed = session.insertAssetBlock(asset, markdown)
                                assetError = insertFailed
                                assetNotice = if (insertFailed == null) {
                                    context.getString(R.string.assets_embedded, asset.name)
                                } else {
                                    null
                                }
                            } else {
                                assetError = failed
                                assetNotice = null
                            }
                        }
                    }
                )
            },
            versionsPane = {
                VersionPane(
                    versions = versionList,
                    diff = versionDiff,
                    diffTarget = versionDiffTarget,
                    notice = versionNotice,
                    error = versionError,
                    onSave = {
                        val version = session.saveVersion()
                        versionList = session.versions()
                        versionNotice = context.getString(R.string.versions_saved, version.id)
                        versionError = null
                    },
                    onDiff = { id ->
                        scope.launch {
                            val (diff, failed) = session.diffWith(id)
                            versionDiff = diff
                            versionDiffTarget = if (diff != null) id else null
                            versionError = failed
                            versionNotice = null
                        }
                    },
                    pairDiff = versionPairDiff,
                    pairTitle = versionPairTitle,
                    onDiffPair = { a, b ->
                        scope.launch {
                            val (pair, failed) = session.diffBetween(a, b)
                            versionPairDiff = pair
                            versionPairTitle = if (pair != null) {
                                context.getString(R.string.versions_pair_title, a, b)
                            } else {
                                null
                            }
                            versionError = failed
                            versionNotice = null
                        }
                    },
                    onClearPair = {
                        versionPairDiff = null
                        versionPairTitle = null
                    },
                    onEditBlock = { blockId ->
                        host.open(dev.ninfenz.mobile.ui.shell.Detail.Editor(draftId, blockId))
                    },
                    onRestore = { id ->
                        val failed = session.restoreVersion(id)
                        versionError = failed
                        versionNotice = if (failed == null) {
                            context.getString(R.string.versions_restored, id)
                        } else {
                            null
                        }
                        if (failed == null) {
                            versionList = session.versions()
                            versionDiff = null
                            versionDiffTarget = null
                        }
                    },
                    merge = versionMerge,
                    mergeBusy = versionMergeBusy,
                    mergeError = versionMergeError,
                    mergeReplayNote = versionMergeReplay,
                    onReplayMerge = {
                        val ids = versionMergeIds
                        val merged = versionMerge
                        if (ids != null && merged != null) {
                            scope.launch {
                                val (ok, note) = session.replayMerge(
                                    ids.first, ids.second, ids.third, merged.draftId
                                )
                                versionMergeReplay = if (ok) {
                                    context.getString(R.string.versions_replay_same)
                                } else {
                                    context.getString(
                                        R.string.versions_replay_diff_reason,
                                        note ?: context.getString(R.string.versions_replay_diff)
                                    )
                                }
                            }
                        }
                    },
                    onMerge = { oursId, baseId, theirsId ->
                        scope.launch {
                            versionMergeBusy = true
                            versionMergeError = null
                            versionMerge = null
                            versionMergeReplay = null
                            val (result, failed) = session.mergeVersionsFrom(oursId, baseId, theirsId)
                            versionMerge = result
                            versionMergeError = failed
                            versionMergeIds = if (result != null) Triple(oursId, baseId, theirsId) else null
                            versionMergeBusy = false
                        }
                    },
                    onOpenMerged = { mergedId -> host.open(Detail.Editor(mergedId)) },
                    commands = versionCommands,
                    commandPreview = versionCommandPreview,
                    onPreviewCommand = { index ->
                        versionCommandPreview = session.commandPreview(index)?.let { preview ->
                            context.getString(
                                R.string.versions_command_diff,
                                preview.added,
                                preview.removed,
                                preview.changed
                            )
                        }
                    },
                    onTravel = { index ->
                        scope.launch {
                            val failed = session.travelToCommand(index)
                            if (failed != null) {
                                versionError = failed
                            } else {
                                versionList = session.versions()
                                versionCommands = session.commandTimeline()
                                versionError = null
                                versionNotice = context.getString(R.string.versions_time_travel_done, index)
                                versionCommandPreview = null
                            }
                        }
                    },
                    onBranch = { versionId ->
                        scope.launch {
                            val (branchId, branchError) = session.branchVersion(versionId)
                            if (branchId != null) {
                                host.toast(context.getString(R.string.versions_branch_done, branchId))
                                host.open(Detail.Editor(branchId))
                            } else {
                                versionError = branchError
                            }
                        }
                    },
                    onResolveConflict = { blockId, takeTheirs ->
                        val merge = versionMerge
                        if (merge != null) {
                            scope.launch {
                                val (draft, failed) = session.resolveMergeConflicts(
                                    merge.draft, merge.conflicts, mapOf(blockId to takeTheirs)
                                )
                                versionMergeError = failed
                                if (draft != null) {
                                    versionMerge = merge.copy(
                                        draft = draft,
                                        conflicts = merge.conflicts.filterNot { it.blockId == blockId }
                                    )
                                    versionNotice = context.getString(
                                        R.string.versions_conflict_resolved, blockId
                                    )
                                }
                            }
                        }
                    },
                    onClearMerge = {
                        versionMerge = null
                        versionMergeError = null
                    },
                    onRename = { id, label ->
                        val failed = session.renameVersion(id, label)
                        versionError = failed
                        if (failed == null) {
                            versionList = session.versions()
                            versionNotice = context.getString(
                                R.string.versions_renamed,
                                label.trim().ifBlank { id }
                            )
                        }
                    }
                )
            },
            bilingualPane = {
                val rows = BilingualPlan.rows(current.blocks, selectedStyle?.glossary.orEmpty())
                val router = aiRouterNow()
                BilingualPane(
                    rows = rows,
                    targets = bilingualTargets,
                    lang = bilingualLang,
                    notice = bilingualNotice,
                    error = bilingualError,
                    online = router != null,
                    busy = bilingualBusy,
                    onLang = { bilingualLang = it },
                    onTargetChange = { id, value ->
                        bilingualTargets = bilingualTargets.toMutableMap().apply { put(id, value) }
                    },
                    onTranslate = { row ->
                        if (router != null) {
                            scope.launch {
                                bilingualBusy = true
                                bilingualError = null
                                val result = AiTranslate.translate(
                                    router, row.source, bilingualLang,
                                    style = selectedStyle, terms = row.glossaryTerms
                                )
                                bilingualBusy = false
                                if (result.text != null) {
                                    bilingualTargets = bilingualTargets + (row.blockId to result.text)
                                    bilingualNotice = context.getString(R.string.bilingual_translated, row.blockId)
                                } else {
                                    bilingualError = context.getString(
                                        R.string.bilingual_translate_failed,
                                        result.failure ?: ""
                                    )
                                }
                            }
                        }
                    },
                    onTranslateAll = { all ->
                        if (router != null) {
                            scope.launch {
                                bilingualBusy = true
                                bilingualError = null
                                var done = 0
                                var failed = 0
                                var collected = bilingualTargets
                                for (row in all) {
                                    val result = AiTranslate.translate(
                                    router, row.source, bilingualLang,
                                    style = selectedStyle, terms = row.glossaryTerms
                                )
                                    if (result.text != null) {
                                        collected = collected + (row.blockId to result.text)
                                        done++
                                    } else {
                                        failed++
                                    }
                                }
                                bilingualTargets = collected
                                bilingualBusy = false
                                bilingualNotice = if (failed == 0) {
                                    context.getString(R.string.bilingual_translated_all, done)
                                } else {
                                    context.getString(R.string.bilingual_translate_partial, done, failed)
                                }
                            }
                        }
                    },
                    memory = bilingualMemory,
                    onAccept = { row ->
                        scope.launch {
                            val target = bilingualTargets[row.blockId].orEmpty()
                            val failed = session.acceptBilingual(row.blockId, target)
                            bilingualError = failed
                            if (failed == null) {
                                // 采纳即入翻译记忆（下次同句同语言可直接取用）。
                                withContext(Dispatchers.IO) {
                                    translationMemory.remember(row.source, target, bilingualLang)
                                }
                                bilingualMemory = bilingualMemory - row.blockId
                                bilingualTargets = bilingualTargets - row.blockId
                                bilingualNotice = context.getString(R.string.bilingual_accepted, row.blockId)
                            }
                        }
                    }
                )
            },
            guidePane = {
                GuidePane(
                    cards = GuidePrompts.cards(current.blocks, scene = guideScene),
                    scene = guideScene,
                    onSceneChange = { next ->
                        guideScene = next
                        guidePrefs.setScene(next)
                    },
                    nextBest = nextBest,
                    notice = guideNotice,
                    error = guideError,
                    opens = guideOpens,
                    inserts = guideInserts,
                    onDisable = {
                        guidePrefs.setEnabled(false)
                        guideEnabled = false
                        pane = EditorPane.BODY
                    },
                    onInsert = { text ->
                        scope.launch {
                            val failed = session.insertGuidedText(text)
                            guideError = failed
                            if (failed == null) {
                                guidePrefs.recordInsert()
                                guideInserts = guidePrefs.inserts()
                            }
                            guideNotice = if (failed == null) {
                                context.getString(R.string.guide_inserted)
                            } else {
                                null
                            }
                        }
                    }
                )
            },
            suggestPane = {
                SuggestPane(
                    blocks = current.blocks,
                    suggestion = suggestion,
                    presetBlockId = suggestPreset,
                    captured = capturedSelection,
                    onClearCaptured = { capturedSelection = null },
                    busy = suggestBusy,
                    error = suggestError,
                    notice = suggestNotice,
                    onGenerate = { blockId, action, selection ->
                        val block = current.blocks.firstOrNull { it.blockId() == blockId }
                        fun offline(fallbackReason: String?) {
                            when (val outcome = session.suggest(blockId, action, style = selectedStyle, selection = selection)) {
                                is SuggestOutcome.Ready -> {
                                    suggestion = outcome.suggestion
                                    suggestError = null
                                    suggestNotice = fallbackReason
                                }
                                is SuggestOutcome.Unavailable -> {
                                    suggestion = null
                                    suggestError = context.getString(
                                        R.string.suggest_unavailable,
                                        outcome.message
                                    )
                                    suggestNotice = null
                                }
                            }
                        }
                        val router = if (block == null) null else aiRouterNow()
                        if (router == null || block == null) {
                            offline(null)
                        } else {
                            scope.launch {
                                suggestBusy = true
                                suggestError = null
                                suggestNotice = null
                                val full = block.textOrNull("text").orEmpty()
                                val level = (block["level"] as? kotlinx.serialization.json.JsonPrimitive)
                                    ?.content?.toIntOrNull()
                                val result = AiSuggestion.suggest(
                                    router = router,
                                    draftId = draftId,
                                    blockId = blockId,
                                    blockType = block.textOrNull("type") ?: "paragraph",
                                    level = level,
                                    action = action,
                                    full = full,
                                    selection = selection,
                                    style = selectedStyle
                                )
                                suggestBusy = false
                                if (result.suggestion != null) {
                                    suggestion = result.suggestion
                                } else {
                                    offline(
                                        context.getString(
                                            R.string.suggest_fallback_rules,
                                            result.failure ?: ""
                                        )
                                    )
                                }
                            }
                        }
                    },
                    onAccept = {
                        val pending = suggestion ?: return@SuggestPane
                        scope.launch {
                            suggestBusy = true
                            suggestError = null
                            val failed = session.applySuggestion(pending.json)
                            suggestError = failed
                            suggestNotice = if (failed == null) {
                                context.getString(R.string.suggest_applied)
                            } else {
                                null
                            }
                            if (failed == null) suggestion = null
                            suggestBusy = false
                        }
                    },
                    onBatchPolish = aiRouterNow()?.let { router ->
                        {
                            scope.launch {
                                suggestBusy = true
                                suggestError = null
                                val result = dev.ninfenz.mobile.data.BatchSuggest.run(
                                    router = router,
                                    blocks = current.blocks,
                                    action = dev.ninfenz.mobile.data.SuggestAction.POLISH,
                                    style = selectedStyle,
                                )
                                var applied = 0
                                result.suggestions.forEach { draft ->
                                    if (session.applySuggestion(draft.json) == null) applied++
                                }
                                suggestBusy = false
                                suggestError = result.failure
                                suggestNotice = context.getString(
                                    R.string.suggest_batch_done, result.done, applied
                                )
                            }
                        }
                    },
                    customTransforms = metaTransforms,
                    onCustomTransform = { blockId, specId ->
                        val spec = metaRegistry.activeObject("transform", specId)?.spec
                        val block = current.blocks.firstOrNull { it.blockId() == blockId }
                        if (spec != null && block != null) {
                            val before = block.textOrNull("text").orEmpty()
                            val json = dev.ninfenz.mobile.data.MetaTransformRunner.suggestion(
                                spec,
                                draftId,
                                blockId,
                                block.textOrNull("type") ?: "paragraph",
                                before
                            )
                            val patch = json["patch"] as? kotlinx.serialization.json.JsonObject
                            val patchBlock = patch?.get("block") as? kotlinx.serialization.json.JsonObject
                            val after = (patchBlock?.get("text") as? kotlinx.serialization.json.JsonPrimitive)?.content ?: before
                            val kind = (json["kind"] as? kotlinx.serialization.json.JsonPrimitive)?.content ?: "polish"
                            val rationale = (json["rationale"] as? kotlinx.serialization.json.JsonPrimitive)?.content ?: context.getString(R.string.suggest_custom_transforms)
                            suggestion = SuggestionDraft(json, kind, before, after, rationale)
                            suggestError = null
                            suggestNotice = null
                        }
                    },
                    onAcceptFragment = { blockId ->
                        val pending = suggestion ?: return@SuggestPane
                        val selection = pending.selection
                        val fragment = pending.fragment
                        if (selection != null && fragment != null) {
                            scope.launch {
                                suggestBusy = true
                                suggestError = null
                                val failed = session.applySelectionSuggestion(blockId, selection, fragment)
                                suggestError = failed
                                suggestNotice = if (failed == null) {
                                    context.getString(R.string.suggest_fragment_applied)
                                } else {
                                    null
                                }
                                if (failed == null) suggestion = null
                                suggestBusy = false
                            }
                        }
                    },
                    onReject = {
                        suggestion = null
                        suggestError = null
                        suggestNotice = context.getString(R.string.suggest_rejected)
                    }
                )
            },
            qualityPane = {
                val qualityScore = remember(current.blocks, qualityIssues, outlineAnalysis) {
                    dev.ninfenz.mobile.data.QualityScore.compute(
                        issues = qualityIssues,
                        blocks = current.blocks,
                        coverageMissing = outlineAnalysis?.coverage?.writtenFlags?.count { !it }
                    )
                }
                val argumentGraph = remember(current.blocks) {
                    dev.ninfenz.mobile.data.ArgumentGraph.build(current.blocks)
                }
                LaunchedEffect(current.blocks) {
                    provenance = withContext(Dispatchers.IO) {
                        val sources = dev.ninfenz.mobile.data.SourceTextStore(host.context.filesDir).all()
                        if (sources.isEmpty()) {
                            null
                        } else {
                            dev.ninfenz.mobile.data.DraftProvenance.attribute(current.blocks, sources)
                        }
                    }
                }
                QualityPane(
                    styles = styles,
                    fingerprint = styleFingerprint,
                    provenance = provenance,
                    score = qualityScore,
                    argument = argumentGraph,
                    onInduce = { name, sample ->
                        val induced = dev.ninfenz.mobile.data.StyleInduction.induce(
                            sample = sample,
                            id = StyleProfile.styleId(name.trim().ifBlank { "induced" }),
                            name = name
                        )
                        if (induced == null) {
                            qualityError = context.getString(R.string.quality_induce_failed)
                        } else {
                            scope.launch {
                                val saved = withContext(Dispatchers.IO) { styleStore.save(induced) }
                                styles = withContext(Dispatchers.IO) { styleStore.list() }
                                selectedStyle = saved
                                qualityError = null
                                qualityNotice = context.getString(R.string.quality_induce_done, saved.name)
                            }
                        }
                    },
                    reviewBusy = qualityReviewBusy,
                    reviewNote = qualityReviewNote,
                    onReview = {
                        val router = aiRouterNow()
                        if (router == null) {
                            qualityReviewNote = context.getString(R.string.quality_ai_review_unavailable)
                        } else {
                            scope.launch {
                                qualityReviewBusy = true
                                qualityReviewNote = null
                                val text = current.blocks.joinToString("\n") { block ->
                                    (block["text"] as? kotlinx.serialization.json.JsonPrimitive)?.content.orEmpty()
                                }
                                val (note, failed) = dev.ninfenz.mobile.data.AiReview.review(router, text)
                                qualityReviewNote = note ?: (failed ?: context.getString(R.string.quality_ai_review_unavailable))
                                qualityReviewBusy = false
                            }
                        }
                    },
                    selected = selectedStyle,
                    issues = qualityIssues,
                    busy = qualityBusy,
                    stale = qualityCheckedBlocks != null && qualityCheckedBlocks != current?.blocks,
                    error = qualityError,
                    notice = qualityNotice,
                    onSelect = { selectedStyle = it },
                    onCheck = {
                        scope.launch {
                            qualityBusy = true
                            qualityError = null
                            qualityNotice = null
                            val (issues, failed) = session.qualityCheck(selectedStyle)
                            qualityIssues = issues
                            qualityError = failed
                            qualityCheckedBlocks = session.state.value?.blocks
                            qualityBusy = false
                        }
                    },
                    onJump = { blockId ->
                        scrollTarget = blockId
                        pane = EditorPane.BODY
                    },
                    ignored = qualityIgnored,
                    coverage = dev.ninfenz.mobile.data.QualityCoverageCalculator.fromBlocks(current.blocks),
                    onIgnoreCode = { code ->
                        qualityIssues.filter { it.code == code }.forEach { issue ->
                            qualityIgnored = qualityIgnoreStore.ignore(draftId, issue)
                        }
                    },
                    onIgnore = { issue ->
                        qualityIgnored = qualityIgnoreStore.ignore(draftId, issue)
                    },
                    onRestore = { issue ->
                        qualityIgnored = qualityIgnoreStore.restore(draftId, issue)
                    },
                    onApplyStyle = {
                        val profile = selectedStyle
                        qualityCheckedBlocks = null
                        if (profile == null) {
                            qualityError = null
                            qualityNotice = context.getString(R.string.quality_apply_none)
                        } else {
                            val preview = dev.ninfenz.mobile.data.StyleApplier.apply(current.blocks, profile)
                            qualityError = null
                            if (preview.changed) {
                                stylePreview = preview
                            } else {
                                qualityNotice = context.getString(R.string.quality_apply_none)
                            }
                        }
                    },
                    onAutoFix = {
                        val changed = session.applyQualityFix(selectedStyle)
                        qualityError = null
                        qualityNotice = if (changed > 0) {
                            context.getString(R.string.quality_fixed, changed)
                        } else {
                            context.getString(R.string.quality_no_fix)
                        }
                        if (changed > 0) {
                            scope.launch {
                                session.flush()
                                val (issues, failed) = session.qualityCheck(selectedStyle)
                                qualityIssues = issues
                                qualityError = failed
                                qualityCheckedBlocks = session.state.value?.blocks
                            }
                        }
                    },
                    onDeleteStyle = { profile ->
                        scope.launch {
                            withContext(Dispatchers.IO) { styleStore.delete(profile.id) }
                            styles = withContext(Dispatchers.IO) { styleStore.list() }
                            selectedStyle = null
                        }
                    },
                    onSaveStyle = { profile ->
                        scope.launch {
                            val saved = runCatching {
                                withContext(Dispatchers.IO) { styleStore.save(profile) }
                                withContext(Dispatchers.IO) { styleStore.list() }
                            }
                            styles = saved.getOrDefault(styles)
                            selectedStyle = profile
                            qualityNotice = context.getString(R.string.quality_saved, profile.name)
                        }
                    }
                )
            },
            findPane = {
                FindPane(
                    blocks = current.blocks,
                    onReplaceAll = { query, replacement, regex, ignoreCase, wholeWord ->
                        session.replaceAll(query, replacement, regex, ignoreCase, wholeWord)
                    },
                    onSetHeadingLevel = { level -> session.setAllHeadingLevels(level) },
                    onJumpBlock = { blockId -> pendingBlock = blockId },
                    onReplaceFirst = { query, replacement, regex, ignoreCase, wholeWord ->
                        session.replaceFirst(query, replacement, regex, ignoreCase, wholeWord)
                    },
                    initialState = findState,
                    onStateChange = { findState = it },
                    crossResults = crossResults,
                    crossBusy = crossBusy,
                    crossReplaceBusy = crossReplaceBusy,
                    crossReplaceNotice = crossReplaceNotice,
                    onReplaceAllDrafts = { query, replacement, regex, ignoreCase, wholeWord ->
                        scope.launch {
                            crossReplaceBusy = true
                            crossReplaceNotice = null
                            val outcome = runCatching {
                                withContext(Dispatchers.IO) {
                                    crossReplaceService.replaceAll(
                                        query = query,
                                        replacement = replacement,
                                        regex = regex,
                                        ignoreCase = ignoreCase,
                                        wholeWord = wholeWord,
                                        excludeDraftId = draftId
                                    )
                                }
                            }
                            crossReplaceBusy = false
                            crossResults = null
                            val run = outcome.getOrNull()
                            crossReplaceNotice = when {
                                run == null -> context.getString(
                                    R.string.find_cross_replace_error,
                                    outcome.exceptionOrNull()?.message ?: "unknown"
                                )
                                run.failures.isEmpty() -> context.getString(
                                    R.string.find_cross_replace_done,
                                    run.replaced,
                                    run.draftCount
                                )
                                else -> context.getString(
                                    R.string.find_cross_replace_failed,
                                    run.replaced,
                                    run.draftCount,
                                    run.failures.size
                                )
                            }
                        }
                    },
                    forceOffline = findForceOffline,
                    onForceOfflineChange = { findForceOffline = it },
                    onSearchAll = { query, regex, ignoreCase, wholeWord ->
                        scope.launch {
                            crossBusy = true
                            val docs = withContext(Dispatchers.IO) {
                                val catalog = dev.ninfenz.mobile.data.DraftCatalog(host.context.filesDir)
                                val reader = DraftStore(host.context.filesDir)
                                catalog.recent(200).mapNotNull { summary ->
                                    val draft = reader.load(summary.id) ?: return@mapNotNull null
                                    val blocks = (draft["blocks"] as? kotlinx.serialization.json.JsonArray)
                                        ?.mapNotNull { it as? kotlinx.serialization.json.JsonObject }
                                        .orEmpty()
                                    dev.ninfenz.mobile.data.CrossDraftDoc(summary.id, summary.title, blocks)
                                }
                            }
                            val offline = findForceOffline
                            crossResults = withContext(Dispatchers.Default) {
                                if (offline) {
                                    dev.ninfenz.mobile.data.CrossDraftSearch.search(
                                        docs, query, regex, ignoreCase, wholeWord
                                    )
                                } else {
                                    dev.ninfenz.mobile.data.CrossDraftSearch.viaCore(
                                        dev.ninfenz.mobile.core.Core.bridge,
                                        docs, query, regex, ignoreCase, wholeWord
                                    )
                                }
                            }
                            crossBusy = false
                        }
                    },
                    onOpenHit = { hitDraftId, hitBlockId ->
                        host.open(Detail.Editor(hitDraftId, hitBlockId))
                    }
                )
            },
            assemblyPane = {
                AssemblyPane(
                    markdown = assemblyMarkdown,
                    busy = assemblyBusy,
                    error = assemblyError,
                    notice = assemblyNotice,
                    onGenerate = {
                        scope.launch {
                            assemblyBusy = true
                            assemblyError = null
                            assemblyNotice = null
                            val slotValues = slotFills?.fills
                                ?.associate { it.slotId to (slotEdits[it.slotId] ?: it.text) }
                                ?.filterValues { it.isNotBlank() }
                            sectionOptions = session.sectionOptions()
                            val (markdown, failed) = session.assemblePreview(slotValues)
                            assemblyMarkdown = markdown
                            assemblyError = failed
                            assemblyBusy = false
                        }
                    },
                    sections = sectionOptions,
                    sectionResult = sectionRecompute?.markdown,
                    sectionDiff = sectionRecompute?.diff.orEmpty(),
                    sectionOutsideUnchanged = sectionRecompute?.outsideUnchanged ?: true,
                    sectionReused = sectionRecompute?.reused ?: false,
                    lockedSections = lockedSections,
                    onToggleSectionLock = { sectionId ->
                        lockedSections = session.toggleSectionLock(sectionId)
                        sectionStaleHint = null
                        assemblyError = null
                    },
                    sectionStaleHint = sectionStaleHint,
                    onRecomputeSection = { sectionId ->
                        scope.launch {
                            assemblyBusy = true
                            assemblyError = null
                            sectionStaleHint = null
                            val index = sectionOptions.indexOfFirst { it.first == sectionId }
                            val downstream = if (index >= 0) sectionOptions.size - index - 1 else 0
                            val slots = slotFills?.fills
                                ?.associate { it.slotId to (slotEdits[it.slotId] ?: it.text) }
                                ?.filterValues { it.isNotBlank() }
                            val (recompute, failed) = session.assembleSection(sectionId, slots)
                            sectionRecompute = recompute
                            assemblyError = failed
                            if (failed == null && downstream > 0) {
                                sectionStaleHint = host.context.getString(
                                    dev.ninfenz.mobile.R.string.assembly_section_stale_hint, downstream
                                )
                            }
                            assemblyBusy = false
                        }
                    },
                    fills = slotFills,
                    slotValues = slotEdits,
                    slotSpec = session.lastSlotSpec,
                    onSlotValueChange = { slotId, value ->
                        slotEdits = slotEdits.toMutableMap().apply { put(slotId, value) }
                    },
                    onAutoFill = {
                        scope.launch {
                            assemblyBusy = true
                            assemblyError = null
                            val (fills, failed) = session.autoFillSlots()
                            slotFills = fills
                            slotEdits = emptyMap()
                            assemblyError = failed
                            assemblyBusy = false
                        }
                    },
                    onInsertFills = {
                        val fills = slotFills ?: return@AssemblyPane
                        scope.launch {
                            assemblyBusy = true
                            val failed = session.insertFillSummary(fills, slotEdits)
                            assemblyError = failed
                            assemblyBusy = false
                        }
                    },
                    onExport = {
                        scope.launch {
                            assemblyBusy = true
                            assemblyError = null
                            assemblyNotice = null
                            val exportJob = exportJobs.start(draftId)
                            val (dir, failed) = session.exportMarkdownWithImages(assetStore, exportsDir)
                            val artifactPath = dir?.let { out ->
                                File(out, "result.md").takeIf { it.isFile }?.absolutePath
                            }
                            exportJobs.finish(exportJob, failed == null, failed, artifactPath)
                            seriesJobs = withContext(Dispatchers.IO) { jobStore.list() }
                            assemblyNotice = dir?.let {
                                val base = if (session.lastExportSkippedImages > 0) {
                                    val names = session.lastExportSkippedNames
                                    val shown = names.take(3).joinToString(
                                        context.getString(R.string.assembly_skipped_sep)
                                    ) + if (names.size > 3) {
                                        context.getString(R.string.assembly_skipped_more)
                                    } else {
                                        ""
                                    }
                                    context.getString(
                                        R.string.assembly_pane_exported_skipped,
                                        it,
                                        session.lastExportSkippedImages,
                                        shown.ifBlank { "—" }
                                    )
                                } else {
                                    context.getString(R.string.assembly_pane_exported, it)
                                }
                                if (session.lastExportImagesAtEnd > 0) {
                                    base + context.getString(
                                        R.string.assembly_export_at_end,
                                        session.lastExportImagesAtEnd
                                    )
                                } else {
                                    base
                                }
                            }
                            assemblyError = failed
                            assemblyBusy = false
                        }
                    },
                    onExportPreset = { preset ->
                        scope.launch {
                            assemblyBusy = true
                            assemblyError = null
                            assemblyNotice = null
                            val (manifest, failed) = session.exportPreset(preset, exportsDir)
                            assemblyNotice = manifest?.let {
                                context.getString(R.string.assembly_preset_exported, it)
                            }
                            assemblyError = failed
                            assemblyBusy = false
                        }
                    }
                )
            },
            variantsPane = {
                VariantPane(
                    building = variantBusy,
                    error = variantError,
                    notice = variantNotice,
                    variants = variants,
                    fidelity = variantFidelity,
                    onBuild = { forms ->
                        scope.launch {
                            variantBusy = true
                            variantError = null
                            variantNotice = null
                            val (built, failed) = session.buildVariants(forms)
                            if (failed == null) {
                                // B4 V2：多形态一致校验（事实点 + 禁词），只标记不阻断保存。
                                val baseText = current.blocks.joinToString("\n") { block ->
                                    (block["text"] as? kotlinx.serialization.json.JsonPrimitive)?.content.orEmpty()
                                }
                                variantFidelity = dev.ninfenz.mobile.data.VariantFacts.check(
                                    baseText,
                                    built.map { it.kind to dev.ninfenz.mobile.data.VariantOps.plainText(it) },
                                    selectedStyle?.banned.orEmpty()
                                ).associateBy { it.variantId }
                            }
                            variants = built
                            variantError = failed
                            variantBusy = false
                        }
                    },
                    onExport = { variant ->
                        scope.launch {
                            variantError = null
                            variantNotice = null
                            val root = File(File(host.context.filesDir, "exports/editor-variants"), draftId)
                            val (path, failed) = session.exportVariant(variant, root)
                            variantError = failed
                            variantNotice = path?.let { context.getString(R.string.variant_exported, it) }
                        }
                    },
                    onSave = { variant ->
                        scope.launch {
                            val id = session.saveVariantAsDraft(variant)
                            variantNotice = if (id != null) {
                                context.getString(R.string.variant_saved, variant.title)
                            } else {
                                null
                            }
                            variantError = if (id == null) {
                                context.getString(R.string.quick_failed)
                            } else {
                                null
                            }
                        }
                    }
                )
            }
        )
        stylePreview?.let { preview ->
            AlertDialog(
                onDismissRequest = { stylePreview = null },
                title = { Text(stringResource(R.string.quality_apply_preview_title)) },
                text = {
                    Text(
                        stringResource(
                            R.string.quality_apply_preview_body,
                            preview.bannedRemoved,
                            preview.glossaryFixed
                        )
                    )
                },
                confirmButton = {
                    TextButton(
                        onClick = {
                            val profile = selectedStyle
                            stylePreview = null
                            if (profile != null) {
                                val applied = session.applyStyleToDraft(profile)
                                qualityNotice = if (applied.total > 0) {
                                    context.getString(
                                        R.string.quality_applied,
                                        applied.total,
                                        applied.bannedRemoved,
                                        applied.glossaryFixed
                                    )
                                } else {
                                    context.getString(R.string.quality_apply_none)
                                }
                            }
                        },
                        modifier = Modifier.testTag("quality_apply_confirm")
                    ) { Text(stringResource(R.string.quality_apply_confirm)) }
                },
                dismissButton = {
                    TextButton(onClick = { stylePreview = null }) {
                        Text(stringResource(android.R.string.cancel))
                    }
                }
            )
        }
        mergeCandidates?.let { candidates ->
            AlertDialog(
                onDismissRequest = { mergeCandidates = null },
                title = { Text(stringResource(R.string.merge_pick_title)) },
                text = {
                    Column(Modifier.verticalScroll(rememberScrollState())) {
                        mergeError?.let {
                            Text(it, color = androidx.compose.material3.MaterialTheme.colorScheme.error)
                        }
                        if (candidates.isEmpty()) {
                            Text(stringResource(R.string.merge_pick_empty))
                        }
                        candidates.forEach { summary ->
                            TextButton(
                                enabled = !mergeBusy,
                                onClick = {
                                    mergeCandidates = null
                                    scope.launch {
                                        mergeBusy = true
                                        val (result, failed) = session.mergeWithOtherDraft(summary.id)
                                        mergeBusy = false
                                        if (result != null) {
                                            host.open(Detail.Editor(result.draftId))
                                        } else {
                                            mergeError = context.getString(
                                                R.string.merge_failed,
                                                failed ?: ""
                                            )
                                        }
                                    }
                                },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .testTag("merge_pick_" + summary.id)
                            ) { Text(summary.title + " · " + summary.id) }
                        }
                    }
                },
                confirmButton = {
                    TextButton(onClick = { mergeCandidates = null }) {
                        Text(stringResource(android.R.string.cancel))
                    }
                }
            )
        }
    }
}
