package dev.ninfenz.mobile.data

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A1 V1：剪贴板历史（最近粘过的文本，去重、封顶、坏文件不炸）。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class ClipboardHistoryStoreTest {

    private fun store(dir: File, clock: () -> Long = { 1000L }) = ClipboardHistoryStore(dir, clock)

    @Test
    fun recordsNewestFirstAndDeduplicates() {
        var now = 1_000L
        val dir = File(System.getProperty("java.io.tmpdir"), "clip-${System.nanoTime()}")
        dir.mkdirs()
        val s = store(dir) { now }

        s.record("第一段")
        now = 2_000L
        val afterSecond = s.record("第二段")
        assertEquals(listOf("第二段", "第一段"), afterSecond.map { it.text })

        now = 3_000L
        val afterRepeat = s.record("第一段")
        assertEquals("重复内容提到最前、不重复存", listOf("第一段", "第二段"), afterRepeat.map { it.text })
        assertEquals(3_000L, afterRepeat.first().at)

        // 落盘后读回一致
        assertEquals(afterRepeat, store(dir) { now }.load())
    }

    @Test
    fun capsAtMaxEntries() {
        val dir = File(System.getProperty("java.io.tmpdir"), "clip-${System.nanoTime()}")
        dir.mkdirs()
        val s = store(dir)
        repeat(ClipboardHistoryStore.MAX + 5) { s.record("条目$it") }
        val loaded = s.load()
        assertEquals(ClipboardHistoryStore.MAX, loaded.size)
        assertEquals("条目${ClipboardHistoryStore.MAX + 4}", loaded.first().text)
    }

    @Test
    fun ignoresBlankAndOversizeAndCorruptFileFailsClosed() {
        val dir = File(System.getProperty("java.io.tmpdir"), "clip-${System.nanoTime()}")
        dir.mkdirs()
        val s = store(dir)
        assertEquals(emptyList<ClipboardHistoryStore.Entry>(), s.record("   "))
        assertTrue(s.record("x".repeat(ClipboardHistoryStore.MAX_CHARS + 1)).isEmpty())

        File(dir, "clipboard-history.json").writeText("{ 坏掉的 json")
        assertTrue(s.load().isEmpty())
        // 坏文件后仍能继续记录（不因坏档永久失效）
        assertEquals(listOf("恢复"), s.record("恢复").map { it.text })
    }

    @Test
    fun expiresAfterTtl() {
        var now = 1_000L
        val dir = File(System.getProperty("java.io.tmpdir"), "clip-${System.nanoTime()}")
        dir.mkdirs()
        val s = store(dir) { now }
        s.record("旧内容")
        now += ClipboardHistoryStore.TTL_MS + 1
        assertTrue("超过 30 天应清掉", s.load().isEmpty())
    }

    @Test
    fun skipsLikelySecretsAndPrivateKeys() {
        val dir = File(System.getProperty("java.io.tmpdir"), "clip-${System.nanoTime()}")
        dir.mkdirs()
        val s = store(dir)
        assertTrue(s.record("api_key = sk-abcdefghijklmnop1234").isEmpty())
        assertTrue(s.record("-----BEGIN PRIVATE KEY-----").isEmpty())
        assertTrue(s.record("ghp_abcdefghijklmnopqrstuvwxyz123456").isEmpty())
        assertTrue("普通文本仍可记录", s.record("普通正文").isNotEmpty())
    }
}
