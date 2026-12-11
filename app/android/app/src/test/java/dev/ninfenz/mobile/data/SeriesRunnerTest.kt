package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SeriesRunnerTest {
    private fun jobStore(n: Int): Pair<JobStore, List<String>> {
        val dir = Files.createTempDirectory("nf-runner").toFile()
        val store = JobStore(dir)
        val ids = (1..n).map { i ->
            val id = "j_%02d".format(i)
            store.save(buildJsonObject {
                put("schema", "nf-job/1")
                put("id", id)
                put("kind", "series_item")
                put("state", "queued")
                put("progress", 0)
                put("attempts", 0)
                put("artifacts", JsonArray(emptyList()))
            })
            id
        }
        return store to ids
    }

    @Test
    fun tenJobsRunWithFailureIsolation() = runBlocking {
        val (store, ids) = jobStore(10)
        val runner = SeriesRunner(store)
        val summary = runner.run(ids) { id ->
            if (id == "j_03") error("第三份失败")
        }
        assertEquals(9, summary.done)
        assertEquals(1, summary.failed)
        assertEquals(0, summary.skipped)
        assertEquals("done", store.get("j_01")!!.state)
        assertEquals("failed", store.get("j_03")!!.state)
        assertEquals(100, store.get("j_10")!!.progress)
        // 失败不拖垮后续
        assertEquals("done", store.get("j_04")!!.state)
    }

    @Test
    fun runnerRecordsEventStreamForEachJob() = runBlocking {
        val (store, ids) = jobStore(3)
        val log = JobEventLog(Files.createTempDirectory("nf-runner-events").toFile())
        val runner = SeriesRunner(store, log)
        runner.run(ids) { id -> if (id == "j_02") error("坏") }

        assertTrue("runner 不负责产物事件", log.artifacts("j_01").isEmpty())
        assertEquals(listOf("running", "done"), log.read("j_01").map { it.type })
        assertEquals(listOf("running", "failed"), log.read("j_02").map { it.type })
        assertEquals("failed", log.replay("j_02")?.state)
        assertEquals("坏", log.replay("j_02")?.detail)
    }

    @Test
    fun budgetStopsAfterMaxJobsAndLeavesRestQueued() = runBlocking {
        val (store, ids) = jobStore(5)
        val summary = SeriesRunner(store).run(ids, maxJobs = 2) { }
        assertEquals(2, summary.done)
        assertTrue("预算到顶要标记", summary.budgetHit)
        assertEquals("queued", store.get("j_03")!!.state)
        assertEquals("queued", store.get("j_05")!!.state)

        // 续跑：跳过已完成 2 个，跑完剩余 3 个
        val resumed = SeriesRunner(store).run(ids) { }
        assertEquals(3, resumed.done)
        assertEquals(2, resumed.skipped)
        assertEquals("done", store.get("j_05")!!.state)
    }

    @Test
    fun rerunSkipsDoneAndRetriesFailed() = runBlocking {
        val (store, ids) = jobStore(3)
        val runner = SeriesRunner(store)
        runner.run(ids) { id -> if (id == "j_02") error("坏") }
        var executed = mutableListOf<String>()
        val summary = runner.run(ids) { id -> executed += id }
        assertEquals(1, summary.done) // j_02 retried and now done
        assertEquals(2, summary.skipped)
        assertEquals(listOf("j_02"), executed)
        assertEquals("done", store.get("j_02")!!.state)
    }

    @Test
    fun pauseStopsBeforeNextJobAndKeepsRestQueued() = runBlocking {
        val (store, ids) = jobStore(3)
        var cancelled = false
        val summary = SeriesRunner(store).run(ids, isCancelled = { cancelled }) { id ->
            if (id == "j_01") cancelled = true
        }
        assertEquals(true, summary.cancelled)
        assertEquals(1, summary.done)
        assertEquals(0, summary.failed)
        assertEquals("done", store.get("j_01")!!.state)
        assertEquals("queued", store.get("j_02")!!.state)
        assertEquals("queued", store.get("j_03")!!.state)
    }

    @Test
    fun progressCallbackReportsRunningCounts() = runBlocking {
        val (store, ids) = jobStore(3)
        val snaps = mutableListOf<Int>()
        SeriesRunner(store).run(
            ids,
            onProgress = { snap -> snaps += snap.done + snap.failed }
        ) { if (it == "j_02") error("坏") }
        assertEquals(listOf(1, 2, 3), snaps)
    }

    @Test
    fun missingJobIsIgnored() = runBlocking {
        val (store, ids) = jobStore(1)
        val summary = SeriesRunner(store).run(ids + "j_99") { }
        assertEquals(1, summary.done)
    }
}
