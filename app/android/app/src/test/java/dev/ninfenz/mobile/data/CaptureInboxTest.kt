package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

private class CaptureFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var created = 0

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "draft-create") return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        created++
        val title = payload["title"]?.toString()?.trim('"') ?: "t"
        val text = payload["text"]?.toString()?.trim('"') ?: ""
        return CoreResponse.ok(
            buildJsonObject {
                put("schema", "nf-draft/1")
                put("id", "d_capture")
                put("title", title)
                put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject {
                        put("id", "b_01"); put("type", "paragraph"); put("text", text)
                    }
                )))
                put("digest", "0".repeat(64))
            }
        )
    }
}

class CaptureInboxTest {
    private fun newStore(dir: java.io.File, bridge: CoreBridge): DraftStore = DraftStore(dir, bridge)

    @Test
    fun fingerprintNormalizesWhitespaceAndNewlines() {
        val dir = Files.createTempDirectory("nf-capture").toFile()
        val inbox = CaptureInbox(dir)
        assertEquals(inbox.fingerprint("甲\r\n乙  "), inbox.fingerprint("甲\n乙"))
        assertTrue(inbox.fingerprint("甲") != inbox.fingerprint("乙"))
    }

    @Test
    fun captureCreatesThenReusesSameContent() = runBlocking {
        val dir = Files.createTempDirectory("nf-capture-2").toFile()
        val bridge = CaptureFakeBridge()
        val store = newStore(dir, bridge)
        val inbox = CaptureInbox(dir)

        val first = inbox.capture(store, "捕获", "第一段素材")
        assertFalse(first.reused)
        assertEquals(1, bridge.created)

        val again = inbox.capture(store, "捕获", "第一段素材")
        assertTrue(again.reused)
        assertEquals("d_capture", again.draftId)
        assertEquals("同内容不得重复建稿", 1, bridge.created)
    }

    @Test
    fun findExistingIgnoresBrokenDraftFiles() {
        val dir = Files.createTempDirectory("nf-capture-3").toFile()
        val broken = java.io.File(dir, "drafts/d_broken").apply { mkdirs() }
        java.io.File(broken, "draft.json").writeText("{oops")
        assertEquals(null, CaptureInbox(dir).findExisting("任意"))
    }

    @Test
    fun quickSessionReusesExistingDraft() = runBlocking {
        val dir = Files.createTempDirectory("nf-capture-quick").toFile()
        val bridge = CaptureFakeBridge()
        val session = QuickSession(DraftStore(dir, bridge))
        val first = session.run("快速草稿", "素材第一段") as QuickState.Done
        assertFalse(first.reused)
        val second = session.run("快速草稿", "素材第一段") as QuickState.Done
        assertTrue(second.reused)
        assertEquals(1, bridge.created)
    }
}
