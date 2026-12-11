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
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

private class MultiSelectBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    override suspend fun call(op: String, payload: JsonObject): CoreResponse =
        CoreResponse.failure("NF-E-003", "unused $op", "fix")
}

/** A4 V1：块多选批量删除（一个撤销单元）。 */
class DraftEditorMultiSelectTest {

    private fun session(): DraftEditorSession {
        val dir = Files.createTempDirectory("nf-multi").toFile()
        val store = DraftStore(dir, MultiSelectBridge())
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_multi"); put("title", "多选")
                put("lang", "zh")
                put("blocks", JsonArray(listOf("一", "二", "三").mapIndexed { index, text ->
                    buildJsonObject {
                        put("id", "b_0" + (index + 1)); put("type", "paragraph"); put("text", text)
                    }
                }))
                put("digest", "0".repeat(64))
            }
        )
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined,
        )
        assertTrue(session.open("d_multi"))
        return session
    }

    @Test
    fun deletesSelectedBlocksInOneUndoUnit() = runBlocking {
        val session = session()
        assertEquals(2, session.deleteBlocks(setOf("b_01", "b_03")))
        assertEquals(listOf("二"), session.state.value!!.blocks.map { it["text"]!!.toString().trim('"') })
        assertTrue(session.undo())
        assertEquals(3, session.state.value!!.blocks.size)
    }

    @Test
    fun emptyOrUnknownSelectionIsNoOp() = runBlocking {
        val session = session()
        assertEquals(0, session.deleteBlocks(emptySet()))
        assertEquals(0, session.deleteBlocks(setOf("b_404")))
        assertEquals(3, session.state.value!!.blocks.size)
        assertEquals("不能删到空稿", 0, session.deleteBlocks(setOf("b_01", "b_02", "b_03")))
        assertEquals(3, session.state.value!!.blocks.size)
    }
}
