package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PromptCompilerTest {

    private fun task(id: String, slot: String, skipped: Boolean) = buildJsonObject {
        put("id", id)
        put("section_id", "SEC-01")
        put("slot_id", slot)
        put("title", "标题 " + slot)
        put("kind", "text")
        put("prompt", "写出 " + slot)
        put("max_chars", 200)
        put("skipped", skipped)
        put("acceptance", buildJsonArray {})
    }

    private fun packJson() = buildJsonObject {
        put("schema", "nf-prompt-pack/1")
        put("spec_digest", "b".repeat(64))
        put("tasks", buildJsonArray {
            add(task("T01", "SLT-01", false))
            add(task("T02", "SLT-02", true))
        })
        // bundle 只含未跳过任务（与核心行为一致）：T02 被 skip，不出现
        put("bundle_markdown", "## T01 · 标题 SLT-01\n\n第一段")
    }

    private val spec = buildJsonObject {
        put("schema", "nf-md-spec/1")
        put("id", "spec-x")
        put("title", "t")
        put("version", "1.0.0")
        put("heading_level", 2)
        put("sections", buildJsonArray {})
        put("slots", buildJsonArray {})
        put("constraints", buildJsonArray {})
        put("acceptance", buildJsonArray {})
        put("references", buildJsonArray {})
    }

    @Test
    fun compilesAndParsesPack() = kotlinx.coroutines.runBlocking {
        val bridge = FakeCoreBridge().enqueue(CoreResponse.ok(packJson()))
        val outcome = PromptCompiler(bridge).compile(spec, mapOf("SLT-02" to "素材"), style = "具体")
        assertTrue(outcome is PromptCompileOutcome.Ok)
        val pack = (outcome as PromptCompileOutcome.Ok).pack
        assertEquals(2, pack.tasks.size)
        assertEquals("prompt-compile", bridge.calls[0].first)
        assertEquals("具体", bridge.calls[0].second["style"]?.let { (it as kotlinx.serialization.json.JsonPrimitive).content })
    }

    @Test
    fun coreFailureIsSurfaced() = kotlinx.coroutines.runBlocking {
        val bridge = FakeCoreBridge().enqueue(
            CoreResponse.failure("NF-AI-003", "spec 缺 slots", "请在 spec 中补 slots 后重试", 1)
        )
        val outcome = PromptCompiler(bridge).compile(spec)
        assertTrue(outcome is PromptCompileOutcome.Failure)
        assertEquals("NF-AI-003", (outcome as PromptCompileOutcome.Failure).code)
    }

    @Test
    fun chunksMapToActiveSlots() = kotlinx.coroutines.runBlocking {
        val bridge = FakeCoreBridge().enqueue(CoreResponse.ok(packJson()))
        val pack = (PromptCompiler(bridge).compile(spec) as PromptCompileOutcome.Ok).pack
        val slots = chunksToSlots(pack)
        assertEquals(setOf("SLT-01"), slots!!.keys)
        assertTrue(slots.getValue("SLT-01").contains("第一段"))
    }

    @Test
    fun chunkMismatchReturnsNull() {
        val pack = dev.ninfenz.mobile.model.PromptPackModel.parse(packJson())
        // bundle 只有 2 段、但把 skipped 清掉后 2 个任务都活跃 → 仍应匹配；构造不匹配用空 bundle
        val bad = buildJsonObject {
            put("schema", "nf-prompt-pack/1")
            put("spec_digest", "b".repeat(64))
            put("tasks", buildJsonArray { add(task("T01", "SLT-01", false)) })
            put("bundle_markdown", "")
        }
        assertNull(chunksToSlots(dev.ninfenz.mobile.model.PromptPackModel.parse(bad)))
        assertTrue(pack.activeTasks().isNotEmpty())
    }
}
