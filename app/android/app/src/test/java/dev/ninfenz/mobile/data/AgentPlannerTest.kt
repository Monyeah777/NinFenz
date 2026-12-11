package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 规划器：同一份 `planner_cases.json` 也由 `test_agent_planner.py` 跑。 */
class AgentPlannerTest {

    @Test
    fun matchesSharedFixture() {
        val cases = Json.parseToJsonElement(fixture().readText(Charsets.UTF_8)).jsonObject["cases"]!!.jsonArray
        assertEquals(12, cases.size)
        for (element in cases) {
            val case = element.jsonObject
            val name = case["name"]!!.jsonPrimitive.content
            val goal = case["goal"]!!.jsonPrimitive.content
            val context = AgentContext(
                draftId = case["context"]?.jsonObject?.get("draft_id")?.jsonPrimitive?.contentOrNull,
                selection = case["context"]?.jsonObject?.get("selection")?.jsonPrimitive?.contentOrNull
            )
            val expectedKind = case["expected_kind"]!!.jsonPrimitive.content
            val expectedTools = case["expected_tools"]!!.jsonArray.map { it.jsonPrimitive.content }
            when (val outcome = AgentPlanner.plan(goal, context)) {
                is AgentPlannerOutcome.Plan -> {
                    assertEquals("$name: kind", "plan", expectedKind)
                    assertEquals("$name: tools", expectedTools, outcome.tools)
                }
                is AgentPlannerOutcome.Clarify -> {
                    assertEquals("$name: kind", "clarify", expectedKind)
                    assertEquals("$name: tools", expectedTools, outcome.tools)
                }
            }
        }
    }

    @Test
    fun generatedPlanPassesPolicyAndCarriesContext() {
        val outcome = AgentPlanner.plan("把这份草稿导出成 docx", AgentContext(draftId = "d1")) as AgentPlannerOutcome.Plan
        assertTrue(AgentPolicy.validate(outcome.plan).isEmpty())
        val steps = outcome.plan["steps"]!!.jsonArray
        assertEquals("read_draft", steps[0].jsonObject["tool"]!!.jsonPrimitive.content)
        assertEquals("export", steps[1].jsonObject["tool"]!!.jsonPrimitive.content)
        assertEquals("d1", steps[0].jsonObject["args"]!!.jsonObject["draft_id"]!!.jsonPrimitive.content)
    }

    @Test
    fun plannerIsDeterministic() {
        val a = AgentPlanner.plan("改短一点", AgentContext(draftId = "d1"))
        val b = AgentPlanner.plan("改短一点", AgentContext(draftId = "d1"))
        assertEquals(a, b)
    }

    @Test
    fun clarifyAsksExactlyOneQuestion() {
        val outcome = AgentPlanner.plan("随便做点什么") as AgentPlannerOutcome.Clarify
        assertEquals(1, outcome.question.count { it == '？' })
    }

    private fun fixture(): File {
        var dir: File? = File(System.getProperty("user.dir") ?: ".").absoluteFile
        repeat(6) {
            val candidate = File(dir, "app/fixtures/agent/planner_cases.json")
            if (candidate.isFile) return candidate
            dir = dir?.parentFile
        }
        throw AssertionError("找不到 planner_cases.json（cwd=${System.getProperty("user.dir")}）")
    }
}
