package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class QuickFakeBridge(
    var failAssemble: Boolean = false,
    private val failOutline: Boolean = false,
    private val failCreate: Boolean = false
) : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val calls = mutableListOf<String>()
    val payloads = mutableListOf<Pair<String, JsonObject>>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        calls += op
        payloads += op to payload
        return when (op) {
            "draft-create" -> if (failCreate) {
                CoreResponse.failure("NF-E-003", "创建失败", "fix")
            } else {
                CoreResponse.ok(draft(withOutline = false, projectId = payload["project_id"]?.jsonPrimitive?.contentOrNull))
            }
            "outline-suggest" -> if (failOutline) {
                CoreResponse.failure("NF-E-002", "建议失败", "fix")
            } else {
                CoreResponse.ok(
                    buildJsonObject {
                        put("schema", "nf-outline-suggest/1")
                        put("outline", buildJsonArrayOf("开篇", "方法"))
                    }
                )
            }
            "outline-apply" -> CoreResponse.ok(
                payload["draft"]!!.jsonObject.withOutline(payload["outline"]!!)
            )
            "canonical" -> CoreResponse.ok(buildJsonObject { put("digest", "c".repeat(64)) })
            "quick-assemble" -> if (failAssemble) {
                CoreResponse.failure("NF-ASM-002", "装配失败", "fix")
            } else {
                CoreResponse.ok(buildJsonObject { put("markdown", "# 首稿") })
            }
            else -> CoreResponse.failure("NF-E-003", "unknown op $op", "fix")
        }
    }

    private fun buildJsonArrayOf(vararg titles: String) =
        JsonArray(titles.map { title ->
            buildJsonObject {
                put("id", "o_01")
                put("title", title)
                put("level", 1)
                put("block_ids", JsonArray(listOf(JsonPrimitive("b_01"))))
            }
        })

    private fun draft(withOutline: Boolean, projectId: String? = null) = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d_quick")
        if (projectId != null) put("project_id", projectId)
        put("title", "快速草稿")
        put("lang", "zh")
        put("blocks", JsonArray(listOf(
            buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "素材第一段") }
        )))
        if (withOutline) put("outline", buildJsonArrayOf("开篇", "方法"))
        put("digest", "0".repeat(64))
    }
}

private fun JsonObject.withOutline(outline: kotlinx.serialization.json.JsonElement): JsonObject =
    JsonObject(
        toMutableMap().apply {
            this["outline"] = outline
            this["digest"] = JsonPrimitive("2".repeat(64))
        }
    )

class QuickSessionTest {
    private fun store(bridge: CoreBridge): DraftStore =
        DraftStore(Files.createTempDirectory("nf-quick").toFile(), bridge)

    @Test
    fun runAppliesOutlineAndReturnsDraft() = runBlocking {
        val bridge = QuickFakeBridge()
        val store = store(bridge)
        val session = QuickSession(store)
        val state = session.run("快速草稿", "素材第一段")
        assertTrue(state is QuickState.Done)
        state as QuickState.Done
        assertEquals(2, state.outlineCount)
        assertEquals("# 首稿", state.markdown)
        assertFalse(state.previewFailed)
        assertEquals("2".repeat(64), state.draft["digest"]!!.jsonPrimitive.content)
        val saved = store.load("d_quick")!!
        assertTrue(saved.containsKey("outline"))
        assertEquals(
            listOf("draft-create", "outline-suggest", "outline-apply", "quick-assemble"),
            bridge.calls
        )
    }

    @Test
    fun briefTitleIsUsedWhenTitleBlank() = runBlocking {
        val bridge = QuickFakeBridge()
        QuickSession(store(bridge)).run("", "标题：《灯灭之后》，写一篇 800 字小说给初中生")
        val create = bridge.payloads.first { it.first == "draft-create" }.second
        assertEquals("灯灭之后", create["title"]!!.jsonPrimitive.content)
    }

    @Test
    fun assembleFailureKeepsDraft() = runBlocking {
        val session = QuickSession(store(QuickFakeBridge(failAssemble = true)))
        val state = session.run("快速草稿", "素材第一段")
        state as QuickState.Done
        assertTrue(state.previewFailed)
        assertEquals("", state.markdown)
        assertEquals(2, state.outlineCount)
    }

