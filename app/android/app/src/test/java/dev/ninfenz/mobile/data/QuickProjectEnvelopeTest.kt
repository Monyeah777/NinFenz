package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class QuickProjectEnvelopeTest {

    private val hex = "0123456789abcdef".repeat(4)

    private fun write(file: File, text: String) {
        file.parentFile.mkdirs()
        file.writeText(text, Charsets.UTF_8)
    }

    private fun setupPack(root: File, id: String = "creator-pack"): PackEntry {
        write(File(root, "nf-pack.json"), "{\"id\":\"$id\",\"version\":\"1.0.0\"}")
        write(File(root, "protocol/nf-protocol-pack.json"), "{\"id\":\"demo-protocol\",\"version\":\"1.0.0\"}")
        write(File(root, "pipeline/main.nfg.json"), "{\"id\":\"demo-pipeline\",\"version\":\"1.0.0\"}")
        write(File(root, "spec/main.nfspec.json"), "{\"id\":\"demo-spec\",\"version\":\"1.0.0\"}")
        return PackEntry(id, "1.0.0", "示例", "d", 3, hex, root)
    }

    private fun canonical() = CoreResponse.ok(buildJsonObject { put("digest", hex) })

    @Test
    fun bindsRealProjectForQuickDraft() = runBlocking {
        val files = Files.createTempDirectory("nf-quick-envelope").toFile()
        val pack = setupPack(File(files, "library/packs/creator-pack/1.0.0"))
        val bridge = FakeCoreBridge()
            .enqueue(canonical())
            .enqueue(canonical())
            .enqueue(canonical())
            .enqueue(CoreResponse.ok(buildJsonObject { put("verdict", "pass") }))
        val envelope = QuickProjectEnvelope(files, packs = { listOf(pack) }) { dir -> ProjectCreator(dir, bridge) }

        val bound = envelope.bind("快速草稿")
        assertTrue(bound is QuickEnvelope.Bound)
        val projectId = (bound as QuickEnvelope.Bound).projectId
        assertTrue(projectId.isNotBlank())
        assertTrue(File(File(files, "projects"), "$projectId.nfproject.json").isFile)
        assertEquals(listOf("canonical", "canonical", "canonical", "project-validate"), bridge.calls.map { it.first })
    }

    @Test
    fun missingPackStaysUnboundWithoutCore() = runBlocking {
        val files = Files.createTempDirectory("nf-quick-envelope-empty").toFile()
        val bridge = FakeCoreBridge()
        val envelope = QuickProjectEnvelope(files, packs = { emptyList() }) { dir -> ProjectCreator(dir, bridge) }
        val bound = envelope.bind("草稿")
        assertTrue(bound is QuickEnvelope.Unbound)
        assertEquals("NF-PCK-002", (bound as QuickEnvelope.Unbound).code)
        assertTrue(bridge.calls.isEmpty())
        assertTrue(File(files, "projects").listFiles().isNullOrEmpty())
    }

    @Test
    fun coreFailureReportsCodeWithoutHalfProject() = runBlocking {
        val files = Files.createTempDirectory("nf-quick-envelope-fail").toFile()
        val pack = setupPack(File(files, "library/packs/creator-pack/1.0.0"))
        val bridge = FakeCoreBridge() // 无响应 → 核心失败
        val envelope = QuickProjectEnvelope(files, packs = { listOf(pack) }) { dir -> ProjectCreator(dir, bridge) }
        val bound = envelope.bind("草稿")
        assertTrue(bound is QuickEnvelope.Unbound)
        assertEquals("NF-E-005", (bound as QuickEnvelope.Unbound).code)
        assertTrue(File(files, "projects").listFiles().isNullOrEmpty())
    }
}
