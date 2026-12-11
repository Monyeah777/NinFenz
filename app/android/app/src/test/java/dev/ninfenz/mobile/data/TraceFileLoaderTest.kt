package dev.ninfenz.mobile.data

import java.nio.charset.StandardCharsets
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class TraceFileLoaderTest {
    private fun bytes(text: String): ByteArray = text.toByteArray(StandardCharsets.UTF_8)

    @Test
    fun decodesPlainJson() {
        val text = """{"schema":"nf-agent-trace/1"}"""
        assertEquals(text, TraceFileLoader.decode(bytes(text)))
    }

    @Test
    fun stripsUtf8Bom() {
        val body = """{"schema":"nf-agent-trace/1"}"""
        val withBom = byteArrayOf(0xEF.toByte(), 0xBB.toByte(), 0xBF.toByte()) + bytes(body)
        assertEquals(body, TraceFileLoader.decode(withBom))
    }

    @Test
    fun rejectsEmptyBlankAndOversized() {
        assertNull(TraceFileLoader.decode(ByteArray(0)))
        assertNull(TraceFileLoader.decode(bytes("   \n\t ")))
        assertNull(TraceFileLoader.decode(ByteArray(TraceFileLoader.MAX_BYTES + 1) { 'a'.code.toByte() }))
    }

    @Test
    fun rejectsInvalidUtf8AndBinary() {
        // 0xFF 在 UTF-8 里是非法起始字节：必须拒绝，而不是替换成 U+FFFD 继续解析。
        assertNull(TraceFileLoader.decode(byteArrayOf(0xFF.toByte(), 0xFE.toByte(), 0x00)))
        // 控制字符占比过高 → 视为误选的二进制文件。
        assertNull(TraceFileLoader.decode(ByteArray(40) { 0x01 }))
    }
    @Test
    fun encodeAppendsTrailingNewline() {
        val encoded = TraceFileLoader.encode("{\"a\":1}")
        assertEquals("{\"a\":1}" + "\n", String(encoded, StandardCharsets.UTF_8))
        assertEquals(0, TraceFileLoader.encode("").size)
    }

    @Test
    fun suggestNameUsesUtcTimestampAndSanitizesKind() {
        assertEquals("trace-19700101-000000.json", TraceFileLoader.suggestName("trace", 0L))
        assertEquals("a-b-c-19700101-000000.json", TraceFileLoader.suggestName("a b/c", 0L))
        assertEquals("trace-19700101-000000.json", TraceFileLoader.suggestName("  ", 0L))
    }

}
