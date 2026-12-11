package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class UnifiedLibraryTest {
    private val digest = "a".repeat(64)

    private fun dir(): File = Files.createTempDirectory("nf-unified-lib").toFile()

    private fun seedDraft(root: File, id: String, title: String) {
        val folder = File(root, "drafts/$id").apply { mkdirs() }
        File(folder, "draft.json").writeText(
            """{"schema":"nf-draft/1","id":"$id","title":"$title","lang":"zh","blocks":[{"id":"b_01","type":"paragraph","text":"正文"}],"digest":"0"}""",
            Charsets.UTF_8
        )
    }

    private fun seedProject(root: File, id: String, title: String) {
        val projects = File(root, "projects").apply { mkdirs() }
        File(projects, "$id.nfproject.json").writeText(
            """
            {"schema":"nf-project/1","id":"$id","title":"$title",
             "refs":{"base_pack":{"id":"pk-demo","version":"1.0.0","tree":"$digest"},
                     "protocol":{"id":"protocol-demo","version":"1.0.0","digest":"$digest"},
                     "graph":{"id":"graph-demo","version":"1.0.0","digest":"$digest"},
                     "spec":{"id":"spec-demo","version":"1.0.0","digest":"$digest"}},
             "status":"draft","review":{"state":"pending"},"history":[]}
            """.trimIndent(),
            Charsets.UTF_8
        )
    }

    private fun fixture(): File {
        val root = dir()
        seedDraft(root, "d_alpha", "阿尔法草稿")
        seedDraft(root, "d_beta", "贝塔草稿")
        seedProject(root, "proj-one", "项目一")
        AssetStore(root).putText("素材甲", "素材正文")
        val exported = File(root, "exports").apply { mkdirs() }
        val file = File(exported, "result.md").apply { writeText("# 成品") }
        ExportHistoryStore(root).record("md", file, "b".repeat(64))
        return root
    }

    @Test
    fun itemsCoverAllKindsWithNamespacedIds() {
        val root = fixture()
        val items = UnifiedLibrary(root).items()
        val kinds = items.map { it.kind }.toSet()
        assertTrue(LibraryKind.DRAFT in kinds)
        assertTrue(LibraryKind.PROJECT in kinds)
        assertTrue(LibraryKind.ASSET in kinds)
        assertTrue(LibraryKind.PRODUCT in kinds)
        assertTrue(items.any { it.id == "draft:d_alpha" })
        assertTrue(items.any { it.id == "project:proj-one" })
        assertTrue(items.all { it.id.substringBefore(':') == it.kind.wire })
    }

    @Test
    fun searchFiltersByTitleAndEmptyQueryReturnsAll() {
        val root = fixture()
        val library = UnifiedLibrary(root)
        val items = library.items()
        assertEquals(items.size, library.search(items, "").size)
        val hits = library.search(items, "贝塔")
        assertEquals(1, hits.size)
        assertEquals("draft:d_beta", hits[0].id)
        assertTrue(library.search(items, "不存在").isEmpty())
    }

    @Test
    fun favoritesAndTagsPersist() {
        val root = fixture()
        val library = UnifiedLibrary(root)
        assertTrue(library.toggleFavorite("draft:d_alpha"))
        assertTrue(library.isFavorite("draft:d_alpha"))
        assertTrue(UnifiedLibrary(root).isFavorite("draft:d_alpha"))
        library.toggleFavorite("draft:d_alpha")
        assertTrue(!library.isFavorite("draft:d_alpha"))

        library.addTag("draft:d_alpha", "开篇")
        library.addTag("draft:d_alpha", "开篇")
        assertEquals(listOf("开篇"), library.tagsOf("draft:d_alpha"))
        library.removeTag("draft:d_alpha", "开篇")
        assertTrue(library.tagsOf("draft:d_alpha").isEmpty())
    }

    @Test
    fun thousandDraftsAreIndexedAndSearchable() {
        val root = dir()
        repeat(1000) { index ->
            seedDraft(root, "d_%04d".format(index), "草稿 %04d".format(index))
        }
        val library = UnifiedLibrary(root)
        val items = library.items()
        assertEquals(1000, items.size)
        val hits = library.search(items, "草稿 0999")
        assertEquals(1, hits.size)
        assertEquals("draft:d_0999", hits[0].id)
    }
}
