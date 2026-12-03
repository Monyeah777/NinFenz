package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 模拟 core：quick-assemble 给装配基线，assemble(block) 只替换目标节。 */
private class SectionFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var blockPayload: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
        "quick-assemble" -> CoreResponse.ok(buildJsonObject {
            put("markdown", "# 全文\n\n## 一\n甲")
            put("spec", buildJsonObject {
                put("schema", "nf-md-spec/1")
                put("heading_level", 2)
                put("sections", JsonArray(listOf(
                    section("SEC-01", "全文", 1),
                    section("SEC-02", "一", 2)
                )))
                put("slots", JsonArray(listOf(
                    buildJsonObject { put("id", "SLT-01") },
                    buildJsonObject { put("id", "SLT-02") }
                )))
            })
            put("plan", buildJsonObject { put("schema", "nf-assembly-plan/1") })
        })
        "assemble" -> {
            blockPayload = payload
            CoreResponse.ok(buildJsonObject { put("markdown", "# 全文\n\n## 一\n乙") })
        }
        else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
    }

    private fun section(id: String, title: String, order: Int) = buildJsonObject {
        put("id", id)
        put("title", title)
        put("order", order)
        put("required", true)
        put("slots", JsonArray(emptyList<kotlinx.serialization.json.JsonElement>()))
    }
}

class SectionReassembleTest {
    private fun openSession(bridge: SectionFakeBridge): Pair<DraftEditorSession, DraftStore> {
        val dir = Files.createTempDirectory("nf-section").toFile()
        val store = DraftStore(dir, bridge)
        store.save(buildJsonObject {
            put("schema", "nf-draft/1"); put("id", "d_sec"); put("title", "t"); put("lang", "zh")
            put("blocks", JsonArray(listOf(
                buildJsonObject { put("id", "b_01"); put("type", "heading"); put("text", "# 全文") },
                buildJsonObject { put("id", "b_02"); put("type", "paragraph"); put("text", "甲") }
            )))
            put("digest", "0".repeat(64))
        })
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_sec"))
        return Pair(session, store)
    }

    @Test
    fun assembleSectionSendsBlockAndBaseMarkdown() = runBlocking {
        val bridge = SectionFakeBridge()
        val (session, _) = openSession(bridge)
        val (recompute, error) = session.assembleSection("SEC-02")
        assertNull(error)
        assertNotNull(recompute)
        assertEquals("# 全文\n\n## 一\n乙", recompute!!.markdown)
        val payload = bridge.blockPayload!!
        assertEquals("SEC-02", payload["block"]!!.jsonPrimitive.content)
        assertEquals("# 全文\n\n## 一\n甲", payload["base_markdown"]!!.jsonPrimitive.content)
        // 输入覆盖全部槽位：段落文本按槽位顺序直填
        val inputs = payload["inputs"]!!.jsonObject
        assertEquals("甲", inputs["SLT-01"]!!.jsonPrimitive.content)
        assertEquals("", inputs["SLT-02"]!!.jsonPrimitive.content)
    }

    @Test
    fun reassembledSectionReportsDiffAndKeepsOutsideBytes() = runBlocking {
        val (session, _) = openSession(SectionFakeBridge())
        val (recompute, error) = session.assembleSection("SEC-02")
        assertNull(error)
        val result = recompute!!
        assertTrue(result.outsideUnchanged)
        assertEquals("## 一\n甲", result.before)
        assertEquals("## 一\n乙", result.after)
        assertTrue(result.diff.any { it.op == SectionDiff.REMOVE && it.text.contains("甲") })
        assertTrue(result.diff.any { it.op == SectionDiff.ADD && it.text.contains("乙") })
        assertTrue(result.diff.none { it.op != SectionDiff.SAME && it.text.contains("全文") })
    }

    @Test
    fun unknownSectionFailsClosed() = runBlocking {
        val (session, _) = openSession(SectionFakeBridge())
        val (recompute, error) = session.assembleSection("SEC-99")
        assertNull(recompute)
        assertTrue(error!!.contains("SEC-99"))
    }
}
