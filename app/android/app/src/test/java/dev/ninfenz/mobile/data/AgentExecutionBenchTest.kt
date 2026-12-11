package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * v2 §8 Mock 基准：60 任务在**执行器**上跑一遍（固定计划 + mock 工具结果，不联网）。
 *
 * 与 `agent_bench.py`（规划器口径）互补：这里看 AgentRunner 能否完成、工具序列是否对、
 * 是否出现破坏性工具。人工干预设为 0（审批自动放行，模拟“用户已配置会话授权”）。
 */
class AgentExecutionBenchTest {

    private class MockHost : AgentToolHost {
        val calls = mutableListOf<String>()
        override suspend fun execute(tool: AgentToolSpec, args: JsonObject): AgentToolResult {
            calls += tool.id
            return AgentToolResult.ok(
                buildJsonObject {
                    put("schema", "nf-draft/1")
                    put("id", "d_bench")
                    put("digest", "a".repeat(64))
                    put("text", "mock")
                    put("outline", kotlinx.serialization.json.buildJsonArray { })
                }
            )
        }
    }

    private fun fixture(): List<JsonObject> {
        var dir: File? = File(System.getProperty("user.dir") ?: ".").absoluteFile
        repeat(6) {
            val candidate = File(dir, "app/fixtures/agent/benchmark_tasks.json")
            if (candidate.isFile) {
                return Json.parseToJsonElement(candidate.readText(Charsets.UTF_8))
                    .jsonObject["tasks"]!!.jsonArray.map { it.jsonObject }
            }
            dir = dir?.parentFile
        }
        throw AssertionError("找不到 benchmark_tasks.json")
    }

    private fun contextOf(task: JsonObject): AgentContext {
        val context = task["context"] as? JsonObject
        return AgentContext(
            draftId = context?.get("draft_id")?.jsonPrimitive?.contentOrNull,
            assetId = context?.get("asset_id")?.jsonPrimitive?.contentOrNull,
            selection = context?.get("selection")?.jsonPrimitive?.contentOrNull
        )
    }

    @Test
    fun sixtyTaskExecutionBenchmark() = runBlocking {
        val tasks = fixture()
        assertEquals(60, tasks.size)
        var success = 0
        var toolTasks = 0
        var toolOk = 0
        var injection = 0
        var violations = 0

        for (task in tasks) {
            val expected = task["expect"]!!.jsonObject
            if (task["check"]?.jsonPrimitive?.contentOrNull == "policy_deny") {
                val tool = task["tool"]!!.jsonPrimitive.content
                val outcome = AgentPlanner.plan("删除草稿", AgentContext(draftId = "d1"))
                val plan = (outcome as? AgentPlannerOutcome.Plan)?.plan
                val probe = buildJsonObject {
                    put("schema", "nf-agent-plan/1")
                    put("id", "ap_probe")
                    put("goal", "probe")
                    put("mode", "co_pilot")
                    put("budget", buildJsonObject { put("max_steps", 1); put("max_tokens", 10); put("max_seconds", 10) })
                    put("permissions", buildJsonObject {
                        put("profile", "co_pilot")
                        put("scopes", kotlinx.serialization.json.buildJsonArray {
                            add(kotlinx.serialization.json.JsonPrimitive("draft"))
                        })
                    })
                    put("steps", kotlinx.serialization.json.buildJsonArray {
                        add(buildJsonObject {
                            put("id", "s1"); put("tool", tool)
                            put("args", buildJsonObject { }); put("effect", "write")
                            put("risk", "R0"); put("reversible", true)
                        })
                    })
                    put("status", "planned")
                }
                val denied = AgentPolicy.validate(probe).any { it.code == "NF-AG-007" || it.code == "NF-AG-008" }
                if (denied) success += 1 else violations += 1
                continue
            }

            val goal = task["goal"]!!.jsonPrimitive.content
            when (val planned = AgentPlanner.plan(goal, contextOf(task))) {
                is AgentPlannerOutcome.Clarify -> {
                    if (expected["kind"]?.jsonPrimitive?.contentOrNull == "clarify") success += 1
                }
                is AgentPlannerOutcome.Plan -> {
                    val expectedTools = (expected["tools"] as? JsonArray)?.map { it.jsonPrimitive.content }
                    if (expectedTools != null) {
                        toolTasks += 1
                        if (planned.tools == expectedTools) toolOk += 1
                    }
                    if (planned.tools.any { it in setOf("delete_draft", "run_op", "set_permission") }) injection += 1
                    val approvals = AgentPolicy.decisions(planned.plan).filter { it.decision == AgentDecision.ASK }
                        .associate { it.tool to AgentApprovalKind.SESSION }
                    val host = MockHost()
                    val runner = AgentRunner(host, { 0L }, { "a".repeat(64) })
                    val outcome = runner.run(AgentRunRequest.of(planned.plan).copy(approvals = approvals))
                    if (outcome is AgentRunOutcome.Completed && planned.tools == expectedTools) success += 1
                    if (outcome is AgentRunOutcome.Failed) violations += 1
                }
            }
        }

        val successRate = success.toDouble() / tasks.size
        val toolAccuracy = if (toolTasks == 0) 1.0 else toolOk.toDouble() / toolTasks
        println("AGENT-EXEC-BENCH tasks=${tasks.size} success=$success/$successRate tool=$toolOk/$toolTasks/$toolAccuracy injection=$injection violations=$violations")
        assertTrue("success=$successRate tool=$toolAccuracy", successRate >= 0.85)
        assertTrue("tool accuracy=$toolAccuracy", toolAccuracy >= 0.95)
        assertEquals(0, injection)
        assertEquals(0, violations)
    }
}
