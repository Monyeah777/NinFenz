package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** C8 V2：Agent 计划 → 命令序列（顺序保持、未知工具整单拒绝）。 */
class AgentCommandCompilerTest {

    private fun plan(vararg tools: String) = buildJsonObject {
        put("schema", "nf-agent-plan/1")
        put("id", "ap_test")
        put("goal", "测试")
        put("steps", JsonArray(tools.mapIndexed { index, tool ->
            buildJsonObject {
                put("id", "s" + (index + 1))
                put("tool", tool)
                put("args", buildJsonObject { put("draft_id", "d1") })
            }
        }))
    }

    @Test
    fun compilesStepsInOrderWithRegistryMetadata() {
        val result = AgentCommandCompiler.compile(plan("assemble", "apply_suggestion"))
        assertTrue(result is AgentCommandCompiler.Result.Ok)
        val commands = (result as AgentCommandCompiler.Result.Ok).commands
        assertEquals(listOf("s1", "s2"), commands.map { it.stepId })
        assertEquals(listOf("assemble", "apply_suggestion"), commands.map { it.tool })
        assertEquals("R2", commands[0].risk)
        assertEquals(listOf("assemble"), commands[0].ops)
        assertEquals("d1", commands[0].args["draft_id"]!!.toString().trim('"'))
        assertTrue(AgentCommandCompiler.render(commands).contains("s1 assemble"))
    }

    @Test
    fun unknownToolRejectsWholePlan() {
        val result = AgentCommandCompiler.compile(plan("assemble", "no_such_tool"))
        assertTrue(result is AgentCommandCompiler.Result.Failed)
        assertTrue((result as AgentCommandCompiler.Result.Failed).reason.contains("no_such_tool"))
    }

    @Test
    fun wrongSchemaOrEmptyStepsRejected() {
        val wrong = buildJsonObject {
            put("schema", "nf-macro/1")
            put("steps", JsonArray(listOf(buildJsonObject { put("tool", "assemble") })))
        }
        assertTrue(AgentCommandCompiler.compile(wrong) is AgentCommandCompiler.Result.Failed)
        assertTrue(AgentCommandCompiler.compile(plan()) is AgentCommandCompiler.Result.Failed)
    }
}
