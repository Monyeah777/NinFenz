package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ExportJobRecorderTest {
    private fun store(): JobStore = JobStore(Files.createTempDirectory("nf-export-jobs").toFile())

    @Test
    fun startCreatesQueuedExportJob() {
        val jobs = store()
        val id = ExportJobRecorder(jobs).start("d_01", now = 1_700_000_000_000)
        assertEquals("j_export_d_01_1700000000000", id)
        val job = jobs.get(id)!!
        assertEquals("queued", job.state)
        assertEquals(0, job.progress)
        assertEquals("export", job.kind)
        assertEquals("d_01", (job.json["draft_id"] as JsonPrimitive).content)
    }

    @Test
    fun sameMillisecondDoesNotCollide() {
        val jobs = store()
        val recorder = ExportJobRecorder(jobs)
        val a = recorder.start("d_01", now = 42)
        val b = recorder.start("d_01", now = 42)
        assertTrue(a != b)
        assertEquals(2, jobs.list().size)
    }

    @Test
    fun draftIdIsSanitizedAndNumericSuffixKeepsSortOrder() {
        val jobs = store()
        val recorder = ExportJobRecorder(jobs)
        recorder.start("d/weird id!", now = 100)
        recorder.start("d/weird id!", now = 200)
        val ids = jobs.list().map { it.id }
        assertEquals(listOf("j_export_dweirdid_100", "j_export_dweirdid_200"), ids)
    }

    @Test
    fun finishOkMarksDoneWithFullProgress() {
        val jobs = store()
        val recorder = ExportJobRecorder(jobs)
        val id = recorder.start("d_01", now = 7)
        recorder.finish(id, ok = true)
        val job = jobs.get(id)!!
        assertEquals("done", job.state)
        assertEquals(100, job.progress)
        assertEquals(null, job.json["error"])
    }

    @Test
    fun finishFailureStoresErrorMessage() {
        val jobs = store()
        val recorder = ExportJobRecorder(jobs)
        val id = recorder.start("d_01", now = 8)
        recorder.finish(id, ok = false, error = "磁盘已满")
        val job = jobs.get(id)!!
        assertEquals("failed", job.state)
        val error = job.json["error"] as JsonObject
        assertEquals("磁盘已满", (error["message"] as JsonPrimitive).content)
    }

    @Test
    fun finishOkRecordsArtifactPath() {
        val jobs = store()
        val recorder = ExportJobRecorder(jobs)
        val id = recorder.start("d_01", now = 10)
        recorder.finish(id, ok = true, artifactPath = "/tmp/exports/result.md")
        val artifacts = jobs.get(id)!!.json["artifacts"] as JsonArray
        assertEquals(1, artifacts.size)
        val entry = artifacts[0] as JsonObject
        assertEquals("md", (entry["kind"] as JsonPrimitive).content)
        assertEquals("/tmp/exports/result.md", (entry["path"] as JsonPrimitive).content)
    }

    @Test
    fun finishFailureDoesNotRecordArtifact() {
        val jobs = store()
        val recorder = ExportJobRecorder(jobs)
        val id = recorder.start("d_01", now = 11)
        recorder.finish(id, ok = false, error = "磁盘已满", artifactPath = "/tmp/exports/result.md")
        assertEquals(0, (jobs.get(id)!!.json["artifacts"] as JsonArray).size)
    }

    @Test
    fun finishFailureWithoutMessageUsesFallback() {
        val jobs = store()
        val recorder = ExportJobRecorder(jobs)
        val id = recorder.start("d_01", now = 9)
        recorder.finish(id, ok = false)
        val job = jobs.get(id)!!
        assertEquals("failed", job.state)
        assertNotNull(job.json["error"])
    }
}
