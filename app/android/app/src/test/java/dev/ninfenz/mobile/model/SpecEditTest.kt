package dev.ninfenz.mobile.model

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.jsonArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A8 spec 可视化编辑的纯逻辑：round-trip 保真 + 章节/槽位增删移。 */
class SpecEditTest {

    private fun spec(): MdSpec = MdSpec(
        id = "demo-spec",
        title = "演示规范",
        version = "1.0.0",
        headingLevel = 2,
        sections = listOf(
            SpecSection("SEC-01", "开场", 1, true, listOf("SLT-01"), level = 3),
            SpecSection("SEC-02", "正文", 2, true, emptyList())
        ),
        slots = listOf(
            SpecSlot(
                id = "SLT-01",
                name = "角色",
                section = "SEC-01",
                kind = "text",
                required = true,
                minChars = 2,
                maxChars = 300,
                examples = listOf("示例一"),
                pattern = "^[\\u4e00-\\u9fa5]+$",
                maxTokens = 120,
                acceptanceIds = listOf("A-01")
            )
        ),
        domain = "demo",
        constraints = listOf(buildJsonObject { put("op", "max_chars"); put("value", 5000) }),
        acceptance = listOf(buildJsonObject {
            put("id", "A-01"); put("description", "角色名非空"); put("severity", "error")
        }),
        references = emptyList()
    )

    @Test
    fun toJsonParseRoundTripPreservesConstraintsAndTopLevel() {
        val original = spec()
        val parsed = SpecModel.parse(SpecModel.toJson(original))

        assertEquals(original.domain, parsed.domain)
        assertEquals(original.constraints.size, parsed.constraints.size)
        assertEquals(original.acceptance.size, parsed.acceptance.size)
        assertEquals(original.references.size, parsed.references.size)

        val section = parsed.sections.first { it.id == "SEC-01" }
        assertEquals(3, section.level)

        val slot = parsed.slots.first()
        assertEquals(2, slot.minChars)
        assertEquals(300, slot.maxChars)
        assertEquals(120, slot.maxTokens)
        assertEquals(listOf("示例一"), slot.examples)
        assertEquals(listOf("A-01"), slot.acceptanceIds)
        assertEquals("^[\\u4e00-\\u9fa5]+$", slot.pattern)
    }

    @Test
    fun toJsonEmitsSchemaRequiredSlotFields() {
        val json = SpecModel.toJson(spec())
        val slot = json["slots"]!!.jsonArray[0]
        val obj = slot as kotlinx.serialization.json.JsonObject
        assertTrue(obj.containsKey("constraints"))
        assertTrue(obj.containsKey("examples"))
        assertTrue(obj.containsKey("acceptance"))
        assertTrue(obj.containsKey("budget"))
        assertEquals(300, (obj["budget"] as kotlinx.serialization.json.JsonObject)["max_chars"]!!
            .let { (it as JsonPrimitive).content.toInt() })
    }

    @Test
    fun addSectionGetsNextIdAndOrder() {
        val next = SpecEdit.addSection(spec())
        assertEquals(3, next.sections.size)
        assertEquals("SEC-03", next.sections.last().id)
        assertEquals(3, next.sections.last().order)
    }

    @Test
    fun moveSectionSwapsOrderAndNormalizes() {
        val moved = SpecEdit.moveSection(spec(), "SEC-02", -1)
        assertEquals(listOf("SEC-02", "SEC-01"), moved.sections.sortedBy { it.order }.map { it.id })
        assertEquals(listOf(1, 2), moved.sections.sortedBy { it.order }.map { it.order })
    }

    @Test
    fun removeSectionRefusesWhenSlotsPresent() {
        assertNull(SpecEdit.removeSection(spec(), "SEC-01"))
        val removed = SpecEdit.removeSection(spec(), "SEC-02")
        assertNotNull(removed)
        assertEquals(listOf("SEC-01"), removed!!.sections.map { it.id })
    }

    @Test
    fun addSlotRegistersOnBothSides() {
        val next = SpecEdit.addSlot(spec(), "SEC-02")!!
        val slot = next.slots.last()
        assertEquals("SLT-02", slot.id)
        assertEquals("SEC-02", slot.section)
        assertTrue(next.sections.first { it.id == "SEC-02" }.slots.contains("SLT-02"))
    }

    @Test
    fun assignSlotMovesBetweenSections() {
        val next = SpecEdit.assignSlot(spec(), "SLT-01", "SEC-02")!!
        assertEquals("SEC-02", next.slots.first { it.id == "SLT-01" }.section)
        assertTrue(next.sections.first { it.id == "SEC-01" }.slots.isEmpty())
        assertTrue(next.sections.first { it.id == "SEC-02" }.slots.contains("SLT-01"))
        assertNull(SpecEdit.assignSlot(spec(), "SLT-01", "SEC-404"))
    }

    @Test
    fun removeSlotRemovesFromSection() {
        val next = SpecEdit.removeSlot(spec(), "SLT-01")
        assertTrue(next.slots.isEmpty())
        assertTrue(next.sections.first { it.id == "SEC-01" }.slots.isEmpty())
    }

    @Test
    fun boundsAndPatternClampOrClear() {
        val bounds = SpecEdit.setSlotBounds(spec(), "SLT-01", -5, 0)
        assertEquals(0, bounds.slots[0].minChars)
        assertEquals(1, bounds.slots[0].maxChars)
        val cleared = SpecEdit.setSlotPattern(spec(), "SLT-01", "  ")
        assertNull(cleared.slots[0].pattern)
    }
}
