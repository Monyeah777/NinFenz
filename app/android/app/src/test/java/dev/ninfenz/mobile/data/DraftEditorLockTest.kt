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
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 记录调用次数的假 core：锁定的节不该碰它。 */
private class RecordingBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val calls = mutableListOf<String>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        calls += op
        return CoreResponse.failure("NF-E-003", "不应调用 $op", "fix")
    }
}

class DraftEditorLockTest {

    private fun session(locked: Set<String> = emptySet()): Triple<DraftEditorSession, SectionLockStore, RecordingBridge> {
        val dir = Files.createTempDirectory("nf-lock-session").toFile()
        val bridge = RecordingBridge()
        val store = DraftStore(dir, bridge)
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_lock"); put("title", "锁定草稿")
                put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "第一段") }
                )))
                put("digest", "0".repeat(64))
            }
        )
        val locks = SectionLockStore(dir)
        locked.forEach { locks.toggle("d_lock", it) }
        val s = DraftEditorSession(
            store = store,
            recovery = EditorRecoveryStore(dir),
            scope = CoroutineScope(Dispatchers.Unconfined),
            journalDispatcher = Dispatchers.Unconfined,
            locks = locks,
        ).also { it.open("d_lock") }
        return Triple(s, locks, bridge)
    }

    @Test
    fun lockedSectionIsNotRecomputedAndCoreIsNotCalled() = runBlocking {
        val (session, _, bridge) = session()
        assertEquals(emptySet<String>(), session.lockedSections())
        bridge.calls.clear()

        assertEquals(setOf("s1"), session.toggleSectionLock("s1"))
        assertEquals(setOf("s1"), session.lockedSections())

        val (result, error) = session.assembleSection("s1")
        assertNull("锁定的节不产生结果", result)
        assertTrue("要给可读原因", error!!.contains("锁定"))
        assertTrue("锁定应在调 core 之前拦住，实际调用：${bridge.calls}", bridge.calls.isEmpty())

        // 解锁后回到正常路径（假 core 会失败，但至少说明不再被锁拦住）
        assertEquals(emptySet<String>(), session.toggleSectionLock("s1"))
        val (_, error2) = session.assembleSection("s1")
        assertTrue(error2 != null)
        assertTrue("解锁后应尝试调 core", bridge.calls.isNotEmpty())
    }
}
