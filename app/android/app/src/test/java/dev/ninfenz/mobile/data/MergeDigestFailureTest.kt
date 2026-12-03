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
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

/** canonical 失败时改选仍要落稿，只是保留旧 digest——不许静默丢改动，也不许写坏 digest。 */
private class CanonicalFailingBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    override suspend fun call(op: String, payload: JsonObject): CoreResponse =
        CoreResponse.failure("NF-E-002", "canonical 不可用", "稍后重试")
}

class MergeDigestFailureTest {
    @Test
    fun resolutionKeepsOldDigestWhenCanonicalFails() = runBlocking {
        val dir = Files.createTempDirectory("nf-merge-digest").toFile()
        val store = DraftStore(dir, CanonicalFailingBridge())
        val seed = buildJsonObject {
            put("schema", "nf-draft/1"); put("id", "d_m"); put("title", "合并稿"); put("lang", "zh")
            put("blocks", JsonArray(listOf(
                buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "我方") }
            )))
            put("digest", "a".repeat(64))
        }
        store.save(seed)
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined
        )
        val conflict = MergeConflict(
            "b_01", "both-changed", "我方", "对方", null,
            oursBlock = buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "我方") },
            theirsBlock = buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "对方") }
        )
        val (next, failed) = session.resolveMergeConflicts(seed, listOf(conflict), mapOf("b_01" to true))
        assertNull(failed)
        assertNotNull(next)
        val saved = store.load("d_m")!!
        assertEquals("a".repeat(64), saved["digest"]!!.jsonPrimitive.content)
        assertEquals("对方", saved["blocks"]!!.jsonArray[0].jsonObject["text"]!!.jsonPrimitive.content)
    }
}
