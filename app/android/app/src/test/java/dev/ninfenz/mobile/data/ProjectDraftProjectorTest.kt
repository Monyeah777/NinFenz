package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class ProjectorBridge(private val fail: Boolean = false) : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var seen: JsonObject? = null
    var seenCount = 0

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "draft-create") return CoreResponse.failure("NF-E-003", "unknown $op", "fix")
        if (fail) return CoreResponse.failure("NF-E-003", "创建失败", "fix")
        seen = payload
        seenCount += 1
        val blocks = payload["blocks"] ?: kotlinx.serialization.json.buildJsonArray {
            add(buildJsonObject { put("id", "b_001"); put("type", "paragraph"); put("text", "来自装配") })
        }
        return CoreResponse.ok(
            buildJsonObject {
                put("schema", "nf-draft/1")
                put("id", "d_proj")
                payload["project_id"]?.let { put("project_id", it) }
                put("title", payload["title"] ?: kotlinx.serialization.json.JsonPrimitive("t"))
                put("lang", "zh")
                put("blocks", blocks)
                put("digest", "a".repeat(64))
            }
        )
    }
}

class ProjectDraftProjectorTest {

    private val spec = kotlinx.serialization.json.Json.parseToJsonElement(
        """
        {"schema":"nf-md-spec/1","id":"spec-main","title":"规格","version":"1.0.0","heading_level":1,
         "sections":[
           {"id":"SEC-01","title":"开篇","order":1,"required":true,"slots":["SLT-01","SLT-02"]},
           {"id":"SEC-02","title":"方法","order":2,"required":true,"slots":["SLT-03"]}
         ],
         "slots":[]}
        """.trimIndent()
    ).jsonObject

    private fun store(bridge: CoreBridge) =
        DraftStore(Files.createTempDirectory("nf-projector").toFile(), bridge)

    @Test
    fun blocksMirrorSpecStructure() {
        val projector = ProjectDraftProjector(store(ProjectorBridge()))
        val blocks = projector.blocksFromSpec(spec)
        assertEquals(5, blocks.size)
        assertEquals("heading", blocks[0]["type"]?.jsonPrimitive?.contentOrNull)
        assertEquals("开篇", blocks[0]["text"]?.jsonPrimitive?.contentOrNull)
        assertEquals("SLT-01", blocks[1]["slot_ref"]?.jsonPrimitive?.contentOrNull)
        assertEquals("SLT-02", blocks[2]["slot_ref"]?.jsonPrimitive?.contentOrNull)
        assertEquals("方法", blocks[3]["text"]?.jsonPrimitive?.contentOrNull)
        assertEquals("SLT-03", blocks[4]["slot_ref"]?.jsonPrimitive?.contentOrNull)
        // 投影只带结构引用，不复制 section/slot 定义。
        assertTrue(blocks.none { it.containsKey("sections") || it.containsKey("slots") })
    }

    @Test
    fun createsDraftBoundToProject() = runBlocking {
        val bridge = ProjectorBridge()
        val store = store(bridge)
        val draft = ProjectDraftProjector(store).project("演示", "project-a", spec)
        assertNotNull(draft)
        assertEquals("project-a", draft!!["project_id"]?.jsonPrimitive?.contentOrNull)
        assertEquals("d_proj", draft["id"]?.jsonPrimitive?.contentOrNull)
        assertEquals("project-a", bridge.seen?.get("project_id")?.jsonPrimitive?.contentOrNull)
        assertEquals("演示", bridge.seen?.get("title")?.jsonPrimitive?.contentOrNull)
        assertNotNull(bridge.seen?.get("blocks"))
        // 落盘 + 索引同一条草稿。
        assertEquals("d_proj", store.load("d_proj")?.get("id")?.jsonPrimitive?.contentOrNull)
        assertEquals("d_proj", DraftIndex(store.root).load()["project-a"]?.draftId)
    }

    @Test
    fun assemblyMarkdownWinsWhenPresent() = runBlocking {
        val bridge = ProjectorBridge()
        val store = store(bridge)
        val draft = ProjectDraftProjector(store).project("演示", "project-b", spec, "# 装配结果\n\n正文")
        assertNotNull(draft)
        assertEquals("来自装配", (draft!!["blocks"] as JsonArray)[0].jsonObject["text"]?.jsonPrimitive?.contentOrNull)
        assertNull(bridge.seen?.get("blocks"))
    }


    @Test
    fun secondProjectionReusesExistingDraft() = runBlocking {
        val bridge = ProjectorBridge()
        val store = store(bridge)
        val projector = ProjectDraftProjector(store)
        val first = projector.project("演示", "project-e", spec)
        val second = projector.project("演示", "project-e", spec)
        assertNotNull(first)
        assertEquals(first!!["id"]?.jsonPrimitive?.contentOrNull, second!!["id"]?.jsonPrimitive?.contentOrNull)
        assertEquals(1, bridge.seenCount)
        assertEquals("d_proj", DraftIndex(store.root).load()["project-e"]?.draftId)
    }

    @Test
    fun assemblyOnlyProjectionNeedsNoSpec() = runBlocking {
        val bridge = ProjectorBridge()
        val store = store(bridge)
        val draft = ProjectDraftProjector(store).project(
            "装配项目", "project-f", kotlinx.serialization.json.JsonObject(emptyMap()), "# 装配结果\n\n正文"
        )
        assertNotNull(draft)
        assertEquals("project-f", draft!!["project_id"]?.jsonPrimitive?.contentOrNull)
        assertTrue(bridge.seen?.get("text")?.jsonPrimitive?.contentOrNull?.contains("装配结果") == true)
    }

    @Test
    fun emptySpecAndFailureReturnNull() = runBlocking {
        val empty = kotlinx.serialization.json.Json.parseToJsonElement(
            """{"schema":"nf-md-spec/1","id":"s","title":"空","version":"1.0.0","sections":[],"slots":[]}"""
        ).jsonObject
        val store = store(ProjectorBridge())
        assertNull(ProjectDraftProjector(store).project("空", "project-c", empty))

        val failing = store(ProjectorBridge(fail = true))
        assertNull(ProjectDraftProjector(failing).project("演示", "project-d", spec))
    }
}
