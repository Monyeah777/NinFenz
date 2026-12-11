package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 内存版 core：实现 outline-suggest / outline-apply 的结构语义。 */
private class OutlineFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val calls = mutableListOf<String>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        calls += op
        return when (op) {
            "outline-suggest" -> CoreResponse.ok(suggestion())
            "outline-apply" -> CoreResponse.ok(apply(payload))
            "draft-block-op" -> CoreResponse.ok(payload["draft"]!!.jsonObject)
            else -> CoreResponse.failure("NF-E-003", "unknown op $op", "fix")
        }
    }

    private fun suggestion() = buildJsonObject {
        put("schema", "nf-outline-suggest/1")
        put("outline", buildJsonArray {
            add(
                buildJsonObject {
                    put("id", "o_01"); put("title", "建议章节"); put("level", 1)
                    put("block_ids", buildJsonArray { add(JsonPrimitive("b_01")); add(JsonPrimitive("b_02")) })
                }
            )
        })
    }

    private fun apply(payload: JsonObject): JsonObject {
        val draft = payload["draft"]!!.jsonObject
        val outline = payload["outline"]!!.jsonArray.map { it.jsonObject }
        val blocks = draft["blocks"]!!.jsonArray.map { it.jsonObject }
        val order = outline.flatMap { item ->
            item["block_ids"]!!.jsonArray.map { it.jsonPrimitive.content }
        }
        val byId = blocks.associateBy { it["id"]!!.jsonPrimitive.content }
        val reordered = order.mapNotNull { byId[it] } +
            blocks.filter { it["id"]!!.jsonPrimitive.content !in order }
        val normalized = outline.mapIndexed { index, item ->
            JsonObject(
                item.toMutableMap().apply { this["id"] = JsonPrimitive("o_%02d".format(index + 1)) }
            )
        }
        return JsonObject(
            draft.toMutableMap().apply {
                this["blocks"] = JsonArray(reordered)
                this["outline"] = JsonArray(normalized)
                this["digest"] = JsonPrimitive("1".repeat(64))
            }
        )
    }
}

class DraftEditorOutlineTest {
    private fun fixture(): Triple<DraftStore, EditorRecoveryStore, OutlineFakeBridge> {
        val dir = Files.createTempDirectory("nf-outline").toFile()
        val bridge = OutlineFakeBridge()
        val store = DraftStore(dir, bridge)
        seed(store)
        return Triple(store, EditorRecoveryStore(dir), bridge)
    }

    private fun block(id: String, type: String, text: String, level: Int? = null) = buildJsonObject {
        put("id", id)
        put("type", type)
        put("text", text)
        if (level != null) put("level", level)
    }

