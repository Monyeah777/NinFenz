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
import dev.ninfenz.mobile.ui.screens.ProOp
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

@Composable
internal fun NfProDetail(host: NfShellHost) {
    var caps by remember { mutableStateOf<List<String>>(emptyList()) }
    var ops by remember { mutableStateOf<List<ProOp>>(emptyList()) }
    var selected by remember { mutableStateOf<ProOp?>(null) }
    var input by remember { mutableStateOf("{}") }
    var result by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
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
    }
    val diag = Core.diagnostics()
    ProConsoleScreen(
        backend = diag.backend,
        abi = diag.abiVersion,
        capabilities = caps,
        ops = ops,
        onOp = { selected = it; input = "{}"; result = null; error = null },
        onBack = { host.back() }
    )
    selected?.let { op ->
        AlertDialog(
            onDismissRequest = { selected = null },
            title = { Text(op.name) },
            text = {
                androidx.compose.foundation.layout.Column {
                    OutlinedTextField(value = input, onValueChange = { input = it }, label = { Text(stringResource(R.string.pro_run_input)) })
                    result?.let { Text(stringResource(R.string.pro_run_result) + "：" + it.take(2000)) }
                    error?.let { Text(stringResource(R.string.pro_run_error) + "：" + it) }
                }
            },
            confirmButton = {
                TextButton(onClick = {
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
                }) { Text(stringResource(R.string.pro_run_confirm)) }
            },
            dismissButton = { TextButton(onClick = { selected = null }) { Text(stringResource(R.string.pro_run_cancel)) } }
        )
    }
}
