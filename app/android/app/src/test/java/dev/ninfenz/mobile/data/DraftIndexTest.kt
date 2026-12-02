package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DraftIndexTest {
    @Test
    fun putGetAndRemove() {
        val dir = Files.createTempDirectory("nf-draft-index").toFile()
        val idx = DraftIndex(dir)
        idx.put("project-a", DraftIndex.Entry("d_01", "a".repeat(64), "drafts/d_01/draft.json"))
        assertEquals("d_01", idx.load()["project-a"]?.draftId)
        assertTrue(idx.remove("project-a"))
        assertTrue(idx.load().isEmpty())
    }

    @Test
    fun rebuildScansDrafts() {
        val dir = Files.createTempDirectory("nf-draft-index-2").toFile()
        val d = java.io.File(dir, "drafts/d_01").apply { mkdirs() }
        java.io.File(d, "draft.json").writeText(
            """{"schema":"nf-draft/1","id":"d_01","project_id":"p_01","title":"t","lang":"zh","blocks":[{"id":"b_01","type":"paragraph","text":"x"}],"digest":"${"0".repeat(64)}"}""",
            Charsets.UTF_8
        )
        val projects = DraftIndex(dir).rebuild()
        assertEquals("d_01", projects["p_01"]?.draftId)
        assertEquals("drafts/d_01/draft.json", projects["p_01"]?.path)
    }
}
