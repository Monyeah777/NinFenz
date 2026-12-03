package dev.ninfenz.mobile.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import dev.ninfenz.mobile.data.DraftStore
import dev.ninfenz.mobile.data.ReaderState
import dev.ninfenz.mobile.data.ReaderStateStore
import dev.ninfenz.mobile.ui.screens.ReaderScreen
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
internal fun NfReaderDetail(host: NfShellHost, draftId: String) {
    val store = remember { DraftStore(host.context.filesDir) }
    val states = remember { ReaderStateStore(host.context.filesDir) }
    var markdown by remember(draftId) { mutableStateOf<String?>(null) }
    var prefs by remember(draftId) { mutableStateOf(states.load(draftId) ?: ReaderState(draftId)) }
    LaunchedEffect(draftId) {
        markdown = withContext(Dispatchers.IO) {
            val draft = store.load(draftId) ?: return@withContext ""
            runCatching { (store.assemble(draft)["markdown"] as? kotlinx.serialization.json.JsonPrimitive)?.content }.getOrNull().orEmpty()
        }
    }
    ReaderScreen(
        markdown = markdown ?: "",
        state = prefs,
        onFontScale = { scale ->
            prefs = prefs.copy(fontScale = scale)
            states.save(prefs)
        },
        onEdit = { host.open(dev.ninfenz.mobile.ui.shell.Detail.Editor(draftId)) },
        onBack = { host.back() }
    )
}
