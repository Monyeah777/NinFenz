package dev.ninfenz.mobile.data

/**
 * B5/B9 系列执行：逐个 job 跑，单份失败不影响其余；已完成的 job 跳过（断点续跑）。
 *
 * 执行体由调用方注入（装配/导出等），Runner 只负责状态机推进与失败隔离，
 * 不持有业务逻辑，也不假设任务之间共享状态。
 */
class SeriesRunner(private val jobs: JobStore, private val events: JobEventLog? = null) {
    data class Summary(
        val done: Int,
        val failed: Int,
        val skipped: Int,
        /** B5/B9 暂停：在某个 job 开始前被叫停，剩余 job 保持原状态（可续跑）。 */
        val cancelled: Boolean = false,
        /** B5 V1 预算：本次只跑到 maxJobs，剩余 job 保持 queued（可续跑）。 */
        val budgetHit: Boolean = false,
    )

    suspend fun run(
        jobIds: List<String>,
        isCancelled: () -> Boolean = { false },
        maxJobs: Int = Int.MAX_VALUE,
        onProgress: (Summary) -> Unit = {},
        execute: suspend (jobId: String) -> Unit
    ): Summary {
        var done = 0
        var failed = 0
        var skipped = 0
        for (id in jobIds) {
            if (isCancelled()) {
                events?.append(id, JobEventLog.PAUSED, "paused", jobs.get(id)?.progress ?: 0, "用户暂停")
                return Summary(done, failed, skipped, cancelled = true)
            }
            if (done + failed >= maxJobs.coerceAtLeast(0)) {
                // 预算到顶：剩余 job 保持原状态（queued），下次可续跑。
                events?.append(id, JobEventLog.BUDGET, "queued", jobs.get(id)?.progress ?: 0, "预算到顶")
                return Summary(done, failed, skipped, budgetHit = true)
            }
            val job = jobs.get(id) ?: continue
            if (job.state == "done") {
                skipped++
                continue
            }
            jobs.update(id, "running", job.progress)
            events?.append(id, JobEventLog.RUNNING, "running", job.progress)
            try {
                execute(id)
                jobs.update(id, "done", 100)
                events?.append(id, JobEventLog.DONE, "done", 100)
                done++
            } catch (t: Throwable) {
                jobs.update(id, "failed", job.progress, t.message ?: t.javaClass.simpleName)
                events?.append(id, JobEventLog.FAILED, "failed", job.progress, t.message ?: t.javaClass.simpleName)
                failed++
            }
            onProgress(Summary(done = done, failed = failed, skipped = skipped))
        }
        return Summary(done = done, failed = failed, skipped = skipped)
    }
}
