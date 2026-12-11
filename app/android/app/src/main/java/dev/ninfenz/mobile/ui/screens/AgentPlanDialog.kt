package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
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
import dev.ninfenz.mobile.data.AgentCommandCompiler
import dev.ninfenz.mobile.data.AgentPlanDraft
import dev.ninfenz.mobile.data.AgentPolicy
import dev.ninfenz.mobile.data.AgentStepInput
import dev.ninfenz.mobile.data.AgentToolRegistry
import dev.ninfenz.mobile.data.AgentTrace
import dev.ninfenz.mobile.data.AgentTraceBuilder
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** D1 v2 计划编辑：目标 + 步骤（工具）+ 权限范围；effect/risk 由注册表派生。 */
@Composable
internal fun AgentPlanDialog(
    onDismiss: () -> Unit,
    onSaved: (AgentTrace) -> Unit
) {
    var goal by remember { mutableStateOf("") }
    var steps by remember { mutableStateOf(listOf(AgentStepInput("read_draft"))) }
    var scopes by remember { mutableStateOf(setOf("draft")) }
    var error by remember { mutableStateOf<String?>(null) }
    val incomplete = stringResource(R.string.agent_plan_incomplete)

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.agent_plan_title)) },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
            ) {
                OutlinedTextField(
                    value = goal,
                    onValueChange = { goal = it },
                    label = { Text(stringResource(R.string.agent_plan_goal)) },
                    singleLine = true,
                    modifier = Modifier.width(260.dp).testTag("agent_plan_goal")
                )
                Text(stringResource(R.string.agent_plan_scopes), style = NfType.meta)
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                    listOf("draft", "project", "export", "network").forEach { scope ->
                        FilterChip(
                            selected = scope in scopes,
                            onClick = {
                                scopes = if (scope in scopes) scopes - scope else scopes + scope
                            },
                            label = { Text(scope) },
                            modifier = Modifier.testTag("agent_scope_$scope")
                        )
                    }
                }
                Text(stringResource(R.string.agent_plan_steps), style = NfType.meta)
                steps.forEachIndexed { index, step ->
                    Column(verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                            OutlinedTextField(
                                value = step.tool,
                                onValueChange = { value ->
                                    steps = steps.toMutableList().also { it[index] = step.copy(tool = value) }
                                },
                                label = { Text(stringResource(R.string.agent_plan_tool)) },
                                singleLine = true,
                                modifier = Modifier.width(200.dp).testTag("agent_step_tool_$index")
                            )
                            TextButton(
                                onClick = { steps = steps.filterIndexed { i, _ -> i != index } },
                                enabled = steps.size > 1,
                                modifier = Modifier.heightIn(min = 48.dp)
                                    .testTag("agent_step_remove_$index")
                            ) { Text("−") }
                        }
                        val spec = AgentToolRegistry.find(step.tool.trim())
                        Text(
                            text = if (spec == null) {
                                stringResource(R.string.agent_plan_tool_unknown)
                            } else {
                                stringResource(R.string.agent_plan_step_meta, spec.effect, spec.risk)
                            },
                            style = NfType.meta
                        )
                    }
                }
                TextButton(
                    onClick = { steps = steps + AgentStepInput("read_draft") },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("agent_step_add")
                ) { Text(stringResource(R.string.agent_plan_add_step)) }
                // C8 V2：计划→命令序列桥（只预览，不执行）。
                val commandPreview = remember(goal, steps, scopes) {
                    val built = AgentPlanDraft.build(goal, steps, scopes.toList(), mode = "co_pilot")
                    if (built == null) {
                        null
                    } else {
                        when (val compiled = AgentCommandCompiler.compile(built)) {
                            is AgentCommandCompiler.Result.Ok ->
                                AgentCommandCompiler.render(compiled.commands).lineSequence().firstOrNull()
                            is AgentCommandCompiler.Result.Failed -> compiled.reason
                        }
                    }
                }
                commandPreview?.let {
                    Text(
                        stringResource(R.string.agent_plan_commands, it),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.testTag("agent_plan_commands")
                    )
                }
                error?.let {
                    Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.error)
                }
            }
        },
        confirmButton = {
            TextButton(
                onClick = {
                    val plan = AgentPlanDraft.build(goal, steps, scopes.toList(), mode = "co_pilot")
                    if (plan == null) {
                        error = incomplete
                    } else {
                        val issues = AgentPolicy.validate(plan)
                        if (issues.isNotEmpty()) {
                            error = issues.first().code + " · " + issues.first().message
                        } else {
                            onSaved(AgentTraceBuilder.build(plan))
                        }
                    }
                },
                modifier = Modifier.testTag("agent_plan_save")
            ) { Text(stringResource(R.string.agent_plan_save)) }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text(stringResource(android.R.string.cancel)) }
        }
    )
}
