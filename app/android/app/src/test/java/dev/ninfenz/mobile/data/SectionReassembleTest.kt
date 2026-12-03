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
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class SectionFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var blockPayload: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
        "quick-assemble" -> CoreResponse.ok(buildJsonObject {
            put("markdown", "# 全文\n\n## 一\n甲")
            put("spec", buildJsonObject {
                put("schema", "nf-md-spec/1")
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
}

class SectionReassembleTest {
    @Test
    fun assembleSectionSendsBlockAndBaseMarkdown() = runBlocking {
        val dir = Files.createTempDirectory("nf-section").toFile()
        val bridge = SectionFakeBridge()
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
        val (markdown, error) = session.assembleSection("SEC-02")
        assertNull(error)
        assertEquals("# 全文\n\n## 一\n乙", markdown)
        val payload = bridge.blockPayload!!
        assertEquals("SEC-02", payload["block"]!!.jsonPrimitive.content)
        assertEquals("# 全文\n\n## 一\n甲", payload["base_markdown"]!!.jsonPrimitive.content)
        // 输入覆盖全部槽位：段落文本按槽位顺序直填
        val inputs = payload["inputs"]!!.jsonObject
        assertEquals("甲", inputs["SLT-01"]!!.jsonPrimitive.content)
        assertEquals("", inputs["SLT-02"]!!.jsonPrimitive.content)
    }
}
