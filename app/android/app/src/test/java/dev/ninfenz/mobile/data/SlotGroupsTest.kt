package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SlotGroupsTest {
    private fun fill(id: String, name: String = id) =
        SlotFill(slotId = id, slotName = name, confidence = 90, fromTitle = "t", text = "正文")

    private fun spec(vararg sections: Pair<String, List<String>>) = buildJsonObject {
        put(
            "sections",
            JsonArray(
                sections.map { (title, slots) ->
                    buildJsonObject {
                        put("title", title)
                        put("slots", JsonArray(slots.map { JsonPrimitive(it) }))
                    }
                }
            )
        )
    }

    @Test
    fun coverageCountsSpecSlotsNotFills() {
        val s = spec("第一章" to listOf("SLT-01", "SLT-02", "SLT-03"))
        val stats = SlotGroups.stats(s, listOf(fill("SLT-01")), emptyMap())
        assertEquals(1, stats.size)
        assertEquals(3, stats[0].total)
        assertEquals(1, stats[0].filled)
        assertEquals(33, stats[0].percent)
    }

    @Test
    fun coverageHalfRoundsUp() {
        val s = spec("第一章" to listOf("SLT-01", "SLT-02"))
        val stats = SlotGroups.stats(s, listOf(fill("SLT-01")), emptyMap())
        assertEquals(1, stats[0].filled)
        assertEquals(50, stats[0].percent)
    }

    @Test
    fun coverageUsesEditedValuesAndBlankAsUnfilled() {
        val s = spec("第一章" to listOf("SLT-01", "SLT-02"))
        val fills = listOf(fill("SLT-01"), fill("SLT-02"))
        val stats = SlotGroups.stats(s, fills, mapOf("SLT-01" to "改过", "SLT-02" to "   "))
        assertEquals(2, stats[0].total)
        assertEquals(1, stats[0].filled)
        assertEquals(50, stats[0].percent)
    }

    @Test
    fun coverageOfUngroupedAndEmptyIsZero() {
        val s = spec("第一章" to listOf("SLT-01"))
        val ungrouped = SlotGroups.stats(s, listOf(fill("SLT-99")), emptyMap())
        assertEquals(1, ungrouped.size)
        assertNull(ungrouped[0].title)
        assertEquals(1, ungrouped[0].total)
        assertEquals(1, ungrouped[0].filled)
        assertEquals(0, SlotGroups.stats(s, emptyList(), emptyMap()).size)
        assertEquals(0, SlotGroups.stats(null, emptyList(), emptyMap()).size)
    }

    @Test
    fun singleSectionKeepsItsFills() {
        val groups = SlotGroups.group(spec("第一章" to listOf("SLT-01")), listOf(fill("SLT-01")))
        assertEquals(1, groups.size)
        assertEquals("第一章", groups[0].title)
        assertEquals(listOf("SLT-01"), groups[0].fills.map { it.slotId })
    }

    @Test
    fun multipleSectionsFollowSpecOrder() {
        val groups = SlotGroups.group(
            spec("第一章" to listOf("SLT-01"), "第二章" to listOf("SLT-02", "SLT-03")),
            listOf(fill("SLT-03"), fill("SLT-01"), fill("SLT-02"))
        )
        assertEquals(listOf("第一章", "第二章"), groups.map { it.title })
        assertEquals(listOf("SLT-01"), groups[0].fills.map { it.slotId })
        assertEquals(listOf("SLT-03", "SLT-02"), groups[1].fills.map { it.slotId })
    }

    @Test
    fun unknownSlotsGoToUngroupedTail() {
        val groups = SlotGroups.group(
            spec("第一章" to listOf("SLT-01")),
            listOf(fill("SLT-09"), fill("SLT-01"))
        )
        assertEquals(2, groups.size)
        assertEquals("第一章", groups[0].title)
        assertNull(groups[1].title)
        assertEquals(listOf("SLT-09"), groups[1].fills.map { it.slotId })
    }

    @Test
    fun missingSpecYieldsSingleUngroupedGroup() {
        val groups = SlotGroups.group(null, listOf(fill("SLT-01"), fill("SLT-02")))
        assertEquals(1, groups.size)
        assertNull(groups[0].title)
        assertEquals(2, groups[0].fills.size)
        assertTrue(SlotGroups.group(null, emptyList()).isEmpty())
    }
}
