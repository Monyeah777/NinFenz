package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * C8 V2：Agent 计划 → 命令序列（只编译，不执行）。
 *
 * 校验 `nf-agent-plan/1` 的每一步工具都在注册表里，按计划顺序产出可执行的命令
 * （工具 id + 参数 + 由注册表派生的风险/可逆性）。未知工具整单拒绝，不跳过。
 */
object AgentCommandCompiler {
    data class Command(
        val stepId: String,
        val tool: String,
        val args: JsonObject,
        val effect: String,
        val risk: String,
        val reversible: Boolean,
        val ops: List<String>,
    )

    sealed interface Result {
        data class Ok(val commands: List<Command>) : Result
        data class Failed(val reason: String) : Result
    }

    fun compile(plan: JsonObject): Result {
        val schema = plan["schema"]?.jsonPrimitive?.contentOrNull
        if (schema != "nf-agent-plan/1") return Result.Failed("不是 Agent 计划：$schema")
        val steps = plan["steps"] as? JsonArray
        if (steps == null || steps.isEmpty()) return Result.Failed("计划没有步骤")
        val commands = mutableListOf<Command>()
        steps.forEachIndexed { index, element ->
            val step = element as? JsonObject ?: return Result.Failed("第 ${index + 1} 步不是对象")
            val toolId = step["tool"]?.jsonPrimitive?.contentOrNull
                ?: return Result.Failed("第 ${index + 1} 步缺工具")
            val spec = AgentToolRegistry.find(toolId)
                ?: return Result.Failed("未知工具：$toolId（整单拒绝，不跳过）")
            commands += Command(
                stepId = step["id"]?.jsonPrimitive?.contentOrNull ?: "s" + (index + 1),
                tool = toolId,
                args = step["args"] as? JsonObject ?: JsonObject(emptyMap()),
                effect = spec.effect,
                risk = spec.risk,
                reversible = spec.reversible,
                ops = spec.ops,
            )
        }
        return Result.Ok(commands)
    }

    /** 命令序列的纯文本清单（给宿主展示/复制，不执行）。 */
    fun render(commands: List<Command>): String = commands.joinToString("\n") { command ->
        command.stepId + " " + command.tool + " " + command.args +
            " (effect=" + command.effect + " risk=" + command.risk + ")"
    }
}
