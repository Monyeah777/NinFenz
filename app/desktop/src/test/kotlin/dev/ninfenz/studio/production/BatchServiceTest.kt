package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class BatchServiceTest {
    private class FakeBridge : CoreBridge {
        val calls = mutableListOf<String>()
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null

        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            calls += op
            return when (op) {
                "import" -> {
                    val name = J.optString(payload, "file") ?: ""
                    if (name.endsWith(".docx")) {
                        CoreResponse.failure("NF-IMP-004", "docx 不支持", "换 md", 3)
                    } else {
                        CoreResponse.ok(buildJsonObject { put("text", "body") })
                    }
                }
                "draft-create" -> CoreResponse.ok(buildJsonObject { put("schema", "nf-draft/1") })
                "quick-assemble" -> CoreResponse.ok(buildJsonObject { put("markdown", "# demo\n\nbody") })
                "series-plan" -> CoreResponse.ok(buildJsonObject {
                    put("schema", "nf-series/1")
                    put("jobs", kotlinx.serialization.json.JsonArray(emptyList()))
                })
                "export" -> {
                    val out = J.optString(payload, "out_dir") ?: "."
                    File(out).mkdirs()
                    File(out, "result.md").writeText("# demo", Charsets.UTF_8)
                    CoreResponse.ok(buildJsonObject { put("schema", "nf-export-manifest/1") })
                }
                else -> CoreResponse.failure("NF-E-003", "unexpected", "fix", 2)
            }
        }
    }

    @Test
    fun batchContinuesAfterOneFailureAndUsesPerItemDirs() = runBlocking {
        val root = Files.createTempDirectory("nf-batch-").toFile()
        val good = File(root, "a.md").apply { writeText("# a", Charsets.UTF_8) }
        val bad = File(root, "b.docx").apply { writeText("bad", Charsets.UTF_8) }
        val out = File(root, "out")
        val service = BatchService(ProductionService(FakeBridge()))
        val results = service.run(listOf(BatchItem(good), BatchItem(bad)), out, "md", "Demo Series")
        assertEquals(2, results.size)
        assertTrue(results[0].ok)
        assertTrue(!results[1].ok)
        assertTrue(results[0].outputDir!!.isDirectory)
        assertTrue(File(results[0].outputDir, "result.md").isFile)
        val series = File(out, "series.json")
        assertTrue("系列清单应生成", series.isFile)
        assertTrue(series.readText(Charsets.UTF_8).contains("Demo Series"))
        assertTrue("核心 series-plan 应落盘", File(out, "series-plan.json").isFile)
    }
}
