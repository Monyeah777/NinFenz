package dev.ninfenz.mobile.data

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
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

    private fun planCheckResult(verdict: String = "pass"): kotlinx.serialization.json.JsonObject =
        buildJsonObject {
            put("schema", "nf-agent-plan-check/1")
            put("verdict", verdict)
            put("summary", buildJsonObject {
                put("steps", JsonPrimitive(3))
                put("risky", JsonPrimitive(1))
                put("irreversible", JsonPrimitive(0))
                put("scopes", JsonPrimitive(2))
            })
            put("issues", kotlinx.serialization.json.JsonArray(emptyList()))
        }

    private fun traceCheckResult(verdict: String = "pass"): kotlinx.serialization.json.JsonObject =
        buildJsonObject {
            put("schema", "nf-agent-trace-check/1")
            put("verdict", verdict)
            put("summary", buildJsonObject {
                put("steps", JsonPrimitive(2))
                put("ok", JsonPrimitive(2))
                put("failed", JsonPrimitive(0))
            })
            put("issues", kotlinx.serialization.json.JsonArray(emptyList()))
        }

    @Test
    fun checkPlanInvalidTextDoesNotCallCore() = runBlocking {
        var called = 0
        val outcome = TracePanelModel.checkPlan("{oops") {
            called++
            PanelResponse(ok = true, result = planCheckResult())
        }
        assertEquals(CheckOutcome.InvalidInput, outcome)
        assertEquals("非法 plan 文本不应调 core", 0, called)
    }

    @Test
    fun checkPlanParsesResultAndCounts() = runBlocking {
        val outcome = TracePanelModel.checkPlan("""{"schema":"nf-agent-plan/1","id":"ap_x"}""") {
            PanelResponse(ok = true, result = planCheckResult())
        }
        val done = outcome as? CheckOutcome.Done ?: error("expected Done, got $outcome")
        assertEquals(3, done.value.steps)
        assertEquals(1, done.value.risky)
        assertEquals(2, done.value.scopes)
        assertTrue(done.value.passed)
    }

    @Test
    fun checkTraceInvalidTraceDoesNotCallCore() = runBlocking {
        var called = 0
        val outcome = TracePanelModel.checkTrace(
            """{"schema":"nf-agent-plan/1","id":"ap_x"}""",
            "{not json"
        ) { _, _ ->
            called++
            PanelResponse(ok = true, result = traceCheckResult())
        }
        assertEquals(CheckOutcome.InvalidInput, outcome)
        assertEquals("非法 trace 文本不应调 core", 0, called)
    }

    @Test
    fun checkTraceParsesResultAndReportsFailure() = runBlocking {
        val outcome = TracePanelModel.checkTrace(
            """{"schema":"nf-agent-plan/1","id":"ap_x"}""",
            """{"schema":"nf-agent-trace/1","plan_digest":"${"a".repeat(64)}","events":[]}"""
        ) { _, _ ->
            PanelResponse(ok = true, result = traceCheckResult(verdict = "fail"))
        }
        val done = outcome as? CheckOutcome.Done ?: error("expected Done, got $outcome")
        assertEquals(2, done.value.steps)
        assertEquals(2, done.value.ok)
        assertTrue(!done.value.passed)
    }

    @Test
    fun importTargetsPlanField() {
        val outcome = TracePanelIo.importOutcome(TraceField.PLAN, "{}")
        assertEquals(ImportOutcome.Target(TraceField.PLAN, "{}"), outcome)
    }

    @Test
    fun importTargetsTraceFieldAndRejectsBlank() {
        assertEquals(ImportOutcome.Target(TraceField.TRACE, "x"), TracePanelIo.importOutcome(TraceField.TRACE, "x"))
        assertEquals(ImportOutcome.Invalid, TracePanelIo.importOutcome(TraceField.TRACE, "   "))
    }

    @Test
    fun exportIsNullWhenTraceBlank() {
        assertNull(TracePanelIo.exportRequest("", 0L))
        assertNull(TracePanelIo.exportRequest("   ", 0L))
    }

    @Test
    fun copyTargetIsNullWhenReportBlank() {
        assertNull(TracePanelIo.copyTarget(""))
        assertEquals("report", TracePanelIo.copyTarget("report"))
    }
}
