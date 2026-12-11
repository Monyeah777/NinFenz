package dev.ninfenz.studio.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.unit.dp
import dev.ninfenz.studio.core.CoreError
import dev.ninfenz.studio.production.ConflictView
import dev.ninfenz.studio.production.SyncService
import dev.ninfenz.studio.ui.ErrorCard
import dev.ninfenz.studio.ui.FileDialogs
import dev.ninfenz.studio.ui.KeyValue
import dev.ninfenz.studio.ui.Notice
import dev.ninfenz.studio.ui.Section
import kotlinx.coroutines.launch
import java.io.File

@Composable
fun SyncScreen() {
    val scope = rememberCoroutineScope()
    val service = remember { SyncService() }
    var projectDir by remember { mutableStateOf<String?>(null) }
    var bundleDir by remember { mutableStateOf<String?>(null) }
    var targetDir by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<CoreError?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var conflictCount by remember { mutableStateOf(0) }
    var zipOutput by remember { mutableStateOf(false) }
    var conflictRows by remember { mutableStateOf<List<ConflictView>>(emptyList()) }
    var editedTexts by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var choices by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var deleteRows by remember { mutableStateOf<List<Pair<String, String>>>(emptyList()) }
    var deleteChoices by remember { mutableStateOf<Map<String, String>>(emptyMap()) }

    fun runDeletePolicy(policy: String) {
        val bundle = bundleDir?.let(::File) ?: return
        val target = targetDir?.let(::File) ?: return
        scope.launch {
            busy = true
            error = null
            try {
                val response = service.importBundle(bundle, target, deletePolicy = policy)
                if (response.ok) {
                    message = if (policy == "delete") "已确认删除远端对象" else "已保留本地并继续"
                    conflictRows = emptyList()
                    conflictCount = 0
                } else {
                    error = response.error
                }
            } finally {
                busy = false
            }
        }
    }

    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Section("1 · 导出同步包（项目目录）") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(enabled = !busy, onClick = {
                    FileDialogs.openDirectory("选择项目目录（含 *.nfproject.json）")?.let { projectDir = it.absolutePath }
                }) { Text("选择项目目录…") }
                OutlinedButton(enabled = !busy, onClick = {
                    if (zipOutput) {
                        FileDialogs.saveFile("输出同步包 zip", "nf-sync.zip", "zip")?.let { bundleDir = it.absolutePath }
                    } else {
                        FileDialogs.openDirectory("选择同步包输出目录")?.let { bundleDir = it.absolutePath }
                    }
                }) { Text(if (zipOutput) "选择输出 zip…" else "选择输出目录…") }
                OutlinedButton(enabled = !busy, onClick = { zipOutput = !zipOutput; bundleDir = null }) {
                    Text(if (zipOutput) "● zip" else "zip")
                }
            }
            projectDir?.let { KeyValue("项目", it) }
            bundleDir?.let { KeyValue("输出", it) }
            Button(enabled = !busy && projectDir != null && bundleDir != null, onClick = {
                val source = projectDir?.let(::File) ?: return@Button
                val out = bundleDir?.let(::File) ?: return@Button
                scope.launch {
                    busy = true
                    error = null
                    message = null
                    try {
                        val response = service.export(source, out, zipOutput)
                        if (response.ok) {
                            message = "同步包已导出：" + out.absolutePath
                        } else {
                            error = response.error
                        }
                    } finally {
                        busy = false
                    }
                }
            }) { Text(if (busy) "处理中…" else "导出同步包") }
            Notice("v1 是显式同步包：收集项目元数据、drafts 下 JSON、assets 下文件；不自动上传/合并。")
        }

        Section("2 · 校验同步包") {
            OutlinedButton(enabled = !busy, onClick = {
                FileDialogs.openDirectory("选择同步包目录")?.let { dir ->
                    bundleDir = dir.absolutePath
                    val response = service.inspect(dir)
                    if (response.ok) {
                        val objects = response.resultObject()?.get("objects")?.toString() ?: "?"
                        message = "同步包校验通过；对象数 " + objects
                        error = null
                    } else {
                        error = response.error
                    }
                }
            }) { Text("选择并校验…") }
            bundleDir?.let { KeyValue("同步包", it) }
        }

        Section("3 · 导入 / 合并 / 写回") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(enabled = !busy, onClick = {
                    FileDialogs.openDirectory("选择目标项目目录")?.let { targetDir = it.absolutePath }
                }) { Text("选择目标目录…") }
            }
            bundleDir?.let { KeyValue("同步包", it) }
            targetDir?.let { KeyValue("目标", it) }
            Button(enabled = !busy && bundleDir != null && targetDir != null, onClick = {
                val bundle = bundleDir?.let(::File) ?: return@Button
                val target = targetDir?.let(::File) ?: return@Button
                scope.launch {
                    busy = true
                    error = null
                    message = null
                    try {
                        val response = service.importBundle(bundle, target)
                        val result = response.resultObject()
                        val merge = result?.get("merge") as? kotlinx.serialization.json.JsonObject
                        val ok = merge?.let { dev.ninfenz.studio.core.J.optBool(it, "ok") } ?: false
                        val conflicts = merge?.let { (it["conflicts"] as? kotlinx.serialization.json.JsonArray)?.size } ?: 0
                        conflictRows = service.conflictViews(response)
                        conflictCount = conflictRows.size
                        choices = emptyMap()
                        val deleteArray = result?.get("delete_conflicts") as? kotlinx.serialization.json.JsonArray
                        deleteRows = deleteArray?.mapNotNull { row ->
                            val c = row as? kotlinx.serialization.json.JsonObject ?: return@mapNotNull null
                            val kind = c["kind"]?.toString()?.trim('"') ?: return@mapNotNull null
                            val id = c["id"]?.toString()?.trim('"') ?: return@mapNotNull null
                            kind to id
                        } ?: emptyList()
                        deleteChoices = emptyMap()
                        message = when {
                            response.error != null -> response.error!!.message
                            ok -> "合并完成并写回：" + target.absolutePath
                            deleteRows.isNotEmpty() -> "检测到 ${deleteRows.size} 个删除/编辑冲突，未写回；选择保留或删除。"
                            else -> "检测到 $conflicts 个冲突，未写回；选择整包策略。"
                        }
                        if (response.error != null) error = response.error
                    } finally {
                        busy = false
                    }
                }
            }) { Text(if (busy) "处理中…" else "合并并写回（无冲突时）") }
            if (conflictCount > 0) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(enabled = !busy, onClick = {
                        val bundle = bundleDir?.let(::File) ?: return@Button
                        val target = targetDir?.let(::File) ?: return@Button
                        scope.launch {
                            busy = true
                            error = null
                            try {
                                val response = service.importBundle(bundle, target, "local")
                                if (response.ok) {
                                    message = "已按“保留本地”解决冲突并写回"
                                    conflictCount = 0
                                } else {
                                    error = response.error
                                }
                            } finally {
                                busy = false
                            }
                        }
                    }) { Text("冲突全部保留本地") }
                    OutlinedButton(enabled = !busy, onClick = {
                        val bundle = bundleDir?.let(::File) ?: return@OutlinedButton
                        val target = targetDir?.let(::File) ?: return@OutlinedButton
                        scope.launch {
                            busy = true
                            error = null
                            try {
                                val response = service.importBundle(bundle, target, "remote")
                                if (response.ok) {
                                    message = "已按“远端覆盖”解决冲突并写回"
                                    conflictCount = 0
                                } else {
                                    error = response.error
                                }
                            } finally {
                                busy = false
                            }
                        }
                    }) { Text("冲突全部用远端") }
                }
                Notice("整包策略只用于当前冲突；下面可按对象选择。")
            }
            if (conflictRows.isNotEmpty()) {
                for (row in conflictRows) {
                    val key = "${row.kind}:${row.id}"
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(key, modifier = Modifier.weight(1f))
                        for (choice in listOf("local", "remote")) {
                            OutlinedButton(enabled = !busy, onClick = {
                                choices = choices + (key to choice)
                            }) {
                                Text((if (choices[key] == choice) "● " else "") + choice)
                            }
                        }
                    }
                    for (block in row.blocks) {
                        Text("BASE", style = MaterialTheme.typography.labelSmall)
                        Text(block.base.take(240), style = MaterialTheme.typography.bodySmall)
                        Text("LOCAL", style = MaterialTheme.typography.labelSmall)
                        Text(block.local.take(240), style = MaterialTheme.typography.bodySmall)
                        Text("REMOTE", style = MaterialTheme.typography.labelSmall)
                        Text(block.remote.take(240), style = MaterialTheme.typography.bodySmall)
                        if (row.kind == "draft" && block.blockId.isNotBlank()) {
                            val editKey = row.id + ":" + block.blockId
                            OutlinedTextField(
                                value = editedTexts[editKey] ?: block.local,
                                onValueChange = { editedTexts = editedTexts + (editKey to it) },
                                label = { Text("合并文本（保存后选 local）") },
                                modifier = Modifier.fillMaxWidth(),
                                minLines = 2,
                            )
                            OutlinedButton(enabled = !busy, onClick = {
                                val target = targetDir?.let(::File) ?: return@OutlinedButton
                                scope.launch {
                                    busy = true
                                    error = null
                                    val response = service.editLocalDraftBlock(
                                        target, row.id, block.blockId,
                                        editedTexts[editKey] ?: block.local
                                    )
                                    message = if (response.ok) "已保存合并文本到本地；请选 local 并应用" else null
                                    error = response.error
                                    busy = false
                                }
                            }) { Text("保存合并文本") }
                        }
                    }
                }
                Button(enabled = !busy && choices.size == conflictRows.size, onClick = {
                    val bundle = bundleDir?.let(::File) ?: return@Button
                    val target = targetDir?.let(::File) ?: return@Button
                    scope.launch {
                        busy = true
                        error = null
                        try {
                            val response = service.importBundle(bundle, target, choices = choices)
                            val merge = response.resultObject()?.get("merge") as? kotlinx.serialization.json.JsonObject
                            val ok = merge?.let { dev.ninfenz.studio.core.J.optBool(it, "ok") } ?: false
                            if (response.ok && ok) {
                                message = "已按逐项选择写回"
                                conflictRows = emptyList()
                                conflictCount = 0
                            } else {
                                error = response.error
                                message = "仍有未解决冲突；检查 merge 选择或改用 local/remote"
                            }
                        } finally {
                            busy = false
                        }
                    }
                }) { Text("应用逐项选择") }
            }
            if (deleteRows.isNotEmpty()) {
                for ((kind, id) in deleteRows) {
                    val key = "$kind:$id"
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("删除冲突 $key", modifier = Modifier.weight(1f))
                        OutlinedButton(enabled = !busy, onClick = {
                            deleteChoices = deleteChoices + (key to "keep")
                        }) { Text((if (deleteChoices[key] == "keep") "● " else "") + "保留本地") }
                        OutlinedButton(enabled = !busy, onClick = {
                            deleteChoices = deleteChoices + (key to "delete")
                        }) { Text((if (deleteChoices[key] == "delete") "● " else "") + "确认删除") }
                    }
                }
                Button(enabled = !busy && deleteChoices.size == deleteRows.size, onClick = {
                    val bundle = bundleDir?.let(::File) ?: return@Button
                    val target = targetDir?.let(::File) ?: return@Button
                    scope.launch {
                        busy = true
                        error = null
                        try {
                            val response = service.importBundle(bundle, target, deleteChoices = deleteChoices)
                            if (response.ok) {
                                message = "已按逐对象删除选择写回"
                                deleteRows = emptyList()
                                conflictCount = 0
                            } else {
                                error = response.error
                            }
                        } finally {
                            busy = false
                        }
                    }
                }) { Text("应用删除选择") }
            }
            if (conflictRows.isEmpty() && deleteRows.isEmpty()) {
                Notice("同 id 两边都改会产生冲突；无冲突时自动写回。")
            }
        }

        error?.let { ErrorCard(it) }
        if (error?.message?.contains("删除/编辑冲突") == true) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(enabled = !busy, onClick = { runDeletePolicy("keep") }) { Text("保留本地并继续") }
                OutlinedButton(enabled = !busy, onClick = { runDeletePolicy("delete") }) { Text("确认删除远端对象") }
            }
        }
        message?.let { Notice(it) }
        Text("v1 同步包：导出、校验、无冲突导入写回；删除/编辑可选保留或确认删除；Android 端未接。", style = MaterialTheme.typography.bodySmall)
    }
}
