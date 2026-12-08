package dev.ninfenz.studio.production

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeCcosLocalExecutorTest {
    private fun sha(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it.toInt() and 0xff) }

    @Test
    fun executesFormalConstraintsWithoutCandidates() {
        val home = File.createTempFile("nf-local-exec-", "").apply { delete(); mkdirs() }
        val payload = """{"schema":"nf-iade-ccos-task/1","id":"ct_demo-1234","created_at":"2026-12-08T00:00:00Z","source_ids":["doc-1"],"block_ids":["b1"],"constraints":{"license_status":"cleared","selected_blocks":1,"evidence_annotations":0},"instructions":"x","policy":{"keys":"ccos-only","auto_publish":false}}"""
        val task = File(home, "task.json").apply {
            writeText(JsonObject(Json.parseToJsonElement(payload) as JsonObject + mapOf("task_digest" to kotlinx.serialization.json.JsonPrimitive(sha(payload)))).toString(), Charsets.UTF_8)
        }
        val out = File(home, "out")
        val response = IadeCcosLocalExecutor(home).execute(task, out)
        assertTrue(response.error?.message ?: "execute failed", response.ok)
        assertEquals("succeeded", response.resultObject()?.get("status")?.toString()?.trim('"'))
        val result = File(out, "iade-result.json").readText(Charsets.UTF_8)
        assertTrue(result.contains("\"candidates\": []"))
    }
}
