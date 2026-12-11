package dev.ninfenz.mobile.data

/**
 * D1 轨迹校验结果的**结构化**报告行：只描述"有哪些内容"，文案由 UI 用字符串资源拼。
 *
 * 这样纯逻辑可以测试（不依赖 Android 资源），也避免在 data 层散中文。
 */
sealed interface TraceReportLine {
    data class Verdict(val passed: Boolean) : TraceReportLine

    data class Counts(
        val steps: Int,
        val ok: Int,
        val failed: Int,
        val skipped: Int,
        val missing: Int,
        val unexpected: Int,
        val outOfOrder: Int,
        val toolMismatch: Int
    ) : TraceReportLine

    data class Issue(val code: String, val message: String, val stepId: String?) : TraceReportLine

    /** 通过且无问题时给一行「无问题」，避免复制出来的报告只有计数没有结论。 */
    data object NoIssues : TraceReportLine
}

object TraceReport {
    fun lines(result: TraceCheckUi): List<TraceReportLine> {
        val lines = mutableListOf<TraceReportLine>()
        lines += TraceReportLine.Verdict(result.passed)
        lines += TraceReportLine.Counts(
            steps = result.steps,
            ok = result.ok,
            failed = result.failed,
            skipped = result.skipped,
            missing = result.missing,
            unexpected = result.unexpected,
            outOfOrder = result.outOfOrder,
            toolMismatch = result.toolMismatch
        )
        if (result.issues.isEmpty()) {
            lines += TraceReportLine.NoIssues
        } else {
            result.issues.forEach { issue ->
                lines += TraceReportLine.Issue(issue.code, issue.message, issue.stepId)
            }
        }
        return lines
    }
}
