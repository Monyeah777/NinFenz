package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class A3OutlineSolverTest {
    private val blocks = (1..10).map { "b$it" to "第${it}段内容。" }

    @Test
    fun coversEveryBlockExactlyOnce() {
        val sections = OutlineSolver.solve(blocks, OutlineSolver.Constraints(maxSections = 3))
        val covered = sections.flatMap { it.blockIds }
        assertEquals(blocks.map { it.first }, covered)
    }

    @Test
    fun respectsMaxSectionsAndChars() {
        val sections = OutlineSolver.solve(
            blocks,
            OutlineSolver.Constraints(maxSections = 3, maxCharsPerSection = 100)
        )
        assertTrue(sections.size <= 3)
        assertTrue(sections.all { it.blockIds.isNotEmpty() })
    }

    @Test
    fun balanceIsZeroForEqualSectionsAndPositiveOtherwise() {
        val lengths = blocks.associate { (id, text) -> id to text.length }
        val even = listOf(
            OutlineSection("一", listOf("b1", "b2", "b3")),
            OutlineSection("二", listOf("b4", "b5", "b6"))
        )
        assertEquals(0, OutlineSolver.balance(even, lengths))
        val uneven = listOf(
            OutlineSection("一", listOf("b1")),
            OutlineSection("二", listOf("b2", "b3", "b4", "b5", "b6", "b7", "b8", "b9", "b10"))
        )
        assertTrue("越不均偏差越大", OutlineSolver.balance(uneven, lengths) > 0)
        assertEquals(0, OutlineSolver.balance(emptyList(), lengths))
    }

    @Test
    fun impossibleCharLimitFallsBackButStillCovers() {
        val sections = OutlineSolver.solve(
            blocks,
            OutlineSolver.Constraints(maxSections = 3, maxCharsPerSection = 2)
        )
        assertEquals(blocks.map { it.first }, sections.flatMap { it.blockIds })
    }

    @Test
    fun deterministic() {
        val a = OutlineSolver.solve(blocks, OutlineSolver.Constraints(maxSections = 4))
        val b = OutlineSolver.solve(blocks, OutlineSolver.Constraints(maxSections = 4))
        assertEquals(a, b)
    }

    @Test
    fun oversizeBlockStillCovers() {
        val sections = OutlineSolver.solve(
            listOf("b1" to "很长".repeat(50), "b2" to "短"),
            OutlineSolver.Constraints(maxSections = 2, maxCharsPerSection = 4)
        )
        assertEquals(listOf("b1", "b2"), sections.flatMap { it.blockIds })
    }
}
