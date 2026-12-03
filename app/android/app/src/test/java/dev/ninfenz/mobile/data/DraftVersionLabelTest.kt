package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Test

class DraftVersionLabelTest {
    private fun draft() = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d_test")
        put("title", "测试草稿")
        put("lang", "zh")
        put("blocks", JsonArray(listOf(
            buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "正文") }
        )))
        put("digest", "0".repeat(64))
    }

    @Test
    fun renamePersistsAndClearsBackToDefault() {
        val dir = Files.createTempDirectory("nf-version-labels").toFile()
        val store = DraftVersionStore(dir)
        store.save(draft())
        store.save(draft())

        store.rename("d_test", "v_001", "初稿")
        val list = store.list("d_test")
        assertEquals("初稿", list.first { it.id == "v_001" }.label)
        assertEquals("v_002", list.first { it.id == "v_002" }.label)
        assertNotNull(store.load("d_test", "v_001"))

        // 新实例读同一份标签（文件即真源）
        assertEquals("初稿", DraftVersionStore(dir).list("d_test").first { it.id == "v_001" }.label)

        store.rename("d_test", "v_001", "  ")
        assertEquals("v_001", store.list("d_test").first { it.id == "v_001" }.label)
    }

    @Test
    fun labelIsTruncatedToFortyChars() {
        val dir = Files.createTempDirectory("nf-version-labels2").toFile()
        val store = DraftVersionStore(dir)
        store.save(draft())
        store.rename("d_test", "v_001", "名".repeat(60))
        assertEquals(40, store.list("d_test").first().label.length)
    }
}
