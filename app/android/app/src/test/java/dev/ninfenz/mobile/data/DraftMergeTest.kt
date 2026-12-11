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
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class MergeFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var seenIds: List<String> = emptyList()
    var seenPayload: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "draft-merge") return CoreResponse.failure("NF-E-003", "unknown op $op", "fix")
        seenPayload = payload
        seenIds = listOf("base", "ours", "theirs").map { key ->
            val draft = payload[key] as JsonObject
            draft["id"]!!.jsonPrimitive.content + ":" + draft["blocks"]!!.jsonArray.size
        }
        val merged = buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", "d_merged01")
            put("title", "测试草稿")
            put("lang", "zh")
            put("blocks", JsonArray(listOf(
                block("b_01", "第一段"),
                block("b_02", "第二章（合并）")
            )))
            put("digest", "1".repeat(64))
        }
        return CoreResponse.ok(buildJsonObject {
            put("schema", "nf-draft-merge/1")
            put("draft", merged)
            put("conflicts", JsonArray(listOf(buildJsonObject {
                put("block_id", "b_02")
                put("kind", "both-changed")
                put("base", block("b_02", "第二章"))
                put("ours", block("b_02", "第二章（我）"))
                put("theirs", block("b_02", "第二章（对方）"))
            })))
            put("stats", buildJsonObject {
                put("blocks", 2)
                put("conflicts", 1)
                put("adopted_from_theirs", 0)
                put("kept_from_ours", 2)
            })
        })
    }

    private fun block(id: String, text: String) = buildJsonObject {
        put("id", id); put("type", "paragraph"); put("text", text)
    }
}

class DraftMergeTest {
    private fun seed() = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d_test")
        put("title", "测试草稿")
        put("lang", "zh")
        put("blocks", JsonArray(listOf(
            buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "第一段") },
            buildJsonObject { put("id", "b_02"); put("type", "heading"); put("text", "第二章"); put("level", 2) }
        )))
        put("digest", "0".repeat(64))
    }

    private fun sessionOf(bridge: MergeFakeBridge): Pair<DraftEditorSession, DraftStore> {
        val dir = Files.createTempDirectory("nf-merge").toFile()
        val store = DraftStore(dir, bridge)
        store.save(seed())
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_test"))
        return Pair(session, store)
    }

    @Test
    fun mergeCreatesNewDraftAndParsesConflicts() = runBlocking {
        val bridge = MergeFakeBridge()
        val (session, store) = sessionOf(bridge)
        session.saveVersion()
        session.saveVersion()
        val (result, failed) = session.mergeVersions("v_001", "v_002")
        assertNull(failed)
        assertNotNull(result)
        result!!
        assertEquals("d_merged01", result.draftId)
        assertEquals(1, result.conflicts.size)
        assertEquals("both-changed", result.conflicts[0].kind)
        assertEquals("第二章（我）", result.conflicts[0].ours)
        assertEquals(2, result.blocks)
        assertEquals(2, result.keptFromOurs)
        // 合并稿落盘为新草稿；当前草稿不被覆盖
        assertNotNull(store.load("d_merged01"))
        assertEquals(2, store.load("d_test")!!["blocks"]!!.jsonArray.size)
        assertEquals("0".repeat(64), store.load("d_test")!!["digest"]!!.jsonPrimitive.content)
        // base/ours/theirs 三个草稿都送到 core
        assertEquals(listOf("d_test:2", "d_test:2", "d_test:2"), bridge.seenIds)
    }

    @Test
    fun mergeFromSelectedOursUsesThatVersionAsOurs() = runBlocking {
        val dir = Files.createTempDirectory("nf-merge-ours").toFile()
        val bridge = MergeFakeBridge()
        val store = DraftStore(dir, bridge)
        store.save(seed())
        val versions = DraftVersionStore(dir)
        fun variant(text: String) = JsonObject(
            seed().toMutableMap().apply {
                this["blocks"] = JsonArray(listOf(
                    buildJsonObject {
                        put("id", "b_01")
                        put("type", "paragraph")
                        put("text", text)
                    }
                ))
            }
        )
        versions.save(variant("base-text"))
        versions.save(variant("ours-text"))
        versions.save(variant("theirs-text"))

        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_test"))
        val (result, failed) = session.mergeVersionsFrom("v_002", "v_001", "v_003")
        assertNull(failed)
        assertNotNull(result)
        val oursBlock = ((bridge.seenPayload!!["ours"] as JsonObject)["blocks"] as JsonArray)[0] as JsonObject
        assertEquals("ours-text", oursBlock["text"]!!.jsonPrimitive.content)
    }

    @Test
    fun mergeRejectsDuplicateOurs() = runBlocking {
        val bridge = MergeFakeBridge()
        val (session, _) = sessionOf(bridge)
        session.saveVersion()
        session.saveVersion()
        val (result, failed) = session.mergeVersionsFrom("v_001", "v_001", "v_002")
        assertNull(result)
        assertTrue(failed!!.contains("三个版本必须不同"))
    }

    @Test
    fun mergeReportsMissingVersion() = runBlocking {
        val bridge = MergeFakeBridge()
        val (session, _) = sessionOf(bridge)
        session.saveVersion()
        val (result, failed) = session.mergeVersions("v_404", "v_001")
        assertNull(result)
        assertTrue(failed!!.contains("版本不存在"))
    }

    @Test
    fun parserReadsConflictsAndStats() {
        val result = MergeResult.parse(buildJsonObject {
            put("schema", "nf-draft-merge/1")
            put("draft", buildJsonObject {
                put("schema", "nf-draft/1")
                put("id", "d_x")
                put("title", "t")
                put("lang", "zh")
                put("blocks", JsonArray(emptyList()))
                put("digest", "2".repeat(64))
            })
            put("conflicts", JsonArray(listOf(buildJsonObject {
                put("block_id", "b_09")
                put("kind", "modify-delete")
                put("ours", buildJsonObject { put("id", "b_09"); put("type", "paragraph"); put("text", "留着") })
                put("theirs", kotlinx.serialization.json.JsonNull)
            })))
            put("stats", buildJsonObject {
                put("blocks", 1)
                put("conflicts", 1)
                put("adopted_from_theirs", 0)
                put("kept_from_ours", 1)
            })
        })
        assertEquals("d_x", result.draftId)
        assertEquals(1, result.conflicts.size)
        assertEquals("b_09", result.conflicts[0].blockId)
        assertEquals("留着", result.conflicts[0].ours)
        assertNull(result.conflicts[0].theirs)
        assertEquals(1, result.blocks)
    }
}
