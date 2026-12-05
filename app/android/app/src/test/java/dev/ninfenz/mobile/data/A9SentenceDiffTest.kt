package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Test

class A9SentenceDiffTest {
    @Test
    fun countsAddedAndRemovedSentences() {
        val result = SentenceDiff.diff("甲。乙。丙。", "甲。丙。丁。")
        assertEquals(1, result.added)
        assertEquals(1, result.removed)
        assertEquals(2, result.unchanged)
    }

    @Test
    fun identicalTextHasNoDiff() {
        assertEquals(0, SentenceDiff.diff("甲。乙。", "甲。乙。").different)
    }

    @Test
    fun emptySidesAreHandled() {
        assertEquals(2, SentenceDiff.diff("", "甲。乙。").added)
        assertEquals(2, SentenceDiff.diff("甲。乙。", "").removed)
    }
}
