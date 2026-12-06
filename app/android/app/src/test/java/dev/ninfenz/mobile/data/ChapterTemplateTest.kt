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

private class TemplateBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    override suspend fun call(op: String, payload: JsonObject): CoreResponse =
        CoreResponse.failure("NF-E-003", "unused $op", "fix")
}

class ChapterTemplateTest {

    @Test
    fun templatesAreDistinctAndNonEmpty() {
        val ids = ChapterTemplates.ALL.map { it.id }
        assertEquals("模板 id 唯一", ids.size, ids.toSet().size)
        ChapterTemplates.ALL.forEach { template ->
            assertTrue("${template.id} 至少一节", template.titleRes.size >= 3)
            assertTrue("${template.id} 层级合法", template.level in 1..6)
        }
        assertEquals("novel", ChapterTemplates.byId("novel")?.id)
        assertEquals(null, ChapterTemplates.byId("nope"))
    }

    @Test
    fun appendSectionsAddsUniqueHeadingsAndUndoRestores() = runBlocking {
        val dir = Files.createTempDirectory("nf-chapter-template").toFile()
        val store = DraftStore(dir, TemplateBridge())
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_tpl"); put("title", "模板草稿")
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
        )
        assertTrue(session.open("d_tpl"))

        val added = session.appendChapterSections(listOf("摘要", "背景", "建议"), level = 2)
        assertEquals(3, added)
        val blocks = session.state.value!!.blocks
        assertEquals(4, blocks.size)
        assertEquals("heading", blocks[1]["type"]!!.jsonPrimitive.content)
        assertEquals("2", blocks[1]["level"]!!.jsonPrimitive.content)
        assertEquals("摘要", blocks[1]["text"]!!.jsonPrimitive.content)
        assertEquals("blocks ids 唯一", blocks.size, blocks.map { it["id"]!!.jsonPrimitive.content }.toSet().size)

        assertTrue(session.undo())
        assertEquals(1, session.state.value!!.blocks.size)
        assertEquals("空模板不改稿", 0, session.appendChapterSections(listOf("  "), 1))
    }
}
