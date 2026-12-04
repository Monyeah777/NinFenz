package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ExecuteResultTest {
    private fun parse(text: String) = ExecuteResult.from(Json.parseToJsonElement(text).jsonObject)

    @Test
    fun parsesCountsTraceAndIssues() {
        val result = parse(
            """{"schema":"nf-agent-execute/1","verdict":"fail",
               "summary":{"executed":2,"skipped":1,"blocked":1},
               "trace":{"schema":"nf-agent-trace/1","plan_digest":"aa","events":[]},
               "issues":[{"code":"NF-EXEC-001","message":"写操作被拒绝","step_id":"s3"}]}"""
        )
        requireNotNull(result)
        assertEquals("fail", result.verdict)
        assertEquals(2, result.executed)
        assertEquals(1, result.skipped)
        assertEquals(1, result.blocked)
        assertEquals(1, result.issues.size)
        assertEquals("NF-EXEC-001", result.issues[0].code)
        assertEquals("s3", result.issues[0].stepId)
        val trace = requireNotNull(result.traceText())
        assertTrue(trace.contains("nf-agent-trace/1"))
    }

    @Test
    fun missingCountsDefaultToZeroAndMissingTraceIsNull() {
        val result = parse("""{"schema":"nf-agent-execute/1","verdict":"pass"}""")
        requireNotNull(result)
        assertEquals(0, result.executed)
        assertEquals(0, result.skipped)
        assertEquals(0, result.blocked)
        assertNull(result.traceText())
        assertTrue(result.passed)
    }

    @Test
    fun wrongSchemaOrMissingVerdictIsRejected() {
        assertNull(parse("""{"schema":"nf-agent-trace-check/1","verdict":"pass"}"""))
        assertNull(parse("""{"schema":"nf-agent-execute/1"}"""))
        assertNull(ExecuteResult.fromText("not json"))
    }
}
