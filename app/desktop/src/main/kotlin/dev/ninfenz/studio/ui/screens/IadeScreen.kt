package dev.ninfenz.studio.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.isCtrlPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.unit.dp
import dev.ninfenz.studio.production.IadeAnnotation
import dev.ninfenz.studio.production.IadeBlock
import dev.ninfenz.studio.production.IadeDocument
import dev.ninfenz.studio.production.IadeAssetService
import dev.ninfenz.studio.production.IadeCatalogService
import dev.ninfenz.studio.production.IadeCcosLocalExecutor
import dev.ninfenz.studio.production.IadeCcosResultService
import dev.ninfenz.studio.production.IadeCcosTaskService
import dev.ninfenz.studio.production.IadeImportSession
import dev.ninfenz.studio.production.IadeCheckService
import dev.ninfenz.studio.production.IadeSearchHit
import dev.ninfenz.studio.production.IadeBackupService
import dev.ninfenz.studio.production.IadeBundleExporter
import dev.ninfenz.studio.production.IadeSyncImporter
import dev.ninfenz.studio.production.IadeReceiptService
import dev.ninfenz.studio.production.IadeSigningService
import dev.ninfenz.studio.production.IadeService
import dev.ninfenz.studio.production.IadeSource
import dev.ninfenz.studio.ui.FileDialogs
import dev.ninfenz.studio.ui.Section
import java.io.File
import kotlinx.coroutines.launch

private fun studioHome(): File {
    val candidates = listOf(
        File(System.getProperty("user.home"), "NFStudio"),
        File(System.getProperty("user.dir"), ".nf-studio-data"),
    )
    for (dir in candidates) {
        try {
            dir.mkdirs()
            val probe = File.createTempFile("nf-studio-probe", ".tmp", dir)
            probe.delete()
            return dir
        } catch (_: Throwable) {
            // try next
        }
    }
    return File(System.getProperty("user.dir"), ".nf-studio-data").apply { mkdirs() }
}

@Composable
fun IadeScreen() {
    var epoch by remember { mutableStateOf(0) }
    key(epoch) {
        IadeScreenBody(onRestored = { epoch++ })
    }
}

