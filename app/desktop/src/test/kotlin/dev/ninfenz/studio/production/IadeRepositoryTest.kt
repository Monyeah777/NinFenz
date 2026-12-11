package dev.ninfenz.studio.production

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeRepositoryTest {
    @Test
    fun deleteWritesTombstoneAndReimportClearsIt() {
        val home = File.createTempFile("nf-iade-tomb-", "").apply { delete(); mkdirs() }
        val repo = IadeRepository(home)
        val source = IadeSource("src", "a.md", "a".repeat(64), "b".repeat(64), "2026-12-08T00:00:00Z")
        val doc = IadeDocument("src", "a.md", "正文")
        val meta = IadeDocumentMeta("src", "src", "a.md", "b".repeat(64), "2026-12-08T00:00:00Z")
        repo.insertImported(source, doc, meta, listOf(IadeBlock("b1", "paragraph", "正文")))
        assertTrue(repo.deleteDocument("src"))
        assertTrue(repo.tombstones().contains("document" to "src"))
        repo.insertImported(source, doc, meta, listOf(IadeBlock("b1", "paragraph", "正文")))
        assertTrue(repo.tombstones().none { it == "document" to "src" })
        repo.close()
    }

    @Test
    fun indexesTenThousandBlocksAndSearches() {
        val home = File.createTempFile("nf-iade-repo-", "").apply { delete(); mkdirs() }
        val repo = IadeRepository(home)
        val source = IadeSource("src", "big.md", "a".repeat(64), "b".repeat(64), "2026-12-08T00:00:00Z", "cleared", "A")
        val doc = IadeDocument("src", "big.md", "")
        val meta = IadeDocumentMeta("src", "src", "big.md", "b".repeat(64), "2026-12-08T00:00:00Z")
        val blocks = (1..10_000).map { IadeBlock("b$it", "paragraph", "term$it 市场规模 $it") }
        val start = System.nanoTime()
        repo.insertImported(source, doc, meta, blocks)
        val elapsedMs = (System.nanoTime() - start) / 1_000_000
        assertEquals(10_000, repo.blocks("src").size)
        assertTrue("10k 块导入应在预算内（实测 ${elapsedMs}ms）", elapsedMs < 5000)
        assertTrue(repo.search("term9999").isNotEmpty())
        assertEquals("src", repo.searchHits("term9999").first().documentId)
        repo.close()
    }
}
