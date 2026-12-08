package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.util.zip.ZipFile
import kotlinx.serialization.json.JsonObject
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
