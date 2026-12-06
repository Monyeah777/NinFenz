package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TraceExporterTest {

    @Test
    fun exportsTraceUnderExportsFolder() {
        val root = Files.createTempDirectory("nf-trace-export").toFile()
        val file = TraceExporter.export(root, "p_01", """{"schema":"nf-agent-trace/2","events":[]}""")
        assertTrue(file != null)
        assertTrue(file!!.isFile)
        assertTrue(file.path.replace('\\', '/').contains("/exports/agent-traces/p_01.json"))
        assertTrue(file.readText(Charsets.UTF_8).contains("nf-agent-trace/2"))
    }

    @Test
    fun rejectsHostilePlanId() {
        val root = Files.createTempDirectory("nf-trace-hostile").toFile()
        assertNull(TraceExporter.export(root, "../../etc/passwd", "{}"))
        assertNull(TraceExporter.export(root, "a/b", "{}"))
        assertNull(TraceExporter.export(root, "", "{}"))
        assertEquals(0, File(root, "exports").listFiles()?.size ?: 0)
    }

    @Test
    fun rejectsBlankOrInvalidJson() {
        val root = Files.createTempDirectory("nf-trace-invalid").toFile()
        assertNull(TraceExporter.export(root, "p_01", null))
        assertNull(TraceExporter.export(root, "p_01", "  "))
        assertNull(TraceExporter.export(root, "p_01", "not json"))
        assertNull(TraceExporter.export(root, "p_01", "[]"))
    }
}
