package dev.ninfenz.mobile.ui.screens

import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.JobStore
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 「最近导出」纯逻辑：过滤/排序/限量、时间戳解析、状态映射。 */
class ExportRecentTest {
    private fun job(id: String, state: String = "done", kind: String = "export") = JobStore.Job(
        id = id,
        state = state,
        progress = if (state == "done") 100 else 0,
        kind = kind,
        json = buildJsonObject { put("id", id); put("state", state) }
    )

    @Test
    fun keepsOnlyExportJobsNewestFirstAndLimited() {
        val jobs = listOf(
            job("j_export_a_1000"),
            job("j_series_2000", kind = "series_item"),
            job("j_export_b_3000"),
            job("j_export_c_500"),
            job("j_export_d_9000", state = "failed"),
            job("j_export_e_4000"),
            job("j_export_f_3500"),
            job("j_export_g_3200")
        )
        val recent = recentExportJobs(jobs)
        assertEquals(5, recent.size)
        assertEquals(
            listOf("j_export_d_9000", "j_export_e_4000", "j_export_f_3500", "j_export_g_3200", "j_export_b_3000"),
            recent.map { it.id }
        )
        assertTrue(recent.none { it.kind != "export" })
    }

    @Test
    fun timestampParsingFallsBackToNull() {
        assertEquals(1700000000000L, exportTimestamp("j_export_d_01_1700000000000"))
        assertNull(exportTimestamp("j_export_nostamp"))
        assertNull(exportTimestamp("j_export_"))
    }

    @Test
    fun timeLabelFormatsOrFallsBackToId() {
        val label = exportTimeLabel("j_export_d_01_1700000000000")
        assertEquals(11, label.length)
        assertTrue(label.contains(":"))
        assertEquals("weird-id", exportTimeLabel("weird-id"))
    }

    @Test
    fun stateLabelsMapKnownStates() {
        assertEquals(R.string.export_state_done, exportStateLabel("done"))
        assertEquals(R.string.export_state_failed, exportStateLabel("failed"))
        assertEquals(R.string.export_state_running, exportStateLabel("running"))
        assertEquals(R.string.export_state_paused, exportStateLabel("paused"))
        assertEquals(R.string.export_state_queued, exportStateLabel("bogus"))
    }
}
