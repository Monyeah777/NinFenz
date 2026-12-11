package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class ContentAssetStoreTest {
    @get:Rule
    val tmp = TemporaryFolder()

    @Test
    fun savesListsAndIsIdempotent() {
        val store = ContentAssetStore(tmp.root)
        val first = store.save("phrase", "不是不想换，是这个月真没预算。", listOf("用户原话"), "p1")
        val again = store.save("phrase", "不是不想换，是这个月真没预算。")
        assertEquals(first.id, again.id)
        assertEquals(1, store.list().size)
        assertEquals("phrase", store.list()[0].kind)
        assertEquals(listOf("用户原话"), store.list()[0].tags)
    }

    @Test
    fun statsCountsByKindAndWeek() {
        val store = ContentAssetStore(tmp.root)
        store.save("snippet", "结构段 A")
        store.save("structure", "结论 → 论据 → 动作")
        val stats = store.stats()
        assertEquals(2, stats.total)
        assertEquals(1, stats.byKind["snippet"])
        assertEquals(2, stats.thisWeek)
    }

    @Test
    fun deleteRemovesAsset() {
        val store = ContentAssetStore(tmp.root)
        val a = store.save("snippet", "待删除片段")
        store.delete(a.id)
        assertTrue(store.list().isEmpty())
    }

    @Test
    fun blankTextRejected() {
        val store = ContentAssetStore(tmp.root)
        val err = runCatching { store.save("snippet", "   ") }.exceptionOrNull()
        assertTrue(err is IllegalArgumentException)
    }

    @Test
    fun brokenFileSkipped() {
        val store = ContentAssetStore(tmp.root)
        store.save("snippet", "正常片段")
        java.io.File(tmp.root, "content-assets").mkdirs()
        java.io.File(tmp.root, "content-assets/broken.json").writeText("{oops")
        assertEquals(1, store.list().size)
    }
}
