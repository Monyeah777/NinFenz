package dev.ninfenz.mobile.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.ui.screens.ProConsoleScreen
import dev.ninfenz.mobile.ui.screens.ProOp
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

@Composable
internal fun NfProDetail(host: NfShellHost) {
    var caps by remember { mutableStateOf<List<String>>(emptyList()) }
    var ops by remember { mutableStateOf<List<ProOp>>(emptyList()) }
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
        onBack = { host.back() }
    )
}
