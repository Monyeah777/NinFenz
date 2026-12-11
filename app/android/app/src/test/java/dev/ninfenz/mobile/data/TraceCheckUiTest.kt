package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TraceCheckUiTest {
    private fun parse(text: String) = TraceCheckUi.fromText(text)

    @Test
    fun parsesPassWithCounts() {
        val ui = parse(
            """{"schema":"nf-agent-trace-check/1","verdict":"pass",
                "summary":{"steps":3,"ok":3,"failed":0,"skipped":0,"missing":0,"unexpected":0,"out_of_order":0},
                "issues":[]}"""
        )
        assertTrue(ui!!.passed)
        assertEquals(3, ui.steps)
        assertEquals(3, ui.ok)
        assertTrue(ui.issues.isEmpty())
    }

    @Test
    fun parsesFailWithIssues() {
        val ui = parse(
            """{"schema":"nf-agent-trace-check/1","verdict":"fail",
                "summary":{"steps":2,"ok":1,"failed":1,"skipped":0,"missing":1,"unexpected":0,"out_of_order":0},
                "issues":[{"code":"NF-AGENT-004","message":"缺少 step s2","step_id":"s2"}]}"""
        )
        assertFalse(ui!!.passed)
        assertEquals(1, ui.failed)
        assertEquals(1, ui.missing)
        assertEquals(1, ui.issues.size)
        assertEquals("NF-AGENT-004", ui.issues[0].code)
        assertEquals("s2", ui.issues[0].stepId)
    }

    @Test
    fun parsesToolMismatchCount() {
        val ui = parse(
            """{"schema":"nf-agent-trace-check/1","verdict":"fail",
                "summary":{"steps":2,"ok":1,"failed":0,"skipped":0,"missing":0,"unexpected":0,"out_of_order":0,"tool_mismatch":2},
                "issues":[{"code":"NF-AGENT-005","message":"工具不一致","step_id":"s2"}]}"""
        )
        assertEquals(2, ui!!.toolMismatch)
        // 缺字段（旧 core）按 0，不崩
        assertEquals(0, parse("""{"schema":"nf-agent-trace-check/1","verdict":"pass"}""")!!.toolMismatch)
    }

    @Test
    fun missingSummaryFieldsDefaultToZero() {
        val ui = parse("""{"schema":"nf-agent-trace-check/1","verdict":"pass"}""")
        assertEquals(0, ui!!.steps)
        assertEquals(0, ui.missing)
        assertTrue(ui.issues.isEmpty())
    }

    @Test
    fun malformedOrWrongSchemaReturnsNull() {
        assertNull(parse("{not json"))
        assertNull(parse("""{"schema":"other/1","verdict":"pass"}"""))
        assertNull(TraceCheckUi.from(null))
        // 形状对但缺 schema：同样不接受
        assertNull(TraceCheckUi.from(Json.parseToJsonElement("""{"verdict":"pass"}""").jsonObject))
    }
}
