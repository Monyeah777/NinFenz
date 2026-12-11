package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A10 V1：本机翻译记忆（精确命中、按语言隔离、覆盖与上限）。 */
class TranslationMemoryTest {

    private fun memory(): TranslationMemory {
        val dir = Files.createTempDirectory("nf-tm").toFile()
        var tick = 1_000L
        return TranslationMemory(dir) { tick++ }
    }

    @Test
    fun remembersAndLooksUpExactSentencePerLanguage() {
        val tm = memory()
        assertNull(tm.lookup("夜里的灯灭了。", "en"))
        tm.remember("夜里的灯灭了。", "The lamp went out.", "en")
        assertEquals("The lamp went out.", tm.lookup("夜里的灯灭了。", "en"))
        assertNull("不同目标语言不串", tm.lookup("夜里的灯灭了。", "ja"))
        assertNull("近似句子不当确定翻译", tm.lookup("夜里的灯灭了", "en").takeIf {
            it == "The lamp went out."
        })
        // 规范化空白后仍命中
        assertEquals("The lamp went out.", tm.lookup("  夜里的灯灭了。  ", "en"))
    }

    @Test
    fun duplicateSourceOverwritesAndBlankIsIgnored() {
        val tm = memory()
        tm.remember("灯灭了。", "第一版", "en")
        tm.remember("灯灭了。", "第二版", "en")
        assertEquals("第二版", tm.lookup("灯灭了。", "en"))
        assertEquals(1, tm.load().size)

        assertNull(tm.remember("灯。", "", "en"))
        assertNull(tm.remember("灯。", "ok", ""))
        assertNull(tm.remember("  ", "x", "en"))
        assertEquals(1, tm.load().size)
    }

    @Test
    fun capAndClear() {
        val tm = memory()
        repeat(TranslationMemory.MAX + 10) { i ->
            tm.remember("第${i}句", "s$i", "en")
        }
        assertEquals(TranslationMemory.MAX, tm.load().size)
        tm.clear()
        assertTrue(tm.load().isEmpty())
    }
}
