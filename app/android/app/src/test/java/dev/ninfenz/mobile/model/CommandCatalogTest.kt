package dev.ninfenz.mobile.model

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CommandCatalogTest {
    @Test
    fun catalogHasAtLeastTwentyRunableCommandsOutsideAudit() {
        val all = CommandCatalog.ALL
        assertTrue("目录至少 20 条", all.size >= 20)
        val normal = all.filter { !it.auditOnly }
        assertTrue("非审计构建也有 20 条可键盘完成（实际 ${normal.size}）", normal.size >= 20)
    }

    @Test
    fun idsAreUnique() {
        val ids = CommandCatalog.ALL.map { it.id }
        assertEquals(ids.size, ids.toSet().size)
    }
}
