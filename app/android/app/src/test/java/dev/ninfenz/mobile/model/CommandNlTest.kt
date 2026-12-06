package dev.ninfenz.mobile.model

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** C8 V1：一句话 → 命令 id（离线规则、可解释、不猜）。 */
class CommandNlTest {
    @Test
    fun resolvesCommonPhrases() {
        assertEquals("search", CommandNl.resolve("帮我搜索灯"))
        assertEquals("export_center", CommandNl.resolve("导出成 docx"))
        assertEquals("templates", CommandNl.resolve("用模板建稿"))
        assertEquals("nf_doc_merge", CommandNl.resolve("合并两稿"))
        assertEquals("settings", CommandNl.resolve("打开设置"))
        assertEquals("import", CommandNl.resolve("导入素材"))
    }

    @Test
    fun moreSpecificRuleWins() {
        assertEquals("export_center", CommandNl.resolve("写完导出"))
        assertEquals("quick", CommandNl.resolve("快速写一段"))
    }

    @Test
    fun unknownDoesNotGuess() {
        assertNull(CommandNl.resolve("夜里的灯灭了"))
        assertNull(CommandNl.resolve("   "))
    }
}