    private fun seed(store: DraftStore) {
        val draft = buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", "d_outline")
            put("title", "大纲草稿")
            put("lang", "zh")
            put("blocks", JsonArray(listOf(
                block("b_01", "heading", "开篇", 1),
                block("b_02", "paragraph", "第一段"),
                block("b_03", "heading", "方法", 1),
                block("b_04", "paragraph", "第二段")
            )))
            put("outline", buildJsonArray {
                add(buildJsonObject {
                    put("id", "o_01"); put("title", "开篇"); put("level", 1)
                    put("block_ids", buildJsonArray { add(JsonPrimitive("b_01")); add(JsonPrimitive("b_02")) })
                })
                add(buildJsonObject {
                    put("id", "o_02"); put("title", "方法"); put("level", 1)
                    put("block_ids", buildJsonArray { add(JsonPrimitive("b_03")); add(JsonPrimitive("b_04")) })
                })
            })
            put("digest", "0".repeat(64))
        }
        store.save(draft)
    }

    private fun sessionOf(store: DraftStore, recovery: EditorRecoveryStore, draftId: String = "d_outline"): DraftEditorSession {
        val session = DraftEditorSession(
            store,
            recovery,
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open(draftId))
        return session
    }

    @Test
    fun openParsesOutline() {
        val (store, recovery, _) = fixture()
        val state = sessionOf(store, recovery).state.value!!
        assertEquals(listOf("开篇", "方法"), state.outline.map { it.title })
        assertFalse(state.outlineDirty)
    }

    @Test
    fun moveOutlineIsLocalUntilSave() {
        val (store, recovery, bridge) = fixture()
        val session = sessionOf(store, recovery)
        session.moveOutline(0, 1)
        val state = session.state.value!!
        assertEquals(listOf("方法", "开篇"), state.outline.map { it.title })
        assertTrue(state.outlineDirty)
        assertFalse(bridge.calls.contains("outline-apply"))
    }

    @Test
    fun flushIsDeferredWhileOutlineDirty() = runBlocking {
        val (store, recovery, bridge) = fixture()
        val session = sessionOf(store, recovery)
        session.setText("b_02", "改过的第一段")
        session.moveOutline(0, 1)
        session.flush()
        assertFalse(bridge.calls.contains("draft-block-op"))
        assertEquals(EditorSaveState.Dirty, session.state.value!!.save)
    }

    @Test
    fun saveOutlineReordersBlocksAndPersists() = runBlocking {
        val (store, recovery, bridge) = fixture()
        val session = sessionOf(store, recovery)
        session.moveOutline(0, 1)
        assertNull(session.saveOutline())
        val saved = store.load("d_outline")!!
        val ids = saved["blocks"]!!.jsonArray.map { it.jsonObject["id"]!!.jsonPrimitive.content }
        assertEquals(listOf("b_03", "b_04", "b_01", "b_02"), ids)
        assertEquals("1".repeat(64), saved["digest"]!!.jsonPrimitive.content)
        assertTrue(bridge.calls.contains("outline-apply"))
        val state = session.state.value!!
        assertFalse(state.outlineDirty)
        assertEquals(EditorSaveState.Saved, state.save)
    }

    @Test
    fun deleteOutlineRemovesChapterBlocks() {
        val (store, recovery, _) = fixture()
        val session = sessionOf(store, recovery)
        assertTrue(session.deleteOutline(1))
        val state = session.state.value!!
        assertEquals(2, state.blocks.size)
        assertEquals(listOf("开篇"), state.outline.map { it.title })
        assertTrue(state.outlineDirty)
    }

    @Test
    fun deleteOutlineRefusesWhenItWouldEmptyDocument() {
        val dir = Files.createTempDirectory("nf-outline-single").toFile()
        val store = DraftStore(dir, OutlineFakeBridge())
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_one"); put("title", "单章"); put("lang", "zh")
                put("blocks", JsonArray(listOf(block("b_01", "paragraph", "唯一一段"))))
                put("outline", buildJsonArray {
                    add(buildJsonObject {
                        put("id", "o_01"); put("title", "唯一"); put("level", 1)
                        put("block_ids", buildJsonArray { add(JsonPrimitive("b_01")) })
                    })
                })
                put("digest", "0".repeat(64))
            }
        )
        val session = sessionOf(store, EditorRecoveryStore(dir), draftId = "d_one")
        assertFalse(session.deleteOutline(0))
        assertEquals(1, session.state.value!!.blocks.size)
    }

    @Test
    fun suggestOutlineReplacesItems() = runBlocking {
        val (store, recovery, bridge) = fixture()
        val session = sessionOf(store, recovery)
        assertNull(session.suggestOutline())
        assertTrue(bridge.calls.contains("outline-suggest"))
        val state = session.state.value!!
        assertEquals(1, state.outline.size)
        assertEquals("建议章节", state.outline[0].title)
        assertTrue(state.outlineDirty)
    }

    @Test
    fun setHeadingLevelIsUndoable() = runBlocking {
        val (store, recovery, _) = fixture()
        val session = sessionOf(store, recovery)
        assertEquals(1, session.headingLevel("b_01"))
        session.setHeadingLevel("b_01", 3)
        assertEquals(3, session.headingLevel("b_01"))
        assertTrue(session.state.value!!.canUndo)
        assertTrue(session.undo())
        assertEquals(1, session.headingLevel("b_01"))
    }
}
