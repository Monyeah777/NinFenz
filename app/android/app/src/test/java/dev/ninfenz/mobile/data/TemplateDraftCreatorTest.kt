package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 内存版核心：canonical / project-validate / draft-create 的最小契约。 */
private class TemplateFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val ops = mutableListOf<String>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        ops += op
        return when (op) {
            "canonical" -> CoreResponse.ok(buildJsonObject { put("digest", "a".repeat(64)) })
            "project-validate" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-validate-report/1")
                put("verdict", "pass")
                put("issues", JsonArray(emptyList()))
            })
            "draft-create" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-draft/1")
                put("id", "d_tpl01")
                put("title", payload["title"]!!.jsonPrimitive.content)
                put("lang", "zh")
                put("blocks", payload["blocks"] ?: JsonArray(emptyList()))
                payload["project_id"]?.let { put("project_id", it) }
                put("digest", "b".repeat(64))
            })
            else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        }
    }
}

class TemplateDraftCreatorTest {
    private fun packDir(): File {
        val dir = java.nio.file.Files.createTempDirectory("nf-template-pack").toFile()
        File(dir, "protocol").mkdirs()
        File(dir, "pipeline").mkdirs()
        File(dir, "spec").mkdirs()
        File(dir, "protocol/nf-protocol-pack.json").writeText(
            """{"schema":"nf-protocol-pack/1","id":"protocol-demo","version":"1.0.0"}"""
        )
        File(dir, "pipeline/main.nfg.json").writeText(
            """{"schema":"nf-pipeline-graph/1","id":"graph-demo","version":"1.0.0","nodes":[],"edges":[]}"""
        )
        File(dir, "spec/main.nfspec.json").writeText(
            """{"schema":"nf-md-spec/1","id":"spec-demo","version":"1.0.0","title":"t","heading_level":3,"sections":[],"slots":[]}"""
        )
        return dir
    }

    private fun candidate(dir: File): File {
        val file = File(dir, "candidate-report.json")
        file.writeText(
            """{"schema":"nf-md-spec/1","id":"spec-demo","title":"报告模板","domain":"报告","heading_level":3,"sections":[{"id":"SEC-01","title":"摘要","order":1,"required":true,"slots":[]},{"id":"SEC-02","title":"正文","order":2,"required":true,"slots":[]},{"id":"SEC-03","title":"结论","order":3,"required":true,"slots":[]}],"slots":[{"id":"SLT-01","section":"SEC-01","kind":"text","label":"一句话"}]}"""
        )
        return file
    }

    @Test
    fun blocksFollowSectionsAndHeadingLevel() {
        val spec = kotlinx.serialization.json.Json.parseToJsonElement(
            """{"schema":"nf-md-spec/1","heading_level":3,"sections":[{"title":"甲"},{"title":"乙"}]}"""
        ).jsonObject
        val blocks = TemplateDraftCreator.blocksFromSpec(spec)
        assertEquals(2, blocks.size)
        assertEquals("b_01", blocks[0].jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals("heading", blocks[0].jsonObject["type"]!!.jsonPrimitive.content)
        assertEquals("甲", blocks[0].jsonObject["text"]!!.jsonPrimitive.content)
        assertEquals(3, blocks[0].jsonObject["level"]!!.jsonPrimitive.content.toInt())
    }

    @Test
    fun createBuildsProjectAndStructuredDraft() = runBlocking {
        val dir = java.nio.file.Files.createTempDirectory("nf-template-draft").toFile()
        val bridge = TemplateFakeBridge()
        val pack = PackEntry("demo-pack", "1.0.0", "Demo", "", 0, "c".repeat(64), packDir())
        val result = TemplateDraftCreator(dir, bridge).create(pack, "报告", candidate(dir))
        assertTrue(result is TemplateDraftResult.Success)
        val success = result as TemplateDraftResult.Success
        assertEquals("d_tpl01", success.draftId)
        assertNotNull(File(dir, "projects/${success.project.id}.nfproject.json"))

        val saved = File(dir, "drafts/d_tpl01/draft.json")
        assertTrue(saved.isFile)
        val draft = kotlinx.serialization.json.Json.parseToJsonElement(saved.readText()).jsonObject
        assertEquals(success.project.id, draft["project_id"]!!.jsonPrimitive.content)
        assertEquals(3, draft["blocks"]!!.jsonArray.size)
        assertEquals("摘要", draft["blocks"]!!.jsonArray[0].jsonObject["text"]!!.jsonPrimitive.content)
        assertTrue(bridge.ops.contains("draft-create"))
    }

    @Test
    fun missingTemplateFailsWithoutProject() = runBlocking {
        val dir = java.nio.file.Files.createTempDirectory("nf-template-missing").toFile()
        val pack = PackEntry("demo-pack", "1.0.0", "Demo", "", 0, "c".repeat(64), packDir())
        val result = TemplateDraftCreator(dir, TemplateFakeBridge())
            .create(pack, "报告", File(dir, "missing.json"))
        assertTrue(result is TemplateDraftResult.Failure)
        assertTrue((result as TemplateDraftResult.Failure).code == "NF-PRJ-001")
    }
}
