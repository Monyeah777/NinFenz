package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** C6 V1：分享历史与撤回（只删自己的产物，不发出去的文本不假装撤回）。 */
class ShareHistoryStoreTest {

    private fun store(): Triple<ShareHistoryStore, File, File> {
        val root = Files.createTempDirectory("nf-share-history").toFile()
        val shared = File(root, "shared").apply { mkdirs() }
        return Triple(ShareHistoryStore(root, shared) { 1_000L }, root, shared)
    }

    @Test
    fun recordsAndUndoesLatestFileShare() {
        val (history, _, shared) = store()
        val card = File(shared, "card.png").apply { writeText("png") }
        history.record("card", "雨夜", card.absolutePath)
        history.record("file", "雨夜", File(shared, "nf.md").apply { writeText("md") }.absolutePath)

        val undone = history.undoLast()
        assertEquals("file", undone?.kind)
        assertFalse(File(shared, "nf.md").exists())
        assertEquals(1, history.load().size)
        assertTrue("卡片文件不在撤回范围（只撤最近一次）", card.exists())
    }

    @Test
    fun neverDeletesFilesOutsideSharedDir() {
        val (history, root, _) = store()
        val outside = File(root, "outside.txt").apply { writeText("keep") }
        history.record("file", "外部", outside.absolutePath)
        history.undoLast()
        assertTrue("产物目录外的文件绝不能被删", outside.exists())
        // 记录仍要移除（撤回的是这次分享本身）
        assertEquals(0, history.load().size)
    }

    @Test
    fun textSharesAreNotUndoableAndCapIsEnforced() {
        val (history, _, shared) = store()
        history.record("text", "只有文本", null)
        assertNull("没有文件产物的分享无法撤回", history.undoLast())

        repeat(ShareHistoryStore.MAX + 5) { i ->
            history.record("file", "第${i}次", File(shared, "f$i.md").apply { writeText("x") }.absolutePath)
        }
        assertEquals(ShareHistoryStore.MAX, history.load().size)
    }
}
