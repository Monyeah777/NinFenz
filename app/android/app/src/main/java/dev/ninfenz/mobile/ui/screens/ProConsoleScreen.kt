package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.MetaSummary
import dev.ninfenz.mobile.data.SchemaCatalog
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

data class ProOp(val name: String, val capability: String)

/** Pro Trace：一个本地 Agent 任务的只读摘要（v3 §12.3-4）。 */
data class ProTrace(val planId: String, val status: String, val events: List<String>)

/**
 * Pro 控制台（v3 §12.3）：Op Explorer + Schema Lab + Trace Inspector 三个工作面。
 *
 * 一切只读或经既有 core op；页面本身不写盘。Daily 看不到本入口（由 FeatureGate 把关）。
 */
@Composable
fun ProConsoleScreen(
    backend: String,
    abi: String?,
    capabilities: List<String>,
    ops: List<ProOp>,
    opCount: Int = ops.size,
    schemas: List<String> = emptyList(),
    traces: List<ProTrace> = emptyList(),
    metaObjects: List<MetaSummary> = emptyList(),
    onOp: (ProOp) -> Unit = {},
    onExportTrace: (String) -> Unit = {},
    onBack: () -> Unit
) {
    var tab by rememberSaveable { mutableStateOf("ops") }
    var query by rememberSaveable { mutableStateOf("") }
    var filter by rememberSaveable { mutableStateOf("all") }
    var selectedSchema by remember { mutableStateOf<String?>(null) }
    var selectedTrace by remember { mutableStateOf<ProTrace?>(null) }
    NfScaffold(title = stringResource(R.string.pro_title), onBack = onBack) { padding ->
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(padding)
                .padding(NfSpacing.page),
            verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
        ) {
            Text(stringResource(R.string.pro_backend, backend, abi ?: "unavailable"), style = NfType.meta)
            Text(stringResource(R.string.pro_ops, opCount), style = NfType.meta)
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                listOf(
                    "ops" to R.string.pro_tab_ops,
                    "schema" to R.string.pro_tab_schema,
                    "trace" to R.string.pro_tab_trace
                ).forEach { (key, label) ->
                    FilterChip(
                        selected = tab == key,
                        onClick = { tab = key },
                        label = { Text(stringResource(label)) }
                    )
                }
            }
            FilterChip(
                selected = tab == "meta",
                onClick = { tab = "meta" },
                label = { Text("Meta") }
            )
            when (tab) {
                "schema" -> SchemaTab(schemas, selectedSchema) { selectedSchema = it }
                "trace" -> TraceTab(traces, selectedTrace, onExportTrace) { selectedTrace = it }
                "meta" -> MetaPane(metaObjects)
                else -> OpsTab(capabilities, ops, query, filter, onQuery = { query = it }, onFilter = { filter = it }, onOp = onOp)
            }
        }
    }
}

@Composable
private fun OpsTab(
    capabilities: List<String>,
    ops: List<ProOp>,
    query: String,
    filter: String,
    onQuery: (String) -> Unit,
    onFilter: (String) -> Unit,
    onOp: (ProOp) -> Unit
) {
    Text(stringResource(R.string.pro_capabilities), style = NfType.sectionTitle)
    capabilities.sorted().forEach { cap ->
        Text(cap, modifier = Modifier.fillMaxWidth(), style = NfType.body)
    }
    Text(stringResource(R.string.pro_ops_title), style = NfType.sectionTitle)
    OutlinedTextField(
        value = query,
        onValueChange = onQuery,
        modifier = Modifier.fillMaxWidth(),
        label = { Text(stringResource(R.string.pro_filter)) },
        singleLine = true
    )
    Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
        listOf(
            "all" to R.string.pro_filter_all,
            "audit" to R.string.pro_filter_audit,
            "pack" to R.string.pro_filter_pack,
            "agent" to R.string.pro_filter_agent
        ).forEach { (key, label) ->
            FilterChip(
                selected = filter == key,
                onClick = { onFilter(key) },
                label = { Text(stringResource(label)) }
            )
        }
    }
    val visible = ops.filter { op ->
        val kindOk = when (filter) {
            "audit" -> op.name.startsWith("audit-") || op.name.startsWith("evidence-") ||
                op.name.startsWith("claim-") || op.name.startsWith("trust-root-") ||
                op.name.startsWith("contract-") || op.name.startsWith("ccos-")
            "pack" -> op.name.startsWith("pack-") || op.name.startsWith("overlay-") ||
                op.name.startsWith("recipe-") || op.name.startsWith("module-")
            "agent" -> op.name.startsWith("agent-") || op.name.startsWith("ai-plan") ||
                op.name.startsWith("budget-")
            else -> true
        }
        kindOk && (query.isBlank() || op.name.contains(query, ignoreCase = true) ||
            op.capability.contains(query, ignoreCase = true))
    }
    if (visible.isEmpty()) Text(stringResource(R.string.pro_no_match), style = NfType.meta)
    visible.sortedWith(compareBy({ it.capability }, { it.name })).forEach { op ->
        Text(
            stringResource(R.string.pro_op_row, op.name, op.capability),
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { onOp(op) },
            style = NfType.meta
        )
    }
}

@Composable
private fun SchemaTab(names: List<String>, selected: String?, onSelect: (String) -> Unit) {
    if (selected != null) {
        val entry = SchemaCatalog.load(selected)
        Text(selected, style = NfType.sectionTitle)
        Text(entry?.body ?: stringResource(R.string.pro_schema_missing), style = NfType.meta)
        TextButton(onClick = { onSelect("") }, modifier = Modifier.heightIn(min = 48.dp)) {
            Text(stringResource(R.string.pro_schema_back))
        }
        return
    }
    Text(stringResource(R.string.pro_tab_schema), style = NfType.sectionTitle)
    if (names.isEmpty()) {
        Text(stringResource(R.string.pro_schema_empty), style = NfType.meta)
        return
    }
    names.forEach { name ->
        Text(
            name,
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { onSelect(name) },
            style = NfType.meta
        )
    }
}

@Composable
private fun TraceTab(
    traces: List<ProTrace>,
    selected: ProTrace?,
    onExportTrace: (String) -> Unit,
    onSelect: (ProTrace) -> Unit
) {
    Text(stringResource(R.string.pro_tab_trace), style = NfType.sectionTitle)
    if (traces.isEmpty()) {
        Text(stringResource(R.string.pro_trace_empty), style = NfType.meta)
        return
    }
    if (selected != null) {
        Text(selected.planId + " · " + selected.status, style = NfType.itemTitle)
        selected.events.forEach { line ->
            Text(line, style = NfType.meta)
        }
        TextButton(onClick = { onExportTrace(selected.planId) }, modifier = Modifier.heightIn(min = 48.dp)) {
            Text(stringResource(R.string.pro_trace_export))
        }
        TextButton(onClick = { onSelect(ProTrace("", "", emptyList())) }, modifier = Modifier.heightIn(min = 48.dp)) {
            Text(stringResource(R.string.pro_schema_back))
        }
        return
    }
    traces.forEach { trace ->
        Text(
            trace.planId + " · " + trace.status + " · " + trace.events.size,
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { onSelect(trace) },
            style = NfType.meta
        )
    }
}
