package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class TemplateCandidateStoreTest {
    @Test
    fun savesListsAndDeletesCandidate() {
        val dir = Files.createTempDirectory("nf-template-store").toFile()
        val store = TemplateCandidateStore(dir)
        val spec = buildJsonObject {
            put("id", "tpl-demo")
            put("title", "演示模板")
        }
        val file = store.save(spec)
        assertTrue(file.isFile)
        assertEquals(listOf(file), store.list())
        assertEquals("演示模板", store.titleOf(file))
        assertTrue(store.delete(file))
        assertTrue(store.list().isEmpty())
    }

    @Test
    fun changedContentBecomesNewRevisionAndKeepsHistory() {
        val dir = Files.createTempDirectory("nf-template-rev").toFile()
        val store = TemplateCandidateStore(dir)
        fun spec(title: String) = buildJsonObject {
            put("id", "tpl-rev"); put("title", title); put("version", "0.1.0")
        }
        val v1 = store.save(spec("第一版"))
        assertEquals(1, store.revisionOf(v1))

        // 相同内容：原地返回，不产生空修订
        assertEquals(v1, store.save(spec("第一版")))
        assertEquals(1, store.list().size)

        val v2 = store.save(spec("第二版"))
        assertEquals("内容变了要出新修订", 2, store.revisionOf(v2))
        assertEquals("两个版本都要保留", 2, store.list().size)
        assertTrue(store.list().any { it.name.endsWith("-r2.json") })

        val v3 = store.save(spec("第三版"))
        assertEquals(3, store.revisionOf(v3))
        assertEquals(3, store.list().size)
        assertEquals("最新修订应带最高版本号", v3, store.list().maxByOrNull { store.revisionOf(it) })
    }
}
