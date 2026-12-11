package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.util.zip.ZipFile
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeBackupServiceTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.failure("NF-E-003", "sample should not call core", "fix", 2)
    }

    @Test
    fun restoreRoundTripIntoFreshHome() {
        val sourceHome = File.createTempFile("nf-backup-src-", "").apply { delete(); mkdirs() }
        IadeService(sourceHome, FakeBridge()).loadSample()
        val zip = File(sourceHome, "backup.zip")
        assertTrue(IadeBackupService(sourceHome).export(zip).ok)

        val targetHome = File.createTempFile("nf-backup-dst-", "").apply { delete(); mkdirs() }
        val restoredResponse = IadeBackupService(targetHome).restore(zip)
        assertTrue(restoredResponse.error?.message ?: "restore failed", restoredResponse.ok)
        val restored = IadeService(targetHome, FakeBridge())
        assertEquals(1, restored.sources().size)
        assertTrue(restored.document(restored.sources().single().id) != null)
    }

    @Test
    fun restoreInvalidArchiveKeepsExistingLibrary() {
        val home = File.createTempFile("nf-backup-bad-", "").apply { delete(); mkdirs() }
        IadeService(home, FakeBridge()).loadSample()
        val marker = File(File(home, "iade"), "keep.txt").apply { writeText("keep") }
        val bad = File(home, "bad.zip")
        ZipOutputStream(bad.outputStream()).use { zip ->
            zip.putNextEntry(ZipEntry("nf-iade-backup/1.json"))
            zip.write("{}".toByteArray()); zip.closeEntry()
        }
        assertTrue(!IadeBackupService(home).restore(bad).ok)
        assertTrue(marker.isFile)
    }

    @Test
    fun exportsSqliteAndObjectsWithoutKeys() {
        val home = File.createTempFile("nf-backup-", "").apply { delete(); mkdirs() }
        IadeService(home, FakeBridge()).loadSample()
        val zip = File(home, "backup.zip")
        assertTrue(IadeBackupService(home).export(zip).ok)
        ZipFile(zip).use { z ->
            assertTrue(z.getEntry("index.sqlite") != null)
            assertTrue(z.getEntry("nf-iade-backup/1.json") != null)
            assertTrue(z.entries().asSequence().any { it.name.startsWith("objects/") })
            assertTrue(z.entries().asSequence().none { it.name.contains("keys") || it.name.contains("private") })
        }
    }
}
