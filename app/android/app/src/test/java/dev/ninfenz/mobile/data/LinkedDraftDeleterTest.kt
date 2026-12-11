package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LinkedDraftDeleterTest {

    private fun draftJson(id: String, projectId: String, blocks: Int = 1): String {
        val rows = (1..blocks).joinToString(",") {
            "{\"id\":\"b_0$it\",\"type\":\"paragraph\",\"text\":\"x\"}"
        }
        return "{\"schema\":\"nf-draft/1\",\"id\":\"$id\",\"project_id\":\"$projectId\",\"title\":\"t\"," +
            "\"lang\":\"zh\",\"blocks\":[$rows],\"digest\":\"" + "a".repeat(64) + "\"}"
    }

    private fun writeDraft(root: File, id: String, projectId: String) {
        val dir = File(File(root, "drafts"), id)
        dir.mkdirs()
        File(dir, "draft.json").writeText(draftJson(id, projectId), Charsets.UTF_8)
        DraftIndex(root).put(
            projectId,
            DraftIndex.Entry(id, "a".repeat(64), "drafts/$id/draft.json")
        )
    }

    @Test
    fun deletesLinkedDraftAndIndex() {
        val root = Files.createTempDirectory("nf-draft-del").toFile()
        writeDraft(root, "d_01", "project-a")
        val result = LinkedDraftDeleter.delete(root, "project-a")
        assertEquals("d_01", result.draftId)
        assertTrue(result.deleted)
        assertFalse(File(File(root, "drafts"), "d_01").exists())
        assertTrue(DraftIndex(root).load().isEmpty())
    }

    @Test
    fun unlinkKeepsDraftFile() {
        val root = Files.createTempDirectory("nf-draft-unlink").toFile()
        writeDraft(root, "d_02", "project-b")
        LinkedDraftDeleter.unlink(root, "project-b")
        assertTrue(File(File(root, "drafts/d_02"), "draft.json").isFile)
        assertTrue(DraftIndex(root).load().isEmpty())
    }

    @Test
    fun missingLinkIsSafe() {
        val root = Files.createTempDirectory("nf-draft-missing").toFile()
        val result = LinkedDraftDeleter.delete(root, "project-c")
        assertEquals(null, result.draftId)
        assertFalse(result.deleted)
        assertTrue(DraftIndex(root).load().isEmpty())
    }

    @Test
    fun hostileDraftIdIsNotFollowed() {
        val root = Files.createTempDirectory("nf-draft-hostile").toFile()
        val outside = File(root, "keep-me.txt").apply { writeText("keep") }
        DraftIndex(root).put(
            "project-d",
            DraftIndex.Entry("../../keep-me.txt", "a".repeat(64), "../../keep-me.txt")
        )
        val result = LinkedDraftDeleter.delete(root, "project-d")
        assertFalse(result.deleted)
        assertTrue(outside.isFile)
        assertTrue(DraftIndex(root).load().isEmpty())
    }
}
