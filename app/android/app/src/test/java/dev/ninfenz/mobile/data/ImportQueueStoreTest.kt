package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A1 V2：导入离线队列（失败项落盘/重试替换/坏文件跳过）。 */
class ImportQueueStoreTest {

    private fun store(): ImportQueueStore {
        val dir = Files.createTempDirectory("nf-import-queue").toFile()
        var tick = 1_000L
        return ImportQueueStore(dir) { tick++ }
    }

    @Test
    fun persistsFailuresAndClearsWhenEmpty() {
        val store = store()
        assertTrue(store.load().isEmpty())
        store.replace(
            listOf("content://a" to "a.txt", "content://b" to "b.txt"),
            listOf("坏文件", null)
        )
        val entries = store.load()
        assertEquals(1, entries.size)
        assertEquals("content://a", entries[0].uri)
        assertEquals("坏文件", entries[0].error)

        store.replace(listOf("content://a" to "a.txt"), listOf(null))
        assertTrue("全部成功后队列应清空", store.load().isEmpty())
    }

    @Test
    fun capsEntriesAndIgnoresCorruptFile() {
        val store = store()
        store.save((1..ImportQueueStore.MAX + 5).map { i ->
            ImportQueueStore.Entry("content://$i", "f$i", "err", i.toLong())
        })
        assertEquals(ImportQueueStore.MAX, store.load().size)

        val dir = Files.createTempDirectory("nf-import-queue-corrupt").toFile()
        java.io.File(dir, "import-queue.json").writeText("{bad", Charsets.UTF_8)
        assertTrue(ImportQueueStore(dir).load().isEmpty())
    }
}
