package dev.ninfenz.mobile.share

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class InboxStoreTest {
    private fun payload(text: String): SharePayload = SharePayload(
        kind = SharePayloadParser.KIND_SEND,
        mime = "text/plain",
        items = listOf(SharedItem(null, text, "text/plain", null)),
        processText = null
    )

    @Test
    fun enqueueDeduplicatesAndPersists() {
        val dir = Files.createTempDirectory("nf-inbox").toFile()
        val store = InboxStore(dir)
        store.enqueue(payload("hello"))
        store.enqueue(payload("hello"))
        store.enqueue(payload("world"))
        val entries = store.load()
        assertEquals(2, entries.size)
        assertEquals("world", entries.first().payload.items.first().text)
    }

    @Test
    fun removeAndClear() {
        val dir = Files.createTempDirectory("nf-inbox-remove").toFile()
        val store = InboxStore(dir)
        store.enqueue(payload("a"))
        val id = store.load().first().id
        store.remove(id)
        assertEquals(0, store.load().size)
        store.enqueue(payload("b"))
        store.clear()
        assertEquals(0, store.load().size)
    }

    @Test
    fun copyWithLimitStopsAtLimit() {
        val store = InboxStore(Files.createTempDirectory("nf-inbox-cap").toFile(), maxItemBytes = 16)
        val big = java.io.ByteArrayInputStream(ByteArray(64) { 1 })
        val out = java.io.ByteArrayOutputStream()
        assertNull("超限必须返回 null（调用方据此删文件）", store.copyWithLimit(big, out, 16))
    }

    @Test
    fun copyWithLimitAcceptsExactlyLimit() {
        val store = InboxStore(Files.createTempDirectory("nf-inbox-cap2").toFile(), maxItemBytes = 16)
        val exact = java.io.ByteArrayInputStream(ByteArray(16) { 2 })
        val out = java.io.ByteArrayOutputStream()
        val n = store.copyWithLimit(exact, out, 16)
        assertEquals(16L, n)
        assertEquals(16, out.size())
    }

    @Test
    fun idsDoNotCollideWithinSameMillisecond() {
        val store = InboxStore(Files.createTempDirectory("nf-inbox-cap3").toFile())
        val payload = SharePayload(
            kind = SharePayloadParser.KIND_SEND, mime = "text/plain",
            items = listOf(SharedItem(uri = null, text = "同一毫秒内连续两次", mime = "text/plain", name = null)),
            processText = null
        )
        store.enqueue(payload.copy(items = listOf(SharedItem(null, "第一条", "text/plain", null))))
        store.enqueue(payload.copy(items = listOf(SharedItem(null, "第二条", "text/plain", null))))
        val ids = store.load().map { it.id }
        assertEquals("同毫秒入队也必须拿到不同 id", ids.size, ids.distinct().size)
    }
}
