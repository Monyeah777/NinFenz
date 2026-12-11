package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class InputFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var lastDraft: JsonObject? = null
    var exports = 0

    override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
        "quick-assemble" -> {
            lastDraft = payload["draft"] as JsonObject
            CoreResponse.ok(buildJsonObject { put("markdown", "# 变体") })
        }
        "assemble" -> CoreResponse.ok(buildJsonObject { put("markdown", "# 配方装配") })
        "export" -> {
            exports++
            val dir = java.io.File(payload["out_dir"]!!.jsonPrimitive.content)
            dir.mkdirs()
            java.io.File(dir, "result.md").writeText("# 变体\n")
            CoreResponse.ok(buildJsonObject {
                put("schema", "nf-export-manifest/1")
                put("files", JsonArray(listOf(buildJsonObject {
                    put("name", "result.md"); put("sha256", "0".repeat(64)); put("bytes", 6)
                })))
            })
        }
        else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
    }
}

class SeriesInputExportTest {
    @Test
    fun exportWithInputAppendsHeadingAndBody() = runBlocking {
        val dir = Files.createTempDirectory("nf-input-export").toFile()
        val bridge = InputFakeBridge()
        val store = DraftStore(dir, bridge)
        store.save(buildJsonObject {
            put("schema", "nf-draft/1"); put("id", "d_in"); put("title", "底稿"); put("lang", "zh")
            put("blocks", JsonArray(listOf(buildJsonObject {
                put("id", "b_01"); put("type", "paragraph"); put("text", "原文")
            })))
            put("digest", "0".repeat(64))
        })
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_in"))
        val out = java.io.File(dir, "out")
        assertNull(session.exportWithInput("第一讲", mapOf("SLT-01" to "开场内容"), out))
        val blocks = bridge.lastDraft!!["blocks"]!!.jsonArray
        assertEquals(3, blocks.size)
        assertEquals("第一讲", (blocks[1] as JsonObject)["text"]!!.jsonPrimitive.content)
        assertEquals("开场内容", (blocks[2] as JsonObject)["text"]!!.jsonPrimitive.content)
        assertEquals(1, bridge.exports)
        // 原草稿不被改动
        assertEquals(1, store.load("d_in")!!["blocks"]!!.jsonArray.size)
    }

    @Test
    fun exportSeriesInputWithUsesCompiledPlanAndSpec() = runBlocking {
        val dir = Files.createTempDirectory("nf-input-recipe").toFile()
        val bridge = InputFakeBridge()
        val store = DraftStore(dir, bridge)
        store.save(buildJsonObject {
            put("schema", "nf-draft/1"); put("id", "d_rcp"); put("title", "底稿"); put("lang", "zh")
            put("blocks", JsonArray(listOf(buildJsonObject {
                put("id", "b_01"); put("type", "paragraph"); put("text", "原文")
            })))
            put("digest", "0".repeat(64))
        })
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_rcp"))
        val outcome = session.exportSeriesInputWith(
            "配方篇", mapOf("SLT-01" to "内容"), java.io.File(dir, "out3"),
            buildJsonObject { put("schema", "nf-assembly-plan/1") },
            buildJsonObject { put("schema", "nf-md-spec/1") }
        )
        assertNull(outcome.error)
        assertEquals(1, outcome.files.size)
        assertEquals("result.md", outcome.files.single().name)
    }

    @Test
    fun exportSeriesInputReturnsWrittenArtifacts() = runBlocking {
        val dir = Files.createTempDirectory("nf-input-artifacts").toFile()
        val bridge = InputFakeBridge()
        val store = DraftStore(dir, bridge)
        store.save(buildJsonObject {
            put("schema", "nf-draft/1"); put("id", "d_art"); put("title", "底稿"); put("lang", "zh")
            put("blocks", JsonArray(listOf(buildJsonObject {
                put("id", "b_01"); put("type", "paragraph"); put("text", "原文")
            })))
            put("digest", "0".repeat(64))
        })
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_art"))
        val outcome = session.exportSeriesInput("第二讲", mapOf("SLT-01" to "内容"), java.io.File(dir, "out2"))
        assertNull(outcome.error)
        assertEquals(1, outcome.files.size)
        assertTrue("产物路径必须真实存在", outcome.files.single().isFile)
        assertEquals("result.md", outcome.files.single().name)
    }
}
