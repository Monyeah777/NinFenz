package dev.ninfenz.mobile.data

/**
 * C7 导出成功率：只统计 JobStore 里 `kind == "export"` 且**已终结**（done/failed）的任务。
 * 排队/运行中的导出不计入分母，否则成功率会被"还没跑完"稀释。
 * 口径不含旧的 `ExportHistoryStore` 文件记录——两套数据源尚未合并。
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
