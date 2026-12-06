package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import java.security.MessageDigest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ExportAuditTest {

    private fun sha256(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }

    private fun run(dir: File, manifest: String?, files: List<String> = listOf("result.md")): ExportRun =
        ExportRun(
            preset = "longform",
            draftId = "d_01",
            artifacts = listOf(ExportArtifact("md", "ok", files, null, 0)),
            platform = emptyList(),
            manifest = manifest,
            outDir = dir.absolutePath
        )

    @Test
    fun verifiesMatchingBytesAndDigest() {
        val dir = Files.createTempDirectory("nf-export-audit").toFile()
        val text = "hello"
        File(dir, "result.md").writeText(text, Charsets.UTF_8)
        val manifest = "{\"schema\":\"nf-export-manifest/1\",\"files\":[" +
            "{\"name\":\"result.md\",\"bytes\":" + text.toByteArray(Charsets.UTF_8).size +
            ",\"sha256\":\"" + sha256(text) + "\"}]}"
        val rows = ExportAudit.verify(run(dir, manifest))
        assertEquals(1, rows.size)
        assertTrue(rows[0].detail, rows[0].ok)
        assertEquals(1, ExportAudit.passed(rows))
    }

    @Test
    fun reportsTamperedFile() {
        val dir = Files.createTempDirectory("nf-export-audit-bad").toFile()
        File(dir, "result.md").writeText("hello", Charsets.UTF_8)
        val manifest = "{\"files\":[{\"name\":\"result.md\",\"bytes\":5,\"sha256\":\"" + sha256("hello") + "\"}]}"
        File(dir, "result.md").writeText("HELLO", Charsets.UTF_8)
        val rows = ExportAudit.verify(run(dir, manifest))
        assertFalse(rows[0].ok)
        assertTrue(rows[0].detail, rows[0].detail.contains("sha256") || rows[0].detail.contains("不一致"))
    }

    @Test
    fun rejectsPathTraversal() {
        val dir = Files.createTempDirectory("nf-export-audit-escape").toFile()
        val manifest = "{\"files\":[{\"name\":\"x\",\"bytes\":0,\"sha256\":\"" + "a".repeat(64) + "\"}]}"
        val rows = ExportAudit.verify(run(dir, manifest, files = listOf("../secret.md")))
        assertFalse(rows[0].ok)
        assertTrue(rows[0].detail, rows[0].detail.contains("越界"))
    }

    @Test
    fun skipsWhenManifestOrDirMissing() {
        val dir = Files.createTempDirectory("nf-export-audit-skip").toFile()
        assertTrue(ExportAudit.verify(run(dir, null)).isEmpty())
        assertTrue(ExportAudit.verify(ExportRun("longform", "d_01", emptyList(), emptyList(), "{}", null)).isEmpty())
    }
}
