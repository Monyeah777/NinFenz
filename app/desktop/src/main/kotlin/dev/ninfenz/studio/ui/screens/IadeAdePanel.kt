package dev.ninfenz.studio.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.ninfenz.studio.live.ArtifactGraph
import dev.ninfenz.studio.live.ArtifactTask
import dev.ninfenz.studio.live.DemoRun
import dev.ninfenz.studio.live.Granularity
import dev.ninfenz.studio.live.AdeSession
import dev.ninfenz.studio.live.LiveError
import dev.ninfenz.studio.production.IadeService
import dev.ninfenz.studio.ui.Mono
import dev.ninfenz.studio.ui.Notice
import dev.ninfenz.studio.ui.Section
import java.io.File

/**
 * IADE 内部的 ADE 面板：复用当前 IadeService（同一个 SQLite/标注），
 * 不新开顶层 Screen、不建第二个资料库。demo 文件只落 live-demo 目录。
 */
@Composable
fun IadeAdePanel(
    home: File,
    iade: IadeService,
    onDemoLoaded: (String) -> Unit = {},
) {
    val service = remember { AdeSession(home, providedIade = iade) }
    var graph by remember { mutableStateOf<ArtifactGraph?>(null) }
    var task by remember { mutableStateOf<ArtifactTask?>(null) }
    var run by remember { mutableStateOf<DemoRun?>(null) }
    var selectedIds by remember { mutableStateOf(setOf(AdeSession.BLOCK_NODE)) }
    var granularity by remember { mutableStateOf(Granularity.MODULE) }
    var annotationText by remember { mutableStateOf("Q3 must match metrics.csv; do not touch Q1/Q2") }
    var centerNodeId by remember { mutableStateOf(AdeSession.BLOCK_NODE) }
    var centerText by remember { mutableStateOf("") }
    var message by remember { mutableStateOf("本地确定性 ADE demo；点“载入 ADE 示例”。") }
    var busy by remember { mutableStateOf(false) }

    DisposableEffect(Unit) { onDispose { service.close() } }

    fun refresh(next: ArtifactGraph? = null) {
        graph = next ?: service.graph()
        graph?.let { g ->
            if (g.node(centerNodeId) == null) centerNodeId = g.nodes.first().id
            centerText = service.nodeText(centerNodeId)
        }
    }

    fun loadDemo() {
        busy = true
        try {
            service.reset()
            selectedIds = setOf("n_module-q3")
            centerNodeId = "n_module-q3"
            refresh()
            task = null
            run = null
            onDemoLoaded(AdeSession.DOC_ID)
            message = "已载入 ADE 示例；仍在同一 IADE 资料库。"
        } catch (t: Throwable) {
            message = (t as? LiveError)?.let { "${it.code}: ${it.message}" } ?: (t.message ?: "载入失败")
        } finally {
            busy = false
        }
    }

    fun selectNode(id: String) {
        selectedIds = if (id in selectedIds) selectedIds - id else selectedIds + id
        centerNodeId = id
        centerText = runCatching { service.nodeText(id) }.getOrElse { "" }
    }

    fun doPlan() {
        busy = true
        try {
            val selection = service.select(selectedIds.toList(), granularity)
            val next = service.plan(selection, "把 Q3 数据同步到 report 和 code，只改选中 module")
            task = next
            run = null
            message = "已规划 ${next.plan.size} 步；revision=${next.revision}。"
        } catch (t: Throwable) {
            message = (t as? LiveError)?.let { "${it.code}: ${it.message}" } ?: (t.message ?: "规划失败")
        } finally {
            busy = false
        }
    }

    fun doRun() {
        val t = task ?: return
        busy = true
        try {
            val next = service.execute(t)
            run = next
            message = "运行通过：${next.output}"
        } catch (e: LiveError) {
            message = "${e.code}: ${e.message}"
        } catch (t: Throwable) {
            message = t.message ?: "执行失败"
        } finally {
            busy = false
        }
    }

    fun doApply() {
        val p = run?.patch ?: return
        busy = true
        try {
            refresh(service.apply(p))
            run = null
            task = null
            message = "已 apply：图 revision=${graph?.revision}；可回滚。"
        } catch (e: LiveError) {
            message = "${e.code}: ${e.message}"
        } finally {
            busy = false
        }
    }

    fun saveCenter() {
        busy = true
        try {
            val g = graph ?: return
            val node = g.node(centerNodeId) ?: return
            val next = when (node.type) {
                "dataset" -> service.updateData(centerText)
                "code" -> service.updateCode(centerText)
                "artifact" -> service.updateReport(centerText)
                "block" -> service.updateBlock(centerNodeId, centerText)
                else -> g
            }
            refresh(next)
            message = "已保存 ${node.label}；旧任务会显示 stale。"
        } catch (e: LiveError) {
            message = "${e.code}: ${e.message}"
        } finally {
            busy = false
        }
    }

    val g = graph
    val stale = task != null && g != null && task!!.revision != g.revision
    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = ::loadDemo, enabled = !busy) { Text("载入 ADE 示例") }
            OutlinedButton(onClick = ::doPlan, enabled = !busy && g != null && selectedIds.isNotEmpty()) { Text("规划") }
            OutlinedButton(onClick = ::doRun, enabled = !busy && task != null && !stale) { Text("执行") }
            OutlinedButton(onClick = ::doApply, enabled = !busy && run != null && !stale) { Text("应用") }
            OutlinedButton(onClick = {
                busy = true
                try { refresh(service.rollback()); message = "已回滚。" } catch (e: LiveError) { message = e.message } finally { busy = false }
            }, enabled = !busy) { Text("回滚") }
            Text("图 revision=${g?.revision ?: "-"} · task=${task?.revision ?: "-"} · 粒度=${granularity.wire}", style = MaterialTheme.typography.labelSmall)
        }
        if (stale) {
            Notice("计划基于旧 revision；请重新规划。IDE 改动已让 ADE 上下文失效。")
        }
        Text(message, style = MaterialTheme.typography.bodySmall)

        Row(modifier = Modifier.fillMaxSize(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Column(modifier = Modifier.weight(0.28f).fillMaxSize().verticalScroll(rememberScrollState())) {
                Section("Artifact Graph") {
                    if (g == null) Text("载入 ADE 示例后显示图。")
                    g?.nodes?.groupBy { it.type }?.forEach { (type, nodes) ->
                        Text(type, style = MaterialTheme.typography.labelMedium)
                        for (node in nodes) {
                            Row(horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                                Checkbox(
                                    checked = node.id in selectedIds,
                                    onCheckedChange = { selectNode(node.id) }
                                )
                                Text(node.label + " · " + node.digest.take(8), style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }
                Section("粒度") {
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        for (value in Granularity.values()) {
                            FilterChip(
                                selected = granularity == value,
                                onClick = { granularity = value },
                                label = { Text(value.wire) }
                            )
                        }
                    }
                    Text("module 才允许同时改 code + report；block/artifact 会被 scope 拒绝。", style = MaterialTheme.typography.labelSmall)
                }
                Section("标注") {
                    OutlinedTextField(value = annotationText, onValueChange = { annotationText = it }, minLines = 2, modifier = Modifier.fillMaxWidth())
                    OutlinedButton(enabled = !busy, onClick = {
                        busy = true
                        try { refresh(service.annotate(AdeSession.BLOCK_NODE, annotationText)); message = "标注已写入当前 IADE。" } catch (e: LiveError) { message = e.message } finally { busy = false }
                    }) { Text("写入标注") }
                }
            }

            Column(modifier = Modifier.weight(0.40f).fillMaxSize().verticalScroll(rememberScrollState())) {
                Section("编辑：" + (g?.node(centerNodeId)?.label ?: "未选择")) {
                    OutlinedTextField(
                        value = centerText,
                        onValueChange = { centerText = it },
                        modifier = Modifier.fillMaxWidth(),
                        minLines = 14,
                    )
                    OutlinedButton(enabled = !busy, onClick = ::saveCenter) { Text("保存节点") }
                }
                Section("运行日志") { Mono(run?.output ?: "尚未执行") }
            }

            Column(modifier = Modifier.weight(0.32f).fillMaxSize().verticalScroll(rememberScrollState())) {
                Section("ADE 计划") {
                    val current = task
                    if (current == null) Text("选 module 后点“规划”。")
                    current?.let { t ->
                        Text("goal: " + t.goal, style = MaterialTheme.typography.bodySmall)
                        for (step in t.plan) {
                            Text(step.id + " " + step.op + " [" + step.risk + "] " + step.expected, style = MaterialTheme.typography.bodySmall)
                        }
                        Text("selection: " + t.selection.joinToString { it.nodeId }, style = MaterialTheme.typography.labelSmall)
                    }
                }
                Section("语义 diff") {
                    val d = run?.diffs
                    if (d.isNullOrEmpty()) Text("执行后显示 typed diff。")
                    d?.forEach { entry ->
                        Text(entry.nodeId + " (" + entry.kind + ")", style = MaterialTheme.typography.labelMedium)
                        Mono("before:\n" + entry.before.take(400) + "\n\nafter:\n" + entry.after.take(400))
                    }
                }
            }
        }
    }
}
