package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DraftEditorMetaTest {
    private val blockSpec = """
        {"schema":"nf-block-spec/1","id":"blk-case-card","version":"1.0.0","title":"案例卡","description":"d","type":"case-card","template":"## {{title}}\n\n{{text}}","fields":[],"exports":{"md":"## {{title}}\n\n{{text}}\n\n> 来源：{{source}}\n"}}
    """.trimIndent()

    private fun pack(): JsonObject {
        val spec = Json.parseToJsonElement(blockSpec).jsonObject
        return buildJsonObject {
            put("schema", "nf-meta-pack/1")
            put("id", "mpk-demo")
            put("version", "1.0.0")
            put("created_at", "2026-12-06T00:00:00Z")
            put("items", kotlinx.serialization.json.JsonArray(listOf(buildJsonObject {
                put("kind", "block")
                put("id", "blk-case-card")
                put("version", "1.0.0")
                put("digest", canonicalDigest(spec))
                put("spec", spec)
                put("compiled", buildJsonObject { put("schema", "x/1") })
            })))
        }
    }

    @Test
    fun insertsMetaBlockThroughEditorSession() = runBlocking {
        val dir = Files.createTempDirectory("nf-meta-editor").toFile()
        val registry = MetaRegistry(dir)
        registry.importPack(pack())
        val draftFile = File(dir, "drafts/d_meta/draft.json")
        draftFile.parentFile.mkdirs()
        draftFile.writeText(
            """{"schema":"nf-draft/1","id":"d_meta","title":"t","lang":"zh","blocks":[{"id":"b_01","type":"paragraph","text":"前文"}],"digest":"${"0".repeat(64)}"}""",
            Charsets.UTF_8
        )
        val session = DraftEditorSession(
            DraftStore(dir),
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined,
            metaRegistry = registry
        )
        assertTrue(session.open("d_meta"))
        val before = session.state.value!!.blocks.size
        assertEquals(3, session.insertMetaBlock("blk-case-card", before))
        val blocks = session.state.value!!.blocks
        assertEquals(before + 3, blocks.size)
        assertEquals("heading", blocks[before].type())
        assertTrue(blocks[before].text().contains("案例卡"))
    }
}
