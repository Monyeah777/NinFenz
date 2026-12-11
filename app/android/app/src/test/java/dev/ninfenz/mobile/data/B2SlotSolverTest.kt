package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class B2SlotSolverTest {
    private val slots = listOf("s1", "s2", "s3")
    private val constraints = listOf(
        SlotConstraint("s1", required = true),
        SlotConstraint("s2", maxChars = 4),
        SlotConstraint("s3", pattern = "^[0-9]+$")
    )

    @Test
    fun fillsWithProvenance() {
        val result = SlotSolver.solve(slots, constraints, mapOf("s1" to "甲", "s2" to "乙", "s3" to "42"))
        assertTrue(result.complete)
        assertEquals(3, result.filled)
        assertEquals("input", result.fills.first { it.id == "s1" }.source)
    }

    @Test
    fun missingRequiredIsViolation() {
        val result = SlotSolver.solve(slots, constraints, mapOf("s2" to "乙"))
        assertFalse(result.complete)
        assertTrue(result.violations.any { it.code == "NF-SLOT-001" && it.id == "s1" })
        assertEquals("empty", result.fills.first { it.id == "s1" }.source)
    }

    @Test
    fun overlengthTruncatesAndReports() {
        val result = SlotSolver.solve(slots, constraints, mapOf("s1" to "甲", "s2" to "一二三四五", "s3" to "42"))
        assertTrue(result.violations.any { it.code == "NF-SLOT-002" })
        assertEquals("一二三四", result.fills.first { it.id == "s2" }.value)
    }

    @Test
    fun patternMismatchReports() {
        val result = SlotSolver.solve(slots, constraints, mapOf("s1" to "甲", "s3" to "abc"))
        assertTrue(result.violations.any { it.code == "NF-SLOT-003" })
    }
}
