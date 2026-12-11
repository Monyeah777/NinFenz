package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 任务库：快照/轨迹/状态/保留 50；坏文件读不出不伪造。 */
class AgentTaskStoreTest {

    private fun plan(id: String = "ap_task"): JsonObject = buildJsonObject {
        put("schema", "nf-agent-plan/1")
        put("id", id)
        put("goal", "g")
        put("mode", "co_pilot")
        put("steps", kotlinx.serialization.json.buildJsonArray {
            add(buildJsonObject {
                put("id", "s1")
                put("tool", "read_draft")
                put("args", buildJsonObject { })
                put("effect", "read")
                put("risk", "R0")
                put("reversible", true)
            })
        })
        put("budget", buildJsonObject {
            put("max_steps", 1)
            put("max_tokens", 10)
            put("max_seconds", 10)
        })
        put("permissions", buildJsonObject {
            put("profile", "co_pilot")
            put("scopes", kotlinx.serialization.json.buildJsonArray { add(kotlinx.serialization.json.JsonPrimitive("draft")) })
        })
        put("status", "planned")
    }

    private fun snapshot(): Map<String, JsonObject> =
        mapOf("d1" to buildJsonObject { put("id", "d1"); put("title", "旧版") })

    @Test
    fun startLoadFinishRoundTrip() {
        val root = Files.createTempDirectory("nf-agent-task").toFile()
        val store = AgentTaskStore(root)
        val started = store.start(plan(), snapshot(), now = 1000)
        assertEquals("running", started.status)
        assertEquals(1000, started.createdAt)

        val trace = buildJsonObject { put("schema", "nf-agent-trace/2") }
        store.saveTrace("ap_task", trace)
        store.finish("ap_task", "done")

        val loaded = store.load("ap_task")!!
        assertEquals("done", loaded.status)
        assertEquals("旧版", loaded.snapshot["d1"]!!["title"]!!.jsonPrimitive.content)
        assertNotNull(store.trace("ap_task"))
        assertEquals(1, store.list().size)
    }

    @Test
    fun corruptPlanReturnsNull() {
        val root = Files.createTempDirectory("nf-agent-task-bad").toFile()
        val store = AgentTaskStore(root)
        store.dir("ap_bad").mkdirs()
        java.io.File(store.dir("ap_bad"), "plan.json").writeText("{broken", Charsets.UTF_8)
        assertNull(store.load("ap_bad"))
    }

    @Test
    fun pruneKeepsNewestNEvents() {
        val root = Files.createTempDirectory("nf-agent-task-prune").toFile()
        val store = AgentTaskStore(root)
        store.start(plan("ap_old"), snapshot(), now = 1000)
        store.start(plan("ap_new"), snapshot(), now = 2000)
        store.prune(keep = 1)
        val ids = store.list().map { it.planId }
        assertEquals(listOf("ap_new"), ids)
    }

    @Test
    fun planIdIsUsedAsSafeDirectoryName() {
        val root = Files.createTempDirectory("nf-agent-task-safe").toFile()
        val store = AgentTaskStore(root)
        store.start(plan("ap_../evil"), snapshot(), now = 1)
        val dirs = store.root().listFiles { f -> f.isDirectory }!!.map { it.name }
        assertTrue(dirs.none { it.contains("..") || it.contains("/") || it.contains("\\") })
    }
}
