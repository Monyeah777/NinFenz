package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.ui.screens.SlotConflicts
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SlotConflictsTest {
    private fun spec(required: Boolean, maxChars: Int) = buildJsonObject {
        put("schema", "nf-md-spec/1")
        put("slots", JsonArray(listOf(buildJsonObject {
            put("id", "SLT-01")
            put("name", "钩子")
            put("section", "SEC-01")
            put("kind", "text")
            put("required", required)
            put("constraints", JsonArray(emptyList()))
            put("examples", JsonArray(emptyList()))
            put("acceptance", JsonArray(emptyList()))
            put("budget", buildJsonObject { put("max_chars", maxChars) })
        })))
        put("constraints", JsonArray(emptyList()))
    }

    private fun fill(text: String) =
        SlotFill("SLT-01", "钩子", 90, "标题", text)

    @Test
    fun oversizedIsReportedWithBudgetAndActual() {
        val conflicts = SlotConflicts.check(spec(required = true, maxChars = 5), listOf(fill("一二三四五六")), emptyMap())
        assertEquals(1, conflicts.size)
        assertEquals(SlotConflicts.OVERSIZED, conflicts[0].kind)
        assertEquals(5, conflicts[0].maxChars)
        assertEquals(6, conflicts[0].actual)
    }

    @Test
    fun requiredEmptyIsReported() {
        val conflicts = SlotConflicts.check(spec(required = true, maxChars = 5), listOf(fill("  ")), emptyMap())
        assertEquals(1, conflicts.size)
        assertEquals(SlotConflicts.MISSING, conflicts[0].kind)
    }

    @Test
    fun noConflictWithinBudgetAndNoSpecYieldsEmpty() {
        assertTrue(SlotConflicts.check(spec(required = true, maxChars = 10), listOf(fill("刚好")), emptyMap()).isEmpty())
        assertTrue(SlotConflicts.check(null, listOf(fill("一二三四五六")), emptyMap()).isEmpty())
    }

    @Test
    fun editedValueOverridesFillText() {
        val conflicts = SlotConflicts.check(
            spec(required = true, maxChars = 3),
            listOf(fill("短文")),
            mapOf("SLT-01" to "被改得很长的一句话")
        )
        assertEquals(1, conflicts.size)
        assertEquals(SlotConflicts.OVERSIZED, conflicts[0].kind)
    }
}
