package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentVerifierTest {
    @Test
    fun artifactsMustExist() {
        val issues = AgentVerifier.verifyArtifacts(
            listOf("file:/a.md", "draft:d1", "file:/b.docx"),
            exists = { it == "/a.md" }
        )
        assertTrue(issues.any { it.contains("/b.docx") })
        assertFalse(issues.any { it.contains("/a.md") })
    }

    @Test
    fun draftsMustSurviveAndChange() {
        fun draft(blocks: String) = buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", "d1")
            put("digest", "a".repeat(64))
            put("blocks", JsonPrimitive(blocks))
        }
        val before = mapOf("d1" to draft("a"))
        assertTrue(AgentVerifier.verifyDrafts(before, mapOf("d1" to draft("a"))).any { it.contains("未变化") })
        assertTrue(AgentVerifier.verifyDrafts(before, emptyMap()).any { it.contains("丢失") })
        assertTrue(AgentVerifier.verifyDrafts(before, mapOf("d1" to draft("b"))).isEmpty())
    }
}
