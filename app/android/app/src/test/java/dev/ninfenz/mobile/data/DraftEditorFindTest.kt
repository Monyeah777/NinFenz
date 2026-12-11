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
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

private class FindFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    override suspend fun call(op: String, payload: JsonObject): CoreResponse =
        CoreResponse.failure("NF-E-003", "unused $op", "fix")
}

class DraftEditorFindTest {
    private fun seed(store: DraftStore) {
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_find"); put("title", "查找草稿")
                put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject {
                        put("id", "b_01"); put("type", "heading"); put("text", "旧标题"); put("level", 1)
                    },
                    buildJsonObject {
                        put("id", "b_02"); put("type", "paragraph"); put("text", "旧标题正文")
                    }
                )))
                put("digest", "0".repeat(64))
            }
        )
    }

    private fun sessionOf(): DraftEditorSession {
        val dir = Files.createTempDirectory("nf-find").toFile()
        val store = DraftStore(dir, FindFakeBridge())
        seed(store)
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_find"))
        return session
    }

    @Test
    fun replaceAllUpdatesBlocksAndUndoRestores() = runBlocking {
        val session = sessionOf()
        assertEquals(2, session.findMatches("旧标题", regex = false).size)
        assertEquals(2, session.replaceAll("旧标题", "新标题", regex = false))
        val state = session.state.value!!
        assertEquals("新标题", state.blocks[0]["text"]!!.jsonPrimitive.content)
        assertEquals("新标题正文", state.blocks[1]["text"]!!.jsonPrimitive.content)
        assertTrue(state.canUndo)
        assertTrue(session.undo())
        // 批量替换是**一个**撤销单元：一次 undo 把所有命中块一起还原。
        assertEquals("旧标题", session.state.value!!.blocks[0]["text"]!!.jsonPrimitive.content)
        assertEquals("旧标题正文", session.state.value!!.blocks[1]["text"]!!.jsonPrimitive.content)
    }

    @Test
    fun setAllHeadingLevelsOnlyTouchesHeadings() {
        val session = sessionOf()
        assertEquals(1, session.setAllHeadingLevels(3))
        val blocks = session.state.value!!.blocks
        assertEquals(3, blocks[0]["level"]!!.jsonPrimitive.content.toInt())
        assertEquals(
            "paragraph",
            (blocks[1]["type"] as JsonPrimitive).content
        )
        // 再设同层级不产生改动
        assertEquals(0, session.setAllHeadingLevels(3))
    }

    @Test
    fun noMatchLeavesStateClean() {
        val session = sessionOf()
        assertEquals(0, session.replaceAll("不存在", "x", regex = false))
        assertEquals(EditorSaveState.Clean, session.state.value!!.save)
    }
}