    @Test
    fun outlineFailureStillProducesDraft() = runBlocking {
        val bridge = QuickFakeBridge(failOutline = true)
        val session = QuickSession(store(bridge))
        val state = session.run("快速草稿", "素材第一段")
        state as QuickState.Done
        assertEquals(0, state.outlineCount)
        assertFalse(bridge.calls.contains("outline-apply"))
    }


    @Test
    fun runBindsQuickDraftToRealProject() = runBlocking {
        val root = Files.createTempDirectory("nf-quick-envelope-session").toFile()
        val pack = File(root, "library/packs/creator-pack/1.0.0").also { dir ->
            dir.mkdirs()
            dir.resolve("nf-pack.json").writeText("{\"id\":\"creator-pack\",\"version\":\"1.0.0\"}")
            dir.resolve("protocol").mkdirs()
            dir.resolve("protocol/nf-protocol-pack.json").writeText("{\"id\":\"p\",\"version\":\"1.0.0\"}")
            dir.resolve("pipeline").mkdirs()
            dir.resolve("pipeline/main.nfg.json").writeText("{\"id\":\"g\",\"version\":\"1.0.0\"}")
            dir.resolve("spec").mkdirs()
            dir.resolve("spec/main.nfspec.json").writeText("{\"id\":\"s\",\"version\":\"1.0.0\"}")
        }
        val hex = "0123456789abcdef".repeat(4)
        val projectBridge = dev.ninfenz.mobile.FakeCoreBridge()
            .enqueue(CoreResponse.ok(buildJsonObject { put("digest", hex) }))
            .enqueue(CoreResponse.ok(buildJsonObject { put("digest", hex) }))
            .enqueue(CoreResponse.ok(buildJsonObject { put("digest", hex) }))
            .enqueue(CoreResponse.ok(buildJsonObject { put("verdict", "pass") }))
        val entry = PackEntry("creator-pack", "1.0.0", "示例", "d", 3, hex, pack)
        val envelope = QuickProjectEnvelope(root, packs = { listOf(entry) }) { dir -> ProjectCreator(dir, projectBridge) }
        val bridge = QuickFakeBridge()
        val session = QuickSession(DraftStore(root, bridge), envelope = envelope)

        val state = session.run("快速草稿", "素材第一段")
        state as QuickState.Done
        val projectId = state.projectId
        assertTrue(projectId != null && projectId.isNotBlank())
        assertEquals(projectId, state.draft["project_id"]!!.jsonPrimitive.content)
        assertEquals("d_quick", DraftIndex(root).load()[projectId]?.draftId)
    }


    @Test
    fun blankTitleIsDerivedFromContent() = runBlocking {
        val bridge = QuickFakeBridge()
        val session = QuickSession(store(bridge))
        val state = session.run("", "# 雨夜边境\n\n正文第一段")
        assertTrue(state is QuickState.Done)
        val create = bridge.payloads.first { it.first == "draft-create" }.second
        assertEquals("雨夜边境", create["title"]?.jsonPrimitive?.contentOrNull)
    }

    @Test
    fun failureKeepsInputForRetry() = runBlocking {
        val session = QuickSession(store(QuickFakeBridge(failCreate = true)))
        val state = session.run("", "要重试的素材")
        assertTrue(state is QuickState.Failed)
        state as QuickState.Failed
        assertEquals("要重试的素材", state.input)
        assertNull(state.draftId)
    }

    @Test
    fun styleTemplateIsAppliedAtDrafting() = runBlocking {
        val bridge = QuickFakeBridge()
        val store = store(bridge)
        val session = QuickSession(store)
        val style = StyleProfile(id = "s_quick", name = "去口头词", banned = listOf("素材"))
        val state = session.run("风格稿", "素材第一段", style)
        assertTrue(state is QuickState.Done)
        val saved = store.load("d_quick")!!
        val text = saved["blocks"]!!.jsonArray.first().jsonObject["text"]!!.jsonPrimitive.content
        assertFalse("禁词应被起稿阶段套用：$text", text.contains("素材"))
        assertTrue(text.contains("第一段"))
    }

    @Test
    fun rebuildFromSourceReusesUnchangedSection() = runBlocking {
        val bridge = QuickFakeBridge()
        val store = store(bridge)
        val session = QuickSession(store)
        val first = session.run("增量稿", "素材第一段") as QuickState.Done
        val draftId = first.draft["id"]!!.jsonPrimitive.content
        val rebuilt = session.rebuildFromSource(draftId, "素材第一段") as QuickState.Done
        assertEquals(1, rebuilt.incremental!!.reused)
        assertEquals(0, rebuilt.incremental!!.regenerated)
        assertEquals(draftId, rebuilt.draft["id"]!!.jsonPrimitive.content)
        assertTrue("装配应成功", !rebuilt.previewFailed)
    }

