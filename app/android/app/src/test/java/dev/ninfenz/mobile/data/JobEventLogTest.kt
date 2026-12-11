package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** B9 V2：任务事件溯源（追加事件、回放取最后状态、产物按序去重、坏行跳过、上限）。 */
class JobEventLogTest {

    private fun dir(): File = Files.createTempDirectory("nf-job-events").toFile()

    @Test
    fun appendsReadsAndReplaysFinalState() {
        var now = 1_000L
        val log = JobEventLog(dir()) { now }
        log.append("j_01", JobEventLog.RUNNING, "running", 0)
        now = 2_000L
        log.append("j_01", JobEventLog.FAILED, "failed", 40, "第三份失败")

        val events = log.read("j_01")
        assertEquals(listOf("running", "failed"), events.map { it.type })
        val replay = log.replay("j_01")
        assertEquals("failed", replay?.state)
        assertEquals(40, replay?.progress)
        assertEquals("第三份失败", replay?.detail)
        assertEquals(2_000L, replay?.at)

        // 另一 job 隔离
        assertTrue(log.read("j_02").isEmpty())
        assertNull(log.replay("j_02"))
    }

    @Test
    fun artifactsAreOrderedAndDeduped() {
        val log = JobEventLog(dir())
        log.append("j_02", JobEventLog.RUNNING, "running", 0)
        log.append("j_02", JobEventLog.ARTIFACT, "done", 100, "/out/a.md")
        log.append("j_02", JobEventLog.ARTIFACT, "done", 100, "/out/b.md")
        log.append("j_02", JobEventLog.ARTIFACT, "done", 100, "/out/a.md")
        assertEquals(listOf("/out/a.md", "/out/b.md"), log.artifacts("j_02"))
        // 回放忽略产物事件，取最后状态事件
        assertEquals("running", log.replay("j_02")?.state)
    }

    @Test
    fun corruptLinesAreSkippedAndCapIsEnforced() {
        val root = dir()
        val log = JobEventLog(root)
        repeat(JobEventLog.MAX_EVENTS + 5) { log.append("j_03", JobEventLog.RUNNING, "running", 0) }
        assertEquals("事件数要有上限", JobEventLog.MAX_EVENTS, log.read("j_03").size)

        val file = File(File(root, "job-events"), "j_03.jsonl")
        file.appendText("{ 坏行\n")
        assertEquals("坏行不废时间轴", JobEventLog.MAX_EVENTS, log.read("j_03").size)
    }
}
