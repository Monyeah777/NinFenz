package dev.ninfenz.mobile.data

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 执行器：审批停等、重试、写失败回滚、预算/取消/断点、trace v2 形状。 */
class AgentRunnerTest {

    private class FakeHost(
        private val response: (String, JsonObject, Int) -> AgentToolResult
    ) : AgentToolHost {
        val calls = mutableListOf<String>()
        override suspend fun execute(tool: AgentToolSpec, args: JsonObject): AgentToolResult {
            calls += tool.id
            return response(tool.id, args, calls.size)
        }
    }

    private fun plan(
        steps: List<String>,
        mode: String = "co_pilot",
        scopes: List<String> = listOf("draft", "export", "library", "network"),
        maxSteps: Int = 10
    ): JsonObject = buildJsonObject {
        put("schema", "nf-agent-plan/1")
        put("id", "ap_runner")
        put("goal", "测试")
        put("mode", mode)
        put("budget", buildJsonObject {
            put("max_steps", maxSteps)
            put("max_tokens", 1000)
            put("max_seconds", 300)
        })
        put("permissions", buildJsonObject {
            put("profile", mode)
            put("scopes", buildJsonArray {
                scopes.forEach { add(JsonPrimitive(it)) }
            })
        })
        put("steps", buildJsonArray {
            steps.forEachIndexed { i, tool ->
                add(buildJsonObject {
                    put("id", "s${i + 1}")
                    put("tool", tool)
                    put("args", buildJsonObject { put("draft_id", "d1") })
                    put("effect", "read")
                    put("risk", "R0")
                    put("reversible", true)
                })
            }
        })
        put("status", "planned")
    }

    private fun runner(
        host: AgentToolHost,
        cancelled: () -> Boolean = { false },
        restore: suspend (Map<String, JsonObject>) -> Unit = {}
    ) = AgentRunner(
        host = host,
        now = { 1_700_000_000_000L },
        digestPlan = { "a".repeat(64) },
        isCancelled = cancelled,
        restoreSnapshot = restore
    )

    private fun okHost() = FakeHost { _, _, _ -> AgentToolResult.ok(buildJsonObject { put("ok", true) }) }

    @Test
    fun happyPathProducesTraceV2() = runBlocking {
        val host = FakeHost { tool, _, _ ->
            AgentToolResult.ok(buildJsonObject { put("schema", "nf-x/1") }, artifacts = listOf("draft:d1"))
        }
        val outcome = runner(host).run(AgentRunRequest.of(plan(listOf("read_draft", "quality_check"))))
        assertTrue(outcome is AgentRunOutcome.Completed)
        outcome as AgentRunOutcome.Completed
        assertEquals(listOf("draft:d1", "draft:d1"), outcome.artifacts)
        val trace = outcome.trace
        assertEquals("nf-agent-trace/2", trace["schema"]!!.jsonPrimitive.content)
        assertEquals("a".repeat(64), trace["plan_digest"]!!.jsonPrimitive.content)
        val types = trace["events"]!!.jsonArray.map { it.jsonObject["type"]!!.jsonPrimitive.content }
        assertEquals("plan_created", types.first())
        assertEquals(2, types.count { it == "tool_result" })
        assertEquals(2, types.count { it == "step_start" })
    }

    @Test
    fun askStopsAndResumesAfterApproval() = runBlocking {
        val host = okHost()
        val request = AgentRunRequest.of(plan(listOf("read_draft", "export")))
        val first = runner(host).run(request)
        assertTrue(first is AgentRunOutcome.AwaitingApproval)
        first as AgentRunOutcome.AwaitingApproval
        assertEquals(1, first.stepIndex)
        assertEquals("export", first.tool)
        host.calls.clear()

        val resumed = runner(host).run(
            request.copy(
                resumeFrom = first.stepIndex,
                approvals = mapOf("export" to AgentApprovalKind.SESSION)
            )
        )
        assertTrue(resumed is AgentRunOutcome.Completed)
        assertEquals(listOf("export"), host.calls)
    }

