package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.model.Project
import dev.ninfenz.studio.model.ProjectRefs
import dev.ninfenz.studio.model.ProjectReview
import dev.ninfenz.studio.model.ProjectStatus
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class ProjectEditorTest {
    private class FakeBridge : CoreBridge {
        val calls = mutableListOf<String>()
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            calls += op
            return when (op) {
                "canonical" -> CoreResponse.ok(buildJsonObject { put("digest", "a".repeat(64)) })
                "project-validate" -> CoreResponse.ok(buildJsonObject { put("ok", true) })
                else -> CoreResponse.failure("NF-E-003", "unexpected", "fix", 2)
            }
        }
    }

    private fun raw(): JsonObject = buildJsonObject {
        put("schema", "nf-project/1")
        put("id", "p-demo")
        put("title", "Demo")
        put("refs", buildJsonObject {
            put("base_pack", buildJsonObject {
                put("id", "demo-pack")
                put("version", "1.0.0")
                put("tree", "b".repeat(64))
            })
            put("graph", buildJsonObject {
                put("id", "main")
                put("version", "1.0.0")
                put("digest", "c".repeat(64))
                put("path", "pack/pipeline/main.nfg.json")
                put("sha256", "d".repeat(64))
            })
            put("spec", buildJsonObject {
                put("id", "main")
                put("version", "1.0.0")
                put("digest", "e".repeat(64))
                put("path", "pack/spec/main.nfspec.json")
                put("sha256", "f".repeat(64))
            })
        })
        put("status", "exported")
        put("review", buildJsonObject { put("state", "none") })
        put("history", kotlinx.serialization.json.JsonArray(emptyList()))
    }

    @Test
    fun approveWritesReviewAndHistory() = runBlocking {
        val file = Files.createTempFile("nf-project-edit-", ".json").toFile()
        file.writeText(raw().toString(), Charsets.UTF_8)
        val project = Project(
            id = "p-demo", title = "Demo",
            refs = ProjectRefs("demo-pack", "1.0.0", "b".repeat(64), "", "", "c".repeat(64), "e".repeat(64), null),
            status = ProjectStatus.EXPORTED,
            review = ProjectReview("none", null, null, null),
            historyCount = 0,
            sourcePath = file.absolutePath,
            raw = raw()
        )
        val bridge = FakeBridge()
        val response = ProjectEditor(bridge).review(project, true, "alice", "ok")
        assertTrue(response.error?.message ?: "review failed", response.ok)
        val written = kotlinx.serialization.json.Json.parseToJsonElement(file.readText(Charsets.UTF_8)) as JsonObject
        assertEquals("reviewed", (written["status"] as JsonPrimitive).content)
        val review = written["review"] as JsonObject
        assertEquals("approved", (review["state"] as JsonPrimitive).content)
        assertEquals("alice", (review["reviewer"] as JsonPrimitive).content)
        assertEquals("a".repeat(64), (review["subject_digest"] as JsonPrimitive).content)
        assertEquals(1, (written["history"] as kotlinx.serialization.json.JsonArray).size)
    }

    @Test
    fun rejectWithoutNoteFailsBeforeCore() = runBlocking {
        val file = Files.createTempFile("nf-project-edit-", ".json").toFile()
        file.writeText(raw().toString(), Charsets.UTF_8)
        val project = Project(
            id = "p-demo", title = "Demo",
            refs = ProjectRefs("demo-pack", "1.0.0", "b".repeat(64), "", "", "c".repeat(64), "e".repeat(64), null),
            status = ProjectStatus.EXPORTED,
            review = ProjectReview("none", null, null, null),
            historyCount = 0,
            sourcePath = file.absolutePath,
            raw = raw()
        )
        val bridge = FakeBridge()
        val response = ProjectEditor(bridge).review(project, false, "alice", "")
        assertFalse(response.ok)
        assertEquals(emptyList<String>(), bridge.calls)
    }
}
