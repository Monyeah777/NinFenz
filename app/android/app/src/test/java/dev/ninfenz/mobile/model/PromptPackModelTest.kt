package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.ModelException
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PromptPackModelTest {

    private fun task(id: String, slot: String, skipped: Boolean): JsonObject = buildJsonObject {
        put("id", id)
        put("section_id", "SEC-01")
        put("slot_id", slot)
        put("title", "标题 " + slot)
        put("kind", "text")
        put("prompt", "写出 " + slot + " 的正文")
        put("max_chars", 200)
        put("skipped", skipped)
        put("acceptance", buildJsonArray {
            add(buildJsonObject {
                put("id", "A-01")
                put("description", "不超预算")
                put("severity", "error")
            })
        })
    }

    private fun pack(tasks: List<JsonObject>, bundle: String): JsonObject = buildJsonObject {
        put("schema", PromptPackModel.SCHEMA)
        put("spec_digest", "a".repeat(64))
        put("style", "具体")
        put("tasks", buildJsonArray { tasks.forEach { add(it) } })
        put("bundle_markdown", bundle)
    }

    private fun twoTasks(): JsonObject =
        pack(listOf(task("T01", "SLT-01", false), task("T02", "SLT-02", true)),
            "## T01 · 标题\n\n正文\n\n---\n\n## T02 · 标题\n\n正文2")

    @Test
    fun parsesTasksAndDigest() {
        val parsed = PromptPackModel.parse(twoTasks())
        assertEquals(64, parsed.specDigest.length)
        assertEquals("具体", parsed.style)
        assertEquals(2, parsed.tasks.size)
        assertEquals("SLT-02", parsed.tasks[1].slotId)
        assertTrue(parsed.tasks[1].skipped)
        assertEquals("A-01", parsed.tasks[0].acceptance[0].id)
    }

    @Test
    fun activeTasksFiltersSkippedAndBundleChunksMatch() {
        val parsed = PromptPackModel.parse(twoTasks())
        assertEquals(1, parsed.activeTasks().size)
        assertEquals(2, parsed.bundleChunks().size)
    }

    @Test
    fun parsesJsonText() {
        val obj = twoTasks()
        val parsed = PromptPackModel.parse(obj.toString())
        assertEquals(2, parsed.tasks.size)
    }

    @Test
    fun rejectsWrongSchema() {
        val bad = buildJsonObject {
            put("schema", "nf-md-spec/1")
            put("spec_digest", "a".repeat(64))
            put("tasks", buildJsonArray { add(task("T01", "SLT-01", false)) })
            put("bundle_markdown", "x")
        }
        val err = runCatching { PromptPackModel.parse(bad) }.exceptionOrNull()
        assertTrue(err is ModelException)
        assertEquals("NF-E-001", (err as ModelException).code)
    }

    @Test
    fun rejectsEmptyTasks() {
        assertNull(runCatching { PromptPackModel.parse(pack(emptyList(), "x")) }.getOrNull())
    }

    @Test
    fun rejectsMalformedJson() {
        assertNull(runCatching { PromptPackModel.parse("{oops") }.getOrNull())
    }
}
