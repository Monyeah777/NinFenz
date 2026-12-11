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
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A7 套用整篇走会话：有改动才进撤销栈，块类型过滤沿用 StyleApplier。 */
class DraftStyleApplyTest {

    private class NoopBridge : CoreBridge {
        override val backendName = "fake"
        override fun abiVersion() = "nf-app-core/1"
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.failure("NF-E-003", "unexpected $op", "test")
    }

    private fun session(): DraftEditorSession {
        val dir = Files.createTempDirectory("nf-style-apply").toFile()
        val draft = buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", "d_style")
            put("title", "风格草稿")
            put("lang", "zh")
            put("blocks", JsonArray(listOf(
                buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "bad 正文") },
                buildJsonObject { put("id", "b_02"); put("type", "code"); put("text", "bad code") }
            )))
            put("digest", "0".repeat(64))
        }
        val store = DraftStore(dir, NoopBridge())
        store.save(draft)
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_style"))
        return session
    }

    @Test
    fun applyChangesOnlyEditableBlocks() = runBlocking {
        val session = session()
        val result = session.applyStyleToDraft(StyleProfile("s1", "风格", banned = listOf("bad")))
        assertEquals(1, result.bannedRemoved)
        assertEquals(1, result.changedBlocks)
        val blocks = session.state.value!!.blocks
        assertEquals("正文", blocks.first { it.blockId() == "b_01" }["text"]!!.jsonPrimitive.content)
        assertEquals("bad code", blocks.first { it.blockId() == "b_02" }["text"]!!.jsonPrimitive.content)
    }
}
