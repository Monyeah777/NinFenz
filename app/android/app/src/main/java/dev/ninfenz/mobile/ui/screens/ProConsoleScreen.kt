package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.res.stringResource
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

data class ProOp(val name: String, val capability: String)

@Composable
fun ProConsoleScreen(
    backend: String,
    abi: String?,
    capabilities: List<String>,
    ops: List<ProOp>,
    opCount: Int = ops.size,
    onOp: (ProOp) -> Unit = {},
    onBack: () -> Unit
) {
    var query by rememberSaveable { mutableStateOf("") }
    var filter by rememberSaveable { mutableStateOf("all") }
    NfScaffold(title = stringResource(R.string.pro_title), onBack = onBack) { padding ->
        Column(
            modifier = Modifier.fillMaxSize().padding(padding).padding(NfSpacing.page),
            verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
        ) {
            Text(stringResource(R.string.pro_backend, backend, abi ?: "unavailable"), style = NfType.meta)
            Text(stringResource(R.string.pro_ops, opCount), style = NfType.meta)
            Text(stringResource(R.string.pro_capabilities), style = NfType.sectionTitle)
            capabilities.sorted().forEach { cap ->
                Text(cap, modifier = Modifier.fillMaxWidth(), style = NfType.body)
            }
            Text(stringResource(R.string.pro_ops_title), style = NfType.sectionTitle)
            OutlinedTextField(
                value = query,
                onValueChange = { query = it },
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
                        onClick = { filter = key },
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
    }
}
