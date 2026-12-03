package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DraftCatalogTest {
    private fun draft(id: String, title: String, blocks: Int): String = """
        {"schema":"nf-draft/1","id":"$id","title":"$title","lang":"zh",
         "blocks":[${(1..blocks).joinToString(",") { """{"id":"b_0$it","type":"paragraph","text":"x"}""" }}],
         "digest":"${"0".repeat(64)}"}
    """.trimIndent()

    private fun put(root: File, id: String, title: String, blocks: Int, modified: Long): File {
        val folder = File(File(root, "drafts"), id)
        folder.mkdirs()
        val file = File(folder, "draft.json")
        file.writeText(draft(id, title, blocks), Charsets.UTF_8)
        file.setLastModified(modified)
        return file
    }

    @Test
    fun recentSortsByModifiedAndSkipsBroken() {
        val root = Files.createTempDirectory("nf-draft-library").toFile()
        put(root, "d_old", "旧草稿", 2, 1_000L)
        put(root, "d_new", "新草稿", 3, 9_000L)
        File(File(root, "drafts/d_broken").apply { mkdirs() }, "draft.json").apply {
            writeText("{not json", Charsets.UTF_8)
        }
        File(File(root, "drafts/d_empty").apply { mkdirs() }, "draft.json").apply {
            writeText("""{"schema":"nf-draft/1","id":"d_empty","title":"空","lang":"zh","blocks":[],"digest":"${"0".repeat(64)}"}""", Charsets.UTF_8)
        }

        val recent = DraftCatalog(root).recent()
        assertEquals(listOf("d_new", "d_old"), recent.map { it.id })
        assertEquals("新草稿", recent[0].title)
        assertEquals(3, recent[0].blockCount)
    }

    @Test
    fun limitCapsResultAndMissingDirIsEmpty() {
        val root = Files.createTempDirectory("nf-draft-library-2").toFile()
        assertTrue(DraftCatalog(root).recent().isEmpty())
        repeat(4) { i -> put(root, "d_$i", "草稿 $i", 1, 1_000L + i) }
        assertEquals(2, DraftCatalog(root).recent(limit = 2).size)
        assertEquals(4, DraftCatalog(root).recent(limit = 10).size)
    }
}
