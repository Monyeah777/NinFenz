package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ShareRedactorTest {
    @Test
    fun stripsCommentsAndSourceLines() {
        val input = "# 标题\n\n<!-- source: p1 -->\n\n正文\n\nsource: C:\\secret.md\n\n尾"
        val out = ShareRedactor.redact(input)
        assertFalse(out.contains("<!--"))
        assertFalse(out.contains("secret.md"))
        assertEquals("# 标题\n\n正文\n\n尾", out)
    }

    @Test
    fun masksAbsolutePathsAndSecrets() {
        val input = "见 /data/user/0/dev.ninfenz.mobile/files/a.md 与 C:\\Users\\mon\\secret.md\n\n" +
            "file:///sdcard/x.md\n\ntoken: Bearer abcdefghijklmnopqrst\n\n结尾"
        val out = ShareRedactor.redact(input)
        assertFalse(out.contains("/data/user/0"))
        assertFalse(out.contains("secret.md"))
        assertFalse(out.contains("sdcard/x.md"))
        assertFalse(out.contains("abcdefghijklmnopqrst"))
        assertTrue(out.contains(ShareRedactor.PATH_MASK))
        assertTrue(out.contains(ShareRedactor.SECRET_MASK))
        assertTrue(out.contains("结尾"))
    }

    @Test
    fun plainProseIsUnchanged() {
        val input = "# 标题\n\n正文里提到 /usr 这种词不算路径，因为缺了目录段。"
        val out = ShareRedactor.redact(input)
        assertEquals(input, out)
        assertTrue(ShareRedactor.sensitiveHits(input).isEmpty())
    }

    @Test
    fun reportsSensitiveCategories() {
        val hits = ShareRedactor.sensitiveHits(
            "<!-- x -->\nsource: a\n见 /data/x/y\nsk-abcdefghijklmnop"
        )
        assertTrue(hits.contains("comment"))
        assertTrue(hits.contains("source"))
        assertTrue(hits.contains("path"))
        assertTrue(hits.contains("secret"))
    }
}
