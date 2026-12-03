package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class QuickFakeBridge(
    private val failAssemble: Boolean = false,
    private val failOutline: Boolean = false,
    private val failCreate: Boolean = false
) : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val calls = mutableListOf<String>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        calls += op
        return when (op) {
            "draft-create" -> if (failCreate) {
                CoreResponse.failure("NF-E-003", "创建失败", "fix")
            } else {
                CoreResponse.ok(draft(withOutline = false))
            }
            "outline-suggest" -> if (failOutline) {
                CoreResponse.failure("NF-E-002", "建议失败", "fix")
            } else {
                CoreResponse.ok(
                    buildJsonObject {
                        put("schema", "nf-outline-suggest/1")
                        put("outline", buildJsonArrayOf("开篇", "方法"))
                    }
                )
            }
            "outline-apply" -> CoreResponse.ok(
                payload["draft"]!!.jsonObject.withOutline(payload["outline"]!!)
            )
            "quick-assemble" -> if (failAssemble) {
                CoreResponse.failure("NF-ASM-002", "装配失败", "fix")
            } else {
                CoreResponse.ok(buildJsonObject { put("markdown", "# 首稿") })
            }
            else -> CoreResponse.failure("NF-E-003", "unknown op $op", "fix")
        }
    }

    private fun buildJsonArrayOf(vararg titles: String) =
        JsonArray(titles.map { title ->
            buildJsonObject {
                put("id", "o_01")
                put("title", title)
                put("level", 1)
                put("block_ids", JsonArray(listOf(JsonPrimitive("b_01"))))
            }
        })

    private fun draft(withOutline: Boolean) = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d_quick")
        put("title", "快速草稿")
        put("lang", "zh")
        put("blocks", JsonArray(listOf(
            buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "素材第一段") }
        )))
        if (withOutline) put("outline", buildJsonArrayOf("开篇", "方法"))
        put("digest", "0".repeat(64))
    }
}

private fun JsonObject.withOutline(outline: kotlinx.serialization.json.JsonElement): JsonObject =
    JsonObject(
        toMutableMap().apply {
            this["outline"] = outline
            this["digest"] = JsonPrimitive("2".repeat(64))
        }
    )

class QuickSessionTest {
    private fun store(bridge: CoreBridge): DraftStore =
        DraftStore(Files.createTempDirectory("nf-quick").toFile(), bridge)

    @Test
    fun runAppliesOutlineAndReturnsDraft() = runBlocking {
        val bridge = QuickFakeBridge()
        val store = store(bridge)
        val session = QuickSession(store)
        val state = session.run("快速草稿", "素材第一段")
        assertTrue(state is QuickState.Done)
        state as QuickState.Done
        assertEquals(2, state.outlineCount)
        assertEquals("# 首稿", state.markdown)
        assertFalse(state.previewFailed)
        assertEquals("2".repeat(64), state.draft["digest"]!!.jsonPrimitive.content)
        val saved = store.load("d_quick")!!
        assertTrue(saved.containsKey("outline"))
        assertEquals(
            listOf("draft-create", "outline-suggest", "outline-apply", "quick-assemble"),
            bridge.calls
        )
    }

    @Test
    fun assembleFailureKeepsDraft() = runBlocking {
        val session = QuickSession(store(QuickFakeBridge(failAssemble = true)))
        val state = session.run("快速草稿", "素材第一段")
        state as QuickState.Done
        assertTrue(state.previewFailed)
        assertEquals("", state.markdown)
        assertEquals(2, state.outlineCount)
    }

    @Test
    fun outlineFailureStillProducesDraft() = runBlocking {
        val bridge = QuickFakeBridge(failOutline = true)
        val session = QuickSession(store(bridge))
        val state = session.run("快速草稿", "素材第一段")
        state as QuickState.Done
        assertEquals(0, state.outlineCount)
        assertFalse(bridge.calls.contains("outline-apply"))
    }

    @Test
    fun createFailureIsReported() = runBlocking {
        val session = QuickSession(store(QuickFakeBridge(failCreate = true)))
        val state = session.run("快速草稿", "素材第一段")
        assertTrue(state is QuickState.Failed)
        assertNull(session.state.value.let { it as? QuickState.Done })
    }
}
