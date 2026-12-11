package dev.ninfenz.mobile.data

/**
 * D1 计划预校验结果的**结构化**报告行：只描述内容，文案由 UI 用字符串资源拼。
 *
 * 与 `TraceReportLine` 分开：计划校验的计数是「步骤 / 中高风险 / 不可逆 / 权限」，
 * 轨迹校验是「步骤 / ok / failed / …」，复用同一 `Counts` 会把字段名讲错。
 */
sealed interface PlanReportLine {
    data class Verdict(val passed: Boolean) : PlanReportLine

    data class Counts(
        val steps: Int,
        val risky: Int,
        val irreversible: Int,
        val scopes: Int
    ) : PlanReportLine

    data class Issue(val code: String, val message: String, val stepId: String?) : PlanReportLine

    /** 通过且无问题时给一行「无问题」，避免复制出来的报告只有计数没有结论。 */
    data object NoIssues : PlanReportLine
}

object PlanReport {
    fun lines(result: PlanCheckUi): List<PlanReportLine> {
        val lines = mutableListOf<PlanReportLine>()
        lines += PlanReportLine.Verdict(result.passed)
        lines += PlanReportLine.Counts(
            steps = result.steps,
            risky = result.risky,
            irreversible = result.irreversible,
            scopes = result.scopes
        )
        if (result.issues.isEmpty()) {
            lines += PlanReportLine.NoIssues
        } else {
            result.issues.forEach { issue ->
                lines += PlanReportLine.Issue(issue.code, issue.message, issue.stepId)
            }
        }
        return lines
    }
}
