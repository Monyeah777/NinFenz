package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

private class SectionStyleBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    override suspend fun call(op: String, payload: JsonObject): CoreResponse =
        CoreResponse.failure("NF-E-003", "unused $op", "fix")
}

class StyleSectionApplyTest {

    @Test
    fun appliesOnlyToListedBlocksAndUndoRestores() = runBlocking {
        val dir = Files.createTempDirectory("nf-section-style").toFile()
        val store = DraftStore(dir, SectionStyleBridge())
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_sec"); put("title", "分节风格")
                put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "非常甲") },
                    buildJsonObject { put("id", "b_02"); put("type", "paragraph"); put("text", "非常乙") },
                )))
                put("digest", "0".repeat(64))
            }
        )
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined,
        )
        assertTrue(session.open("d_sec"))
        val profile = StyleProfile(id = "s1", name = "去非常", banned = listOf("非常"))
        val changed = session.applyStyleToBlocks(setOf("b_01"), profile)
        assertEquals(1, changed)
        val blocks = session.state.value!!.blocks
        assertEquals("甲", blocks[0]["text"]!!.jsonPrimitive.content)
        assertEquals("非常乙", blocks[1]["text"]!!.jsonPrimitive.content)

        assertTrue(session.undo())
        assertEquals("非常甲", session.state.value!!.blocks[0]["text"]!!.jsonPrimitive.content)
    }

    @Test
    fun emptyTargetsOrNullProfileIsNoOp() = runBlocking {
        val dir = Files.createTempDirectory("nf-section-style-2").toFile()
        val store = DraftStore(dir, SectionStyleBridge())
        store.save(buildJsonObject {
            put("schema", "nf-draft/1"); put("id", "d_sec2"); put("title", "空")
            put("lang", "zh")
            put("blocks", JsonArray(listOf(buildJsonObject {
                put("id", "b_01"); put("type", "paragraph"); put("text", "非常甲")
            })))
            put("digest", "0".repeat(64))
        })
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined,
        )
        assertTrue(session.open("d_sec2"))
        val profile = StyleProfile(id = "s1", name = "去非常", banned = listOf("非常"))
        assertEquals(0, session.applyStyleToBlocks(emptySet(), profile))
        assertEquals(0, session.applyStyleToBlocks(setOf("b_01"), null))
        assertEquals("非常甲", session.state.value!!.blocks[0]["text"]!!.jsonPrimitive.content)
    }
}
