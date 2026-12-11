package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Test

class BilingualCheckTest {
    @Test
    fun countsTranslatedBlocks() {
        assertEquals(2 to 3, BilingualCheck.translated(mapOf("b1" to "x", "b2" to " ", "b3" to "y"), 3))
        assertEquals(0 to 0, BilingualCheck.translated(emptyMap(), 0))
    }

    @Test
    fun reportsMissingGlossaryTerms() {
        assertEquals(listOf("主角"), BilingualCheck.missingTerms("The hero walks in.", listOf("主角")))
        assertEquals(emptyList<String>(), BilingualCheck.missingTerms("主角走进来", listOf("主角")))
    }
}
