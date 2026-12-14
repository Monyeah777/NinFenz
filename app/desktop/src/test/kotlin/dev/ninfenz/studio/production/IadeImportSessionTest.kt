package dev.ninfenz.studio.production

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class IadeImportSessionTest {
    private val source = IadeSource("a".repeat(64), "a.md", "b".repeat(64), "c".repeat(64), "t")

    @Test
    fun followsStageTransitions() {
        val s = IadeImportSession()
        assertEquals(IadeImportSession.Stage.EMPTY, s.stage)
        s.open(source)
        assertEquals(IadeImportSession.Stage.SOURCE, s.stage)
        s.preview(); assertEquals(IadeImportSession.Stage.PREVIEW, s.stage)
        s.mapping(); assertEquals(IadeImportSession.Stage.MAPPING, s.stage)
        s.draft(); assertEquals(IadeImportSession.Stage.DRAFT, s.stage)
        s.reset(); assertEquals(IadeImportSession.Stage.EMPTY, s.stage)
    }

    @Test
    fun rejectsIllegalTransitions() {
        val s = IadeImportSession()
        assertThrows(IllegalArgumentException::class.java) { s.preview() }
        s.open(source)
        assertThrows(IllegalArgumentException::class.java) { s.mapping() }
    }
}
