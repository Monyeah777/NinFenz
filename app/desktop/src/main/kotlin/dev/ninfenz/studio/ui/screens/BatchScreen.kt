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
import dev.ninfenz.studio.production.BatchItem
import dev.ninfenz.studio.production.BatchResult
import dev.ninfenz.studio.production.BatchService
import dev.ninfenz.studio.ui.ErrorCard
import dev.ninfenz.studio.ui.FileDialogs
import dev.ninfenz.studio.ui.KeyValue
import dev.ninfenz.studio.ui.Notice
import dev.ninfenz.studio.ui.Section
import kotlinx.coroutines.launch
import java.io.File

@Composable
fun BatchScreen() {
    val scope = rememberCoroutineScope()
    val service = remember { BatchService() }
    var files by remember { mutableStateOf<List<File>>(emptyList()) }
    var outDir by remember { mutableStateOf<String?>(null) }
    var format by remember { mutableStateOf("md") }
    var seriesTitle by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<CoreError?>(null) }
    var results by remember { mutableStateOf<List<BatchResult>>(emptyList()) }

    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Section("1 · 批量输入") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(enabled = !busy, onClick = {
                    files = files + FileDialogs.openFiles("选择批量输入", "md", "markdown", "txt", "docx", "pdf", "epub")
                }) { Text("添加文件…") }
                OutlinedButton(enabled = !busy && files.isNotEmpty(), onClick = { files = emptyList(); results = emptyList() }) { Text("清空") }
            }
            if (files.isEmpty()) {
                Notice("尚未选择文件；每项独立导入→装配→导出，失败不阻断其余。")
            } else {
                for ((i, file) in files.withIndex()) {
                    KeyValue("${i + 1}", file.absolutePath)
                }
            }
        }

        Section("2 · 输出") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(enabled = !busy, onClick = {
                    val dir = FileDialogs.openDirectory("选择批量输出根目录")
                    if (dir != null) outDir = dir.absolutePath
                }) { Text("选择输出目录…") }
                for (f in listOf("md", "docx", "zip", "json")) {
                    OutlinedButton(enabled = !busy, onClick = { format = f }) {
                        Text((if (format == f) "● " else "") + f)
                    }
                }
            }
            outDir?.let { KeyValue("输出根目录", it) }
            OutlinedTextField(
                value = seriesTitle,
                onValueChange = { seriesTitle = it },
                label = { Text("系列名（可选；填写后写 series.json）") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true
            )
            Button(enabled = !busy && files.isNotEmpty() && outDir != null, onClick = {
                val root = PathOrNull(outDir) ?: return@Button
                scope.launch {
                    busy = true
                    error = null
                    results = emptyList()
                    try {
                        results = service.run(files.map { BatchItem(it) }, root, format, seriesTitle.ifBlank { null })
                    } finally {
                        busy = false
                    }
                }
            }) { Text(if (busy) "批量处理中…" else "开始批量") }
        }

        Section("3 · 结果") {
            if (results.isEmpty()) {
                Text("尚无结果。", style = MaterialTheme.typography.bodySmall)
            } else {
                val ok = results.count { it.ok }
                KeyValue("成功/失败", "$ok / ${results.size - ok}")
                for (result in results) {
                    Notice((if (result.ok) "OK " else "FAIL ") + result.item.file.name + " · " + result.message)
                }
            }
            error?.let { ErrorCard(it) }
        }
    }
}

private fun PathOrNull(text: String?): File? = if (text.isNullOrBlank()) null else File(text)