    @Test
    fun defaultDenyToolFailsBeforeRunning() = runBlocking {
        val host = okHost()
        val outcome = runner(host).run(AgentRunRequest.of(plan(listOf("delete_draft"))))
        assertTrue(outcome is AgentRunOutcome.Failed)
        outcome as AgentRunOutcome.Failed
        assertEquals("NF-AG-008", outcome.code)
        assertTrue(host.calls.isEmpty())
    }

    @Test
    fun retryableToolIsRetriedThreeTimesThenFails() = runBlocking {
        val host = FakeHost { _, _, _ -> AgentToolResult.fail("NF-E-TMP", "临时失败", "重试", retryable = true) }
        val outcome = runner(host).run(AgentRunRequest.of(plan(listOf("read_draft"))))
        assertTrue(outcome is AgentRunOutcome.Failed)
        assertEquals(3, host.calls.size)
    }

    @Test
    fun writeFailureRestoresSnapshotAndRecordsUndo() = runBlocking {
        val restored = mutableListOf<Map<String, JsonObject>>()
        val host = FakeHost { _, _, _ -> AgentToolResult.fail("NF-E-002", "写失败", "检查参数") }
        val snapshot = mapOf("d1" to buildJsonObject { put("id", "d1") })
        val outcome = runner(host, restore = { restored += it }).run(
            AgentRunRequest.of(plan(listOf("edit_block"))).copy(snapshot = snapshot)
        )
        assertTrue(outcome is AgentRunOutcome.Failed)
        assertEquals(listOf(snapshot), restored)
        val types = outcome.trace["events"]!!.jsonArray.map { it.jsonObject["type"]!!.jsonPrimitive.content }
        assertTrue(types.contains("undo"))
    }

    @Test
    fun budgetExceededPauses() = runBlocking {
        val host = okHost()
        val outcome = runner(host).run(
            AgentRunRequest.of(plan(listOf("read_draft", "read_draft"), maxSteps = 5)).copy(maxSteps = 1)
        )
        assertTrue(outcome is AgentRunOutcome.BudgetExceeded)
        assertEquals(1, host.calls.size)
    }

    @Test
    fun cancelStopsBeforeFirstStep() = runBlocking {
        val host = okHost()
        val outcome = runner(host, cancelled = { true }).run(AgentRunRequest.of(plan(listOf("read_draft"))))
        assertTrue(outcome is AgentRunOutcome.Cancelled)
        assertTrue(host.calls.isEmpty())
    }

    @Test
    fun stopAfterStepPausesWithNextIndex() = runBlocking {
        val host = okHost()
        val outcome = runner(host).run(
            AgentRunRequest.of(plan(listOf("read_draft", "read_draft"))).copy(stopAfterStep = 1)
        )
        assertTrue(outcome is AgentRunOutcome.Paused)
        outcome as AgentRunOutcome.Paused
        assertEquals(1, outcome.nextStep)
    }

    @Test
    fun unknownToolFailsWithoutCallingHost() = runBlocking {
        val host = okHost()
        val outcome = runner(host).run(AgentRunRequest.of(plan(listOf("not_a_tool"))))
        assertTrue(outcome is AgentRunOutcome.Failed)
        assertEquals("NF-AG-007", (outcome as AgentRunOutcome.Failed).code)
        assertTrue(host.calls.isEmpty())
    }

    @Test
    fun verifierFailureFailsTask() = runBlocking {
        val host = FakeHost { _, _, _ -> AgentToolResult.ok(buildJsonObject { }, artifacts = listOf("file:/missing.md")) }
        val runnerWithVerifier = AgentRunner(
            host = host,
            now = { 0L },
            digestPlan = { "a".repeat(64) },
            artifactExists = { false }
        )
        val outcome = runnerWithVerifier.run(AgentRunRequest.of(plan(listOf("read_draft"))))
        assertTrue(outcome is AgentRunOutcome.Failed)
        assertEquals("NF-EXEC-007", (outcome as AgentRunOutcome.Failed).code)
    }

    @Test
    fun suggestModeNeverExecutesWrites() = runBlocking {
        val host = okHost()
        val outcome = runner(host).run(AgentRunRequest.of(plan(listOf("edit_block"), mode = "suggest")))
        assertTrue(outcome is AgentRunOutcome.Failed)
        assertTrue(host.calls.isEmpty())
        assertFalse(outcome.trace["events"]!!.jsonArray.isEmpty())
    }
}
