package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PackUpdateGuardTest {

    private fun write(file: File, text: String) {
        file.parentFile.mkdirs()
        file.writeText(text, Charsets.UTF_8)
    }

    @Test
    fun snapshotCoversDraftsAndOverlaysOnly() {
        val root = Files.createTempDirectory("nf-guard").toFile()
        write(File(root, "drafts/d_01/draft.json"), "{\"a\":1}")
        write(File(root, "projects/p1/overlay/nf-overlay.json"), "{\"b\":2}")
        write(File(root, "projects/p1/other.txt"), "ignore")
        val snapshot = PackUpdateGuard.snapshotUserData(root)
        assertEquals(setOf("drafts/d_01/draft.json", "projects/p1/overlay/nf-overlay.json"), snapshot.keys)
    }

    @Test
    fun changedDetectsAddedModifiedRemoved() {
        val root = Files.createTempDirectory("nf-guard-changed").toFile()
        write(File(root, "drafts/d_01/draft.json"), "one")
        val before = PackUpdateGuard.snapshotUserData(root)
        write(File(root, "drafts/d_01/draft.json"), "two")
        write(File(root, "drafts/d_02/draft.json"), "new")
        val after = PackUpdateGuard.snapshotUserData(root)
        assertEquals(listOf("drafts/d_01/draft.json", "drafts/d_02/draft.json"), PackUpdateGuard.changed(before, after))
    }

    @Test
    fun installedPackCheckUsesVerifyAndTree() = runBlocking {
        val dir = Files.createTempDirectory("nf-guard-install").toFile()
        val bridge = FakeCoreBridge()
            .enqueue(CoreResponse.ok(buildJsonObject { put("verdict", "pass") }))
            .enqueue(
                CoreResponse.ok(
                    buildJsonObject { putJsonObject("hashes") { put("tree", "t".repeat(64)) } }
                )
            )
        val ok = PackUpdateGuard.checkInstalled(bridge, dir, "t".repeat(64))
        assertTrue(ok.detail, ok.ok)
        assertTrue(ok.treeMatches)

        val mismatch = FakeCoreBridge()
            .enqueue(CoreResponse.ok(buildJsonObject { put("verdict", "pass") }))
            .enqueue(CoreResponse.ok(buildJsonObject { putJsonObject("hashes") { put("tree", "x".repeat(64)) } }))
        val bad = PackUpdateGuard.checkInstalled(mismatch, dir, "t".repeat(64))
        assertFalse(bad.ok)
        assertFalse(bad.treeMatches)
    }

    @Test
    fun verifyFailureFailsCheck() = runBlocking {
        val dir = Files.createTempDirectory("nf-guard-verify-fail").toFile()
        val bridge = FakeCoreBridge()
            .enqueue(CoreResponse.failure("NF-PCK-001", "bad", "fix"))
        val result = PackUpdateGuard.checkInstalled(bridge, dir, "t".repeat(64))
        assertFalse(result.ok)
        assertTrue(result.detail, result.detail.contains("NF-PCK-001"))
    }
}
