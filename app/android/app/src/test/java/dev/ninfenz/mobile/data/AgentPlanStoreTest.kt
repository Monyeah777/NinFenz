package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentPlanStoreTest {
    private fun plan(id: String = "ap_keep", goal: String = "整理") = buildJsonObject {
        put("schema", "nf-agent-plan/1")
        put("id", id)
        put("goal", goal)
    }

    @Test
    fun saveListLoadDelete() {
        val dir = Files.createTempDirectory("nf-agent-plans").toFile()
        val store = AgentPlanStore(dir)
        store.save(plan(), now = 100)
        store.save(plan("ap_other", "导出"), now = 200)
        assertEquals(listOf("ap_other", "ap_keep"), store.list().map { it.id })
        assertEquals("整理", store.load("ap_keep")!!["goal"]!!.let { (it as kotlinx.serialization.json.JsonPrimitive).content })
        assertTrue(store.delete("ap_keep"))
        assertNull(store.load("ap_keep"))
    }

    @Test
    fun missingOrCorruptReturnsNull() {
        val dir = Files.createTempDirectory("nf-agent-plans-bad").toFile()
        val store = AgentPlanStore(dir)
        assertNull(store.load("nope"))
        java.io.File(store.dir().apply { mkdirs() }, "ap_bad.json").writeText("{bad", Charsets.UTF_8)
        assertNull(store.load("ap_bad"))
    }
}
