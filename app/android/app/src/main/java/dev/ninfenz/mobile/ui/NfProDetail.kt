package dev.ninfenz.mobile.ui

import androidx.compose.material3.AlertDialog
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.res.stringResource
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.ui.screens.ProConsoleScreen
import dev.ninfenz.mobile.ui.screens.ProTrace
import dev.ninfenz.mobile.ui.screens.ProOp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

@Composable
internal fun NfProDetail(host: NfShellHost) {
    var caps by remember { mutableStateOf<List<String>>(emptyList()) }
    var ops by remember { mutableStateOf<List<ProOp>>(emptyList()) }
    var selected by remember { mutableStateOf<ProOp?>(null) }
    var input by remember { mutableStateOf("{}") }
    var result by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var highRiskConfirm by remember { mutableStateOf(false) }
    var schemas by remember { mutableStateOf<List<String>>(emptyList()) }
    var traces by remember { mutableStateOf<List<ProTrace>>(emptyList()) }
    var metaObjects by remember { mutableStateOf<List<dev.ninfenz.mobile.data.MetaSummary>>(emptyList()) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(Unit) {
        val res: CoreResponse = Core.bridge.call("capability-list", buildJsonObject {})
        val obj = res.resultObject()
        caps = obj?.get("capabilities")?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull }.orEmpty()
        ops = obj?.get("ops")?.jsonArray?.mapNotNull { row ->
            val ro = row.jsonObject
            val name = ro["op"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            ProOp(name, ro["capability"]?.jsonPrimitive?.contentOrNull.orEmpty())
        }.orEmpty()
        schemas = dev.ninfenz.mobile.data.SchemaCatalog.names()
        metaObjects = withContext(Dispatchers.IO) {
            dev.ninfenz.mobile.data.MetaCatalog.proObjects(
                dev.ninfenz.mobile.data.MetaRegistry(host.context.filesDir)
            )
        }
        traces = withContext(Dispatchers.IO) {
            val store = dev.ninfenz.mobile.data.AgentTaskStore(host.context.filesDir)
            store.list().map { task ->
                val trace = store.trace(task.planId)
                val lines = trace?.get("events")?.jsonArray?.mapNotNull { event ->
                    val ev = event as? JsonObject ?: return@mapNotNull null
                    listOf(
                        ev["type"]?.jsonPrimitive?.contentOrNull,
                        ev["step"]?.jsonPrimitive?.contentOrNull,
                        ev["tool"]?.jsonPrimitive?.contentOrNull,
                        ev["status"]?.jsonPrimitive?.contentOrNull
                    ).filterNotNull().joinToString(" · ")
                }.orEmpty()
                ProTrace(task.planId, task.status, lines)
            }
        }
    }
    val diag = Core.diagnostics()
    ProConsoleScreen(
        backend = diag.backend,
        abi = diag.abiVersion,
        capabilities = caps,
        ops = ops,
        schemas = schemas,
        traces = traces,
        metaObjects = metaObjects,
        onOp = { selected = it; input = "{}"; result = null; error = null; highRiskConfirm = false },
        onExportTrace = { planId ->
            scope.launch {
                val trace = withContext(Dispatchers.IO) {
                    dev.ninfenz.mobile.data.AgentTaskStore(host.context.filesDir).trace(planId)
                }
                val file = dev.ninfenz.mobile.data.TraceExporter.export(
                    host.context.filesDir, planId, trace?.toString()
                )
                host.toast(
                    if (file != null) host.context.getString(dev.ninfenz.mobile.R.string.pro_trace_export_done, file.absolutePath)
                    else host.context.getString(dev.ninfenz.mobile.R.string.pro_trace_export_fail)
                )
            }
        },
        onBack = { host.back() }
    )
    selected?.let { op ->
        val highRisk = op.capability in setOf("audit", "evidence", "ccos", "trust", "contract") ||
            op.name.startsWith("audit-") || op.name.startsWith("evidence-") || op.name.startsWith("claim-") ||
            op.name.startsWith("trust-root-") || op.name.startsWith("contract-") || op.name.startsWith("ccos-")
        AlertDialog(
            onDismissRequest = { selected = null },
            title = { Text(op.name) },
            text = {
                androidx.compose.foundation.layout.Column {
                    OutlinedTextField(value = input, onValueChange = { input = it }, label = { Text(stringResource(R.string.pro_run_input)) })
                    if (highRisk) Text(stringResource(R.string.pro_run_risk), color = androidx.compose.material3.MaterialTheme.colorScheme.error)
                    result?.let { body ->
                        Text(stringResource(R.string.pro_run_result) + "：" + body.take(2000))
                        TextButton(onClick = {
                            scope.launch {
                                val file = dev.ninfenz.mobile.data.OpResultExporter.export(
                                    host.context.filesDir, op.name, body, System.currentTimeMillis()
                                )
                                host.toast(
                                    if (file != null) host.context.getString(R.string.pro_export_result_done, file.absolutePath)
                                    else host.context.getString(R.string.pro_export_result_fail)
                                )
                            }
                        }) { Text(stringResource(R.string.pro_export_result)) }
                    }
                    error?.let { Text(stringResource(R.string.pro_run_error) + "：" + it) }
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    if (highRisk && !highRiskConfirm) {
                        highRiskConfirm = true
                        return@TextButton
                    }
                    val req = runCatching { Json.parseToJsonElement(input) as? JsonObject }.getOrNull()
                    if (req == null) {
                        error = "JSON"
                        return@TextButton
                    }
                    scope.launch {
                        val res = Core.bridge.call(op.name, req)
                        if (res.ok) {
                            result = res.result?.toString()
                            error = null
                        } else {
                            error = res.error?.code.orEmpty() + " " + res.error?.message.orEmpty()
                            result = null
                        }
                    }
                }) { Text(stringResource(if (highRisk && !highRiskConfirm) R.string.pro_run_high_confirm else R.string.pro_run_confirm)) }
            },
            dismissButton = { TextButton(onClick = { selected = null }) { Text(stringResource(R.string.pro_run_cancel)) } }
        )
    }
}
