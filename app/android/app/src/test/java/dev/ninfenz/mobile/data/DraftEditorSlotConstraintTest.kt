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
import kotlinx.serialization.json.put
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 记录 quick-assemble 入参的假 core。 */
private class SlotBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val payloads = mutableListOf<JsonObject>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        payloads += payload
        return when (op) {
            "quick-assemble" -> CoreResponse.ok(buildJsonObject { put("markdown", "# 成品\n\n正文") })
            else -> CoreResponse.failure("NF-E-003", "unknown op $op", "fix")
        }
    }
}

class DraftEditorSlotConstraintTest {

    private fun session(): Pair<DraftEditorSession, SlotBridge> {
        val dir = Files.createTempDirectory("nf-slot-constraint").toFile()
        val bridge = SlotBridge()
        val store = DraftStore(dir, bridge)
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_slot"); put("title", "槽位草稿")
                put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "正文") }
                )))
                put("digest", "0".repeat(64))
            }
        )
        val session = DraftEditorSession(
            store = store,
            recovery = EditorRecoveryStore(dir),
            scope = CoroutineScope(Dispatchers.Unconfined),
            journalDispatcher = Dispatchers.Unconfined,
        ).also { it.open("d_slot") }
        session.lastSlotSpec = buildJsonObject {
            put("schema", "nf-md-spec/1")
            put("slots", JsonArray(listOf(
                buildJsonObject {
                    put("id", "SLT-01"); put("name", "主题"); put("required", true)
                    put("budget", buildJsonObject { put("max_chars", 5) })
                },
                buildJsonObject { put("id", "SLT-02"); put("name", "可选"); put("required", false) }
            )))
        }
        return session to bridge
    }

    @Test
    fun requiredSlotMissingBlocksAssemblyBeforeCore() = runBlocking {
        val (session, bridge) = session()
        val (markdown, error) = session.assemblePreview(mapOf("SLT-01" to ""))
        assertNull(markdown)
        assertNotNull(error)
        assertTrue("应指出必填槽位，实际：$error", error!!.contains("必填"))
        assertTrue("应拦在 core 之前，实际调用：${bridge.payloads.size}", bridge.payloads.isEmpty())
    }

    @Test
    fun overlongSlotIsTruncatedToBudget() = runBlocking {
        val (session, bridge) = session()
        val (markdown, error) = session.assemblePreview(mapOf("SLT-01" to "一二三四五六七八"))
        assertNull(error)
        assertNotNull(markdown)
        val request = bridge.payloads.last()
        val inputs = request["inputs"] as JsonObject
        assertTrue("超长槽位应按 max_chars 截断", inputs["SLT-01"].toString().trim('"').length <= 5)
    }

    @Test
    fun nullSlotsSkipConstraintsSoOfflinePreviewStillWorks() = runBlocking {
        val (session, _) = session()
        val (markdown, error) = session.assemblePreview(null)
        assertNull(error)
        assertNotNull(markdown)
    }
}
