package dev.ninfenz.mobile.data

import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Test

/** C7 导出成功率口径：只算 export 且已终结的任务，排队/运行中不进分母。 */
class ExportStatsTest {
    private fun job(id: String, state: String, kind: String = "export") = JobStore.Job(
        id = id,
        state = state,
        progress = if (state == "done") 100 else 0,
        kind = kind,
        json = buildJsonObject { put("id", id); put("state", state) }
    )

    @Test
    fun allDoneIsHundredPercent() {
        val stats = exportStats(listOf(job("j_export_a_1", "done"), job("j_export_b_2", "done")))
        assertEquals(ExportStats(total = 2, done = 2, failed = 0), stats)
        assertEquals(100, stats.successRate)
    }

    @Test
    fun allFailedIsZeroPercent() {
        val stats = exportStats(listOf(job("j_export_a_1", "failed"), job("j_export_b_2", "failed")))
        assertEquals(0, stats.successRate)
        assertEquals(2, stats.total)
    }

    @Test
    fun mixedRoundsHalfUp() {
        // 1/3 = 33.33% → 33；2/3 = 66.67% → 67；1/8 = 12.5% → 13
        assertEquals(33, exportStats(listOf(job("j_export_a_1", "done")) + (2..3).map {
            job("j_export_f_$it", "failed")
        }).successRate)
        assertEquals(67, exportStats((1..2).map { job("j_export_d_$it", "done") } + job("j_export_f_9", "failed")).successRate)
        assertEquals(13, exportStats(listOf(job("j_export_a_1", "done")) + (2..8).map {
            job("j_export_f_$it", "failed")
        }).successRate)
    }

    @Test
    fun emptyIsZeroAndNoDivByZero() {
        val stats = exportStats(emptyList())
        assertEquals(ExportStats(0, 0, 0), stats)
        assertEquals(0, stats.successRate)
    }

    @Test
    fun nonExportAndUnfinishedAreIgnored() {
        val stats = exportStats(
            listOf(
                job("j_export_a_1", "done"),
                job("j_series_2", "done", kind = "series_item"),
                job("j_export_b_3", "queued"),
                job("j_export_c_4", "running"),
                job("j_export_d_5", "paused")
            )
        )
        assertEquals(1, stats.total)
        assertEquals(1, stats.done)
        assertEquals(0, stats.failed)
        assertEquals(100, stats.successRate)
    }

    @Test
    fun failedCountIsExposedForUi() {
        val stats = exportStats(listOf(job("j_export_a_1", "done"), job("j_export_b_2", "failed")))
        assertEquals(1, stats.failed)
        assertEquals(50, stats.successRate)
    }

    private fun entry(ok: Boolean?, jobId: String? = null) = ExportHistoryStore.Entry(
        format = "md", name = "a.md", path = "a.md", sha256 = "0".repeat(64),
        at = 1L, ok = ok, jobId = jobId
    )

    @Test
    fun mergesLegacyFileRecordsWithoutDoubleCounting() {
        val jobs = listOf(job("j1", "done"), job("j2", "failed"), job("j3", "running"))
        val history = listOf(
            entry(true),
            entry(false),
            entry(null),
            entry(true, "j1")
        )
        val stats = exportStats(jobs, history)
        assertEquals(4, stats.total)
        assertEquals(2, stats.done)
        assertEquals(2, stats.failed)
        assertEquals(50, stats.successRate)
    }

    @Test
    fun mergedEmptyKeepsZero() {
        val stats = exportStats(emptyList(), emptyList())
        assertEquals(ExportStats(0, 0, 0), stats)
        assertEquals(0, stats.successRate)
    }
}
