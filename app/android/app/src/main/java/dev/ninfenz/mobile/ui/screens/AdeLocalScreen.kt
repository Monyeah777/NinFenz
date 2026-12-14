package dev.ninfenz.mobile.ui.screens

import android.graphics.Paint
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.IadeLocalDocument
import dev.ninfenz.mobile.data.IadeSourceStore
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.EmptyState
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.components.MonoText
import java.io.File
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject

/** Android 本地 ADE：选块 → 编辑 → apply/rollback（文档级快照，不联网）。 */
private fun lineDiff(before: String, after: String): String {
    val nl = (10).toChar().toString()
    val crlf = (13).toChar().toString() + nl
    val a = before.replace(crlf, nl).split(nl)
    val b = after.replace(crlf, nl).split(nl)
    val sb = StringBuilder()
    val max = maxOf(a.size, b.size)
    for (i in 0 until max) {
        val x = a.getOrNull(i) ?: ""
        val y = b.getOrNull(i) ?: ""
        if (x == y) sb.append("  ").append(x).append(nl)
        else {
            if (x.isNotEmpty()) sb.append("- ").append(x).append(nl)
            if (y.isNotEmpty()) sb.append("+ ").append(y).append(nl)
        }
    }
    return sb.toString()
}

@Composable
private fun BlockGraphCanvas(
    nodes: List<Pair<String, String>>,
    edges: List<Pair<String, String>>,
    selectedIndex: Int,
    selectedIds: Set<String>,
    lastEdge: Pair<String, String>?,
    onSelect: (Int) -> Unit,
    onLongPress: (Int) -> Unit,
    onConnect: (Int, Int) -> Unit
) {
    var dragFrom by remember { mutableStateOf(-1) }
    var dragTo by remember { mutableStateOf(-1) }
    var dragPoint by remember { mutableStateOf<Offset?>(null) }
    fun nearest(offset: Offset, width: Float, height: Float): Int {
        if (nodes.isEmpty()) return -1
        val cols = 3.coerceAtMost(nodes.size)
        val rows = (nodes.size + cols - 1) / cols
        val cellW = width / cols
        val cellH = height / rows.coerceAtLeast(1)
        var best = -1
        var bestDist = Float.MAX_VALUE
        for (i in nodes.indices) {
            val p = Offset(cellW * (i % cols) + cellW / 2, cellH * (i / cols) + cellH / 2)
            val d = (p.x - offset.x) * (p.x - offset.x) + (p.y - offset.y) * (p.y - offset.y)
            if (d < bestDist) { bestDist = d; best = i }
        }
        return best
    }
    Canvas(modifier = Modifier.fillMaxWidth().height(220.dp).pointerInput(nodes) {
        detectDragGestures(
            onDragStart = { offset -> dragFrom = nearest(offset, size.width.toFloat(), size.height.toFloat()) },
            onDragEnd = {
                if (dragFrom >= 0 && dragTo >= 0 && dragFrom != dragTo) onConnect(dragFrom, dragTo)
                dragFrom = -1
                dragTo = -1
                dragPoint = null
            }
        ) { change, _ ->
            dragPoint = change.position
            dragTo = nearest(change.position, size.width.toFloat(), size.height.toFloat())
        }
        detectTapGestures(
            onLongPress = { offset ->
                val i = nearest(offset, size.width.toFloat(), size.height.toFloat())
                if (i >= 0) onLongPress(i)
            }
        ) { offset ->
            if (nodes.isEmpty()) return@detectTapGestures
            val cols = 3.coerceAtMost(nodes.size)
            val rows = (nodes.size + cols - 1) / cols
            val cellW = size.width.toFloat() / cols
            val cellH = size.height.toFloat() / rows.coerceAtLeast(1)
            var best = -1
            var bestDist = Float.MAX_VALUE
            for (i in nodes.indices) {
                val p = Offset(cellW * (i % cols) + cellW / 2, cellH * (i / cols) + cellH / 2)
                val d = (p.x - offset.x) * (p.x - offset.x) + (p.y - offset.y) * (p.y - offset.y)
                if (d < bestDist) { bestDist = d; best = i }
            }
            if (best >= 0) onSelect(best)
        }
    }) {
        if (nodes.isEmpty()) return@Canvas
        val cols = 3.coerceAtMost(nodes.size)
        val rows = (nodes.size + cols - 1) / cols
        val cellW = size.width / cols
        val cellH = size.height / rows.coerceAtLeast(1)
        val points = nodes.indices.map { i ->
            Offset(cellW * (i % cols) + cellW / 2, cellH * (i / cols) + cellH / 2)
        }
        val index = nodes.mapIndexed { i, n -> n.first to i }.toMap()
        for ((from, to) in edges) {
            val a = index[from] ?: continue
            val b = index[to] ?: continue
            drawLine(if (lastEdge == (from to to)) Color(0xFF16A34A) else Color(0xFF6B7280), points[a], points[b], strokeWidth = if (lastEdge == (from to to)) 4f else 2f)
        }
        if (dragFrom >= 0 && dragPoint != null) {
            drawLine(Color(0xFF16A34A), points[dragFrom], dragPoint!!, strokeWidth = 3f)
        }
        val paint = Paint().apply { color = android.graphics.Color.WHITE; textSize = 24f; textAlign = Paint.Align.CENTER }
        nodes.forEachIndexed { i, node ->
            val color = when {
                node.first in selectedIds -> Color(0xFF9333EA)
                i == selectedIndex -> Color(0xFF16A34A)
                else -> Color(0xFF2563EB)
            }
            drawCircle(color, radius = 22f, center = points[i])
            drawCircle(Color(0xFF93C5FD), radius = 22f, center = points[i], style = Stroke(width = 2f))
            drawContext.canvas.nativeCanvas.drawText((i + 1).toString(), points[i].x, points[i].y + 8f, paint)
        }
    }
}

