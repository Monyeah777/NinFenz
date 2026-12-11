package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A4 性能证据（JVM，不是真机帧率）：5k 块下编辑+撤销的本地预算。 */
class DraftEditorSessionPerfTest {

    @Test
    fun fiveThousandBlocksEditAndUndoStayUnderBudget() = runBlocking {
        val root = Files.createTempDirectory("nf-a4-perf").toFile()
        val store = DraftStore(root)
        val blocks = (0 until 5_000).map { i ->
            buildJsonObject {
                put("id", "b_%05d".format(i))
                put("type", "paragraph")
                put("text", "第 $i 段正文，用来验证 5k 块编辑预算。")
            }
        }
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1")
                put("id", "d_perf")
                put("title", "5k 性能稿")
                put("blocks", JsonArray(blocks))
            }
        )
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(root),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined,
            now = { 0L }
        )
        assertTrue(session.open("d_perf"))
        assertEquals(5_000, session.state.value!!.blocks.size)

        val start = System.nanoTime()
        repeat(20) { i ->
            session.beginTextEdit("b_00000")
            session.setText("b_00000", "编辑 $i")
        }
        session.undo()
        val elapsedMs = (System.nanoTime() - start) / 1_000_000
        assertTrue("5k 块 20 次编辑+撤销耗时（CI 共享机 3s 预算） ${elapsedMs}ms", elapsedMs < 3_000)
        assertEquals(5_000, session.state.value!!.blocks.size)
    }
}
