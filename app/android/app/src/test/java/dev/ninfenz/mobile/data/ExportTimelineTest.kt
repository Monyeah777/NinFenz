package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** C7 两源合并：任务为主、文件按 job_id/产物路径归并、旧记录单独保留、按时间倒序。 */
class ExportTimelineTest {

    private fun job(id: String, state: String = "done", artifacts: List<String> = emptyList()) = JobStore.Job(
        id = id,
        state = state,
        progress = if (state == "done") 100 else 0,
        kind = "export",
        json = buildJsonObject {
            put("id", id)
            put("state", state)
            put(
                "artifacts",
                JsonArray(artifacts.map { path ->
                    buildJsonObject {
                        put("kind", "md")
                        put("path", path)
                    }
                })
            )
        }
    )

    private fun file(path: String, at: Long, jobId: String? = null) = ExportHistoryStore.Entry(
        format = "md",
        name = path.substringAfterLast('/'),
        path = path,
        sha256 = "0",
        at = at,
        jobId = jobId
    )

    @Test
    fun filesGroupUnderJobByJobId() {
        val timeline = ExportTimeline.build(
            listOf(job("j_export_a_1000")),
            listOf(file("/out/a.md", 1001, "j_export_a_1000"), file("/out/b.md", 1002, "j_export_a_1000"))
        )
        assertEquals(1, timeline.size)
        val record = timeline[0]
        assertEquals(ExportRecordSource.JOB, record.source)
        assertEquals("j_export_a_1000", record.job?.id)
        assertEquals(listOf("/out/b.md", "/out/a.md"), record.files.map { it.path })
        assertEquals(1002, record.at)
    }

    @Test
    fun legacyFilesAttachByArtifactPath() {
        val timeline = ExportTimeline.build(
            listOf(job("j_export_a_1000", artifacts = listOf("/out/result.md"))),
            listOf(file("/out/result.md", 1005))
        )
        assertEquals(1, timeline.size)
        assertEquals(1, timeline[0].files.size)
        assertNull(timeline[0].orphanFile)
    }

    @Test
    fun orphanFilesStayAsFileRecords() {
        val timeline = ExportTimeline.build(
            listOf(job("j_export_a_1000")),
            listOf(file("/legacy/old.md", 5000))
        )
        assertEquals(2, timeline.size)
        assertEquals(ExportRecordSource.FILE, timeline[0].source)
        assertEquals("/legacy/old.md", timeline[0].orphanFile?.path)
        assertEquals(ExportRecordSource.JOB, timeline[1].source)
    }

    @Test
    fun missingJobIdFallsBackToFileRecord() {
        val timeline = ExportTimeline.build(
            listOf(job("j_export_a_1000")),
            listOf(file("/x/y.md", 3000, "j_export_gone_1"))
        )
        assertEquals(2, timeline.size)
        assertTrue(timeline.any { it.source == ExportRecordSource.FILE })
    }

    @Test
    fun nonExportJobsAreIgnored() {
        val series = JobStore.Job(
            id = "j_1",
            state = "done",
            progress = 100,
            kind = "series",
            json = buildJsonObject { put("id", "j_1"); put("kind", "series") }
        )
        val timeline = ExportTimeline.build(listOf(series), emptyList())
        assertTrue(timeline.isEmpty())
    }

    @Test
    fun timestampParsingIsStrict() {
        assertEquals(1700000000000L, ExportTimeline.jobTimestamp("j_export_a_1700000000000"))
        assertNull(ExportTimeline.jobTimestamp("j_export_nostamp"))
        assertNull(ExportTimeline.jobTimestamp("j_export_"))
    }
}
