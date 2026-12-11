package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** B3 V1：节锁定落盘（开/关、按草稿隔离、坏档 fail-closed）。 */
class SectionLockStoreTest {

    private fun dir(): File = Files.createTempDirectory("nf-locks").toFile()

    @Test
    fun togglesAndPersistsPerDraft() {
        val root = dir()
        val store = SectionLockStore(root)
        assertTrue(store.load("d1").isEmpty())

        assertEquals(setOf("s1"), store.toggle("d1", "s1"))
        assertEquals(setOf("s1", "s2"), store.toggle("d1", "s2"))
        assertEquals("另一份草稿不共享锁", emptySet<String>(), store.load("d2"))

        // 重新构造读回（落盘确定：按 id 排序）
        assertEquals(setOf("s1", "s2"), SectionLockStore(root).load("d1"))

        assertEquals(setOf("s1"), store.toggle("d1", "s2"))
        assertEquals(setOf("s1"), SectionLockStore(root).load("d1"))
        store.clear("d1")
        assertTrue(SectionLockStore(root).load("d1").isEmpty())
    }

    @Test
    fun corruptFileFailsClosedAndPathIsSanitized() {
        val root = dir()
        val store = SectionLockStore(root)
        store.toggle("d1", "s1")
        File(File(root, "section-locks"), "d1.json").writeText("{ 坏 json")
        assertTrue(store.load("d1").isEmpty())

        // 危险 draftId 只落成一个安全文件名，不逃出目录
        store.toggle("../../escape", "s1")
        val files = File(root, "section-locks").listFiles()?.map { it.name }.orEmpty()
        assertTrue(files.isNotEmpty())
        assertTrue(files.none { it.contains("/") || it.contains("\\") || it == ".." })
    }
}
