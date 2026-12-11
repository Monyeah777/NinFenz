package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LinkedDraftResolverTest {

    private fun draft(id: String, projectId: String?, blocks: Int = 2): String {
        val blockRows = (1..blocks).joinToString(",") {
            "{\"id\":\"b_0$it\",\"type\":\"paragraph\",\"text\":\"第 $it 段\"}"
        }
        val project = if (projectId == null) "" else ",\"project_id\":\"$projectId\""
        return "{\"schema\":\"nf-draft/1\",\"id\":\"$id\"$project,\"title\":\"t\",\"lang\":\"zh\"," +
            "\"blocks\":[$blockRows],\"digest\":\"" + "a".repeat(64) + "\"}"
    }

    private fun writeDraft(root: File, id: String, json: String) {
        val dir = File(File(root, "drafts"), id)
        dir.mkdirs()
        File(dir, "draft.json").writeText(json, Charsets.UTF_8)
    }

    @Test
    fun resolvesThroughIndex() {
        val root = Files.createTempDirectory("nf-linked-draft").toFile()
        writeDraft(root, "d_01", draft("d_01", "p_01", blocks = 3))
        DraftIndex(root).put("p_01", DraftIndex.Entry("d_01", "a".repeat(64), "drafts/d_01/draft.json"))

        val link = LinkedDraftResolver.resolve(root, "p_01")
        assertEquals("d_01", link?.draftId)
        assertEquals(3, link?.blockCount)
        assertEquals("a".repeat(64), link?.digest)
    }

    @Test
    fun rebuildsWhenIndexMissing() {
        val root = Files.createTempDirectory("nf-linked-draft-rebuild").toFile()
        writeDraft(root, "d_02", draft("d_02", "p_02", blocks = 1))

        val link = LinkedDraftResolver.resolve(root, "p_02")
        assertEquals("d_02", link?.draftId)
        assertEquals(1, link?.blockCount)
        // 兜底重建会落盘索引，后续读取走索引。
        assertEquals("d_02", DraftIndex(root).load()["p_02"]?.draftId)
    }

    @Test
    fun rejectsMismatchedProjectOrMissingFile() {
        val root = Files.createTempDirectory("nf-linked-draft-mismatch").toFile()
        writeDraft(root, "d_03", draft("d_03", "p_other"))
        DraftIndex(root).put("p_03", DraftIndex.Entry("d_03", "a".repeat(64), "drafts/d_03/draft.json"))
        assertNull(LinkedDraftResolver.resolve(root, "p_03"))

        DraftIndex(root).put("p_04", DraftIndex.Entry("d_04", "a".repeat(64), "drafts/d_04/draft.json"))
        assertNull(LinkedDraftResolver.resolve(root, "p_04"))
    }

    @Test
    fun unboundDraftIsNotLinked() {
        val root = Files.createTempDirectory("nf-linked-draft-unbound").toFile()
        writeDraft(root, "d_05", draft("d_05", null))
        DraftIndex(root).put("p_05", DraftIndex.Entry("d_05", "a".repeat(64), "drafts/d_05/draft.json"))
        assertNull(LinkedDraftResolver.resolve(root, "p_05"))
    }
}