@Composable
private fun IadeScreenBody(onRestored: () -> Unit) {
    val home = remember { studioHome() }
    val service = remember { IadeService(home) }
    val assets = remember { IadeAssetService(home, service) }
    val catalog = remember { IadeCatalogService(home) }
    val checks = remember { IadeCheckService(service) }
    val ccos = remember { IadeCcosTaskService(service, home) }
    val ccosResults = remember { IadeCcosResultService(service, home) }
    val signing = remember { IadeSigningService(home) }
    val receipts = remember { IadeReceiptService(home, signing) }
    val syncImporter = remember { IadeSyncImporter(service) }
    val bundleExporter = remember { IadeBundleExporter(service) }
    val backup = remember { IadeBackupService(home) }
    val localExecutor = remember { IadeCcosLocalExecutor(home) }
    val scope = rememberCoroutineScope()
    var sources by remember { mutableStateOf(service.sources()) }
    var selectedSource by remember { mutableStateOf<IadeSource?>(null) }
    var document by remember { mutableStateOf<IadeDocument?>(null) }
    var blocks by remember { mutableStateOf<List<IadeBlock>>(emptyList()) }
    var selectedBlock by remember { mutableStateOf<IadeBlock?>(null) }
    var annotations by remember { mutableStateOf<List<IadeAnnotation>>(emptyList()) }
    var annotationText by remember { mutableStateOf("") }
    var blockEdit by remember { mutableStateOf("") }
    var lastBlockEdit by remember { mutableStateOf<Pair<String, String>?>(null) }
    var lastDeletedAnnotation by remember { mutableStateOf<dev.ninfenz.studio.production.IadeAnnotation?>(null) }
    var historyVersion by remember { mutableStateOf(0) }
    var confirmDelete by remember { mutableStateOf<IadeDocument?>(null) }
    var confirmRestore by remember { mutableStateOf<File?>(null) }
    var licenseTarget by remember { mutableStateOf<IadeSource?>(null) }
    var licenseStatusEdit by remember { mutableStateOf("") }
    var licenseTierEdit by remember { mutableStateOf("") }
    var licenseTextEdit by remember { mutableStateOf("") }
    var collapsedHeadings by remember { mutableStateOf<Set<String>>(emptySet()) }
    val searchFocus = remember { FocusRequester() }
    var message by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var searchQuery by remember { mutableStateOf("") }
    var searchHits by remember { mutableStateOf<List<IadeSearchHit>>(emptyList()) }
    var selectedBlockIds by remember { mutableStateOf<List<String>>(emptyList()) }
    val importSession = remember { IadeImportSession() }
    var iadeStage by remember { mutableStateOf(IadeImportSession.Stage.EMPTY) }

    LaunchedEffect(selectedBlock?.id) {
        blockEdit = selectedBlock?.text ?: ""
    }

    fun open(source: IadeSource) {
        importSession.open(source)
        selectedSource = source
        val doc = service.document(source.id)
        document = doc
        blocks = doc?.let(service::blocks) ?: emptyList()
        selectedBlock = blocks.firstOrNull()
        annotations = service.annotations(source.id)
        if (doc != null) importSession.preview()
        iadeStage = importSession.stage
    }

    Column(
        modifier = Modifier.fillMaxSize().onPreviewKeyEvent { event ->
            if (event.type == KeyEventType.KeyDown && event.isCtrlPressed && event.key == Key.K) {
                searchFocus.requestFocus(); true
            } else false
        },
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = !busy, onClick = {
                val file = FileDialogs.openFile("导入本地资料", "md", "txt", "pdf", "docx", "html", "csv", "json")
                    ?: return@Button
                scope.launch {
                    busy = true
                    message = null
                    val response = service.import(file!!)
                    if (!response.ok) {
                        message = response.error?.message ?: "导入失败"
                    } else {
                        sources = service.sources()
                        sources.firstOrNull { it.name == file.name }?.let(::open)
                        message = "已导入：" + file.name
                    }
                    busy = false
                }
            }) { Text("导入本地资料") }
            OutlinedButton(enabled = !busy, onClick = {
                val response = service.loadSample()
                sources = service.sources()
                message = if (response.ok) "已载入示例（演示数据，非真实研究）" else (response.error?.message ?: "载入示例失败")
            }) { Text("载入示例") }
            OutlinedButton(enabled = !busy, onClick = {
                val dir = FileDialogs.openDirectory("导入文件夹") ?: return@OutlinedButton
                scope.launch {
                    busy = true
                    val (count, errors) = service.importFolder(dir)
                    sources = service.sources()
                    message = "导入 " + count + " 个文件" + if (errors.isEmpty()) "" else "；失败 " + errors.size
                    busy = false
                }
            }) { Text("导入文件夹") }
            OutlinedButton(enabled = !busy, onClick = {
                val file = FileDialogs.saveFile("导出 IADE 备份", "iade-backup.zip", "zip") ?: return@OutlinedButton
                val response = backup.export(file)
                message = if (response.ok) "备份已导出（含 SQLite/CAS，不含私钥）" else (response.error?.message ?: "备份失败")
            }) { Text("导出备份") }
            OutlinedButton(enabled = !busy, onClick = {
                val file = FileDialogs.openFile("恢复 IADE 备份", "zip") ?: return@OutlinedButton
                confirmRestore = file
            }) { Text("恢复备份") }
            OutlinedButton(enabled = !busy, onClick = {
                val file = FileDialogs.saveFile("导出 IADE 同步包", "iade-sync.json", "json") ?: return@OutlinedButton
                val response = bundleExporter.export(file)
                message = if (response.ok) "同步包已导出" else (response.error?.message ?: "导出失败")
            }) { Text("导出同步包") }
            OutlinedButton(enabled = !busy, onClick = {
                val file = FileDialogs.openFile("导入 IADE 同步包", "json") ?: return@OutlinedButton
                val response = syncImporter.import(file)
                sources = service.sources()
                message = if (response.ok) "同步包已导入" else (response.error?.message ?: "同步失败")
            }) { Text("导入同步包") }
            OutlinedButton(enabled = !busy, onClick = {
                sources = service.sources()
                message = "已刷新供给库"
            }) { Text("刷新") }
            OutlinedButton(enabled = !busy, onClick = {
                importSession.reset()
                iadeStage = importSession.stage
                message = "导入会话已重置；已保存资料未删除"
            }) { Text("重置会话") }
            message?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(
                value = searchQuery,
                onValueChange = { searchQuery = it },
                label = { Text("搜索块（Ctrl+K）") },
                modifier = Modifier.weight(1f).focusRequester(searchFocus),
                singleLine = true,
            )
            OutlinedButton(enabled = searchQuery.isNotBlank(), onClick = {
                searchHits = service.searchHits(searchQuery.trim())
            }) { Text("搜索") }
            OutlinedButton(enabled = !busy && document != null, onClick = {
                val doc = document ?: return@OutlinedButton
                val chosen = blocks.filter { it.id in selectedBlockIds }.ifEmpty { selectedBlock?.let { listOf(it) } ?: emptyList() }
                val out = FileDialogs.openDirectory("导出 CCOS 任务") ?: return@OutlinedButton
                val response = ccos.write(doc, chosen, out)
                message = if (response.ok) "已导出 CCOS 任务（无密钥，不自动发布）" else (response.error?.message ?: "导出任务失败")
            }) { Text("导出 CCOS 任务") }
            OutlinedButton(enabled = !busy && document != null, onClick = {
                val doc = document ?: return@OutlinedButton
                val chosen = blocks.filter { it.id in selectedBlockIds }.ifEmpty { selectedBlock?.let { listOf(it) } ?: emptyList() }
                val response = checks.check(doc, chosen)
                val result = response.resultObject()
                val ready = result?.get("ready")?.toString() == "true"
                val n = (result?.get("issues") as? kotlinx.serialization.json.JsonArray)?.size ?: 0
                message = if (response.ok) {
                    if (ready) "预检通过" else "预检：$n 个问题（许可/标注/选择）"
                } else (response.error?.message ?: "预检失败")
            }) { Text("预检") }
            OutlinedButton(enabled = !busy && document != null && selectedBlockIds.isNotEmpty(), onClick = {
                val doc = document ?: return@OutlinedButton
                val out = FileDialogs.openDirectory("保存资产到目录") ?: return@OutlinedButton
                val response = assets.create(doc, blocks.filter { it.id in selectedBlockIds }, out)
                message = if (response.ok) "已保存并签名（本地 Ed25519）" else (response.error?.message ?: "保存资产失败")
            }) { Text("保存并签名资产") }
            OutlinedButton(enabled = !busy, onClick = {
                val manifest = FileDialogs.openFile("校验资产 manifest", "json") ?: return@OutlinedButton
                val response = assets.verify(manifest)
                message = if (response.ok) {
                    val signed = response.resultObject()?.get("signed")?.toString() == "true"
                    if (signed) "资产摘要与签名标记校验通过" else "资产摘要通过，但仍是 UNSIGNED"
                } else (response.error?.message ?: "校验失败")
            }) { Text("校验资产") }
            OutlinedButton(enabled = !busy, onClick = {
                val out = FileDialogs.openDirectory("导出资产目录") ?: return@OutlinedButton
                val response = catalog.export(out)
                message = if (response.ok) "已导出 catalog.json（仅门禁通过的资产）" else (response.error?.message ?: "导出目录失败")
            }) { Text("导出资产目录") }
            OutlinedButton(enabled = !busy, onClick = {
                val response = catalog.build()
                val included = response.resultObject()?.get("included")?.toString() ?: "?"
                val blocked = response.resultObject()?.get("blocked")?.toString() ?: "?"
                message = if (response.ok) "目录已生成：收录 $included，阻断 $blocked（未签名/许可未清）" else (response.error?.message ?: "目录生成失败")
            }) { Text("生成目录（门禁）") }
            OutlinedButton(enabled = !busy && document != null && selectedBlockIds.isNotEmpty(), onClick = {
                val doc = document ?: return@OutlinedButton
                val out = FileDialogs.openDirectory("导出选中块") ?: return@OutlinedButton
                scope.launch {
                    busy = true
                    val response = service.exportBlocks(doc, selectedBlockIds.mapNotNull { id -> blocks.firstOrNull { it.id == id } }, out)
                    message = if (response.ok) "已导出 ${selectedBlockIds.size} 个块" else (response.error?.message ?: "导出失败")
                    busy = false
                }
            }) { Text("导出选中（" + selectedBlockIds.size + "）") }
            OutlinedButton(enabled = !busy && document != null, onClick = {
                val doc = document ?: return@OutlinedButton
                val out = FileDialogs.openDirectory("导出标注 CSV") ?: return@OutlinedButton
                val response = service.exportAnnotations(doc, out)
                message = if (response.ok) "已导出标注 CSV" else (response.error?.message ?: "导出标注失败")
            }) { Text("导出标注 CSV") }
        }

        Row(modifier = Modifier.fillMaxSize(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Column(modifier = Modifier.weight(0.28f).fillMaxSize().verticalScroll(rememberScrollState())) {
                Section("供给库") {
                    if (sources.isEmpty()) Text("把本地文件拖进这里之前，先用“导入本地资料”。")
                    for (source in sources) {
                        val selected = selectedSource?.id == source.id
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text(
                                (if (selected) "● " else "") + source.name,
                                modifier = Modifier.weight(1f).clickable { open(source) }.padding(vertical = 6.dp),
                                style = if (selected) MaterialTheme.typography.titleSmall else MaterialTheme.typography.bodyMedium
                            )
                            TextButton(onClick = {
                                licenseTarget = source
                                licenseStatusEdit = source.licenseStatus
                                licenseTierEdit = source.tier
                                licenseTextEdit = source.license
                            }) { Text("许可") }
                        }
                        Text(source.textDigest.take(12) + "… · " + source.licenseStatus + "/" + source.tier, style = MaterialTheme.typography.labelSmall)
                    }
                }
            }

            Column(modifier = Modifier.weight(0.44f).fillMaxSize().verticalScroll(rememberScrollState())) {
                if (searchHits.isNotEmpty()) {
                    Section("搜索结果") {
                        for (hit in searchHits) {
                            Text(
                                "[" + hit.documentName + "] " + hit.block.text.take(160),
                                modifier = Modifier.fillMaxWidth().clickable {
                                    sources.firstOrNull { it.id == hit.documentId }?.let { source ->
                                        open(source)
                                        selectedBlock = blocks.firstOrNull { it.id == hit.block.id }
                                    }
                                }.padding(vertical = 4.dp),
                                style = MaterialTheme.typography.bodySmall
                            )
                        }
                    }
                }
                val docForOutline = document
                if (docForOutline != null) {
                    val outline = service.outline(docForOutline)
                    if (outline.isNotEmpty()) {
                        Section("大纲") {
                            for (heading in outline) {
                                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                    Text(
                                        (if (heading.id in collapsedHeadings) "▸ " else "▾ ") +
                                            "  ".repeat(heading.level.coerceAtLeast(1) - 1) + "§ " + heading.text.take(100),
                                        modifier = Modifier.weight(1f).clickable { selectedBlock = heading }.padding(vertical = 2.dp),
                                        style = MaterialTheme.typography.bodySmall
                                    )
                                    TextButton(onClick = {
                                        collapsedHeadings = if (heading.id in collapsedHeadings) {
                                            collapsedHeadings - heading.id
                                        } else collapsedHeadings + heading.id
                                    }) { Text(if (heading.id in collapsedHeadings) "展开" else "折叠") }
                                }
                            }
                        }
                    }
                }
                Section(document?.name ?: "语义块") {
                    if (document == null) Text("选择左侧资料后显示段落块。")
                    document?.let { doc ->
                        OutlinedButton(enabled = !busy, onClick = {
                            val response = service.rebuildDocument(doc)
                            if (response.ok) {
                                document = service.document(doc.id)
                                message = "文档快照已从块重建（覆盖快照，不改原始文件）"
                            } else {
                                message = response.error?.message ?: "重建失败"
                            }
                        }) { Text("重建文档快照") }
                        TextButton(enabled = !busy, onClick = { confirmDelete = doc }) { Text("删除资料") }
                    }
                    val visibleBlocks = buildList {
                        var hiddenAt: Int? = null
                        for (block in blocks) {
                            if (block.kind == "heading" && hiddenAt != null && block.level <= hiddenAt) hiddenAt = null
                            if (hiddenAt == null && block.kind == "heading" && block.id in collapsedHeadings) {
                                hiddenAt = block.level
                                continue
                            }
                            if (hiddenAt == null) add(block)
                        }
                    }
                    for (block in visibleBlocks) {
                        val selected = selectedBlock?.id == block.id
                        Text(
                            (if (block.id in selectedBlockIds) "● " else "○ ") + "[" + block.kind + "] " + block.text,
                            modifier = Modifier.fillMaxWidth().clickable {
                                selectedBlock = block
                                selectedBlockIds = if (block.id in selectedBlockIds) selectedBlockIds - block.id else selectedBlockIds + block.id
                            }.padding(vertical = 4.dp),
                            style = if (selected) MaterialTheme.typography.bodyMedium else MaterialTheme.typography.bodySmall
                        )
                    }
                }
            }

            Column(modifier = Modifier.weight(0.28f).fillMaxSize().verticalScroll(rememberScrollState())) {
                Section("本机签名") {
                    Text("公钥指纹 " + signing.fingerprint().take(24) + "…", style = MaterialTheme.typography.labelSmall)
                    Text("只证明本机签名，不是第三方身份背书。", style = MaterialTheme.typography.labelSmall)
                    TextButton(enabled = !busy, onClick = {
                        val out = FileDialogs.saveFile("导出本机公钥", "nf-iade-public-key.txt", "txt") ?: return@TextButton
                        out.writeText("fingerprint: " + signing.fingerprint() + "\npublic_key: " + signing.publicKeyBase64() + "\n", Charsets.UTF_8)
                        message = "已导出本机公钥"
                    }) { Text("导出公钥") }
                    document?.let { doc ->
                        val digest = service.source(doc.id)?.textDigest
                        if (digest != null) {
                            TextButton(enabled = !busy, onClick = {
                                val response = receipts.create(digest, "iade.document.export", "local")
                                message = if (response.ok) "已生成回执（本机签名）" else (response.error?.message ?: "回执失败")
                            }) { Text("生成回执") }
                        }
                    }
                }
                Section("装配托盘") {
                    if (selectedBlockIds.isEmpty()) Text("在中间点块加入装配。", style = MaterialTheme.typography.bodySmall)
                    for (id in selectedBlockIds) {
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text(id, modifier = Modifier.weight(1f), style = MaterialTheme.typography.labelSmall)
                            TextButton(onClick = {
                                val index = selectedBlockIds.indexOf(id)
                                if (index > 0) {
                                    selectedBlockIds = selectedBlockIds.toMutableList().apply {
                                        removeAt(index); add(index - 1, id)
                                    }
                                }
                            }) { Text("↑") }
                            TextButton(onClick = {
                                val index = selectedBlockIds.indexOf(id)
                                if (index in 0 until selectedBlockIds.size - 1) {
                                    selectedBlockIds = selectedBlockIds.toMutableList().apply {
                                        removeAt(index); add(index + 1, id)
                                    }
                                }
                            }) { Text("↓") }
                            TextButton(onClick = { selectedBlockIds = selectedBlockIds - id }) { Text("移除") }
                        }
                    }
                }
                Section("反向标注") {
                    val block = selectedBlock
                    if (block == null) {
                        Text("先选中一个语义块。")
                    } else {
                        OutlinedTextField(
                            value = blockEdit,
                            onValueChange = { blockEdit = it },
                            label = { Text("编辑块") },
                            modifier = Modifier.fillMaxWidth(),
                            minLines = 3,
                        )
                        OutlinedButton(enabled = !busy && blockEdit.isNotBlank(), onClick = {
                            val previous = blocks.firstOrNull { it.id == block.id }?.text ?: ""
                            val ok = service.updateBlock(block.id, blockEdit)
                            if (ok) {
                                lastBlockEdit = block.id to previous
                                blocks = document?.let(service::blocks) ?: blocks
                                historyVersion++
                                message = "块已更新（本地）"
                            }
                        }) { Text("保存块修改") }
                        lastBlockEdit?.let { (id, previous) ->
                            TextButton(enabled = !busy, onClick = {
                                if (service.updateBlock(id, previous)) {
                                    blocks = document?.let(service::blocks) ?: blocks
                                    lastBlockEdit = null
                                    historyVersion++
                                    message = "已撤销块修改"
                                }
                            }) { Text("撤销块修改") }
                        }
                        val history = service.blockHistory(block.id)
                        if (history.isNotEmpty()) {
                            Text("历史（最近 " + minOf(3, history.size) + " 条）", style = MaterialTheme.typography.labelSmall)
                            for (entry in history.take(3)) {
                                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                    Text(entry.oldText.take(60), modifier = Modifier.weight(1f), style = MaterialTheme.typography.labelSmall)
                                    TextButton(enabled = !busy, onClick = {
                                        if (service.updateBlock(block.id, entry.oldText)) {
                                            blocks = document?.let(service::blocks) ?: blocks
                                            blockEdit = entry.oldText
                                            historyVersion++
                                            message = "已恢复历史版本"
                                        }
                                    }) { Text("恢复") }
                                }
                            }
                        }
                        Text("证据候选（启发式）", style = MaterialTheme.typography.labelMedium)
                        for (candidate in service.evidenceCandidates(block)) {
                            Text("· " + candidate, style = MaterialTheme.typography.bodySmall)
                        }
                        OutlinedTextField(
                            value = annotationText,
                            onValueChange = { annotationText = it },
                            label = { Text("标注/待核") },
                            modifier = Modifier.fillMaxWidth(),
                            minLines = 2,
                        )
                        OutlinedButton(enabled = !busy, onClick = {
                            val out = FileDialogs.openDirectory("导出到目录") ?: return@OutlinedButton
                            scope.launch {
                                busy = true
                                val response = service.exportBlock(document!!, block, out)
                                message = if (response.ok) "已导出当前块" else (response.error?.message ?: "导出失败")
                                busy = false
                            }
                        }) { Text("导出当前块") }
                        Button(enabled = !busy && annotationText.isNotBlank(), onClick = {
                            val ok = service.addAnnotation(document!!.id, block.id, annotationText)
                            if (ok) {
                                annotations = service.annotations(document!!.id)
                                annotationText = ""
                            }
                        }) { Text("保存标注") }
                        Text("已保存 " + annotations.size + " 条", style = MaterialTheme.typography.labelSmall)
                        lastDeletedAnnotation?.let { deleted ->
                            TextButton(onClick = {
                                service.addAnnotation(deleted.documentId, deleted.blockId, deleted.text, deleted.kind)
                                annotations = service.annotations(document!!.id)
                                lastDeletedAnnotation = null
                            }) { Text("撤销删除标注") }
                        }
                        for (annotation in annotations.takeLast(8)) {
                            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text("· " + annotation.text, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                                TextButton(onClick = {
                                    lastDeletedAnnotation = annotation
                                    service.deleteAnnotation(annotation.id)
                                    annotations = service.annotations(document!!.id)
                                }) { Text("删除") }
                            }
                        }
                    }
                }
            }
        }
    }

    confirmRestore?.let { file ->
        AlertDialog(
            onDismissRequest = { confirmRestore = null },
            title = { Text("恢复 IADE 备份？") },
            text = { Text("会覆盖当前本地 IADE 库；当前库会移到 .iade-before-restore-*，不删除原文件。") },
            confirmButton = {
                TextButton(enabled = !busy, onClick = {
                    busy = true
                    val response = backup.restore(file) { service.close() }
                    message = if (response.ok) "备份已恢复；已重载本地库" else (response.error?.message ?: "恢复失败")
                    confirmRestore = null
                    busy = false
                    onRestored()
                }) { Text("确认恢复") }
            },
            dismissButton = { TextButton(onClick = { confirmRestore = null }) { Text("取消") } }
        )
    }

    confirmDelete?.let { doc ->
        AlertDialog(
            onDismissRequest = { confirmDelete = null },
            title = { Text("删除本地资料？") },
            text = { Text("会删除该资料、块、标注、历史与索引；原始文件不动。CAS 对象可能残留。") },
            confirmButton = {
                TextButton(onClick = {
                    service.deleteDocument(doc)
                    sources = service.sources()
                    document = null
                    blocks = emptyList()
                    annotations = emptyList()
                    selectedBlock = null
                    selectedBlockIds = emptyList()
                    confirmDelete = null
                    message = "资料已从本地库删除（原始文件未动）"
                }) { Text("删除") }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = null }) { Text("取消") } }
        )
    }

    licenseTarget?.let { source ->
        AlertDialog(
            onDismissRequest = { licenseTarget = null },
            title = { Text("编辑许可") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedTextField(value = licenseStatusEdit, onValueChange = { licenseStatusEdit = it }, label = { Text("license_status") }, singleLine = true)
                    OutlinedTextField(value = licenseTierEdit, onValueChange = { licenseTierEdit = it }, label = { Text("tier") }, singleLine = true)
                    OutlinedTextField(value = licenseTextEdit, onValueChange = { licenseTextEdit = it }, label = { Text("license（实际许可）") }, singleLine = true)
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    service.setLicense(source.id, licenseStatusEdit.trim(), licenseTierEdit.trim(), licenseTextEdit.trim())
                    sources = service.sources()
                    licenseTarget = null
                    message = "许可信息已更新（本地）"
                }) { Text("保存") }
            },
            dismissButton = { TextButton(onClick = { licenseTarget = null }) { Text("取消") } }
        )
    }
}