    @Test
    fun retryAssembleResumesWithoutNewCapture() = runBlocking {
        val bridge = QuickFakeBridge(failAssemble = true)
        val session = QuickSession(store(bridge))
        val first = session.run("续跑稿", "一段素材")
        first as QuickState.Done
        assertTrue("装配失败应标记 previewFailed", first.previewFailed)
        val createsBefore = bridge.payloads.count { it.first == "draft-create" }

        bridge.failAssemble = false
        val resumed = session.retryAssemble()
        resumed as QuickState.Done
        assertFalse(resumed.previewFailed)
        assertTrue("续跑应复用草稿", resumed.reused)
        assertEquals(first.draft["id"], resumed.draft["id"])
        assertEquals("续跑不得重新捕获建稿", createsBefore, bridge.payloads.count { it.first == "draft-create" })
    }

    @Test
    fun runChaptersContinuesPastFailures() = runBlocking {
        val bridge = QuickFakeBridge(failCreate = true)
        val session = QuickSession(store(bridge))
        val result = session.runChapters(
            "分章",
            listOf(
                MultiSourceDraft.Source("甲", "甲章正文"),
                MultiSourceDraft.Source("乙", "乙章正文"),
            )
        )
        assertEquals(0, result.draftIds.size)
        assertEquals(2, result.failed)
        assertTrue(result.firstError!!.contains("甲"))
    }

    @Test
    fun runArchivesSourceTextForProvenance() = runBlocking {
        val bridge = QuickFakeBridge()
        val store = store(bridge)
        val session = QuickSession(store)
        assertTrue(session.run("溯源稿", "素材原文第一段") is QuickState.Done)
        val sources = SourceTextStore(store.root).all()
        assertEquals(1, sources.size)
        assertEquals("素材原文第一段", sources.first().text)
        assertEquals("溯源稿", sources.first().name)
    }

    @Test
    fun runMultiMergesSourcesIntoOneCapture() = runBlocking {
        val bridge = QuickFakeBridge()
        val session = QuickSession(store(bridge))
        val state = session.runMulti(
            "",
            listOf(
                MultiSourceDraft.Source("甲", "第一份素材"),
                MultiSourceDraft.Source("乙", "第二份素材"),
            )
        )
        assertTrue(state is QuickState.Done)
        val create = bridge.payloads.first { it.first == "draft-create" }.second
        val payload = create.toString()
        assertTrue("合并稿应带来源标题：$payload", payload.contains("## 甲"))
        assertTrue(payload.contains("第一份素材"))
        assertTrue(payload.contains("## 乙"))
        assertTrue(payload.contains("第二份素材"))
    }

    @Test
    fun runMultiWithoutContentFailsClosed() = runBlocking {
        val bridge = QuickFakeBridge()
        val session = QuickSession(store(bridge))
        val state = session.runMulti("", listOf(MultiSourceDraft.Source("空", "  ")))
        assertTrue(state is QuickState.Failed)
        assertTrue(bridge.payloads.none { it.first == "draft-create" })
    }


    @Test
    fun restoreReloadsLastDraftWithFreshPreview() = runBlocking {
        val store = store(QuickFakeBridge())
        QuickSession(store).run("快速草稿", "素材第一段")
        val restored = QuickSession(store).restore("d_quick")
        assertTrue(restored is QuickState.Done)
        restored as QuickState.Done
        assertTrue(restored.reused)
        assertEquals(2, restored.outlineCount)
        assertEquals("# 首稿", restored.markdown)
        assertFalse(restored.previewFailed)
    }

    @Test
    fun restoreMissingDraftKeepsIdle() = runBlocking {
        val session = QuickSession(store(QuickFakeBridge()))
        assertNull(session.restore("d_missing"))
        assertTrue(session.state.value is QuickState.Idle)
    }

    @Test
    fun createFailureIsReported() = runBlocking {
        val session = QuickSession(store(QuickFakeBridge(failCreate = true)))
        val state = session.run("快速草稿", "素材第一段")
        assertTrue(state is QuickState.Failed)
        assertNull(session.state.value.let { it as? QuickState.Done })
    }
}
