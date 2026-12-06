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
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class TravelBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    override suspend fun call(op: String, payload: JsonObject): CoreResponse =
        CoreResponse.failure("NF-E-003", "unused $op", "fix")
}

class DraftTimeTravelTest {

    private fun session(): Pair<DraftEditorSession, java.io.File> {
        val dir = Files.createTempDirectory("nf-travel").toFile()
        val store = DraftStore(dir, TravelBridge())
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_travel"); put("title", "时间旅行")
                put("lang", "zh")
                put("blocks", JsonArray(listOf(buildJsonObject {
                    put("id", "b_01"); put("type", "paragraph"); put("text", "原文")
                })))
                put("digest", "0".repeat(64))
            }
        )
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined,
            commandLog = DraftCommandLog(dir),
        )
        assertTrue(session.open("d_travel"))
        return session to dir
    }

    @Test
    fun travelsToCommandSnapshotAndUndoReturns() = runBlocking {
        val (session, _) = session()
        session.replaceAll("原文", "第一版", regex = false)
        session.replaceAll("第一版", "第二版", regex = false)
        val timeline = session.commandTimeline()
        assertTrue("命令日志至少两条（实际 ${timeline.size}）", timeline.size >= 2)

        // A4：先预览差异（不改状态）
        val preview = session.commandPreview(0)!!
        assertEquals(1, preview.changed)
        assertEquals(0, preview.added)
        assertEquals(0, preview.removed)
        assertNull(session.commandPreview(999))

        // 回到第一条命令的快照（= 第一次替换后的状态）
        assertNull(session.travelToCommand(0))
        assertEquals("第一版", session.state.value!!.blocks[0]["text"]!!.jsonPrimitive.content)
        assertTrue("时间旅行要进撤销栈", session.state.value!!.canUndo)

        // 一次 undo 回到旅行前
        assertTrue(session.undo())
        assertEquals("第二版", session.state.value!!.blocks[0]["text"]!!.jsonPrimitive.content)

        // 越界不伪造
        assertTrue(session.travelToCommand(999)!!.contains("不存在"))
    }

    @Test
    fun collaborationBaseReflectsCurrentBlocks() = runBlocking {
        val (session, _) = session()
        val before = session.collaborationBase().root
        session.replaceAll("原文", "改过", regex = false)
        val after = session.collaborationBase()
        assertTrue("块内容变 → 协作根变", before != after.root)
        assertEquals(1, after.heads.size)
        assertEquals(64, after.root.length)
        // 块集合与草稿一致
        assertEquals(
            session.state.value!!.blocks.map { it["id"]!!.jsonPrimitive.content }.toSet(),
            after.heads.keys
        )
    }
}
