package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** C2 V2：编辑器面板/滚动位置按草稿持久化（只存位置，不存正文）。 */
class EditorUiStateStoreTest {

    private fun store(): Pair<EditorUiStateStore, java.io.File> {
        val dir = Files.createTempDirectory("nf-editor-ui").toFile()
        return EditorUiStateStore(dir) to dir
    }

    @Test
    fun savesAndLoadsPaneAndScrollPerDraft() {
        val (store, _) = store()
        assertNull(store.load("d1"))
        store.save("d1", "FIND", 12)
        store.save("d2", "BODY", 0)
        val d1 = store.load("d1")!!
        assertEquals("FIND", d1.pane)
        assertEquals(12, d1.scrollIndex)
        assertEquals("BODY", store.load("d2")!!.pane)
    }

    @Test
    fun negativeScrollIsClampedAndClearRemoves() {
        val (store, _) = store()
        store.save("d1", "BODY", -5)
        assertEquals(0, store.load("d1")!!.scrollIndex)
        store.clear("d1")
        assertNull(store.load("d1"))
    }

    @Test
    fun capsEntriesAndIgnoresCorruptFile() {
        val (store, dir) = store()
        repeat(EditorUiStateStore.MAX + 10) { i -> store.save("d$i", "BODY", i) }
        val raw = java.io.File(dir, "editor-ui.json").readText(Charsets.UTF_8)
        assertTrue("超上限应淘汰旧条目", raw.contains("\"d" + (EditorUiStateStore.MAX + 9) + "\""))
        assertTrue("最旧条目应被淘汰", !raw.contains("\"d0\""))

        java.io.File(dir, "editor-ui.json").writeText("{not json", Charsets.UTF_8)
        assertNull("坏文件不抛、返回空", store.load("d$EditorUiStateStore.MAX"))
        store.save("d_ok", "BODY", 1)
        assertEquals(1, store.load("d_ok")!!.scrollIndex)
    }
}
