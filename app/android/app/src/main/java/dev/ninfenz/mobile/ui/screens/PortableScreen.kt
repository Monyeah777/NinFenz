package dev.ninfenz.mobile.ui.screens

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import dev.ninfenz.mobile.data.PortableExport
import dev.ninfenz.mobile.data.PortablePreview
import dev.ninfenz.mobile.data.PortableTransfer
import dev.ninfenz.mobile.data.SyncExportService
import dev.ninfenz.mobile.data.SyncImportService
import dev.ninfenz.mobile.data.UriIo
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.share.ShareExporter
import dev.ninfenz.mobile.ui.theme.NfSpacing
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * C9 便携迁移：断网可用，全程本地。
 * 导出 = 项目 + 偏好打成 nf-portable zip；导入 = 选 zip → 预览冲突 → 保留/覆盖后解包。
 */
@Composable
fun PortableScreen(
    filesDir: File,
    onBack: () -> Unit,
    transfer: PortableTransfer? = null,
    onOpenReview: (() -> Unit)? = null,
    onOpenSource: (() -> Unit)? = null
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val ops = remember(filesDir) { transfer ?: PortableTransfer(filesDir) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    var exported by remember { mutableStateOf<PortableExport?>(null) }
    var pendingZip by remember { mutableStateOf<File?>(null) }
    var preview by remember { mutableStateOf<PortablePreview?>(null) }
    var overwrite by remember { mutableStateOf(false) }
    var syncMessage by remember { mutableStateOf<String?>(null) }
    var pendingSyncZip by remember { mutableStateOf<File?>(null) }
    var syncConflictItems by remember { mutableStateOf<List<dev.ninfenz.mobile.data.SyncConflictItem>>(emptyList()) }
    var syncChoices by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var syncEditTexts by remember { mutableStateOf<Map<String, String>>(emptyMap()) }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            busy = true
            error = null
            notice = null
            val target = File(context.cacheDir, "portable-import.zip")
            val copied = withContext(Dispatchers.IO) { UriIo.copyTo(context, uri, target) }
            if (!copied) {
                error = context.getString(R.string.portable_zip_missing)
                busy = false
                return@launch
            }
            val (result, failed) = ops.preview(target)
            preview = result
            pendingZip = if (result != null) target else null
            error = failed
            overwrite = false
            busy = false
        }
    }

    val syncPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            busy = true
            syncMessage = null
            val target = File(context.cacheDir, "sync-import.zip")
            val copied = withContext(Dispatchers.IO) { UriIo.copyTo(context, uri, target) }
            if (!copied) {
                syncMessage = context.getString(R.string.sync_import_failed)
                busy = false
                return@launch
            }
            val (result, failed) = SyncImportService(filesDir).import(target)
            syncMessage = when {
                failed != null -> failed
                result == null -> context.getString(R.string.sync_import_failed)
                result.conflicts > 0 -> context.getString(R.string.sync_import_conflicts, result.conflicts)
                else -> context.getString(R.string.sync_imported, result.imported)
            }
            pendingSyncZip = if (result != null && result.conflicts > 0) target else null
            syncConflictItems = result?.conflictItems ?: emptyList()
            syncChoices = emptyMap()
            busy = false
        }
    }

    NfScaffold(title = stringResource(R.string.portable_title), onBack = onBack) {
        Column(modifier = Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
            Text(stringResource(R.string.portable_hint), style = NfType.meta)
            error?.let { Notice(it, Tone.ERROR) }
            notice?.let { Notice(it, Tone.INFO) }

            Button(
                enabled = !busy,
                modifier = Modifier.fillMaxWidth().height(48.dp),
                onClick = {
                    scope.launch {
                        busy = true
                        error = null
                        notice = null
                        val (result, failed) = ops.export()
                        exported = result
                        error = failed ?: if (result?.zipPath == null && result?.manifestSha256.isNullOrBlank()) {
                            context.getString(R.string.portable_export_failed)
                        } else {
                            null
                        }
                        if (result != null && result.zipPath != null) {
                            notice = context.getString(
                                R.string.portable_exported,
                                result.zipPath,
                                result.projects
                            )
                        }
                        busy = false
                    }
                }
            ) { Text(stringResource(if (busy) R.string.portable_busy else R.string.portable_export)) }

            exported?.let { result ->
                CardBox(title = stringResource(R.string.portable_exported_title)) {
                    result.zipPath?.let { Text(it, style = NfType.meta) }
                    Text(stringResource(R.string.portable_manifest, result.manifestSha256), style = NfType.meta)
                    Text(stringResource(R.string.portable_projects, result.projects), style = NfType.meta)
                }
            }

            Button(
                enabled = !busy,
                modifier = Modifier.fillMaxWidth().height(48.dp),
                onClick = { picker.launch(arrayOf("application/zip", "application/octet-stream")) }
            ) { Text(stringResource(R.string.portable_import)) }

            Text(stringResource(R.string.sync_export_title), style = NfType.sectionTitle)
            Text(stringResource(R.string.sync_export_hint), style = NfType.meta)
            Button(
                enabled = !busy,
                modifier = Modifier.fillMaxWidth().height(48.dp),
                onClick = {
                    scope.launch {
                        busy = true
                        syncMessage = null
                        val project = ops.projectFiles().firstOrNull()
                        if (project == null) {
                            syncMessage = context.getString(R.string.sync_export_no_project)
                            busy = false
                            return@launch
                        }
                        val (result, failed) = SyncExportService(filesDir).export(project, ShareExporter.sharedDir(context))
                        if (result == null) {
                            syncMessage = failed ?: context.getString(R.string.sync_export_failed)
                        } else {
                            syncMessage = context.getString(R.string.sync_export_done, result.file.name, result.objects)
                            ShareExporter.launchChooser(
                                context,
                                ShareExporter.shareFileIntent(context, result.file, "application/zip", "NF sync bundle"),
                                context.getString(R.string.sync_export_action)
                            )
                        }
                        busy = false
                    }
                }
            ) { Text(context.getString(R.string.sync_export_action)) }
            OutlinedButton(
                enabled = !busy,
                modifier = Modifier.fillMaxWidth().height(48.dp),
                onClick = { syncPicker.launch(arrayOf("application/zip", "application/octet-stream")) }
            ) { Text(stringResource(R.string.sync_import)) }
            onOpenReview?.let { openReview ->
                OutlinedButton(
                    enabled = !busy,
                    modifier = Modifier.fillMaxWidth().height(48.dp),
                    onClick = openReview
                ) { Text(stringResource(R.string.iade_review_open)) }
            }
            onOpenSource?.let { openSource ->
                OutlinedButton(
                    enabled = !busy,
                    modifier = Modifier.fillMaxWidth().height(48.dp),
                    onClick = openSource
                ) { Text(stringResource(R.string.iade_source_open)) }
            }
            pendingSyncZip?.let { zip ->
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    Button(
                        enabled = !busy,
                        onClick = {
                            scope.launch {
                                busy = true
                                val (result, failed) = SyncImportService(filesDir).import(zip, "local")
                                syncMessage = failed ?: context.getString(R.string.sync_imported, result?.imported ?: 0)
                                pendingSyncZip = null
                                busy = false
                            }
                        }
                    ) { Text(stringResource(R.string.sync_keep_local)) }
                    Button(
                        enabled = !busy,
                        onClick = {
                            scope.launch {
                                busy = true
                                val (result, failed) = SyncImportService(filesDir).import(zip, "remote")
                                syncMessage = failed ?: context.getString(R.string.sync_imported, result?.imported ?: 0)
                                pendingSyncZip = null
                                busy = false
                            }
                        }
                    ) { Text(stringResource(R.string.sync_use_remote)) }
                }
            }
            if (syncConflictItems.isNotEmpty()) {
                for (item in syncConflictItems) {
                    val key = "${item.kind}:${item.id}"
                    Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                        Text(key, modifier = Modifier.weight(1f), style = NfType.meta)
                        TextButton(onClick = { syncChoices = syncChoices + (key to "local") }) {
                            Text((if (syncChoices[key] == "local") "● " else "") + stringResource(R.string.sync_keep_local))
                        }
                        TextButton(onClick = { syncChoices = syncChoices + (key to "remote") }) {
                            Text((if (syncChoices[key] == "remote") "● " else "") + stringResource(R.string.sync_use_remote))
                        }
                    }
                    for (block in item.blocks) {
                        Text("BASE: " + block.base.take(120), style = NfType.meta)
                        Text("LOCAL: " + block.local.take(120), style = NfType.meta)
                        Text("REMOTE: " + block.remote.take(120), style = NfType.meta)
                        if (item.kind == "draft" && block.blockId.isNotBlank()) {
                            val editKey = item.id + ":" + block.blockId
                            OutlinedTextField(
                                value = syncEditTexts[editKey] ?: block.local,
                                onValueChange = { syncEditTexts = syncEditTexts + (editKey to it) },
                                label = { Text(stringResource(R.string.sync_merge_text)) },
                                modifier = Modifier.fillMaxWidth(),
                                minLines = 2,
                            )
                            TextButton(enabled = !busy, onClick = {
                                scope.launch {
                                    busy = true
                                    val (ok, error) = withContext(Dispatchers.IO) {
                                        SyncImportService(filesDir).editLocalDraftBlock(
                                            item.id, block.blockId, syncEditTexts[editKey] ?: block.local
                                        )
                                    }
                                    syncMessage = error ?: if (ok) context.getString(R.string.sync_save_merge) else context.getString(R.string.sync_import_failed)
                                    busy = false
                                }
                            }) { Text(stringResource(R.string.sync_save_merge)) }
                        }
                    }
                }
                Button(
                    enabled = !busy && syncChoices.size == syncConflictItems.size,
                    onClick = {
                        val zip = pendingSyncZip ?: return@Button
                        scope.launch {
                            busy = true
                            val (result, failed) = SyncImportService(filesDir).import(zip, choices = syncChoices)
                            syncMessage = failed ?: context.getString(R.string.sync_imported, result?.imported ?: 0)
                            pendingSyncZip = null
                            syncConflictItems = emptyList()
                            busy = false
                        }
                    }
                ) { Text(stringResource(R.string.sync_apply_choices)) }
            }
            syncMessage?.let { Notice(it, Tone.INFO) }
        }
    }

    pendingZip?.let { zip ->
        val current = preview
        AlertDialog(
            onDismissRequest = { pendingZip = null; preview = null },
            title = { Text(stringResource(R.string.portable_import_title)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    Text(
                        stringResource(
                            R.string.portable_import_preview,
                            current?.projects ?: 0,
                            current?.conflicts?.size ?: 0
                        ),
                        style = NfType.meta
                    )
                    if (current != null && current.hasConflicts) {
                        Text(
                            stringResource(R.string.portable_import_conflicts, current.conflicts.joinToString("、")),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.error
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                            FilterChip(
                                selected = !overwrite,
                                onClick = { overwrite = false },
                                label = { Text(stringResource(R.string.portable_keep)) }
                            )
                            FilterChip(
                                selected = overwrite,
                                onClick = { overwrite = true },
                                label = { Text(stringResource(R.string.portable_overwrite)) }
                            )
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(
                    enabled = !busy,
                    onClick = {
                        scope.launch {
                            busy = true
                            error = null
                            notice = null
                            val (result, failed) = ops.import(zip, overwrite)
                            error = failed
                            if (result != null) {
                                notice = context.getString(
                                    R.string.portable_imported,
                                    result.imported,
                                    result.overwritten.size,
                                    result.skipped.size
                                )
                            }
                            pendingZip = null
                            preview = null
                            busy = false
                        }
                    }
                ) { Text(stringResource(R.string.portable_import_action)) }
            },
            dismissButton = {
                TextButton(onClick = { pendingZip = null; preview = null }) {
                    Text(stringResource(android.R.string.cancel))
                }
            }
        )
    }
}
