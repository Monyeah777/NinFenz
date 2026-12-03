package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class GuidePromptsTest {
    private fun block(id: String, type: String, text: String) = buildJsonObject {
        put("id", id)
        put("type", type)
        put("text", text)
    }

    @Test
    fun emptyDraftAsksWhoAndWhat() {
        val cards = GuidePrompts.cards(listOf(block("b_01", "heading", "第一章")))
        assertTrue(cards.any { it.id == "opening" })
        assertTrue(cards.any { it.id == "section-0" })
        assertEquals("opening", cards.first().id)
    }

    @Test
    fun sectionWithoutBodyGetsQuestionButWrittenSectionDoesNot() {
        val cards = GuidePrompts.cards(listOf(
            block("b_01", "heading", "已写"),
            block("b_02", "paragraph", "这里有正文。"),
            block("b_03", "heading", "空节")
        ))
        assertEquals(listOf("section-2"), cards.map { it.id })
        assertEquals("「空节」这一节要回答什么问题？", cards[0].question)
        assertFalse(cards.any { it.id == "opening" })
    }

    @Test
    fun writtenDraftGetsOneDetailPrompt() {
        val cards = GuidePrompts.cards(listOf(
            block("b_01", "paragraph", "已经有正文了。")
        ))
        assertEquals(listOf("detail"), cards.map { it.id })
        assertTrue(cards[0].nextSentence.contains("数字"))
    }

    @Test
    fun respectsMaxAndIsDeterministic() {
        val blocks = listOf(
            block("b_01", "heading", "一"),
            block("b_02", "heading", "二"),
            block("b_03", "heading", "三"),
            block("b_04", "heading", "四"),
            block("b_05", "heading", "五")
        )
        val cards = GuidePrompts.cards(blocks, max = 2)
        assertEquals(2, cards.size)
        assertEquals(GuidePrompts.cards(blocks, max = 2), cards)
    }

    @Test
    fun blankHeadingFallsBackToPlaceholder() {
        val cards = GuidePrompts.cards(listOf(block("b_01", "heading", "  ")))
        assertTrue(cards.any { it.question.contains("未命名小节") })
    }

    @Test
    fun cardsAreJsonObjectFriendlyForUi() {
        val cards: List<GuideCard> = GuidePrompts.cards(emptyList<JsonObject>())
        assertTrue(cards.isNotEmpty())
        assertTrue(cards.all { it.question.isNotBlank() && it.example.isNotBlank() && it.nextSentence.isNotBlank() })
    }
}
