package dev.ninfenz.mobile.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import dev.ninfenz.mobile.data.DraftStore
import dev.ninfenz.mobile.data.MarkdownOutline
import dev.ninfenz.mobile.data.ReaderState
import dev.ninfenz.mobile.data.ReaderStateStore
import dev.ninfenz.mobile.data.ShareCardModel
import dev.ninfenz.mobile.data.SharePreset
import dev.ninfenz.mobile.data.ShareRedactor
import dev.ninfenz.mobile.share.ShareCardRenderer
import dev.ninfenz.mobile.share.ShareExporter
import dev.ninfenz.mobile.ui.screens.ReaderScreen
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
internal fun NfReaderDetail(host: NfShellHost, draftId: String) {
    val store = remember { DraftStore(host.context.filesDir) }
    val states = remember { ReaderStateStore(host.context.filesDir) }
    var markdown by remember(draftId) { mutableStateOf<String?>(null) }
    var draftTitle by remember(draftId) { mutableStateOf("") }
    var prefs by remember(draftId) { mutableStateOf(states.load(draftId) ?: ReaderState(draftId)) }
    val shareHistory = remember {
        dev.ninfenz.mobile.data.ShareHistoryStore(
            host.context.filesDir,
            ShareExporter.sharedDir(host.context)
        )
    }
    var canUndoShare by remember {
        mutableStateOf(shareHistory.load().any { !it.path.isNullOrBlank() })
    }
    LaunchedEffect(draftId) {
        markdown = withContext(Dispatchers.IO) {
            val draft = store.load(draftId) ?: return@withContext ""
            draftTitle = (draft["title"] as? kotlinx.serialization.json.JsonPrimitive)?.content.orEmpty()
            runCatching { (store.assemble(draft)["markdown"] as? kotlinx.serialization.json.JsonPrimitive)?.content }
                .getOrNull().orEmpty()
        }
    }
    androidx.compose.runtime.key(draftId) {
        ReaderScreen(
            markdown = markdown ?: "",
            state = prefs,
            onFontScale = { scale ->
                prefs = prefs.copy(fontScale = scale)
                states.save(prefs)
            },
            onEdit = { host.open(dev.ninfenz.mobile.ui.shell.Detail.Editor(draftId)) },
            onBack = { host.back() },
            onTheme = { theme ->
                prefs = prefs.copy(theme = theme)
                states.save(prefs)
            },
            canUndoShare = canUndoShare,
            onUndoShare = {
                val undone = shareHistory.undoLast()
                canUndoShare = shareHistory.load().any { !it.path.isNullOrBlank() }
                host.toast(
                    host.context.getString(
                        if (undone != null) {
                            dev.ninfenz.mobile.R.string.share_undo_done
                        } else {
                            dev.ninfenz.mobile.R.string.share_undo_none
                        }
                    )
                )
            },
            onBookmarks = { list ->
                prefs = prefs.copy(bookmarks = list)
                states.save(prefs)
            },
            onPosition = { index, total ->
                val percent = ((index + 1) * 100 / total.coerceAtLeast(1)).coerceIn(0, 100)
                if (prefs.position != index || prefs.percent != percent) {
                    prefs = prefs.copy(position = index, percent = percent)
                    states.save(prefs)
                }
            },
            onShareSelection = { text ->
                val safe = ShareRedactor.redact(text)
                val intent = ShareExporter.shareTextIntent(
                    safe,
                    host.context.getString(dev.ninfenz.mobile.R.string.reader_share)
                )
                ShareExporter.launchChooser(
                    host.context,
                    intent,
                    host.context.getString(dev.ninfenz.mobile.R.string.reader_share)
                )
            },
            onShareText = { preset, maxChars ->
                val safe = ShareRedactor.redact(markdown ?: "")
                val text = SharePreset.render(preset, draftTitle, safe, maxChars)
                val intent = ShareExporter.shareTextIntent(
                    text,
                    host.context.getString(dev.ninfenz.mobile.R.string.reader_share)
                )
                ShareExporter.launchChooser(
                    host.context,
                    intent,
                    host.context.getString(dev.ninfenz.mobile.R.string.reader_share)
                )
            },
            onShareFile = {
                val safe = ShareRedactor.redact(markdown ?: "")
                val file = ShareExporter.writeSharedFile(
                    host.context,
                    "nf-reader-" + draftId,
                    "md",
                    safe
                )
                shareHistory.record("file", draftTitle, file.absolutePath)
                canUndoShare = true
                val intent = ShareExporter.shareFileIntent(
                    host.context,
                    file,
                    "text/markdown",
                    draftTitle
                )
                ShareExporter.launchChooser(
                    host.context,
                    intent,
                    host.context.getString(dev.ninfenz.mobile.R.string.reader_share)
                )
            },
            onShareCard = {
                val safe = ShareRedactor.redact(markdown ?: "")
                val heading = MarkdownOutline.headings(safe).firstOrNull()?.title
                    ?: host.context.getString(dev.ninfenz.mobile.R.string.reader_share_card_default_title)
                val card = ShareCardModel.from(safe, heading)
                val file = ShareCardRenderer.render(
                    host.context,
                    card,
                    host.context.getString(dev.ninfenz.mobile.R.string.share_watermark_default)
                )
                shareHistory.record("card", heading, file.absolutePath)
                canUndoShare = true
                val intent = ShareExporter.shareFileIntent(host.context, file, "image/png", heading)
                ShareExporter.launchChooser(
                    host.context,
                    intent,
                    host.context.getString(dev.ninfenz.mobile.R.string.reader_share)
                )
            }
        )
    }
}
