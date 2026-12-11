package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class WordDiffTest {
    @Test
    fun identicalTextHasNoChanges() {
        val (left, right) = WordDiff.diff("同一段文字", "同一段文字")
        assertTrue(left.all { it.kind == DiffKind.SAME })
        assertTrue(right.all { it.kind == DiffKind.SAME })
        assertEquals("同一段文字", left.joinToString("") { it.text })
    }

    @Test
    fun replacementMarksRemovedAndAdded() {
        val (left, right) = WordDiff.diff("我很快乐", "我很高兴")
        assertEquals("我很快乐", left.joinToString("") { it.text })
        assertEquals("我很高兴", right.joinToString("") { it.text })
        assertTrue(left.any { it.kind == DiffKind.REMOVED })
        assertTrue(right.any { it.kind == DiffKind.ADDED })
    }

    @Test
    fun insertionOnlyMarksRight() {
        val (left, right) = WordDiff.diff("abc", "abXc")
        assertTrue(left.all { it.kind == DiffKind.SAME })
        assertTrue(right.any { it.kind == DiffKind.ADDED })
    }

    @Test
    fun longTextFallsBackToWholeSides() {
        val a = "a".repeat(600)
        val b = "b".repeat(600)
        val (left, right) = WordDiff.diff(a, b)
        assertEquals(1, left.size)
        assertEquals(DiffKind.REMOVED, left[0].kind)
        assertEquals(1, right.size)
        assertEquals(DiffKind.ADDED, right[0].kind)
    }
}
