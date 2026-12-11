package dev.ninfenz.mobile.data

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SafeLinkTest {
    @Test
    fun allowsWebAndRelativeOnly() {
        assertTrue(SafeLink.allowed("https://example.com"))
        assertTrue(SafeLink.allowed("mailto:a@b.c"))
        assertTrue(SafeLink.allowed("../a.md"))
        assertTrue(SafeLink.allowed("#a"))
        assertFalse(SafeLink.allowed("javascript:alert(1)"))
        assertFalse(SafeLink.allowed("file:///etc/passwd"))
        assertFalse(SafeLink.allowed("data:text/html,x"))
        assertTrue(SafeLink.allowedImage("data:image/png;base64,AA"))
    }

    @Test
    fun rejectsSvgDataImagesBecauseTheyCanCarryScript() {
        assertFalse("SVG 可内嵌脚本，导出成 HTML 就会跑", SafeLink.allowedImage("data:image/svg+xml;base64,PHN2Zz4="))
        assertFalse(SafeLink.allowedImage("DATA:image/svg+xml,<svg onload=alert(1)>"))
        assertTrue("普通位图仍放行", SafeLink.allowedImage("data:image/png;base64,AA"))
        assertFalse("非图片 data: 一律拒", SafeLink.allowedImage("data:text/html,x"))
    }
}
