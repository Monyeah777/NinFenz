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
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A4 图片块更换素材：走撤销栈/保存路径，类型与块 id 都校验，不静默改别的块。 */
class DraftImageReplaceTest {

    private class NoopBridge : CoreBridge {
        override val backendName = "fake"
        override fun abiVersion() = "nf-app-core/1"
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.failure("NF-E-003", "unexpected $op", "test")
    }

    private fun seed(): JsonObject = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d_img")
        put("title", "图片草稿")
        put("lang", "zh")
        put("blocks", JsonArray(listOf(
            buildJsonObject {
                put("id", "b_01")
                put("type", "image")
                put("text", "旧图")
                put("source_refs", JsonArray(listOf(buildJsonObject {
                    put("asset_id", "a_old")
                    put("digest", "0".repeat(64))
                })))
            },
            buildJsonObject {
                put("id", "b_02")
                put("type", "paragraph")
                put("text", "正文")
            }
        )))
        put("digest", "0".repeat(64))
    }

    private fun session(): DraftEditorSession {
        val dir = Files.createTempDirectory("nf-image-replace").toFile()
        val store = DraftStore(dir, NoopBridge())
        store.save(seed())
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_img"))
        return session
    }

    private val asset = Asset(
        id = "a_new",
        kind = "image",
        name = "new.png",
        digest = "1".repeat(64),
        size = 10
    )

    @Test
    fun replacesImageSourceAndAlt() = runBlocking {
        val session = session()
        val failed = session.replaceImageAssetBlock("b_01", asset, "新图")
        assertNull(failed)
        val image = session.state.value!!.blocks.first { it.blockId() == "b_01" }
        assertEquals("新图", image.text())
        val refs = image["source_refs"]!!.jsonArray
        assertEquals("a_new", refs[0].jsonObject["asset_id"]!!.jsonPrimitive.content)
        assertEquals("1".repeat(64), refs[0].jsonObject["digest"]!!.jsonPrimitive.content)
    }

    @Test
    fun appendParagraphAddsEmptyParagraphAtEnd() = runBlocking {
        val session = session()
        val id = session.appendParagraph()
        val blocks = session.state.value!!.blocks
        assertEquals(3, blocks.size)
        assertEquals(id, blocks.last().blockId())
        assertEquals("paragraph", blocks.last().type())
        assertEquals("", blocks.last().text())
    }

    @Test
    fun rejectsNonImageOrMissingBlock() = runBlocking {
        val session = session()
        val notImage = session.replaceImageAssetBlock("b_02", asset, "x")
        assertNotNull(notImage)
        assertTrue(notImage!!.contains("不是图片块"))
        val missing = session.replaceImageAssetBlock("b_404", asset, "x")
        assertNotNull(missing)
        assertTrue(missing!!.contains("块不存在"))
        // 失败不产生改动
        assertEquals("正文", session.state.value!!.blocks.first { it.blockId() == "b_02" }.text())
    }
}
