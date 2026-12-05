package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** A4 行内格式化：包裹/解包/空选区/空白边界/链接；纯逻辑，无 Compose。 */
class MarkdownInlineTest {

    @Test
    fun wrapsSelectionAndKeepsItSelected() {
        val edit = MarkdownInline.toggle("hello world", 0, 5, MarkdownInline.BOLD)!!
        assertEquals("**hello** world", edit.text)
        assertEquals(2, edit.selectionStart)
        assertEquals(7, edit.selectionEnd)
    }

    @Test
    fun unwrapsWhenAlreadyWrapped() {
        val edit = MarkdownInline.toggle("**hello** world", 2, 7, MarkdownInline.BOLD)!!
        assertEquals("hello world", edit.text)
        assertEquals(0, edit.selectionStart)
        assertEquals(5, edit.selectionEnd)
    }

    @Test
    fun unwrapsMarkerInsideSelection() {
        val edit = MarkdownInline.toggle("a **bold** b", 2, 10, MarkdownInline.BOLD)!!
        assertEquals("a bold b", edit.text)
        assertEquals(2, edit.selectionStart)
        assertEquals(6, edit.selectionEnd)
    }

    @Test
    fun collapsedSelectionInsertsPairAndCentersCaret() {
        val edit = MarkdownInline.toggle("ab", 1, 1, MarkdownInline.ITALIC)!!
        assertEquals("a**b", edit.text)
        assertEquals(2, edit.selectionStart)
        assertEquals(2, edit.selectionEnd)
    }

    @Test
    fun whitespaceEdgesStayOutsideMarker() {
        val edit = MarkdownInline.toggle("  hi  ", 0, 6, MarkdownInline.CODE)!!
        assertEquals("  `hi`  ", edit.text)
    }

    @Test
    fun rejectsUnknownMarker() {
        assertNull(MarkdownInline.toggle("x", 0, 1, "_"))
    }

    @Test
    fun linkWrapsSelection() {
        val edit = MarkdownInline.link("see docs now", 4, 8, "https://e.x")!!
        assertEquals("see [docs](https://e.x) now", edit.text)
        assertEquals(edit.text.length - 4, edit.selectionStart)
    }

    @Test
    fun linkOnCollapsedSelectionPutsCaretInBrackets() {
        val edit = MarkdownInline.link("ab", 1, 1, "https://e.x")!!
        assertEquals("a[](https://e.x)b", edit.text)
        assertEquals(2, edit.selectionStart)
    }

    @Test
    fun linkWithBlankUrlIsRejected() {
        assertNull(MarkdownInline.link("ab", 0, 1, "  "))
    }
}
