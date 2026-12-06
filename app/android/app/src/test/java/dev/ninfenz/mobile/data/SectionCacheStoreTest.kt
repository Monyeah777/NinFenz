package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** B3 V2：节重算缓存（内容寻址：键变即失效，坏档 fail-open 到无缓存）。 */
class SectionCacheStoreTest {

    private fun dir(): File = Files.createTempDirectory("nf-section-cache").toFile()

    private fun block(id: String, text: String, type: String = "paragraph") = buildJsonObject {
        put("id", id); put("text", text); put("type", type)
    }

    @Test
    fun hitOnlyWhenInputDigestMatches() {
        val root = dir()
        val store = SectionCacheStore(root)
        val blocks = listOf(block("b_01", "甲"))
        val key = SectionCacheStore.digestOf("SEC-01", blocks, mapOf("SLT-01" to "值"))
        assertNull(store.get("d_1", "SEC-01", key))

        store.put("d_1", "SEC-01", SectionCacheStore.Entry(key, "# 新文", "旧", "新", true))
        val hit = store.get("d_1", "SEC-01", key)
        assertEquals("# 新文", hit?.markdown)
        assertEquals(true, hit?.outsideUnchanged)

        // 文本变 → 摘要变 → 失效
        val changed = SectionCacheStore.digestOf("SEC-01", listOf(block("b_01", "乙")), mapOf("SLT-01" to "值"))
        assertNull(store.get("d_1", "SEC-01", changed))
        // 槽位输入变 → 失效
        val slotChanged = SectionCacheStore.digestOf("SEC-01", blocks, mapOf("SLT-01" to "另一个值"))
        assertNull(store.get("d_1", "SEC-01", slotChanged))
        // 另一份草稿不共享缓存
        assertNull(store.get("d_2", "SEC-01", key))

        // 重新读盘仍在
        assertEquals("# 新文", SectionCacheStore(root).get("d_1", "SEC-01", key)?.markdown)
    }

    @Test
    fun corruptFileFailsOpen() {
        val root = dir()
        val store = SectionCacheStore(root)
        store.put("d_1", "SEC-01", SectionCacheStore.Entry("k", "m", null, null, true))
        File(File(root, "section-cache"), "d_1.json").writeText("{ 坏 json")
        assertNull(store.get("d_1", "SEC-01", "k"))
        // 坏档后仍可写入（不永久失效）
        store.put("d_1", "SEC-02", SectionCacheStore.Entry("k2", "m2", null, null, true))
        assertEquals("m2", store.get("d_1", "SEC-02", "k2")?.markdown)
    }

    @Test
    fun digestIsOrderAndContentSensitive() {
        val a = SectionCacheStore.digestOf("SEC-01", listOf(block("b_01", "甲"), block("b_02", "乙")), emptyMap())
        val b = SectionCacheStore.digestOf("SEC-01", listOf(block("b_02", "乙"), block("b_01", "甲")), emptyMap())
        assertTrue("块顺序影响成品，摘要必须不同", a != b)
        assertEquals(64, a.length)
    }
}
