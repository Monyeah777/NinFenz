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
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private fun draftOf(text: String, digest: String = "0".repeat(64)) = buildJsonObject {
    put("schema", "nf-draft/1"); put("id", "d_v"); put("title", "版本草稿"); put("lang", "zh")
    put("blocks", JsonArray(listOf(
        buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", text) }
    )))
    put("digest", digest)
}

class DraftVersionStoreTest {
    @Test
    fun saveLoadAndRollingLimit() {
        val dir = Files.createTempDirectory("nf-versions").toFile()
        val store = DraftVersionStore(dir)
        repeat(23) { i -> store.save(draftOf("第 $i 版", "%064x".format(i + 1))) }
        val versions = store.list("d_v")
        assertEquals(DraftVersionStore.LIMIT, versions.size)
        // 最旧的 3 个被滚动删除
        assertEquals("v_004", versions.first().id)
        assertEquals("v_023", versions.last().id)
        val loaded = store.load("d_v", "v_023")
        assertEquals("第 22 版", (loaded!!["blocks"]!!.jsonArray[0] as JsonObject).textOrNull("text"))
    }

    @Test
    fun loadMissingIsNull() {
        val dir = Files.createTempDirectory("nf-versions-2").toFile()
        assertNull(DraftVersionStore(dir).load("d_v", "v_999"))
    }
}

private class VersionFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "draft-diff") return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        val from = payload["from"] as JsonObject
        val to = payload["to"] as JsonObject
        return CoreResponse.ok(
            buildJsonObject {
                put("schema", "nf-draft-diff/1")
                put("changes", JsonArray(listOf(
                    buildJsonObject {
                        put("op", "changed"); put("block_id", "b_01")
                        put("before", from["blocks"]!!.jsonArray[0])
                        put("after", to["blocks"]!!.jsonArray[0])
                    }
                )))
            }
        )
    }
}

class DraftEditorVersionTest {
    private fun sessionOf(dir: java.io.File): Pair<DraftEditorSession, DraftStore> {
        val store = DraftStore(dir, VersionFakeBridge())
        store.save(draftOf("第一版", "a".repeat(64)))
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_v"))
        return session to store
    }

    @Test
    fun saveVersionThenRestoreKeepsCurrentAsNewVersion() = runBlocking {
        val dir = Files.createTempDirectory("nf-version-session").toFile()
        val (session, store) = sessionOf(dir)
        val v1 = session.saveVersion()
        session.setText("b_01", "第二版")
        assertNull(session.restoreVersion(v1.id))
        assertEquals("第一版", session.state.value!!.blocks[0]["text"]!!.jsonPrimitive.content)
        // 恢复前把「第二版」存成了新版本
        val versions = session.versions()
        assertEquals(2, versions.size)
        val preRestore = DraftVersionStore(dir).load("d_v", versions.last().id)!!
        assertEquals("第二版", (preRestore["blocks"]!!.jsonArray[0] as JsonObject).textOrNull("text"))
        // 草稿文件已是恢复后的内容
        assertEquals("第一版", (store.load("d_v")!!["blocks"]!!.jsonArray[0] as JsonObject).textOrNull("text"))
    }

    @Test
    fun diffBetweenTwoVersionsComparesThem() = runBlocking {
        val dir = Files.createTempDirectory("nf-version-pair").toFile()
        val (session, _) = sessionOf(dir)
        val v1 = session.saveVersion()
        session.setText("b_01", "第二版")
        val v2 = session.saveVersion()
        val (diff, failed) = session.diffBetween(v1.id, v2.id)
        assertNull(failed)
        assertEquals(1, diff!!.changes.size)
        assertEquals("第一版", diff.changes[0].before)
        assertEquals("第二版", diff.changes[0].after)
    }

    @Test
    fun diffBetweenSameVersionIsRejected() = runBlocking {
        val dir = Files.createTempDirectory("nf-version-pair-same").toFile()
        val (session, _) = sessionOf(dir)
        val v1 = session.saveVersion()
        val (diff, failed) = session.diffBetween(v1.id, v1.id)
        assertNull(diff)
        assertTrue(failed!!.contains("不同"))
    }

    @Test
    fun diffBetweenMissingVersionFails() = runBlocking {
        val dir = Files.createTempDirectory("nf-version-pair-missing").toFile()
        val (session, _) = sessionOf(dir)
        val v1 = session.saveVersion()
        val (diff, failed) = session.diffBetween(v1.id, "v_999")
        assertNull(diff)
        assertTrue(failed!!.contains("不存在"))
    }

    @Test
    fun diffWithVersionParsesChanges() = runBlocking {
        val dir = Files.createTempDirectory("nf-version-diff").toFile()
        val (session, _) = sessionOf(dir)
        val v1 = session.saveVersion()
        session.setText("b_01", "改过")
        val (diff, error) = session.diffWith(v1.id)
        assertNull(error)
        assertEquals(1, diff!!.changes.size)
        assertEquals(1, diff.changed)
        assertEquals("改过", diff.changes[0].after)
        assertEquals("第一版", diff.changes[0].before)
    }

    @Test
    fun diffFilterByOperation() {
        val diff = DraftDiff(
            listOf(
                DiffChange("added", "b_1", null, "a"),
                DiffChange("removed", "b_2", "b", null),
                DiffChange("changed", "b_3", "c", "d")
            )
        )
        assertEquals(3, diff.filtered(null).size)
        assertEquals(listOf("b_1"), diff.filtered("added").map { it.blockId })
        assertEquals(1, diff.filtered("removed").size)
        assertTrue(diff.filtered("moved").isEmpty())
    }
}
