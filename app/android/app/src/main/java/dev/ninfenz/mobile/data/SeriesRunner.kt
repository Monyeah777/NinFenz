package dev.ninfenz.mobile.data

/**
 * B5/B9 系列执行：逐个 job 跑，单份失败不影响其余；已完成的 job 跳过（断点续跑）。
 *
 * 执行体由调用方注入（装配/导出等），Runner 只负责状态机推进与失败隔离，
 * 不持有业务逻辑，也不假设任务之间共享状态。
 */
class SeriesRunner(private val jobs: JobStore) {
    data class Summary(
        val done: Int,
        val failed: Int,
        val skipped: Int
    )

    suspend fun run(
        jobIds: List<String>,
        execute: suspend (jobId: String) -> Unit
    ): Summary {
        var done = 0
        var failed = 0
        var skipped = 0
        for (id in jobIds) {
            val job = jobs.get(id) ?: continue
            if (job.state == "done") {
                skipped++
                continue
            }
            jobs.update(id, "running", job.progress)
            try {
                execute(id)
                jobs.update(id, "done", 100)
                done++
            } catch (t: Throwable) {
                jobs.update(id, "failed", job.progress, t.message ?: t.javaClass.simpleName)
                failed++
            }
        }
        return Summary(done = done, failed = failed, skipped = skipped)
    }
}
