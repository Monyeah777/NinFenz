package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Test

class MergeResolverTest {
    private fun block(id: String, text: String) = buildJsonObject {
        put("id", id); put("type", "paragraph"); put("text", text)
    }

    private fun draft(vararg blocks: JsonObject) = buildJsonObject {
        put("schema", "nf-draft/1"); put("id", "d_m"); put("title", "合并稿"); put("lang", "zh")
        put("blocks", JsonArray(blocks.toList()))
        put("digest", "0".repeat(64))
    }

    private fun text(draft: JsonObject, id: String): String? =
        draft["blocks"]!!.jsonArray.map { it as JsonObject }
            .firstOrNull { (it["id"] as JsonPrimitive).content == id }
            ?.get("text")?.jsonPrimitive?.content

    private val bothChanged = MergeConflict(
        "b_01", "both-changed", "我方", "对方", "原来",
        oursBlock = block("b_01", "我方"), theirsBlock = block("b_01", "对方")
    )

    @Test
    fun takingTheirsReplacesOurs() {
        val outcome = MergeResolver.resolve(draft(block("b_01", "我方")), listOf(bothChanged), mapOf("b_01" to true))
        assertEquals(1, outcome.applied)
        assertEquals("对方", text(outcome.draft, "b_01"))
    }

    @Test
    fun takingOursKeepsMergedText() {
        val outcome = MergeResolver.resolve(draft(block("b_01", "我方")), listOf(bothChanged), mapOf("b_01" to false))
        assertEquals(1, outcome.applied)
        assertEquals("我方", text(outcome.draft, "b_01"))
    }

    @Test
    fun theirDeletionRemovesBlock() {
        val conflict = MergeConflict(
            "b_01", "modify-delete", "我方", null, "原来",
            oursBlock = block("b_01", "我方"), theirsBlock = null
        )
        val outcome = MergeResolver.resolve(draft(block("b_01", "我方")), listOf(conflict), mapOf("b_01" to true))
        assertEquals(1, outcome.applied)
        assertEquals(null, text(outcome.draft, "b_01"))
        assertEquals(0, outcome.draft["blocks"]!!.jsonArray.size)
    }

    @Test
    fun ourDeletionCanBeRestoredFromTheirs() {
        val conflict = MergeConflict(
            "b_01", "delete-modify", null, "对方改过", "原来",
            oursBlock = null, theirsBlock = block("b_01", "对方改过")
        )
        val merged = draft(block("b_99", "其它"))
        val outcome = MergeResolver.resolve(merged, listOf(conflict), mapOf("b_01" to true))
        assertEquals("对方改过", text(outcome.draft, "b_01"))
    }

    @Test
    fun unknownConflictIdChangesNothing() {
        val before = draft(block("b_01", "我方"))
        val outcome = MergeResolver.resolve(before, listOf(bothChanged), mapOf("b_missing" to true))
        assertEquals(0, outcome.applied)
        assertEquals(before, outcome.draft)
    }

    @Test
    fun noChoiceLeavesDraftUntouched() {
        val before = draft(block("b_01", "我方"))
        val outcome = MergeResolver.resolve(before, listOf(bothChanged), emptyMap())
        assertEquals(0, outcome.applied)
        assertEquals(before, outcome.draft)
    }
}
