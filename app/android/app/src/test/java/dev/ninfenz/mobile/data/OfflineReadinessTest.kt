package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OfflineReadinessTest {

    private fun write(file: File, text: String) {
        file.parentFile.mkdirs()
        file.writeText(text, Charsets.UTF_8)
    }

    private fun draft(projectId: String = "p1") =
        "{\"schema\":\"nf-draft/1\",\"id\":\"d_01\",\"project_id\":\"$projectId\",\"title\":\"t\",\"lang\":\"zh\"," +
            "\"blocks\":[{\"id\":\"b_01\",\"type\":\"paragraph\",\"text\":\"x\"}],\"digest\":\"" + "a".repeat(64) + "\"}"

    @Test
    fun reportsReadyWhenCorePackAndDraftsAreFine() = runBlocking {
        val root = Files.createTempDirectory("nf-offline-ready").toFile()
        val packDir = File(root, "library/packs/creator-pack/1.0.0").apply { mkdirs() }
        write(File(root, "drafts/d_01/draft.json"), draft())
        val bridge = FakeCoreBridge()
            .enqueue(CoreResponse.ok(buildJsonObject { put("verdict", "pass") }))
        val rows = OfflineReadiness.check(root, listOf(PackEntry("creator-pack", "1.0.0", "示例", "", 1, "a".repeat(64), packDir)), bridge)
        val byId = rows.associateBy { it.id }
        assertTrue(byId.getValue("core").ok)
        assertTrue(byId.getValue("pack_installed").ok)
        assertTrue(byId.getValue("sample_pack").ok)
        assertTrue(byId.getValue("pack_verify").ok)
        assertTrue(byId.getValue("drafts").ok)
        assertTrue(byId.getValue("exports_writable").ok)
        assertFalse(File(root, "exports/.offline-probe").exists())
    }

    @Test
    fun reportsMissingPackAndBrokenDraft() = runBlocking {
        val root = Files.createTempDirectory("nf-offline-missing").toFile()
        write(File(root, "drafts/d_01/draft.json"), "not json")
        val rows = OfflineReadiness.check(root, emptyList(), FakeCoreBridge())
        val byId = rows.associateBy { it.id }
        assertFalse(byId.getValue("pack_installed").ok)
        assertFalse(byId.getValue("sample_pack").ok)
        assertFalse(byId.getValue("pack_verify").ok)
        assertFalse(byId.getValue("drafts").ok)
        assertTrue(byId.getValue("drafts").detail.contains("损坏"))
    }

    @Test
    fun missingCoreIsFailedNotCrashed() = runBlocking {
        val root = Files.createTempDirectory("nf-offline-nocore").toFile()
        val rows = OfflineReadiness.check(root, emptyList(), null)
        val byId = rows.associateBy { it.id }
        assertFalse(byId.getValue("core").ok)
        assertTrue(byId.getValue("core").detail.contains("NF-E-005"))
        assertEquals(7, rows.size)
    }
}
