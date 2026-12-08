package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeCcosResultServiceTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.ok(buildJsonObject { put("schema", "nf-import/1"); put("text", "# T\n\n2024 年 120。") })
    }

    @Test
    fun importsCandidatesAndRejectsPreReviewed() = runBlocking {
        val home = File.createTempFile("nf-result-", "").apply { delete(); mkdirs() }
        val src = File(home, "s.md").apply { writeText("# T\n\n2024 年 120。", Charsets.UTF_8) }
        val iade = IadeService(home, FakeBridge())
        assertTrue(iade.import(src).ok)
        val doc = iade.document(iade.sources().single().id)!!
        val block = iade.blocks(doc).first { it.text.contains("120") }
        val result = File(home, "result.json").apply {
            writeText(
                """{"schema":"nf-iade-ccos-result/1","task_id":"ct_demo-1234","document_id":"${doc.id}","status":"succeeded","candidates":[{"block_id":"${block.id}","kind":"evidence","text":"候选来源","confidence":60}],"human_review":false}""",
                Charsets.UTF_8
            )
        }
        val response = IadeCcosResultService(iade, home).import(result)
        assertTrue(response.error?.message ?: "result failed", response.ok)
        assertEquals(1, iade.annotations(doc.id).size)
        val bad = File(home, "bad.json").apply {
            writeText(result.readText(Charsets.UTF_8).replace("\"human_review\":false", "\"human_review\":true"), Charsets.UTF_8)
        }
        assertTrue(!IadeCcosResultService(iade, home).import(bad).ok)
        val taskDir = File(home, "iade/ccos/tasks").apply { mkdirs() }
        File(taskDir, "ct_demo-1234.json").writeText("""{"task_digest":"${"a".repeat(64)}"}""", Charsets.UTF_8)
        val mismatched = File(home, "mismatched.json").apply {
            val text = result.readText(Charsets.UTF_8)
                .replace("\"human_review\":false", "\"task_digest\":\"" + "b".repeat(64) + "\",\"human_review\":false")
            writeText(text, Charsets.UTF_8)
        }
        assertTrue(!IadeCcosResultService(iade, home).import(mismatched).ok)
    }
}
