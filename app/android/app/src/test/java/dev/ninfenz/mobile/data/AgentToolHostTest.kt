package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 生产工具宿主：本地草稿读写、core op 映射、导出目录由宿主钉死、未接工具明示。 */
class AgentToolHostTest {

    private class FakeBridge(
        private val respond: (String, JsonObject) -> CoreResponse
    ) : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        val calls = mutableListOf<String>()
        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            calls += op
            return respond(op, payload)
        }
    }

    private fun draft(id: String, title: String = "t"): JsonObject = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", id)
        put("title", title)
        put("blocks", kotlinx.serialization.json.buildJsonArray { })
        put("digest", "0".repeat(64))
    }

    private fun spec(id: String): AgentToolSpec = AgentToolRegistry.find(id)!!

    @Test
    fun readDraftReadsLocalStore() = runBlocking {
        val root = Files.createTempDirectory("nf-host").toFile()
        val bridge = FakeBridge { _, _ -> CoreResponse.ok(null) }
        val store = DraftStore(root, bridge)
        store.save(draft("d1", "标题"))
        val host = AgentToolHostImpl(store, bridge, Files.createTempDirectory("nf-out").toFile())
        val out = host.execute(spec("read_draft"), buildJsonObject { put("draft_id", "d1") })
        assertTrue(out.ok)
        assertEquals("标题", out.result!!["title"]!!.jsonPrimitive.content)
        assertTrue(bridge.calls.isEmpty())
    }

    @Test
    fun editBlockGoesThroughCoreAndSaves() = runBlocking {
        val root = Files.createTempDirectory("nf-host-edit").toFile()
        val updated = draft("d1", "改后")
        val bridge = FakeBridge { op, payload ->
            if (op == "draft-block-op") {
                assertEquals("d1", payload["draft"]!!.jsonObjectId())
                CoreResponse.ok(updated)
            } else {
                CoreResponse.failure("NF-E-003", "unexpected $op", "x", 2)
            }
        }
        val store = DraftStore(root, bridge)
        store.save(draft("d1"))
        val host = AgentToolHostImpl(store, bridge, Files.createTempDirectory("nf-out").toFile())
        val out = host.execute(
            spec("edit_block"),
            buildJsonObject { put("draft_id", "d1"); put("op", "update"); put("block_id", "b1") }
        )
        assertTrue(out.ok)
        assertEquals("改后", store.load("d1")!!["title"]!!.jsonPrimitive.content)
        assertTrue(out.artifacts.contains("draft:d1"))
    }

    @Test
    fun exportUsesHostDirectoryAndIgnoresPlanPath() = runBlocking {
        val root = Files.createTempDirectory("nf-host-export").toFile()
        val outDir = Files.createTempDirectory("nf-host-outdir").toFile()
        var seen: String? = null
        val bridge = FakeBridge { op, payload ->
            if (op == "export-preset") {
                seen = payload["out_dir"]!!.jsonPrimitive.content
                CoreResponse.ok(buildJsonObject {
                    put("files", kotlinx.serialization.json.buildJsonArray {
                        add(kotlinx.serialization.json.JsonPrimitive("file.md"))
                    })
                })
            } else {
                CoreResponse.failure("NF-E-003", "unexpected $op", "x", 2)
            }
        }
        val store = DraftStore(root, bridge)
        store.save(draft("d1"))
        val host = AgentToolHostImpl(store, bridge, outDir)
        val out = host.execute(
            spec("export"),
            buildJsonObject {
                put("draft_id", "d1")
                put("preset", "longform")
                put("out_dir", "C:/evil")
            }
        )
        assertTrue(out.ok)
        assertEquals(outDir.absolutePath, seen)
        assertEquals(listOf("file:file.md"), out.artifacts)
    }

    @Test
    fun unsupportedToolIsExplicit() = runBlocking {
        val root = Files.createTempDirectory("nf-host-unsupported").toFile()
        val bridge = FakeBridge { _, _ -> CoreResponse.ok(null) }
        val host = AgentToolHostImpl(DraftStore(root, bridge), bridge, root)
        val unknown = AgentToolSpec("unknown_tool", "read", "R0", setOf("draft"))
        val out = host.execute(unknown, buildJsonObject { put("q", "x") })
        assertFalse(out.ok)
        assertEquals("NF-AG-011", out.errorCode)
    }
}

private fun kotlinx.serialization.json.JsonElement.jsonObjectId(): String? =
    (this as? JsonObject)?.get("id")?.jsonPrimitive?.content
