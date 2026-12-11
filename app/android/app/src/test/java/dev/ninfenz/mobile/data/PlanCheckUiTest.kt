package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PlanCheckUiTest {
    private fun parse(json: String) = PlanCheckUi.from(Json.parseToJsonElement(json).jsonObject)

    @Test
    fun parsesPassingPlanWithCounts() {
        val ui = parse(
            """{"schema":"nf-agent-plan-check/1","verdict":"pass",
                "summary":{"steps":3,"risky":1,"irreversible":0,"scopes":2},"issues":[]}"""
        )
        assertTrue(ui!!.passed)
        assertEquals(3, ui.steps)
        assertEquals(1, ui.risky)
        assertEquals(0, ui.irreversible)
        assertEquals(2, ui.scopes)
        assertTrue(ui.issues.isEmpty())
    }

    @Test
    fun parsesFailingPlanAndDefaultsMissingCountsToZero() {
        val ui = parse(
            """{"schema":"nf-agent-plan-check/1","verdict":"fail",
                "summary":{"steps":2},
                "issues":[{"code":"NF-PLAN-005","message":"R3 不可逆","step_id":"s2"}]}"""
        )
        assertTrue(!ui!!.passed)
        assertEquals(2, ui.steps)
        assertEquals(0, ui.risky)
        assertEquals(0, ui.irreversible)
        assertEquals(0, ui.scopes)
        assertEquals("NF-PLAN-005", ui.issues[0].code)
        assertEquals("s2", ui.issues[0].stepId)
    }

    @Test
    fun rejectsWrongSchemaAndMalformedJson() {
        assertNull(parse("""{"schema":"nf-agent-trace-check/1","verdict":"pass"}"""))
        assertNull(PlanCheckUi.fromText("{oops"))
        assertNull(PlanCheckUi.from(null))
    }
}
