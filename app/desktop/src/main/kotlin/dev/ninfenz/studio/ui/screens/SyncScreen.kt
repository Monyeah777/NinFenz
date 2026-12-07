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
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<CoreError?>(null) }
    var message by remember { mutableStateOf<String?>(null) }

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
                    FileDialogs.openDirectory("选择同步包输出目录")?.let { bundleDir = it.absolutePath }
                }) { Text("选择输出目录…") }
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
                        val response = service.export(source, out)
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

        error?.let { ErrorCard(it) }
        message?.let { Notice(it) }
        Text("合并/冲突写回尚未接 UI；当前桌面只做 v1 同步包导出与校验。", style = MaterialTheme.typography.bodySmall)
    }
}