@Composable
fun AdeLocalScreen(filesDir: File, onBack: () -> Unit) {
    val store = remember { IadeSourceStore(filesDir) }
    val res = LocalContext.current.resources
    var docs by remember { mutableStateOf(store.documents()) }
    var docIndex by rememberSaveable { mutableIntStateOf(0) }
    var blockIndex by rememberSaveable { mutableIntStateOf(0) }
    val doc: IadeLocalDocument? = docs.getOrNull(docIndex)
    val blocks = doc?.let { store.blocks(it) }.orEmpty()
    var text by remember(doc?.id, blockIndex) { mutableStateOf(blocks.getOrNull(blockIndex)?.second ?: "") }
    var previousText by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var taskJson by remember { mutableStateOf<String?>(null) }
    var patchJson by remember { mutableStateOf<String?>(null) }
    var edges by remember { mutableStateOf(store.graphEdges()) }
    var edgeFrom by remember { mutableStateOf("") }
    var edgeTo by remember { mutableStateOf("") }
    var batchFind by remember { mutableStateOf("") }
    var batchReplace by remember { mutableStateOf("") }
    var diffText by remember { mutableStateOf<String?>(null) }
    var selectedIds by remember { mutableStateOf(setOf<String>()) }
    var lastEdge by remember { mutableStateOf<Pair<String, String>?>(null) }
    val graphJson = doc?.let { d ->
        buildJsonObject {
            put("schema", "nf-artifact-graph/1")
            put("id", "ag_android")
            put("revision", 0)
            putJsonArray("nodes") {
                blocks.forEach { (id, text) ->
                    add(buildJsonObject {
                        put("id", id)
                        put("type", "block")
                        put("text", text.take(80))
                    })
                }
            }
            putJsonArray("edges") {
                edges.forEach { (from, to) -> add(buildJsonObject { put("from", from); put("to", to) }) }
            }
        }
    }

    NfScaffold(title = stringResource(R.string.ade_local_title), onBack = onBack) {
        Column(modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (docs.isEmpty()) {
                EmptyState(stringResource(R.string.ade_local_import_hint))
                return@NfScaffold
            }
            CardBox(title = stringResource(R.string.ade_local_objects)) {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { docIndex = (docIndex - 1 + docs.size) % docs.size; blockIndex = 0; message = null }, modifier = Modifier.weight(1f)) { Text(stringResource(R.string.ade_local_prev_doc)) }
                    OutlinedButton(onClick = { docIndex = (docIndex + 1) % docs.size; blockIndex = 0; message = null }, modifier = Modifier.weight(1f)) { Text(stringResource(R.string.ade_local_next_doc)) }
                }
                Text(doc?.name ?: "")
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { blockIndex = (blockIndex - 1 + blocks.size.coerceAtLeast(1)) % blocks.size.coerceAtLeast(1); message = null }, modifier = Modifier.weight(1f)) { Text(stringResource(R.string.ade_local_prev_block)) }
                    OutlinedButton(onClick = { blockIndex = (blockIndex + 1) % blocks.size.coerceAtLeast(1); message = null }, modifier = Modifier.weight(1f)) { Text(stringResource(R.string.ade_local_next_block)) }
                }
                Text(blocks.getOrNull(blockIndex)?.first ?: stringResource(R.string.ade_local_no_block))
                if (blocks.isNotEmpty()) BlockGraphCanvas(
                    nodes = blocks,
                    edges = edges,
                    selectedIndex = blockIndex,
                    selectedIds = selectedIds,
                    lastEdge = lastEdge,
                    onSelect = { picked ->
                        blockIndex = picked
                        text = blocks[picked].second
                        val id = blocks[picked].first
                        when {
                            edgeFrom.isBlank() -> { edgeFrom = id; message = res.getString(R.string.ade_local_edge_from_selected) }
                            id == edgeFrom -> { edgeFrom = ""; edgeTo = ""; message = res.getString(R.string.ade_local_edge_from_cancelled) }
                            edgeTo.isBlank() -> {
                                edgeTo = id
                                if (store.addGraphEdge(edgeFrom, id)) { edges = store.graphEdges(); lastEdge = edgeFrom to id; message = res.getString(R.string.ade_local_edge_added) }
                                edgeFrom = ""; edgeTo = ""
                            }
                            else -> { edgeFrom = id; edgeTo = ""; message = res.getString(R.string.ade_local_edge_from_changed) }
                        }
                    },
                    onLongPress = { picked ->
                        val id = blocks[picked].first
                        selectedIds = if (id in selectedIds) selectedIds - id else selectedIds + id
                        message = res.getString(R.string.ade_local_multi_selected, selectedIds.size)
                    },
                    onConnect = { from, to ->
                        if (from != to && store.addGraphEdge(blocks[from].first, blocks[to].first)) {
                            edges = store.graphEdges()
                            lastEdge = blocks[from].first to blocks[to].first
                            message = res.getString(R.string.ade_local_edge_dragged)
                        }
                    }
                )
                graphJson?.let { MonoText("graph: " + it) }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(value = edgeFrom, onValueChange = { edgeFrom = it }, modifier = Modifier.weight(1f), label = { Text("from block") })
                    OutlinedTextField(value = edgeTo, onValueChange = { edgeTo = it }, modifier = Modifier.weight(1f), label = { Text("to block") })
                }
                OutlinedButton(onClick = {
                    if (store.removeLastGraphEdge()) {
                        edges = store.graphEdges()
                        message = res.getString(R.string.ade_local_edge_undone)
                    } else message = res.getString(R.string.ade_local_no_edge_to_undo)
                }, modifier = Modifier.fillMaxWidth()) { Text(stringResource(R.string.ade_local_undo_edge)) }
                Button(onClick = {
                    if (store.addGraphEdge(edgeFrom, edgeTo)) {
                        edges = store.graphEdges()
                        edgeFrom = ""
                        edgeTo = ""
                        message = res.getString(R.string.ade_local_edge_added)
                    } else message = res.getString(R.string.ade_local_edge_invalid)
                }, modifier = Modifier.fillMaxWidth()) { Text(stringResource(R.string.ade_local_add_edge)) }
            }
            CardBox(title = stringResource(R.string.ade_local_editor_title)) {
                OutlinedTextField(
                    value = text,
                    onValueChange = { text = it },
                    modifier = Modifier.fillMaxWidth().height(220.dp),
                    label = { Text(stringResource(R.string.ade_local_block_body)) }
                )
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = {
                        val d = doc ?: return@Button
                        val b = blocks.getOrNull(blockIndex) ?: return@Button
                        previousText = d.text
                        val next = d.text.replaceFirst(b.second, text)
                        taskJson = buildJsonObject {
                            put("schema", "nf-artifact-task/1")
                            put("id", "at_android")
                            put("graph_id", "ag_android")
                            put("revision", 0)
                            put("goal", "Edit local block")
                            put("mode", "co_pilot")
                            put("granularity", "block")
                            putJsonArray("selection") { add(buildJsonObject { put("node_id", b.first); put("type", "block") }) }
                            putJsonArray("plan") { add(buildJsonObject { put("id", "s01"); put("op", "patch"); put("node_ids", kotlinx.serialization.json.JsonArray(listOf(kotlinx.serialization.json.JsonPrimitive(b.first)))) }) }
                            put("status", "planned")
                        }.toString()
                        patchJson = buildJsonObject {
                            put("schema", "nf-artifact-patch/1")
                            put("task_id", "at_android")
                            putJsonArray("ops") { add(buildJsonObject { put("op", "replace-block"); put("node_id", b.first); put("text", text) }) }
                        }.toString()
                        if (store.replaceText(d.id, next) != null) {
                            docs = store.documents()
                            diffText = lineDiff(d.text, next)
                            message = res.getString(R.string.ade_local_applied) + b.first
                        } else message = res.getString(R.string.ade_local_apply_failed)
                    }, modifier = Modifier.weight(1f)) { Text(stringResource(R.string.ade_local_apply)) }
                    OutlinedButton(onClick = {
                        val d = doc ?: return@OutlinedButton
                        val prev = previousText ?: return@OutlinedButton
                        if (store.replaceText(d.id, prev) != null) {
                            docs = store.documents()
                            diffText = lineDiff(store.loadDocument(d.id)?.text ?: prev, prev)
                            message = res.getString(R.string.ade_local_rolled_back)
                            previousText = null
                        } else message = res.getString(R.string.ade_local_rollback_failed)
                    }, modifier = Modifier.weight(1f)) { Text(stringResource(R.string.ade_local_rollback)) }
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(value = batchFind, onValueChange = { batchFind = it }, modifier = Modifier.weight(1f), label = { Text(stringResource(R.string.ade_local_find)) })
                    OutlinedTextField(value = batchReplace, onValueChange = { batchReplace = it }, modifier = Modifier.weight(1f), label = { Text(stringResource(R.string.ade_local_replace)) })
                }
                Button(onClick = {
                    val d = doc ?: return@Button
                    if (batchFind.isBlank()) { message = res.getString(R.string.ade_local_find_empty); return@Button }
                    val targets = if (selectedIds.isEmpty()) blocks else blocks.filter { it.first in selectedIds }
                    val count = targets.sumOf { Regex(Regex.escape(batchFind)).findAll(it.second).count() }
                    var next = d.text
                    for ((_, blockText) in targets) next = next.replace(blockText, blockText.replace(batchFind, batchReplace))
                    previousText = d.text
                    if (store.replaceText(d.id, next) != null) {
                        docs = store.documents()
                        message = res.getString(R.string.ade_local_batch_patch, targets.size, count)
                        taskJson = buildJsonObject {
                            put("schema", "nf-artifact-task/1")
                            put("id", "at_android_batch")
                            put("node_ids", kotlinx.serialization.json.JsonArray(targets.map { kotlinx.serialization.json.JsonPrimitive(it.first) }))
                            put("op", "replace-all")
                            put("status", "planned")
                        }.toString()
                        patchJson = buildJsonObject {
                            put("schema", "nf-artifact-patch/1")
                            put("task_id", "at_android_batch")
                            put("ops", kotlinx.serialization.json.JsonArray(targets.map { b ->
                                buildJsonObject {
                                    put("op", "replace-block")
                                    put("node_id", b.first)
                                    put("text", b.second.replace(batchFind, batchReplace))
                                }
                            }))
                        }.toString()
                    } else message = res.getString(R.string.ade_local_batch_failed)
                }, modifier = Modifier.fillMaxWidth()) { Text(stringResource(R.string.ade_local_batch_all)) }
                message?.let { Text(it) }
                diffText?.let { MonoText("diff: " + it) }
                taskJson?.let { MonoText("task: " + it) }
                patchJson?.let { MonoText("patch: " + it) }
            }
        }
    }
}
