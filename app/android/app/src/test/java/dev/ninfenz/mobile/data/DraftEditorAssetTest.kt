package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class AssetBlockFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "draft-block-op") {
            return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        }
        val draft = payload["draft"] as JsonObject
        val incoming = payload["block"] as JsonObject
        val blocks = draft["blocks"]!!.jsonArray.toMutableList()
        blocks.add(incoming.toMutableMap().apply { this["id"] = JsonPrimitive("b_99") }.let { JsonObject(it) })
        val next = JsonObject(
            draft.toMutableMap().apply {
                this["blocks"] = JsonArray(blocks)
                this["digest"] = JsonPrimitive("7".repeat(64))
            }
        )
        return CoreResponse.ok(next)
    }
}

class DraftEditorAssetTest {
    @Test
    fun insertImageAssetBlockKeepsImageTypeAndAlt() = runBlocking {
        val dir = Files.createTempDirectory("nf-image-block").toFile()
        val store = DraftStore(dir, AssetBlockFakeBridge())
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_a"); put("title", "图片草稿"); put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "开头") }
                )))
                put("digest", "0".repeat(64))
            }
        )
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_a"))
        val asset = Asset("a_img", "image", "截图", "f".repeat(64), 100, "image/png")
        assertNull(session.insertImageAssetBlock(asset, "首页截图"))
        val block = session.state.value!!.blocks[1]
        assertEquals("image", (block["type"] as JsonPrimitive).content)
        assertEquals("首页截图", (block["text"] as JsonPrimitive).content)
        val ref = block["source_refs"]!!.jsonArray[0] as JsonObject
        assertEquals("a_img", (ref["asset_id"] as JsonPrimitive).content)
        assertEquals("f".repeat(64), (ref["digest"] as JsonPrimitive).content)
    }

    @Test
    fun insertAssetBlockCarriesSourceRefsAndDigest() = runBlocking {
        val dir = Files.createTempDirectory("nf-asset-block").toFile()
        val store = DraftStore(dir, AssetBlockFakeBridge())
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_a"); put("title", "素材草稿"); put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "开头") }
                )))
                put("digest", "0".repeat(64))
            }
        )
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_a"))
        val asset = Asset("a_01", "text", "会议记录", "e".repeat(64), 12)
        assertNull(session.insertAssetBlock(asset, "插入的正文"))
        val blocks = session.state.value!!.blocks
        assertEquals(2, blocks.size)
        val refs = blocks[1]["source_refs"]!!.jsonArray
        assertEquals("a_01", (refs[0] as JsonObject)["asset_id"]!!.jsonPrimitive.content)
        assertEquals("e".repeat(64), (refs[0] as JsonObject)["digest"]!!.jsonPrimitive.content)
        assertEquals("插入的正文", blocks[1]["text"]!!.jsonPrimitive.content)
        assertEquals("7".repeat(64), store.load("d_a")!!["digest"]!!.jsonPrimitive.content)
    }
}
