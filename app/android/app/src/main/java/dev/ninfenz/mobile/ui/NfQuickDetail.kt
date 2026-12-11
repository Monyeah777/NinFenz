package dev.ninfenz.mobile.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.res.stringResource
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.AppMode
import dev.ninfenz.mobile.data.AppPrefs
import dev.ninfenz.mobile.data.DraftCatalog
import dev.ninfenz.mobile.data.DraftStore
import dev.ninfenz.mobile.data.DraftSummary
import dev.ninfenz.mobile.data.QuickCards
import dev.ninfenz.mobile.data.QuickCardsLoader
import dev.ninfenz.mobile.data.QuickProjectEnvelope
import dev.ninfenz.mobile.data.QuickSession
import dev.ninfenz.mobile.data.QuickState
import dev.ninfenz.mobile.ui.screens.QuickScreen
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull

@Composable
internal fun NfQuickDetail(host: NfShellHost, topLevel: Boolean = false) {
    val session = remember {
        QuickSession(
            DraftStore(host.context.filesDir),
            envelope = QuickProjectEnvelope(host.context.filesDir, packs = { host.packs.packs })
        )
    }
    val state by session.state.collectAsState()
    var styles by remember { mutableStateOf(emptyList<dev.ninfenz.mobile.data.StyleProfile>()) }
    LaunchedEffect(host.context.filesDir) {
        styles = withContext(Dispatchers.IO) {
            dev.ninfenz.mobile.data.StyleStore(host.context.filesDir).list()
        }
    }
    val scope = rememberCoroutineScope()
    val library = remember { DraftCatalog(host.context.filesDir) }
    val prefs = remember { AppPrefs(host.context) }
    var mode by remember { mutableStateOf(prefs.appMode) }
    var recent by remember { mutableStateOf(emptyList<DraftSummary>()) }
    var cards by remember { mutableStateOf<QuickCards?>(null) }
    LaunchedEffect(Unit) {
        if (session.state.value is QuickState.Idle) {
            prefs.quickLastDraftId?.let { id -> session.restore(id) }
        }
    }
    LaunchedEffect(state) {
        (state as? QuickState.Done)?.let { done ->
            (done.draft["id"] as? kotlinx.serialization.json.JsonPrimitive)?.content?.let { id ->
                if (id.isNotBlank()) prefs.quickLastDraftId = id
            }
        }
        recent = withContext(Dispatchers.IO) { library.recent() }
        val projectId = (state as? QuickState.Done)?.projectId
        cards = if (projectId == null) null else withContext(Dispatchers.IO) {
            QuickCardsLoader.load(host.context.filesDir, projectId, host.packs.packs)
        }
    }
    var lastRunText by rememberSaveable { mutableStateOf("") }
    var job by remember { mutableStateOf<Job?>(null) }
    QuickScreen(
        state = state,
        onRun = { text ->
            lastRunText = text
            job = scope.launch { session.run("", text) }
        },
        onRunMulti = { sources ->
            job = scope.launch {
                session.runMulti(
                    "",
                    sources.map { (name, text) -> dev.ninfenz.mobile.data.MultiSourceDraft.Source(name, text) }
                )
            }
        },
        onRebuild = { text ->
            val id = (state as? QuickState.Done)?.draft
                ?.let { it["id"] as? kotlinx.serialization.json.JsonPrimitive }
                ?.content
            if (id != null) {
                job = scope.launch { session.rebuildFromSource(id, text) }
            }
        },
        styles = styles,
        onRunWithStyle = { text, style ->
            lastRunText = text
            job = scope.launch { session.run("", text, style) }
        },
        onRunChapters = { sources ->
            job = scope.launch {
                val result = session.runChapters(
                    "",
                    sources.map { (name, text) -> dev.ninfenz.mobile.data.MultiSourceDraft.Source(name, text) }
                )
                host.toast(
                    host.context.getString(
                        dev.ninfenz.mobile.R.string.quick_chapters_done,
                        result.draftIds.size,
                        result.failed
                    )
                )
            }
        },
        onRetryAssemble = {
            job = scope.launch { session.retryAssemble() }
        },
        onCancel = { job?.cancel() },
        onRetry = {
            if (lastRunText.isNotBlank()) {
                job = scope.launch { session.run("", lastRunText) }
            }
        },
        onReset = {
            prefs.quickLastDraftId = null
            session.reset()
        },
        onOpenReader = { draft ->
            val id = draft.idString()
            if (!id.isNullOrBlank()) host.open(dev.ninfenz.mobile.ui.shell.Detail.Reader(id))
        },
        onEdit = { draft ->
            val id = draft.idString()
            if (!id.isNullOrBlank()) host.open(dev.ninfenz.mobile.ui.shell.Detail.Editor(id))
        },
        recentDrafts = recent,
        onOpenDraft = { id -> host.open(dev.ninfenz.mobile.ui.shell.Detail.Editor(id)) },
        onStartFromSource = { host.open(dev.ninfenz.mobile.ui.shell.Detail.Import) },
        onStartFromTemplate = { host.open(dev.ninfenz.mobile.ui.shell.Detail.Templates) },
        onRead = {
            recent.firstOrNull()?.let { host.open(dev.ninfenz.mobile.ui.shell.Detail.Reader(it.id)) }
                ?: host.select(dev.ninfenz.mobile.ui.shell.TopDestination.LIBRARY)
        },
        onPublish = { host.open(dev.ninfenz.mobile.ui.shell.Detail.ExportCenter) },
        onAgent = { host.open(dev.ninfenz.mobile.ui.shell.Detail.Agent) },
        manualMode = prefs.manualMode,
        cards = cards,
        onOpenProject = { id -> host.open(dev.ninfenz.mobile.ui.shell.Detail.Project(id)) },
        onOpenSpec = { id -> host.open(dev.ninfenz.mobile.ui.shell.Detail.Author(id)) },
        onOpenGraph = { host.open(dev.ninfenz.mobile.ui.shell.Detail.Graph) },
        onOpenModules = {
            cards?.let { host.open(dev.ninfenz.mobile.ui.shell.Detail.Pack(it.packId, it.packVersion)) }
        },
        onOpenAssets = { host.open(dev.ninfenz.mobile.ui.shell.Detail.UnifiedLibrary) },
        mode = mode,
        onCycleMode = {
            mode = when (mode) {
                AppMode.QUICK -> AppMode.STUDIO
                AppMode.STUDIO -> AppMode.EXPERT
                AppMode.EXPERT -> AppMode.QUICK
            }
            host.setMode(mode)
        },
        onBack = if (topLevel) null else ({ host.back() })
    )
}

private fun JsonObject.idString(): String? = (this["id"] as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull
