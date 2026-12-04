package dev.ninfenz.mobile.data

import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A12 跨草稿替换纯逻辑：与单文档 replaceAll 同语义，只收有改动的草稿。 */
class CrossDraftReplaceTest {

    private fun doc(id: String, vararg texts: String) = CrossDraftDoc(
        id = id,
        title = "title-$id",
        blocks = texts.mapIndexed { index, text ->
            buildJsonObject {
                put("id", "b_${index + 1}")
                put("type", "paragraph")
                put("text", text)
            }
        }
    )

    @Test
    fun onlyChangedDraftsAreKept() {
        val plan = CrossDraftReplace.plan(
            listOf(doc("d1", "alpha", "alpha"), doc("d2", "beta")),
            query = "alpha",
            replacement = "gamma"
        )
        assertEquals(1, plan.draftCount)
        assertEquals(2, plan.replaced)
        assertEquals("d1", plan.docs[0].id)
        assertEquals(
            listOf("gamma", "gamma"),
            plan.docs[0].blocks.map { it.textOrNull("text") }
        )
    }

    @Test
    fun replacementIsLiteralNotCaptureGroup() {
        val plan = CrossDraftReplace.plan(
            listOf(doc("d1", "abc")),
            query = "b",
            replacement = "\$1"
        )
        assertEquals("a\$1c", plan.docs[0].blocks[0].textOrNull("text"))
    }

    @Test
    fun wholeWordAndCaseFollowSingleDocumentSemantics() {
        val plan = CrossDraftReplace.plan(
            listOf(doc("d1", "Cat cat concatenate")),
            query = "cat",
            replacement = "dog",
            ignoreCase = true,
            wholeWord = true
        )
        assertEquals(2, plan.replaced)
        assertEquals("dog dog concatenate", plan.docs[0].blocks[0].textOrNull("text"))
    }

    @Test
    fun regexModeIsHonored() {
        val plan = CrossDraftReplace.plan(
            listOf(doc("d1", "a1 b2")),
            query = "[0-9]",
            replacement = "#",
            regex = true
        )
        assertEquals(2, plan.replaced)
        assertEquals("a# b#", plan.docs[0].blocks[0].textOrNull("text"))
    }

    @Test
    fun emptyQueryOrDocsGivesEmptyPlan() {
        assertTrue(CrossDraftReplace.plan(emptyList(), "a", "b").empty)
        assertTrue(CrossDraftReplace.plan(listOf(doc("d1", "abc")), "", "b").empty)
    }

    @Test
    fun documentLimitIsEnforced() {
        val plan = CrossDraftReplace.plan(
            listOf(doc("d1", "x"), doc("d2", "x"), doc("d3", "x")),
            query = "x",
            replacement = "y",
            limit = 2
        )
        assertEquals(2, plan.draftCount)
    }

    @Test
    fun nonTextBlocksAreUntouched() {
        val blocks = listOf(
            buildJsonObject { put("id", "b_1"); put("type", "divider") },
            buildJsonObject { put("id", "b_2"); put("type", "paragraph"); put("text", "alpha") }
        )
        val plan = CrossDraftReplace.plan(
            listOf(CrossDraftDoc("d1", "T", blocks)),
            query = "alpha",
            replacement = "beta"
        )
        val next = plan.docs[0].blocks
        assertEquals("divider", next[0].textOrNull("type"))
        assertEquals(null, next[0].textOrNull("text"))
        assertEquals("beta", next[1].textOrNull("text"))
    }
}
