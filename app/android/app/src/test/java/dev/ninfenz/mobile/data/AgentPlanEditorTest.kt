package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 计划编辑：状态/调序/换工具（重派生风险）/改参/删步；非法操作返回 null 不改计划。 */
class AgentPlanEditorTest {

    private fun plan(): kotlinx.serialization.json.JsonObject {
        val outcome = AgentPlanner.plan("把这份草稿导出成 docx", AgentContext(draftId = "d1"))
        return (outcome as AgentPlannerOutcome.Plan).plan
    }

    @Test
    fun setStatusMarksStepSkipped() {
        val edited = AgentPlanEditor.setStatus(plan(), "s2", "skipped")!!
        assertEquals("skipped", edited["steps"]!!.jsonArray[1].jsonObject["status"]!!.jsonPrimitive.content)
    }

    @Test
    fun moveReordersSteps() {
        val edited = AgentPlanEditor.move(plan(), "s2", 0)!!
        assertEquals("export", edited["steps"]!!.jsonArray[0].jsonObject["tool"]!!.jsonPrimitive.content)
        assertEquals("read_draft", edited["steps"]!!.jsonArray[1].jsonObject["tool"]!!.jsonPrimitive.content)
    }

    @Test
    fun replaceToolRederivesRiskAndReversibility() {
        val edited = AgentPlanEditor.replaceTool(plan(), "s2", "delete_draft")!!
        val step = edited["steps"]!!.jsonArray[1].jsonObject
        assertEquals("delete_draft", step["tool"]!!.jsonPrimitive.content)
        assertEquals("write", step["effect"]!!.jsonPrimitive.content)
        assertEquals("R3", step["risk"]!!.jsonPrimitive.content)
        assertEquals("false", step["reversible"]!!.jsonPrimitive.content)
        assertTrue(AgentPolicy.validate(edited).any { it.code == "NF-AG-008" })
    }

    @Test
    fun setArgMergesArguments() {
        val edited = AgentPlanEditor.setArg(plan(), "s2", "preset", JsonPrimitive("report"))!!
        val args = edited["steps"]!!.jsonArray[1].jsonObject["args"]!!.jsonObject
        assertEquals("report", args["preset"]!!.jsonPrimitive.content)
        assertEquals("d1", args["draft_id"]!!.jsonPrimitive.content)
    }

    @Test
    fun removeStepNeverGoesEmpty() {
        val once = AgentPlanEditor.removeStep(plan(), "s2")!!
        assertEquals(1, once["steps"]!!.jsonArray.size)
        assertNull(AgentPlanEditor.removeStep(once, "s1"))
    }

    @Test
    fun setLockedTogglesBoolean() {
        val locked = AgentPlanEditor.setLocked(plan(), "s2", true)!!
        val step = locked["steps"]!!.jsonArray[1].jsonObject
        assertEquals("true", step["locked"]!!.jsonPrimitive.content)
        val unlocked = AgentPlanEditor.setLocked(locked, "s2", false)!!
        assertEquals("false", unlocked["steps"]!!.jsonArray[1].jsonObject["locked"]!!.jsonPrimitive.content)
    }

    @Test
    fun setArgsReplacesWholeObject() {
        val edited = AgentPlanEditor.setArgs(
            plan(), "s2",
            kotlinx.serialization.json.buildJsonObject { put("preset", "report") }
        )!!
        val args = edited["steps"]!!.jsonArray[1].jsonObject["args"]!!.jsonObject
        assertEquals("report", args["preset"]!!.jsonPrimitive.content)
    }

    @Test
    fun unknownStepOrToolReturnsNull() {
        assertNull(AgentPlanEditor.setStatus(plan(), "s9", "skipped"))
        assertNull(AgentPlanEditor.replaceTool(plan(), "s1", "not_a_tool"))
        assertNull(AgentPlanEditor.move(plan(), "s1", 5))
        assertNull(AgentPlanEditor.setStatus(plan(), "s1", "bogus"))
        assertNotNull(AgentPlanEditor.setStatus(plan(), "s1", "pending"))
    }
}
