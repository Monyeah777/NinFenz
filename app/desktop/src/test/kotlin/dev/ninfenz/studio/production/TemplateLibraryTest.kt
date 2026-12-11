package dev.ninfenz.studio.production

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class TemplateLibraryTest {
    @Test
    fun templatesAreUniqueAndNonEmpty() {
        val ids = TemplateLibrary.builtin.map { it.id }
        assertEquals(ids.size, ids.toSet().size)
        assertTrue(TemplateLibrary.builtin.all { it.title.isNotBlank() && it.starter.isNotBlank() })
        assertEquals("report", TemplateLibrary.byId("report")?.id)
        assertTrue(TemplateLibrary.byId("missing") == null)
    }
}
