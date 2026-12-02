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
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

@Composable
internal fun NfProDetail(host: NfShellHost) {
    var caps by remember { mutableStateOf<List<String>>(emptyList()) }
    var ops by remember { mutableStateOf(0) }
    LaunchedEffect(Unit) {
        val res: CoreResponse = Core.bridge.call("capability-list", buildJsonObject {})
        val obj = res.resultObject()
        caps = obj?.get("capabilities")?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull }.orEmpty()
        ops = obj?.get("ops")?.jsonArray?.size ?: 0
    }
    val diag = Core.diagnostics()
    ProConsoleScreen(
        backend = diag.backend,
        abi = diag.abiVersion,
        capabilities = caps,
        opCount = ops,
        onBack = { host.back() }
    )
}
