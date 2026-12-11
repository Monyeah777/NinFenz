package dev.ninfenz.studio.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.ninfenz.studio.ui.safeCall
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put

/**
 * 桌面 Agent 面（只读面）：粘贴/载入 `nf-agent-plan/1`，调 core 校验与只读执行，展示 trace。
 *
 * 边界（明示）：桌面端不生成计划、不执行写工具——计划由 App/CLI 产出；写路径留在 Android 控制面。
 */
@Composable
fun AgentScreen() {
    val scope = rememberCoroutineScope()
    var planText by remember { mutableStateOf(SAMPLE_PLAN) }
    var output by remember { mutableStateOf("粘贴计划后点「校验」或「只读执行」。") }
    var busy by remember { mutableStateOf(false) }

    fun run(op: String) {
        scope.launch {
            busy = true
            val plan = runCatching { Json.parseToJsonElement(planText).jsonObject }.getOrNull()
            if (plan == null) {
                output = "计划不是 JSON 对象（$op 未调用核心）"
                busy = false
                return@launch
            }
            val payload = buildJsonObject {
                put("plan", plan)
                if (op == "agent-plan-execute") {
                    put("max_steps", 50)
                    put("start_at_ms", 0)
                }
            }
            val response = safeCall(op, payload)
            output = if (response.ok) {
                pretty(response.result)
            } else {
                val error = response.error
                "${error?.code}: ${error?.message}\nfix: ${error?.fix}"
            }
            busy = false
        }
    }

    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Text(
            "桌面端只读 Agent：校验计划 + 执行只读白名单步骤；计划生成与写工具在 App/CLI。",
            style = MaterialTheme.typography.bodySmall
        )
        OutlinedTextField(
            value = planText,
            onValueChange = { planText = it },
            label = { Text("nf-agent-plan/1（JSON）") },
            modifier = Modifier.fillMaxWidth(),
            minLines = 12
        )
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Button(onClick = { run("agent-plan-check") }, enabled = !busy) { Text("校验计划") }
            Button(onClick = { run("agent-plan-execute") }, enabled = !busy) { Text("只读执行") }
        }
        Text(output, style = MaterialTheme.typography.bodySmall)
    }
}

private fun pretty(element: JsonElement?): String =
    if (element == null) "(空结果)" else runCatching {
        Json { prettyPrint = true }.encodeToString(JsonElement.serializer(), element)
    }.getOrElse { element.toString() }

private val SAMPLE_PLAN = """
{
  "schema": "nf-agent-plan/1",
  "id": "ap_desktop",
  "goal": "校验只读计划",
  "mode": "suggest",
  "budget": { "max_steps": 3, "max_tokens": 1000, "max_seconds": 60 },
  "permissions": { "profile": "suggest", "scopes": ["draft"] },
  "steps": [
    {
      "id": "s1",
      "tool": "canonical",
      "args": { "value": { "a": 1 } },
      "effect": "read",
      "risk": "R0",
      "reversible": true
    }
  ],
  "status": "planned"
}
""".trimIndent()
