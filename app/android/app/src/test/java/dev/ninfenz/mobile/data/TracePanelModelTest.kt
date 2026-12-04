package dev.ninfenz.mobile.data

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * `TracePanelModel.executePlan` 的宿主逻辑证据（对应 §177 记录的空缺）：
 * 非法 plan 不调 core、core 失败写错误、成功填 trace + 计数、无 trace 视为不可解析。
 */
class TracePanelModelTest {
    private fun executeResult(trace: Boolean, executed: Int = 2): kotlinx.serialization.json.JsonObject =
        buildJsonObject {
            put("schema", "nf-agent-execute/1")
            put("verdict", "pass")
            put("summary", buildJsonObject {
                put("executed", JsonPrimitive(executed))
                put("skipped", JsonPrimitive(1))
                put("blocked", JsonPrimitive(0))
            })
            put(
                "issues",
                kotlinx.serialization.json.JsonArray(emptyList())
            )
            if (trace) {
                put("trace", buildJsonObject {
                    put("schema", "nf-agent-trace/1")
                    put("plan_digest", "a".repeat(64))
                    put("events", kotlinx.serialization.json.JsonArray(emptyList()))
                })
            }
        }

    @Test
    fun invalidPlanDoesNotCallCore() = runBlocking {
        var called = 0
        val outcome = TracePanelModel.executePlan("{not json") {
            called++
            PanelResponse(ok = true, result = executeResult(trace = true))
        }
        assertEquals(ExecuteOutcome.InvalidPlan, outcome)
        assertEquals("非法 plan 不应调 core", 0, called)
    }

    @Test
    fun coreFailureCarriesFormattedError() = runBlocking {
        val outcome = TracePanelModel.executePlan("""{"schema":"nf-agent-plan/1"}""") {
            PanelResponse(ok = false, result = null, error = "NF-E-002：计划不合法")
        }
        assertTrue(outcome is ExecuteOutcome.CoreFailed)
        assertEquals("NF-E-002：计划不合法", (outcome as ExecuteOutcome.CoreFailed).error)
    }

    @Test
    fun successFillsTraceAndCounts() = runBlocking {
        val outcome = TracePanelModel.executePlan("""{"schema":"nf-agent-plan/1"}""") {
            PanelResponse(ok = true, result = executeResult(trace = true, executed = 3))
        }
        assertTrue(outcome is ExecuteOutcome.Done)
        val done = outcome as ExecuteOutcome.Done
        assertEquals(3, done.executed)
        assertEquals(1, done.skipped)
        assertEquals(0, done.blocked)
        assertTrue("trace 应被序列化填回，含 schema", done.traceText.contains("nf-agent-trace/1"))
    }

    @Test
    fun missingTraceIsUnreadable() = runBlocking {
        val outcome = TracePanelModel.executePlan("""{"schema":"nf-agent-plan/1"}""") {
            PanelResponse(ok = true, result = executeResult(trace = false))
        }
        assertEquals(ExecuteOutcome.Unreadable, outcome)
    }
}
