package dev.ninfenz.mobile.data

import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Test

/** C7 两源合并：任务终态 + 无 jobId 的旧文件记录；未知 ok 不计。 */
class ExportStatsTest {
    private fun job(id: String, state: String) = JobStore.Job(
        id = id,
        state = state,
        progress = if (state == "done") 100 else 0,
        kind = "export",
        json = kotlinx.serialization.json.buildJsonObject {
            put("id", id)
            put("state", state)
        }
    )

    private fun entry(ok: Boolean?, jobId: String? = null) = ExportHistoryStore.Entry(
        format = "md", name = "a.md", path = "a.md", sha256 = "0".repeat(64),
        at = 1L, ok = ok, jobId = jobId
    )

    @Test
    fun mergesLegacyFileRecordsWithoutDoubleCounting() {
        val jobs = listOf(job("j1", "done"), job("j2", "failed"), job("j3", "running"))
        val history = listOf(
            entry(true),          // legacy success
            entry(false),         // legacy failure
            entry(null),          // unknown → ignored
            entry(true, "j1")     // already counted as job
        )
        val stats = exportStats(jobs, history)
        assertEquals(4, stats.total)
        assertEquals(2, stats.done)
        assertEquals(2, stats.failed)
        assertEquals(50, stats.successRate)
    }

    @Test
    fun jobOnlyKeepsOriginalSemantics() {
        val stats = exportStats(listOf(job("j1", "done"), job("j2", "queued")))
        assertEquals(1, stats.total)
        assertEquals(100, stats.successRate)
    }
}
