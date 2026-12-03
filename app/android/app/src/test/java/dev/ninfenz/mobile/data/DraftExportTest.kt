package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DraftExportTest {
    private fun store(): AssetStore = AssetStore(Files.createTempDirectory("nf-exp-img").toFile())

    @Test
    fun appendsReferencedImageDataUri() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(9, 8, 7))
        val block = buildJsonObject {
            put("id", "b_01"); put("type", "image"); put("text", "alt")
            put("source_refs", JsonArray(listOf(buildJsonObject {
                put("asset_id", asset.id); put("digest", asset.digest)
            })))
        }
        val out = DraftExport.withReferenceImages("# 正文", listOf(block), store)
        assertTrue(out.startsWith("# 正文\n\n![图.png](data:image/png;base64,"))
    }

    @Test
    fun noImagesLeavesMarkdownUntouched() {
        val store = store()
        val para = buildJsonObject { put("id", "b_02"); put("type", "paragraph"); put("text", "正文") }
        assertEquals("# 正文", DraftExport.withReferenceImages("# 正文", listOf(para), store))
    }

    @Test
    fun imageWithoutResolvableAssetIsIgnored() {
        val store = store()
        val block = buildJsonObject {
            put("id", "b_03"); put("type", "image"); put("text", "alt")
            put("source_refs", JsonArray(listOf(buildJsonObject {
                put("asset_id", "a_missing"); put("digest", "0".repeat(64))
            })))
        }
        assertEquals("# 正文", DraftExport.withReferenceImages("# 正文", listOf(block), store))
    }
}
