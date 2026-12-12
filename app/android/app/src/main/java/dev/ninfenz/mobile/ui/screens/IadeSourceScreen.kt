package dev.ninfenz.mobile.ui.screens

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.IadeLocalDocument
import dev.ninfenz.mobile.data.IadeSourceStore
import dev.ninfenz.mobile.data.IadeSyncExporter
import dev.ninfenz.mobile.data.IadeSyncImporter
import dev.ninfenz.mobile.data.PdfTextImporter
import dev.ninfenz.mobile.share.ShareExporter
import dev.ninfenz.mobile.data.UriIo
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.EmptyState
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun IadeSourceScreen(filesDir: File, onBack: () -> Unit, onOpenWorkbench: (() -> Unit)? = null) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val store = remember { IadeSourceStore(filesDir, pdfExtractor = { file -> PdfTextImporter.extract(context, file) }) }
    var docs by remember { mutableStateOf(store.documents()) }
    var selected by remember { mutableStateOf<IadeLocalDocument?>(null) }
    var annotation by remember { mutableStateOf("") }
    var message by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }

    val syncPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri: Uri? ->
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            busy = true
            val target = File(context.cacheDir, "iade-sync-import.json")
            if (!withContext(Dispatchers.IO) { UriIo.copyTo(context, uri, target) }) {
                message = context.getString(R.string.iade_review_failed)
            } else {
                val (count, error) = withContext(Dispatchers.IO) { IadeSyncImporter(store).import(target) }
                docs = store.documents()
                message = error ?: context.getString(R.string.iade_source_sync_imported, count)
            }
            busy = false
        }
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris: List<Uri> ->
        if (uris.isEmpty()) return@rememberLauncherForActivityResult
        scope.launch {
            busy = true
            var imported = 0
            var last: IadeLocalDocument? = null
            var failure: String? = null
            for (uri in uris.take(200)) {
                val name = UriIo.displayName(context, uri) ?: "source"
                val safe = name.replace(Regex("[^A-Za-z0-9._-]"), "_").trim('_').ifBlank { "source" }
                val target = File(context.cacheDir, "iade-" + safe)
                val copied = withContext(Dispatchers.IO) { UriIo.copyTo(context, uri, target) }
                if (!copied) { failure = context.getString(R.string.iade_review_failed); continue }
                val (doc, error) = withContext(Dispatchers.IO) { store.import(target) }
                if (doc != null) { imported++; last = doc } else if (error != null) failure = error
            }
            if (last != null) selected = last
            docs = store.documents()
            message = failure ?: context.getString(R.string.iade_source_imported, imported)
            busy = false
        }
    }

    NfScaffold(title = stringResource(R.string.iade_source_title), onBack = onBack) {
        onOpenWorkbench?.let {
            OutlinedButton(
                modifier = Modifier.fillMaxWidth().height(44.dp),
                onClick = it
            ) { Text(stringResource(R.string.workbench_title)) }
        }
        Button(
            enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(48.dp),
            onClick = { picker.launch(arrayOf("text/*", "application/pdf", "application/json")) }
        ) { Text(stringResource(R.string.iade_source_import)) }
        OutlinedButton(
            enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(48.dp),
            onClick = { syncPicker.launch(arrayOf("application/json", "text/*")) }
        ) { Text(stringResource(R.string.iade_source_sync_import)) }
        message?.let { Notice(it, Tone.INFO) }
        if (docs.isEmpty()) {
            EmptyState(stringResource(R.string.iade_source_empty))
            return@NfScaffold
        }
        for (doc in docs) {
            Text(
                (if (selected?.id == doc.id) "● " else "○ ") + doc.name,
                modifier = Modifier.fillMaxWidth().clickable { selected = doc }.padding(vertical = 6.dp),
                style = NfType.body
            )
        }
        val doc = selected ?: return@NfScaffold
        OutlinedButton(enabled = !busy, onClick = {
            val file = IadeSyncExporter(filesDir, store).export()
            if (file == null) {
                message = context.getString(R.string.iade_review_failed)
            } else {
                ShareExporter.launchChooser(
                    context,
                    ShareExporter.shareFileIntent(context, file, "application/json", "IADE sync"),
                    context.getString(R.string.iade_source_sync_export)
                )
            }
        }) { Text(stringResource(R.string.iade_source_sync_export)) }
        OutlinedButton(enabled = !busy, onClick = {
            val json = store.reviewJson(doc.id)
            if (json == null) {
                message = context.getString(R.string.iade_review_failed)
            } else {
                val file = ShareExporter.writeSharedFile(context, "iade-review-" + doc.id.take(8), "json", json)
                ShareExporter.launchChooser(
                    context,
                    ShareExporter.shareFileIntent(context, file, "application/json", "IADE review"),
                    context.getString(R.string.iade_source_export)
                )
            }
        }) { Text(stringResource(R.string.iade_source_export)) }
        for ((blockId, text) in store.blocks(doc).take(200)) {
            CardBox(title = blockId) {
                Text(text.take(400), style = NfType.body)
                OutlinedButton(enabled = !busy, onClick = {
                    scope.launch {
                        busy = true
                        store.addAnnotation(doc.id, blockId, annotation.ifBlank { context.getString(R.string.iade_source_default_annotation) })
                        annotation = ""
                        message = context.getString(R.string.iade_source_saved)
                        busy = false
                    }
                }) { Text(stringResource(R.string.iade_source_save)) }
            }
        }
        OutlinedTextField(
            value = annotation,
            onValueChange = { annotation = it },
            label = { Text(stringResource(R.string.iade_source_annotation)) },
            modifier = Modifier.fillMaxWidth(),
            minLines = 2,
        )
    }
}
