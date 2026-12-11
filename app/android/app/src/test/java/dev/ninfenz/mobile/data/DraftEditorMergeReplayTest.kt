package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import java.security.MessageDigest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 假 core：draft-merge 确定性合并，canonical 用同一 JSON 文本的 sha256。 */
private class ReplayBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"

    private fun sha(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }

    override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
        "canonical" -> CoreResponse.ok(buildJsonObject { put("digest", sha(payload["value"].toString())) })
        "draft-merge" -> {
            val ours = payload["ours"] as JsonObject
            val theirs = payload["theirs"] as JsonObject
            val blocks = JsonArray(
                ((ours["blocks"] as JsonArray) + (theirs["blocks"] as JsonArray)).toList()
            )
            val draft = buildJsonObject {
                put("schema", "nf-draft/1")
                put("id", "d_merged")
                put("title", "合并稿")
                put("lang", "zh")
                put("blocks", blocks)
            }
            val digest = sha(draft.toString())
            CoreResponse.ok(buildJsonObject {
                put("schema", "nf-draft-merge/1")
                put("draft", JsonObject(draft.toMutableMap().apply {
                    this["digest"] = kotlinx.serialization.json.JsonPrimitive(digest)
                }))
                put("conflicts", JsonArray(emptyList()))
                put("stats", buildJsonObject {
                    put("blocks", blocks.size); put("adopted_from_theirs", 0); put("kept_from_ours", 0)
                })
            })
        }
        else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
    }
}

class DraftEditorMergeReplayTest {

    private fun session(): Pair<DraftEditorSession, DraftStore> {
        val dir = Files.createTempDirectory("nf-merge-replay").toFile()
        val bridge = ReplayBridge()
        val store = DraftStore(dir, bridge)
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_cur"); put("title", "底稿"); put("lang", "zh")
                put("blocks", JsonArray(listOf(buildJsonObject {
                    put("id", "b_01"); put("type", "paragraph"); put("text", "甲")
                })))
                put("digest", "0".repeat(64))
            }
        )
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined,
        )
        assertTrue(session.open("d_cur"))
        return session to store
    }

    @Test
    fun replayIsConsistentAfterMergeAndDetectsTampering() = runBlocking {
        val (session, store) = session()
        val v1 = session.saveVersion()
        session.setText("b_01", "乙")
        session.endTextEdit()
        val v2 = session.saveVersion()

        val (merged, failed) = session.mergeVersionsFrom(null, v1.id, v2.id)
        assertNull(failed)
        assertNotNull(merged)

        val (same, note) = session.replayMerge(null, v1.id, v2.id, merged!!.draftId)
        assertTrue("同输入重放应一致：$note", same)

        // 篡改合并稿（改块文本但不重算 digest）→ 回放应报不一致
        val stored = store.load(merged.draftId)!!
        val blocks = (stored["blocks"] as JsonArray).map { element ->
            val block = element as JsonObject
            JsonObject(block.toMutableMap().apply {
                this["text"] = kotlinx.serialization.json.JsonPrimitive("被篡改")
            })
        }
        store.save(JsonObject(stored.toMutableMap().apply { this["blocks"] = JsonArray(blocks) }))

        val (tampered, tamperedNote) = session.replayMerge(null, v1.id, v2.id, merged.draftId)
        assertFalse("篡改后回放必须报不一致：$tamperedNote", tampered)
    }
}
