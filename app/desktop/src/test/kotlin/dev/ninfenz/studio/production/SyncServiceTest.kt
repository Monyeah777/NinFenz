package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridgeJna
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class SyncServiceTest {
    @Test
    fun exportAndInspectProjectBundle() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val root = Files.createTempDirectory("nf-sync-src-").toFile()
        root.resolve("p_demo.nfproject.json").writeText(
            """{"schema":"nf-project/1","id":"p_demo","title":"Demo"}""",
            Charsets.UTF_8
        )
        root.resolve("drafts").mkdirs()
        root.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[]}""",
            Charsets.UTF_8
        )
        root.resolve("assets").mkdirs()
        root.resolve("assets/note.txt").writeText("hello", Charsets.UTF_8)

        val out = root.resolve("bundle")
        val service = SyncService(CoreBridgeJna())
        val exported = service.export(root, out)
        assertTrue(exported.error?.message ?: "export failed", exported.ok)
        assertTrue(File(out, "sync.json").isFile)
        assertTrue(File(out, "manifest.json").isFile)
        assertTrue(File(out, "objects").isDirectory)

        val inspected = service.inspect(out)
        assertTrue(inspected.error?.message ?: "inspect failed", inspected.ok)

        val objectFile = File(out, "objects").listFiles()!!.first()
        objectFile.writeText("tampered", Charsets.UTF_8)
        val bad = service.inspect(out)
        assertTrue(!bad.ok)
    }
}
