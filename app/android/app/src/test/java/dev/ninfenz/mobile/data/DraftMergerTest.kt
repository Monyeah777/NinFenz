package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** B6 多稿合并：空 base 占位、三路请求形状、合并稿落盘；重复段落检测。 */
class DraftMergerTest {

    private class MergeBridge(private val fail: Boolean = false) : CoreBridge {
        var payloadSeen: JsonObject? = null
        override val backendName = "fake"
        override fun abiVersion() = "nf-app-core/1"

        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            if (op != "draft-merge") return CoreResponse.failure("NF-E-003", "unexpected $op", "test")
            payloadSeen = payload
            if (fail) return CoreResponse.failure("NF-E-002", "merge failed", "test")
            return CoreResponse.ok(buildJsonObject {
                put("schema", "nf-draft-merge/1")
                put("draft", buildJsonObject {
                    put("schema", "nf-draft/1")
                    put("id", "d_merged")
                    put("title", "合并稿")
                    put("lang", "zh")
                    put("blocks", JsonArray(listOf(buildJsonObject {
                        put("id", "b_01")
                        put("type", "paragraph")
                        put("text", "合并正文")
                    })))
                    put("digest", "1".repeat(64))
                })
                put("conflicts", JsonArray(emptyList()))
                put("stats", buildJsonObject {
                    put("blocks", 1); put("conflicts", 0)
                    put("adopted_from_theirs", 1); put("kept_from_ours", 0)
                })
            })
        }
    }

    private fun draft(id: String, text: String) = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", id)
        put("title", "草稿 $id")
        put("lang", "zh")
        put("blocks", JsonArray(listOf(buildJsonObject {
            put("id", "b_01"); put("type", "paragraph"); put("text", text)
        })))
        put("digest", "0".repeat(64))
    }

    private fun dir() = Files.createTempDirectory("nf-draft-merge").toFile()

    @Test
    fun mergesWithSyntheticEmptyBaseAndSavesNewDraft() = runBlocking {
        val bridge = MergeBridge()
        val root = dir()
        val store = DraftStore(root, bridge)
        val ours = draft("d_ours", "我们的正文")
        val theirs = draft("d_theirs", "对方的正文")
        store.save(ours)
        store.save(theirs)

        val (result, failed) = DraftMerger.merge(store, ours, theirs)
        assertNull(failed)
        assertNotNull(result)
        assertEquals("d_merged", result!!.draftId)
        assertNotNull(store.load("d_merged"))

        val payload = bridge.payloadSeen!!
        val base = payload["base"] as JsonObject
        val baseBlocks = base["blocks"]!!.jsonArray
        assertEquals(1, baseBlocks.size)
        assertEquals("", (baseBlocks[0] as JsonObject)["text"]!!.jsonPrimitive.content)
        assertEquals("d_ours", ((payload["ours"] as JsonObject)["id"]!!).jsonPrimitive.content)
        assertEquals("d_theirs", ((payload["theirs"] as JsonObject)["id"]!!).jsonPrimitive.content)
    }

    @Test
    fun mergeFailureIsReported() = runBlocking {
        val root = dir()
        val store = DraftStore(root, MergeBridge(fail = true))
        val (result, failed) = DraftMerger.merge(store, draft("d_ours", "a"), draft("d_theirs", "b"))
        assertNull(result)
        assertTrue(failed!!.isNotBlank())
    }

    @Test
    fun duplicatesPointAtFirstOccurrence() {
        fun block(id: String, type: String, text: String) = buildJsonObject {
            put("id", id); put("type", type); put("text", text)
        }
        val blocks = listOf(
            block("b_01", "paragraph", "这是一段足够长的正文内容用来测试重复检测"),
            block("b_02", "paragraph", "  这是一段足够长的正文内容用来测试重复检测  "),
            block("b_03", "code", "这是一段足够长的正文内容用来测试重复检测"),
            block("b_04", "paragraph", "太短")
        )
        val duplicates = DuplicateParagraphs.duplicates(blocks)
        assertEquals(mapOf("b_02" to "b_01"), duplicates)
    }
}
