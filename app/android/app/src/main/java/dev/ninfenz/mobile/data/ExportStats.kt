package dev.ninfenz.mobile.data

/**
 * C7 导出成功率：只统计 JobStore 里 `kind == "export"` 且**已终结**（done/failed）的任务。
 * 排队/运行中的导出不计入分母，否则成功率会被"还没跑完"稀释。
 * 另提供与 `ExportHistoryStore` 合并的重载：只收 ok!=null 且无 jobId 的旧文件记录，
 * 避免与任务记录重复计数；口径在 UI 上一个数字里说明。
 */
data class ExportStats(val total: Int, val done: Int, val failed: Int) {
    /** 整数百分比，四舍五入；total = 0 时为 0（UI 不显示百分比）。 */
    val successRate: Int
        get() = if (total <= 0) 0 else ((done.toLong() * 100 + total / 2) / total).toInt()
}

fun exportStats(jobs: List<JobStore.Job>): ExportStats {
    val finished = jobs.filter { it.kind == "export" && (it.state == "done" || it.state == "failed") }
    return ExportStats(
        total = finished.size,
        done = finished.count { it.state == "done" },
        failed = finished.count { it.state == "failed" }
    )
}

/** C7 两源合并：任务终态 + 无 jobId 的旧文件记录（ok 明确才计入，未知不算）。 */
fun exportStats(
    jobs: List<JobStore.Job>,
    history: List<ExportHistoryStore.Entry>
): ExportStats {
    val base = exportStats(jobs)
    val legacy = history.filter { it.jobId == null && it.ok != null }
    return ExportStats(
        total = base.total + legacy.size,
        done = base.done + legacy.count { it.ok == true },
        failed = base.failed + legacy.count { it.ok == false }
    )
}
