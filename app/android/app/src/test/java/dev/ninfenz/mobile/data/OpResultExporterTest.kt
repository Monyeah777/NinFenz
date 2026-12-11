package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class OpResultExporterTest {

    @Test
    fun exportsResultUnderAuditFolder() {
        val root = Files.createTempDirectory("nf-op-export").toFile()
        val file = OpResultExporter.export(root, "audit-verify", """{"verdict":"pass"}""", 1700000000000L)
        assertTrue(file != null)
        assertTrue(file!!.isFile)
        assertTrue(file.path.replace('\\', '/').contains("/exports/audit/audit-verify-1700000000000.json"))
        assertTrue(file.readText(Charsets.UTF_8).contains("pass"))
    }

    @Test
    fun rejectsHostileOpAndNonJson() {
        val root = Files.createTempDirectory("nf-op-bad").toFile()
        assertNull(OpResultExporter.export(root, "../escape", "{}", 1L))
        assertNull(OpResultExporter.export(root, "audit-verify", null, 2L))
        assertNull(OpResultExporter.export(root, "audit-verify", "not json", 3L))
        assertNull(OpResultExporter.export(root, "audit-verify", "\"scalar\"", 4L))
        assertTrue(File(root, "exports").listFiles().isNullOrEmpty())
    }
}
