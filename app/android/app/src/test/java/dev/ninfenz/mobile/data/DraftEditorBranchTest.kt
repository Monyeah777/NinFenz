package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import java.security.MessageDigest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 假 core：draft-create 用请求里的 blocks 生成新草稿；canonical 用 JSON 文本 sha256。 */
private class BranchBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"

    private fun sha(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }

    override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
        "canonical" -> CoreResponse.ok(buildJsonObject { put("digest", sha(payload["value"].toString())) })
        "draft-create" -> CoreResponse.ok(buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", "d_branch")
            put("title", payload["title"]?.toString()?.trim('"') ?: "分支")
            put("lang", "zh")
            put("blocks", payload["blocks"] ?: JsonArray(emptyList()))
            put("digest", "0".repeat(64))
        })
        else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
    }
}

class DraftEditorBranchTest {

    private fun session(): Pair<DraftEditorSession, DraftStore> {
        val dir = Files.createTempDirectory("nf-branch").toFile()
        val bridge = BranchBridge()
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
    fun branchCreatesIndependentDraftWithLineage() = runBlocking {
        val (session, store) = session()
        val version = session.saveVersion()
        val (branchId, error) = session.branchVersion(version.id)
        assertNull(error)
        assertNotNull(branchId)
        assertEquals("d_branch", branchId)

        val branch = store.load(branchId!!)!!
        val source = (branch["sources"] as JsonArray).single() as JsonObject
        assertEquals("text", source["kind"]?.toString()?.trim('"'))
        assertEquals(DraftBranching.lineageRef("d_cur", version.id), source["ref"]?.toString()?.trim('"'))
        assertTrue("分支稿要带块", (branch["blocks"] as JsonArray).isNotEmpty())
        assertTrue("digest 必须重算而不是沿用占位", branch["digest"]?.toString()?.contains("000000") == false)

        // 原稿不动
        assertEquals("d_cur", store.load("d_cur")!!["id"]?.toString()?.trim('"'))
    }

    @Test
    fun missingVersionReturnsError() = runBlocking {
        val (session, _) = session()
        val (id, error) = session.branchVersion("v_404")
        assertNull(id)
        assertTrue(error!!.contains("版本不存在"))
    }
}
