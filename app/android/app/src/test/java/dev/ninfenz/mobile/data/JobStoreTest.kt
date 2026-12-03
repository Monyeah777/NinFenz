package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class JobStoreTest {
    private fun job(id: String, state: String = "queued", progress: Int = 0) = buildJsonObject {
        put("schema", "nf-job/1")
        put("id", id)
        put("kind", "series_item")
        put("state", state)
        put("progress", progress)
        put("attempts", 0)
        put("artifacts", JsonArray(emptyList()))
    }

    private fun exportJob(id: String, state: String = "done") = buildJsonObject {
        put("schema", "nf-job/1")
        put("id", id)
        put("kind", "export")
        put("state", state)
        put("progress", 100)
        put("attempts", 0)
        put("artifacts", JsonArray(emptyList()))
    }

    @Test
    fun saveListUpdateAndDelete() {
        val dir = Files.createTempDirectory("nf-jobs").toFile()
        val store = JobStore(dir)
        store.save(job("j_01"))
        store.save(job("j_02"))
        assertEquals(listOf("j_01", "j_02"), store.list().map { it.id })
        val running = store.update("j_01", "running", 40)
        assertEquals("running", running?.state)
        assertEquals(40, running?.progress)
        val failed = store.update("j_01", "failed", 40, "装配失败")
        assertTrue(failed!!.json.containsKey("error"))
        val done = store.update("j_01", "done", 100)
        assertTrue(!done!!.json.containsKey("error"))
        assertNull(store.update("j_99", "done", 100))
        assertTrue(store.delete("j_02"))
        assertEquals(1, store.list().size)
    }

    @Test
    fun resetToQueuedClearsError() {
        val dir = Files.createTempDirectory("nf-jobs-3").toFile()
        val store = JobStore(dir)
        store.save(job("j_01"))
        store.update("j_01", "failed", 40, "第三份失败")
        assertEquals("failed", store.get("j_01")!!.state)
        store.update("j_01", "queued", 0)
        val reset = store.get("j_01")!!
        assertEquals("queued", reset.state)
        assertEquals(0, reset.progress)
        assertNull("重置为排队应清掉上次错误", reset.json["error"])
        assertEquals(
            "重置为排队应把 attempts 归零",
            0,
            (reset.json["attempts"] as kotlinx.serialization.json.JsonPrimitive).content.toInt()
        )
    }

    @Test
    fun badStateFileIsSkippedOnRead() {
        val dir = Files.createTempDirectory("nf-jobs-5").toFile()
        JobStore(dir).save(job("j_01"))
        java.io.File(dir, "jobs/j_bad.json").writeText(
            """{"schema":"nf-job/1","id":"j_bad","kind":"series_item","state":"weird","progress":0}"""
        )
        val list = JobStore(dir).list()
        assertEquals(1, list.size)
        assertEquals("j_01", list[0].id)
    }

    @Test
    fun failedStateWithoutMessageKeepsExistingError() {
        val dir = Files.createTempDirectory("nf-jobs-8").toFile()
        val store = JobStore(dir)
        store.save(job("j_01"))
        store.update("j_01", "failed", 40, "第一次失败")
        store.update("j_01", "failed", 50)
        val error = store.get("j_01")!!.json["error"] as kotlinx.serialization.json.JsonObject
        assertEquals(
            "第一次失败",
            (error["message"] as kotlinx.serialization.json.JsonPrimitive).content
        )
    }

    @Test
    fun doneStateForcesFullProgress() {
        val dir = Files.createTempDirectory("nf-jobs-7").toFile()
        val store = JobStore(dir)
        store.save(job("j_01"))
        store.update("j_01", "done", 40)
        assertEquals("done", store.get("j_01")!!.state)
        assertEquals(100, store.get("j_01")!!.progress)
    }

    @Test
    fun progressIsClamped() {
        val dir = Files.createTempDirectory("nf-jobs-6").toFile()
        val store = JobStore(dir)
        store.save(job("j_01"))
        store.update("j_01", "running", 150)
        assertEquals(100, store.get("j_01")!!.progress)
        store.update("j_01", "running", -5)
        assertEquals(0, store.get("j_01")!!.progress)
    }

    @Test
    fun unknownStateIsRejected() {
        val dir = Files.createTempDirectory("nf-jobs-4").toFile()
        val store = JobStore(dir)
        store.save(job("j_01"))
        assertNull(store.update("j_01", "bogus", 0))
        assertEquals("queued", store.get("j_01")!!.state)
    }

    @Test
    fun jobsAreSortedByNumericSuffix() {
        val dir = Files.createTempDirectory("nf-jobs-9").toFile()
        val store = JobStore(dir)
        listOf("j_99", "j_100", "j_101").forEach { store.save(job(it)) }
        assertEquals(listOf("j_99", "j_100", "j_101"), store.list().map { it.id })
    }

    @Test
    fun nonNumericIdsSortLastByFileName() {
        val dir = Files.createTempDirectory("nf-jobs-10").toFile()
        val store = JobStore(dir)
        store.save(job("j_02"))
        store.save(job("j_extra"))
        store.save(job("j_01"))
        assertEquals(listOf("j_01", "j_02", "j_extra"), store.list().map { it.id })
    }

    @Test
    fun missingIdUpdateAndDeleteAreNoOps() {
        val dir = Files.createTempDirectory("nf-jobs-11").toFile()
        val store = JobStore(dir)
        store.save(job("j_01"))
        assertNull(store.update("j_missing", "running", 10))
        assertTrue(!store.delete("j_missing"))
        assertEquals(1, store.list().size)
    }

    @Test
    fun pruneKeepsNewestExportsAndDeletesOlder() {
        val dir = Files.createTempDirectory("nf-jobs-prune").toFile()
        val store = JobStore(dir)
        (1..5).forEach { store.save(exportJob("j_export_d_01_17000000000%02d".format(it))) }
        java.io.File(dir, "jobs/readme.txt").writeText("keep me")
        assertEquals(3, store.prune(keep = 2))
        assertEquals(
            listOf("j_export_d_01_1700000000004", "j_export_d_01_1700000000005"),
            store.list().map { it.id }
        )
        assertTrue("非 .json 文件不该被删", java.io.File(dir, "jobs/readme.txt").isFile)
    }

    @Test
    fun pruneNeverDeletesSeriesJobs() {
        val dir = Files.createTempDirectory("nf-jobs-prune-series").toFile()
        val store = JobStore(dir)
        (1..5).forEach { store.save(job("j_%02d".format(it))) }
        java.io.File(dir, "jobs/bad.json").writeText("{oops")
        assertEquals(0, store.prune(keep = 1))
        assertEquals(5, store.list().size)
        assertTrue("读不出 kind 的文件不该被删", java.io.File(dir, "jobs/bad.json").isFile)
    }

    @Test
    fun pruneOnlyTouchesExportJobsInMixedSet() {
        val dir = Files.createTempDirectory("nf-jobs-prune-mixed").toFile()
        val store = JobStore(dir)
        (1..3).forEach { store.save(job("j_%02d".format(it))) }
        store.save(exportJob("j_export_a_1700000000001"))
        store.save(exportJob("j_export_b_1700000000002"))
        store.save(exportJob("j_export_c_1700000000003"))
        assertEquals(1, store.prune(keep = 2))
        assertEquals(
            listOf(
                "j_01", "j_02", "j_03",
                "j_export_b_1700000000002", "j_export_c_1700000000003"
            ),
            store.list().map { it.id }
        )
    }

    @Test
    fun pruneRejectsNonPositiveKeep() {
        val dir = Files.createTempDirectory("nf-jobs-prune0").toFile()
        val store = JobStore(dir)
        (1..3).forEach { store.save(exportJob("j_export_d_01_17000000000%02d".format(it))) }
        assertEquals(0, store.prune(keep = 0))
        assertEquals(3, store.list().size)
        assertEquals(0, store.prune(keep = -1))
        assertEquals(3, store.list().size)
    }

    @Test
    fun brokenFileIsSkipped() {
        val dir = Files.createTempDirectory("nf-jobs-2").toFile()
        JobStore(dir).save(job("j_01"))
        java.io.File(dir, "jobs/bad.json").writeText("{oops")
        assertEquals(1, JobStore(dir).list().size)
    }
}
