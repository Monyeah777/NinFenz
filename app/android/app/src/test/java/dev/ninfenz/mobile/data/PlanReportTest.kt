package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PlanReportTest {
    private fun plan(
        verdict: String = "pass",
        steps: Int = 3,
        risky: Int = 1,
        irreversible: Int = 0,
        scopes: Int = 2,
        issues: List<TraceIssue> = emptyList()
    ) = PlanCheckUi(verdict, steps, risky, irreversible, scopes, issues)

    @Test
    fun passingPlanWithoutIssuesEndsWithNoIssuesLine() {
        val lines = PlanReport.lines(plan())
        assertEquals(3, lines.size)
        assertEquals(PlanReportLine.Verdict(true), lines[0])
        assertEquals(PlanReportLine.Counts(3, 1, 0, 2), lines[1])
        assertEquals(PlanReportLine.NoIssues, lines[2])
    }

    @Test
    fun failingPlanListsEveryIssueInOrder() {
        val lines = PlanReport.lines(
            plan(
                verdict = "fail",
                steps = 2,
                risky = 2,
                irreversible = 1,
                scopes = 1,
                issues = listOf(
                    TraceIssue("NF-PLAN-001", "step id 重复", "s1"),
                    TraceIssue("NF-PLAN-005", "R3 不可逆", null)
                )
            )
        )
        assertEquals(PlanReportLine.Verdict(false), lines[0])
        assertEquals(PlanReportLine.Counts(2, 2, 1, 1), lines[1])
        assertEquals(PlanReportLine.Issue("NF-PLAN-001", "step id 重复", "s1"), lines[2])
        assertEquals(PlanReportLine.Issue("NF-PLAN-005", "R3 不可逆", null), lines[3])
        assertTrue(lines.none { it is PlanReportLine.NoIssues })
    }

    @Test
    fun countsAreCarriedVerbatim() {
        val counts = PlanReport.lines(plan(steps = 9, risky = 4, irreversible = 3, scopes = 5))
            .filterIsInstance<PlanReportLine.Counts>().single()
        assertEquals(9, counts.steps)
        assertEquals(4, counts.risky)
        assertEquals(3, counts.irreversible)
        assertEquals(5, counts.scopes)
    }
}
