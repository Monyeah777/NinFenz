package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class VariantsTest {
    private fun variant(kind: String, blocks: JsonArray, chars: Int = 10) = buildJsonObject {
        put("id", "var_$kind"); put("kind", kind); put("title", kind); put("chars", chars)
        put("blocks", blocks)
    }

    @Test
    fun parseSkipsUnknownShapes() {
        val set = buildJsonObject {
            put("variants", JsonArray(listOf(
                variant("summary", JsonArray(emptyList())),
                buildJsonObject { put("kind", "cards") }
            )))
        }
        val parsed = VariantOps.parse(set)
        assertEquals(1, parsed.size)
        assertEquals("summary", parsed[0].kind)
        assertEquals(10, parsed[0].chars)
    }

    @Test
    fun previewSkipsEmptyBlocks() {
        val blocks = JsonArray(listOf(
            buildJsonObject { put("id", "b_01"); put("type", "heading"); put("text", "标题") },
            buildJsonObject { put("id", "b_02"); put("type", "divider"); put("text", "") },
            buildJsonObject { put("id", "b_03"); put("type", "paragraph"); put("text", "正文") }
        ))
        val parsed = VariantOps.parse(
            buildJsonObject { put("variants", JsonArray(listOf(variant("summary", blocks)))) }
        )
        assertEquals(listOf("标题", "正文"), VariantOps.preview(parsed[0]))
        assertEquals("标题\n\n\n\n正文", VariantOps.plainText(parsed[0]))
    }

    @Test
    fun defaultFormsAreThree() {
        assertEquals(3, VariantOps.DEFAULT_FORMS.size)
        assertTrue(VariantOps.FORMS.containsAll(VariantOps.DEFAULT_FORMS))
    }
}
