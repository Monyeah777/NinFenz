package dev.ninfenz.studio.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import dev.ninfenz.studio.core.J
import dev.ninfenz.studio.production.ProductionService
import dev.ninfenz.studio.production.TemplateLibrary
import dev.ninfenz.studio.ui.ErrorCard
import dev.ninfenz.studio.ui.FileDialogs
import dev.ninfenz.studio.ui.KeyValue
import dev.ninfenz.studio.ui.Mono
import dev.ninfenz.studio.ui.Notice
import dev.ninfenz.studio.ui.Section
import kotlinx.coroutines.launch
import java.io.File

/**
 * 生产工作区 P2 最小链路：导入 → 草稿 → quick-assemble → 导出。
 *
 * 这是桌面从“只读管理台”走向“生产端”的第一条竖切；项目写回/批量/模板后续接。
 */
@Composable
fun ProduceScreen() {
    val scope = rememberCoroutineScope()
    val service = remember { ProductionService() }
    var title by remember { mutableStateOf("") }
    var text by remember { mutableStateOf("") }
    var sourcePath by remember { mutableStateOf<String?>(null) }
    var markdown by remember { mutableStateOf("") }
    var outDir by remember { mutableStateOf<String?>(null) }
    var format by remember { mutableStateOf("md") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<CoreError?>(null) }
    var message by remember { mutableStateOf<String?>(null) }

    fun importFile(file: File) {
        scope.launch {
            busy = true
            error = null
            message = null
            try {
                val response = service.importFile(file)
                if (response.ok) {
                    val result = response.resultObject()
                    val imported = result?.let { J.optString(it, "text") }
                    if (imported.isNullOrBlank() && file.extension.lowercase() in setOf("md", "markdown", "txt")) {
                        text = file.readText(Charsets.UTF_8)
                    } else {
                        text = imported ?: ""
                    }
                    if (title.isBlank()) title = file.nameWithoutExtension
                    sourcePath = file.absolutePath
                    message = "已导入 " + file.name + "（" + text.length + " 字符）"
                } else {
                    error = response.error
                }
            } finally {
                busy = false
            }
        }
    }

    fun build() {
        scope.launch {
            busy = true
            error = null
            message = null
            try {
                val response = service.build(title, text)
                if (response.ok) {
                    markdown = service.markdownOf(response)
                    message = "装配完成：Markdown " + markdown.length + " 字符"
                } else {
                    error = response.error
                }
            } finally {
                busy = false
            }
        }
    }

    fun export() {
        val dir = FileDialogs.openDirectory("选择导出目录")
        if (dir == null) return
        outDir = dir.absolutePath
        scope.launch {
            busy = true
            error = null
            message = null
            try {
                val response = service.export(title, markdown, dir, format)
                if (response.ok) {
                    message = "已导出 " + format + " 到 " + dir.absolutePath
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
        Section("0 · 模板") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (template in TemplateLibrary.builtin) {
                    OutlinedButton(enabled = !busy, onClick = {
                        title = template.title
                        text = template.starter
                        markdown = ""
                        message = "已载入模板：" + template.title
                    }) { Text(template.title) }
                }
            }
            Notice("模板只是可编辑起点；正式结构仍由 Pack/Spec 与核心校验决定。")
        }

        Section("1 · 输入") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(enabled = !busy, onClick = {
                    val file = FileDialogs.openFile("导入正文", "md", "markdown", "txt", "docx", "pdf", "epub")
                    if (file != null) importFile(file)
                }) { Text("导入文件…") }
                sourcePath?.let { KeyValue("来源", it) }
            }
            OutlinedTextField(
                value = title,
                onValueChange = { title = it },
                label = { Text("标题") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true
            )
            OutlinedTextField(
                value = text,
                onValueChange = { text = it },
                label = { Text("正文 / Markdown") },
                modifier = Modifier.fillMaxWidth().height(260.dp),
                textStyle = MaterialTheme.typography.bodySmall
            )
        }

        Section("2 · 装配") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(enabled = !busy && text.isNotBlank(), onClick = { build() }) {
                    Text(if (busy) "处理中…" else "生成 Markdown")
                }
                if (markdown.isNotBlank()) {
                    OutlinedButton(onClick = { markdown = ""; message = null }) { Text("清空结果") }
                }
            }
            if (markdown.isBlank()) {
                Notice("导入或粘贴正文后点“生成 Markdown”；走核心 draft-create → quick-assemble。")
            } else {
                Mono(markdown)
            }
        }

        Section("3 · 导出") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (f in listOf("md", "docx", "zip", "json", "html", "epub")) {
                    OutlinedButton(enabled = !busy, onClick = { format = f }) {
                        Text((if (format == f) "● " else "") + f)
                    }
                }
                Button(enabled = !busy && markdown.isNotBlank(), onClick = { export() }) { Text("选择目录并导出") }
            }
            outDir?.let { KeyValue("输出目录", it) }
            Notice("PDF 由平台打印生成；HTML/EPUB 为本地导出；核心仍产 md/docx/zip/json。")
        }

        error?.let { ErrorCard(it) }
        message?.let { Notice(it) }
        Text(
            "这一屏只做桌面生产链竖切；项目写回、批量、模板/域包与同步 UI 在后续阶段接入。",
            style = MaterialTheme.typography.bodySmall
        )
    }
}
