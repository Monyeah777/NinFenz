package dev.ninfenz.mobile.ui.screens

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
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
import dev.ninfenz.mobile.data.IadeReview
import dev.ninfenz.mobile.data.IadeReviewService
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
fun IadeReviewScreen(filesDir: File, onBack: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val service = remember { IadeReviewService(filesDir) }
    var review by remember { mutableStateOf<IadeReview?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri: Uri? ->
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            busy = true
            val target = File(context.cacheDir, "iade-review.json")
            val copied = withContext(Dispatchers.IO) { UriIo.copyTo(context, uri, target) }
            if (!copied) {
                message = context.getString(R.string.iade_review_failed)
            } else {
                val (parsed, error) = withContext(Dispatchers.IO) { service.import(target) }
                review = parsed
                message = error
            }
            busy = false
        }
    }

    NfScaffold(title = stringResource(R.string.iade_review_title), onBack = onBack) {
        Button(
            enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(48.dp),
            onClick = { picker.launch(arrayOf("application/json", "text/plain")) }
        ) { Text(stringResource(R.string.iade_review_import)) }
        message?.let { Notice(it, Tone.INFO) }
        val current = review
        if (current == null) {
            EmptyState(stringResource(R.string.iade_review_empty))
            return@NfScaffold
        }
        for (candidate in current.candidates) {
            CardBox(title = candidate.kind) {
                Text("#" + (candidate.index + 1) + " · " + candidate.kind + " · " + candidate.confidence + "%", style = NfType.meta)
                Text(candidate.text, style = NfType.body)
                Text("block: " + candidate.blockId, style = NfType.meta)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(enabled = !busy, onClick = {
                        review = current.copy(candidates = current.candidates.map {
                            if (it.index == candidate.index) it.copy(decision = "accepted") else it
                        })
                    }) { Text(stringResource(R.string.iade_review_accept)) }
                    OutlinedButton(enabled = !busy, onClick = {
                        review = current.copy(candidates = current.candidates.map {
                            if (it.index == candidate.index) it.copy(decision = "rejected") else it
                        })
                    }) { Text(stringResource(R.string.iade_review_reject)) }
                    Text(candidate.decision, style = NfType.meta)
                }
            }
        }
        Button(enabled = !busy, onClick = {
            val latest = review ?: return@Button
            scope.launch {
                busy = true
                val ok = withContext(Dispatchers.IO) { service.save(latest) }
                message = if (ok) context.getString(R.string.iade_review_saved) else context.getString(R.string.iade_review_failed)
                busy = false
            }
        }) { Text(stringResource(R.string.iade_review_saved)) }
        OutlinedButton(enabled = !busy, onClick = {
            val latest = review ?: return@OutlinedButton
            val file = service.export(latest)
            if (file == null) {
                message = context.getString(R.string.iade_review_failed)
            } else {
                ShareExporter.launchChooser(
                    context,
                    ShareExporter.shareFileIntent(context, file, "application/json", "IADE accepted candidates"),
                    context.getString(R.string.iade_review_export)
                )
            }
        }) { Text(stringResource(R.string.iade_review_export)) }
    }
}
