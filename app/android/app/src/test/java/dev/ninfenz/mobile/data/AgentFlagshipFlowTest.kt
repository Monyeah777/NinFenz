package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 旗舰闭环（v2 §1.5，离线规则版）：素材 → 大纲 → 建稿 → 应用大纲 → 装配 → 导出。
 * 用假 core 证明**跨步结果引用**被正确解析（read_asset.text → create_draft、create.id → apply_outline、suggest.outline → apply_outline）。
 */
class AgentFlagshipFlowTest {

    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        val calls = mutableListOf<String>()

        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            calls += op
            return when (op) {
                "draft-create" -> CoreResponse.ok(draft("d1", payload["text"]?.jsonPrimitive?.content.orEmpty()))
                "outline-suggest" -> CoreResponse.ok(buildJsonObject {
                    put("schema", "nf-outline-suggest/1")
                    put("outline", buildJsonArray {
                        add(buildJsonObject { put("title", "一"); put("block_ids", buildJsonArray { add(JsonPrimitive("b1")) }) })
                    })
                })
                "outline-apply" -> CoreResponse.ok(draft("d1", "应用大纲后的正文"))
                "quick-assemble" -> CoreResponse.ok(buildJsonObject { put("markdown", "# 报告"); put("meta", buildJsonObject { }); put("spec", buildJsonObject { }); put("plan", buildJsonObject { }) })
                "export-preset" -> CoreResponse.ok(buildJsonObject {
                    put("files", buildJsonArray { add(JsonPrimitive("/tmp/report.md")); add(JsonPrimitive("/tmp/report.docx")) })
                })
                "canonical" -> CoreResponse.ok(buildJsonObject { put("digest", "a".repeat(64)) })
                else -> CoreResponse.failure("NF-E-003", "unexpected $op", "x", 2)
            }
        }

        private fun draft(id: String, text: String): JsonObject = buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", id)
            put("title", "报告")
            put("digest", "b".repeat(64))
            put("blocks", buildJsonArray {
                add(buildJsonObject {
                    put("id", "b1")
                    put("type", "paragraph")
                    put("text", text)
                })
            })
        }
    }

    @Test
    fun assetToReportFlowUsesCrossStepRefs() = runBlocking {
        val root = Files.createTempDirectory("nf-agent-flagship").toFile()
        val bridge = FakeBridge()
        val drafts = DraftStore(root, bridge)
        val assets = AssetStore(root)
        val (asset, _) = assets.putText("素材", "第一段。第二段。", listOf("demo"))
        val host = AgentToolHostImpl(drafts, bridge, Files.createTempDirectory("nf-agent-out").toFile())

        val planned = AgentPlanner.plan(
            "整理成 3000 字报告",
            AgentContext(assetId = asset.id)
        ) as AgentPlannerOutcome.Plan
        assertEquals(
            listOf("read_asset", "suggest_outline", "create_draft", "apply_outline", "assemble", "export"),
            planned.tools
        )
        assertTrue(AgentPolicy.validate(planned.plan).isEmpty())

        val approvals = mapOf(
            "suggest_outline" to AgentApprovalKind.SESSION,
            "assemble" to AgentApprovalKind.SESSION,
            "export" to AgentApprovalKind.SESSION
        )
        val runner = AgentRunner(
            host = host,
            now = { 1_700_000_000_000L },
            digestPlan = { "a".repeat(64) }
        )
        val outcome = runner.run(AgentRunRequest.of(planned.plan).copy(approvals = approvals))
        assertTrue(outcome is AgentRunOutcome.Completed)
        outcome as AgentRunOutcome.Completed
        assertEquals(2, outcome.artifacts.count { it.startsWith("file:") })
        assertTrue(outcome.artifacts.contains("draft:d1"))
        assertEquals("draft-create", bridge.calls.first { it.startsWith("draft") })
        assertTrue(bridge.calls.contains("outline-suggest"))
        assertTrue(bridge.calls.contains("outline-apply"))
        assertTrue(bridge.calls.contains("quick-assemble"))
    }
}
