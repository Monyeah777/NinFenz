package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AssetReferenceImagesTest {
    private fun store(): AssetStore = AssetStore(Files.createTempDirectory("nf-ref-img").toFile())

    private fun imageBlock(assetId: String?, digest: String) = buildJsonObject {
        put("id", "b_01")
        put("type", "image")
        put("text", "首页截图")
        if (assetId != null) {
            put("source_refs", JsonArray(listOf(buildJsonObject {
                put("asset_id", assetId); put("digest", digest)
            })))
        }
    }

    @Test
    fun expandsReferencedImageToDataUri() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(1, 2, 3))
        val out = AssetReferenceImages.expand(listOf(imageBlock(asset.id, asset.digest)), store)
        val text = (out[0]["text"] as JsonPrimitive).content
        assertTrue(text.startsWith("![图.png](data:image/png;base64,"))
    }

    @Test
    fun missingAssetKeepsOriginalBlock() {
        val store = store()
        val block = imageBlock("a_missing", "0".repeat(64))
        val out = AssetReferenceImages.expand(listOf(block), store)
        assertEquals(block, out[0])
    }

    @Test
    fun nonImageAndNoRefsAreUntouched() {
        val store = store()
        val para = buildJsonObject { put("id", "b_02"); put("type", "paragraph"); put("text", "正文") }
        val noRefs = imageBlock(null, "0".repeat(64))
        val out = AssetReferenceImages.expand(listOf(para, noRefs), store)
        assertEquals(para, out[0])
        assertEquals(noRefs, out[1])
    }
}
