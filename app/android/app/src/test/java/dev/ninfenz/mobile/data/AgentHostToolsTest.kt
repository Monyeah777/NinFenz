package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Daily 30 的本地/核心工具接入：素材、搜索、元信息、任务、删除/恢复、批量、大纲。 */
class AgentHostToolsTest {

    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        val calls = mutableListOf<Pair<String, JsonObject>>()
        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            calls += op to payload
            return when (op) {
                "canonical" -> CoreResponse.ok(buildJsonObject { put("digest", "a".repeat(64)) })
                "fulltext-search" -> CoreResponse.ok(buildJsonObject { put("schema", "nf-search/1") })
                "export-preset" -> CoreResponse.ok(buildJsonObject {
                    put("files", buildJsonArray { add(JsonPrimitive("out.md")) })
                })
                "draft-create" -> CoreResponse.ok(draft("d_created", payload["text"]?.jsonPrimitive?.content.orEmpty()))
                "outline-suggest" -> CoreResponse.ok(buildJsonObject {
                    put("schema", "nf-outline-suggest/1")
                    put("outline", buildJsonArray { add(buildJsonObject { put("title", "一") }) })
                })
                else -> CoreResponse.failure("NF-E-003", "unexpected $op", "x", 2)
            }
        }

        private fun draft(id: String, text: String): JsonObject = buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", id)
            put("title", "t")
            put("digest", "b".repeat(64))
            put("blocks", buildJsonArray {
                add(buildJsonObject { put("id", "b1"); put("type", "paragraph"); put("text", text) })
            })
        }
    }

    private fun setup(): Triple<File, FakeBridge, AgentToolHostImpl> {
        val root = Files.createTempDirectory("nf-host-tools").toFile()
        val bridge = FakeBridge()
        val host = AgentToolHostImpl(DraftStore(root, bridge), bridge, File(root, "exports"))
        return Triple(root, bridge, host)
    }

    private fun tool(id: String) = AgentToolRegistry.find(id)!!

    private fun seedDraft(store: DraftStore, id: String = "d1", title: String = "旧标题"): JsonObject =
        buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", id)
            put("title", title)
            put("digest", "b".repeat(64))
            put("blocks", buildJsonArray {
                add(buildJsonObject { put("id", "b1"); put("type", "paragraph"); put("text", "正文") })
            })
        }.also { store.save(it) }

    @Test
    fun importReadAndTagAsset() = runBlocking {
        val (_, _, host) = setup()
        val imported = host.execute(tool("import_asset"), buildJsonObject {
            put("name", "素材"); put("text", "第一段"); put("tags", buildJsonArray { add(JsonPrimitive("demo")) })
        })
        assertTrue(imported.ok)
        val id = imported.result!!["id"]!!.jsonPrimitive.content
        val read = host.execute(tool("read_asset"), buildJsonObject { put("asset_id", id) })
        assertEquals("第一段", read.result!!["text"]!!.jsonPrimitive.content)
        val tagged = host.execute(tool("tag_asset"), buildJsonObject {
            put("asset_id", id); put("tags", buildJsonArray { add(JsonPrimitive("x")) })
        })
        assertTrue(tagged.ok)
    }

    @Test
    fun searchSendsDraftDocuments() = runBlocking {
        val (root, bridge, host) = setup()
        seedDraft(DraftStore(root, bridge))
        val out = host.execute(tool("search"), buildJsonObject { put("query", "正文") })
        assertTrue(out.ok)
        val call = bridge.calls.first { it.first == "fulltext-search" }
        assertEquals(1, (call.second["documents"] as JsonArray).size)
    }

    @Test
    fun setMetaUpdatesTitleAndDigest() = runBlocking {
        val (root, bridge, host) = setup()
        val store = DraftStore(root, bridge)
        seedDraft(store)
        val out = host.execute(tool("set_meta"), buildJsonObject { put("draft_id", "d1"); put("title", "新标题") })
        assertTrue(out.ok)
        val saved = store.load("d1")!!
        assertEquals("新标题", saved["title"]!!.jsonPrimitive.content)
        assertEquals("a".repeat(64), saved["digest"]!!.jsonPrimitive.content)
    }

    @Test
    fun deleteDraftRemovesDirectory() = runBlocking {
        val (root, bridge, host) = setup()
        val store = DraftStore(root, bridge)
        seedDraft(store)
        val out = host.execute(tool("delete_draft"), buildJsonObject { put("draft_id", "d1") })
        assertTrue(out.ok)
        assertNull(store.load("d1"))
        val again = host.execute(tool("delete_draft"), buildJsonObject { put("draft_id", "d1") })
        assertEquals("NF-E-004", again.errorCode)
    }

    @Test
    fun restoreVersionBringsBackSavedCopy() = runBlocking {
        val (root, bridge, host) = setup()
        val store = DraftStore(root, bridge)
        val versions = DraftVersionStore(root)
        seedDraft(store, title = "版本一")
        val version = versions.save(store.load("d1")!!)
        var changed = store.load("d1")!!
        changed = JsonObject(changed + ("title" to JsonPrimitive("版本二")))
        store.save(changed)
        val out = host.execute(tool("restore_version"), buildJsonObject {
            put("draft_id", "d1"); put("version_id", version.id)
        })
        assertTrue(out.ok)
        assertEquals("版本一", store.load("d1")!!["title"]!!.jsonPrimitive.content)
    }

    @Test
    fun exportAllCoversEveryDraft() = runBlocking {
        val (root, bridge, host) = setup()
        val store = DraftStore(root, bridge)
        seedDraft(store, "d1")
        seedDraft(store, "d2")
        val out = host.execute(tool("export_all"), buildJsonObject { put("preset", "longform") })
        assertTrue(out.ok)
        assertEquals(2, out.result!!["count"]!!.jsonPrimitive.content.toInt())
    }

    @Test
    fun runSeriesCreatesDraftsAndExports() = runBlocking {
        val (root, bridge, host) = setup()
        val out = host.execute(tool("run_series"), buildJsonObject {
            put("inputs", buildJsonArray { add(JsonPrimitive("第一份")); add(JsonPrimitive("第二份")) })
        })
        assertTrue(out.ok)
        assertEquals(2, out.result!!["count"]!!.jsonPrimitive.content.toInt())
        assertTrue(DraftStore(root, bridge).load("d_created") != null)
    }

    @Test
    fun pauseJobUpdatesState() = runBlocking {
        val (root, _, host) = setup()
        val dir = File(root, "jobs").apply { mkdirs() }
        File(dir, "j_1.json").writeText(
            buildJsonObject { put("id", "j_1"); put("state", "running"); put("progress", 10) }.toString(),
            Charsets.UTF_8
        )
        val out = host.execute(tool("pause_job"), buildJsonObject { put("job_id", "j_1") })
        assertTrue(out.ok)
        assertEquals("paused", JobStore(root).get("j_1")!!.state)
    }

    @Test
    fun suggestOutlineFromAssetUsesTempDraft() = runBlocking {
        val (root, bridge, host) = setup()
        val assets = AssetStore(root)
        val (asset, _) = assets.putText("素材", "第一段。第二段。")
        val out = host.execute(tool("suggest_outline"), buildJsonObject { put("asset_id", asset.id) })
        assertTrue(out.ok)
        assertTrue(bridge.calls.any { it.first == "draft-create" })
        assertTrue(bridge.calls.any { it.first == "outline-suggest" })
        assertEquals(1, (out.result!!["outline"] as JsonArray).size)
    }

    @Test
    fun aiToolsFailClosedWithoutModel() = runBlocking {
        val (_, _, host) = setup()
        for (id in listOf("suggest_text", "translate")) {
            val out = host.execute(tool(id), buildJsonObject { put("draft_id", "d1") })
            assertFalse(out.ok)
            assertEquals("NF-AG-012", out.errorCode)
        }
    }
}
