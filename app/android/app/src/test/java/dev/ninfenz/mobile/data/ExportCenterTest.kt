package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class ExportFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var calls = 0
    var lastPayload: JsonObject? = null
    var onCall: (() -> Unit)? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "export-preset") return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        calls++
        lastPayload = payload
        onCall?.invoke()
        val outDir = File(payload["out_dir"]!!.jsonPrimitive.content)
        outDir.mkdirs()
        File(outDir, "result.md").writeText("# 导出结果\n")
        return CoreResponse.ok(buildJsonObject {
            put("schema", "nf-export-preset/1")
            put("preset", payload["preset"]!!.jsonPrimitive.content)
            put("draft", "d_mine")
            put("files", JsonArray(listOf(
                buildJsonObject {
                    put("format", "md")
                    put("status", "ok")
                    put("files", JsonArray(listOf(kotlinx.serialization.json.JsonPrimitive("result.md"))))
                },
                buildJsonObject {
                    put("format", "docx")
                    put("status", "failed")
                    put("message", "字体缺失")
                }
            )))
            put("platform", JsonArray(listOf(
                kotlinx.serialization.json.JsonPrimitive("epub"),
                kotlinx.serialization.json.JsonPrimitive("html"),
                kotlinx.serialization.json.JsonPrimitive("pdf")
            )))
            put("manifest", File(outDir, "preset.manifest.json").absolutePath)
        })
    }
}

class ExportCenterTest {
    private fun fixture(): Triple<File, ExportFakeBridge, ExportCenter> {
        val dir = Files.createTempDirectory("nf-export-center").toFile()
        val draftDir = File(dir, "drafts/d_mine")
        draftDir.mkdirs()
        File(draftDir, "draft.json").writeText(
            """{"schema":"nf-draft/1","id":"d_mine","title":"导出草稿","lang":"zh","blocks":[{"id":"b_01","type":"paragraph","text":"正文"}],"digest":"0"}""",
            Charsets.UTF_8
        )
        val bridge = ExportFakeBridge()
        return Triple(dir, bridge, ExportCenter(dir, bridge, now = { 42L }))
    }

    @Test
    fun runExportsAndRecordsHistoryWithSource() = runBlocking {
        val (_, bridge, center) = fixture()
        val (run, failed) = center.run("d_mine", "longform")
        assertNull(failed)
        assertNotNull(run)
        run!!
        assertEquals("longform", run.preset)
        assertEquals(1, run.ok)
        assertEquals(1, run.failed)
        assertEquals(listOf("epub", "html", "pdf"), run.platform)
        assertTrue(run.manifest!!.endsWith("preset.manifest.json"))
        assertEquals(1, bridge.calls)

        val history = center.history()
        assertEquals(2, history.size)
        val ok = history.first { it.ok == true }
        assertEquals("md", ok.format)
        assertEquals("d_mine", ok.draftId)
        assertEquals("longform", ok.preset)
        assertTrue(ok.sha256.isNotBlank())
        val failedRow = history.first { it.ok == false }
        assertEquals("docx", failedRow.format)
        assertEquals("字体缺失", failedRow.message)
        assertEquals("d_mine", failedRow.draftId)
    }

    @Test
    fun jobIsRunningWhileCoreExportsThenDone() = runBlocking {
        val (dir, bridge, center) = fixture()
        var during = ""
        bridge.onCall = {
            during = JobStore(dir).list().first { it.kind == "export" }.state
        }
        center.run("d_mine", "longform")
        assertEquals("running", during)
        assertEquals("done", JobStore(dir).list().first { it.kind == "export" }.state)
    }

    @Test
    fun packageNameOverridesTitleAndWritesSidecar() = runBlocking {
        val (dir, bridge, center) = fixture()
        center.run(
            "d_mine",
            "longform",
            ExportPackage(name = "交付包", author = "作者", description = "描述")
        )
        val title = ((bridge.lastPayload!!["draft"] as JsonObject)["title"]!!)
            .jsonPrimitive.content
        assertEquals("交付包", title)
        val sidecar = java.io.File(dir, "exports").walk()
            .firstOrNull { it.isFile && it.name == "package.json" }
        assertNotNull(sidecar)
        val json = kotlinx.serialization.json.Json
            .parseToJsonElement(sidecar!!.readText()).jsonObject
        assertEquals("交付包", json["name"]!!.jsonPrimitive.content)
        assertEquals("作者", json["author"]!!.jsonPrimitive.content)
    }

    @Test
    fun runCreatesLinkedJobForTimeline() = runBlocking {
        val (_, _, center) = fixture()
        center.run("d_mine", "longform")

        val jobs = center.jobs().filter { it.kind == "export" }
        assertEquals(1, jobs.size)
        assertEquals("done", jobs[0].state)
        val history = center.history()
        assertEquals(2, history.size)
        assertTrue(history.all { it.jobId == jobs[0].id })

        val timeline = ExportTimeline.build(center.jobs(), history)
        assertEquals(1, timeline.size)
        assertEquals(ExportRecordSource.JOB, timeline[0].source)
        assertEquals(2, timeline[0].files.size)
    }

    @Test
    fun rerunUsesRecordedDraftAndPreset() = runBlocking {
        val (_, bridge, center) = fixture()
        center.run("d_mine", "report")
        val entry = center.history().first()
        val (run, failed) = center.rerun(entry)
        assertNull(failed)
        assertEquals("report", run!!.preset)
        assertEquals(2, bridge.calls)
    }

    @Test
    fun rerunWithoutSourceFailsClosed() = runBlocking {
        val (_, _, center) = fixture()
        val legacy = ExportHistoryStore.Entry(
            format = "md", name = "old.md", path = "/tmp/old.md", sha256 = "", at = 1L
        )
        val (run, failed) = center.rerun(legacy)
        assertNull(run)
        assertTrue(failed!!.contains("没有来源草稿"))
    }

    @Test
    fun unknownPresetAndMissingDraftFailClosed() = runBlocking {
        val (_, _, center) = fixture()
        val (noPreset, presetError) = center.run("d_mine", "bogus")
        assertNull(noPreset)
        assertTrue(presetError!!.contains("未知交付预设"))

        val (noDraft, draftError) = center.run("d_404", "longform")
        assertNull(noDraft)
        assertTrue(draftError!!.contains("草稿不存在"))
    }

    @Test
    fun draftsListsBlockDrafts() {
        val (_, _, center) = fixture()
        val drafts = center.drafts()
        assertEquals(listOf("d_mine"), drafts.map { it.id })
    }
}
