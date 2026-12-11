package dev.ninfenz.studio

import org.junit.Assert.assertEquals
import org.junit.Test

class BuildInfoTest {
    @Test
    fun versionComesFromSingleSource() {
        assertEquals("0.4.0", BuildInfo.version)
        assertEquals("preview.2", BuildInfo.preview)
        assertEquals("0.4.0-preview.2", BuildInfo.display)
    }
}
