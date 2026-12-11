package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Test

class NextBestActionTest {
    @Test
    fun emptyDraftStartsWithWriting() {
        assertEquals("write", NextBestActions.suggest(0, false, 0, null, 0).id)
    }

    @Test
    fun missingOutlineComesBeforeVersion() {
        assertEquals("outline", NextBestActions.suggest(3, false, 0, "s", 0).id)
    }

    @Test
    fun versionThenQualityThenStyle() {
        assertEquals("save_version", NextBestActions.suggest(3, true, 0, "s", 0).id)
        assertEquals("quality_fix", NextBestActions.suggest(3, true, 1, "s", 2).id)
        assertEquals("set_style", NextBestActions.suggest(3, true, 1, null, 0).id)
        assertEquals("export", NextBestActions.suggest(3, true, 1, "s", 0).id)
    }
}
