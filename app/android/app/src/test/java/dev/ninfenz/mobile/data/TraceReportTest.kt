package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class TraceReportTest {
    private fun ui(
        verdict: String = "pass",
        toolMismatch: Int = 0,
        issues: List<TraceIssue> = emptyList()
    ) = TraceCheckUi(
        verdict = verdict,
        steps = 3,
        ok = 2,
        failed = 1,
        skipped = 0,
        missing = 1,
        unexpected = 0,
        outOfOrder = 0,
        toolMismatch = toolMismatch,
        issues = issues
    )

    @Test
    fun passingResultHasVerdictCountsAndNoIssuesLine() {
        val lines = TraceReport.lines(ui())
        assertEquals(3, lines.size)
        assertEquals(TraceReportLine.Verdict(true), lines[0])
        assertEquals(
            TraceReportLine.Counts(3, 2, 1, 0, 1, 0, 0, 0),
            lines[1]
        )
        assertEquals(TraceReportLine.NoIssues, lines[2])
    }

    @Test
    fun failingResultListsEveryIssueWithoutNoIssuesLine() {
        val lines = TraceReport.lines(
            ui(
                verdict = "fail",
                issues = listOf(
                    TraceIssue("NF-AGENT-004", "缺少 step s2", "s2"),
                    TraceIssue("NF-AGENT-005", "工具不一致", "s3")
                )
            )
        )
        assertEquals(TraceReportLine.Verdict(false), lines[0])
        assertEquals(2, lines.count { it is TraceReportLine.Issue })
        assertTrue(lines.none { it == TraceReportLine.NoIssues })
        assertEquals(
            TraceReportLine.Issue("NF-AGENT-005", "工具不一致", "s3"),
            lines.last()
        )
    }

    @Test
    fun toolMismatchIsCarriedInCounts() {
        val lines = TraceReport.lines(ui(toolMismatch = 2))
        val counts = lines.filterIsInstance<TraceReportLine.Counts>().single()
        assertEquals(2, counts.toolMismatch)
    }
}
