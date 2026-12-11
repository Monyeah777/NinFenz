package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.AgentReplay
import dev.ninfenz.mobile.data.AgentTrace
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** D1 v1 只读轨迹回放：选一条 trace，按步前进/后退，显示 denied 原因；不执行任何工具。 */
@Composable
internal fun AgentTraceDialog(
    traces: List<AgentTrace>,
    onDismiss: () -> Unit
) {
    var selected by remember { mutableStateOf(traces.firstOrNull()) }
    var upto by remember(selected) { mutableStateOf(0) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.agent_trace_title)) },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
            ) {
                if (traces.isEmpty()) {
                    Text(stringResource(R.string.agent_trace_empty), style = NfType.meta)
                } else {
                    Text(
                        stringResource(
                            R.string.agent_trace_pick,
                            selected?.planId.orEmpty(),
                            traces.size
                        ),
                        style = NfType.meta,
                        modifier = Modifier.testTag("agent_trace_pick")
                    )
                    val trace = selected ?: traces.first()
                    Text(trace.goal, style = NfType.itemTitle)
                    val visible = AgentReplay.visible(trace, upto)
                    if (visible.isEmpty()) {
                        Text(stringResource(R.string.agent_trace_start), style = NfType.meta)
                    }
                    visible.forEach { event ->
                        Text(
                            event.stepId + " · " + event.tool + " · " + event.status +
                                (event.code?.let { " · " + it } ?: ""),
                            style = NfType.meta,
                            color = if (event.status == "denied") {
                                MaterialTheme.colorScheme.error
                            } else {
                                MaterialTheme.colorScheme.onSurfaceVariant
                            },
                            modifier = Modifier.testTag("agent_trace_step_" + event.stepId)
                        )
                        event.message?.let { Text("  " + it, style = NfType.meta) }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                        TextButton(
                            onClick = { upto = (upto - 1).coerceAtLeast(0) },
                            enabled = upto > 0,
                            modifier = Modifier.heightIn(min = 48.dp).testTag("agent_trace_prev")
                        ) { Text(stringResource(R.string.agent_trace_prev)) }
                        TextButton(
                            onClick = { upto = (upto + 1).coerceAtMost(trace.events.size) },
                            enabled = upto < trace.events.size,
                            modifier = Modifier.heightIn(min = 48.dp).testTag("agent_trace_next")
                        ) { Text(stringResource(R.string.agent_trace_next)) }
                        Text(
                            "$upto/${trace.events.size}",
                            style = NfType.meta,
                            modifier = Modifier.testTag("agent_trace_count")
                        )
                    }
                    if (traces.size > 1) {
                        TextButton(
                            onClick = {
                                val index = traces.indexOf(trace)
                                selected = traces[(index + 1) % traces.size]
                            },
                            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                .testTag("agent_trace_cycle")
                        ) { Text(stringResource(R.string.agent_trace_cycle)) }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss, modifier = Modifier.testTag("agent_trace_close")) {
                Text(stringResource(android.R.string.ok))
            }
        }
    )
}
