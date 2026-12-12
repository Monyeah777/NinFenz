package dev.ninfenz.mobile.ui.shell

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ShellStateCodecTest {
    @Test
    fun roundTripsAllDetailTypes() {
        val details = listOf(
            Detail.Import, Detail.Search, Detail.NewProject, Detail.Settings,
            Detail.Protocol, Detail.Graph, Detail.Workbench, Detail.Assembly, Detail.Recipe, Detail.ExportCenter, Detail.UnifiedLibrary, Detail.Portable, Detail.PackUpdate, Detail.ErrorCodes,
            Detail.PackCenter, Detail.Ccos, Detail.NfDocMerge, Detail.Quick, Detail.Reader("d_01"), Detail.Editor("d_01"), Detail.Pro, Detail.Patch(), Detail.Project("p"), Detail.Author("p"),
            Detail.Delivery("p"), Detail.Flow("p"), Detail.Pack("demo", "1.0.0")
        )
        for (detail in details) {
            val state = ShellState(TopDestination.DELIVER, detail)
            assertEquals(state, ShellStateCodec.decode(ShellStateCodec.encode(state)))
        }
    }

    @Test
    fun editorBlockIdSurvivesRoundTrip() {
        val state = ShellState(TopDestination.LIBRARY, Detail.Editor("d_01", "b_07"))
        val decoded = ShellStateCodec.decode(ShellStateCodec.encode(state))
        assertEquals(state, decoded)
        assertEquals("b_07", (decoded.detail as Detail.Editor).blockId)
    }

    @Test
    fun editorWithoutBlockIdStaysNull() {
        val decoded = ShellStateCodec.decode(ShellStateCodec.encode(ShellState(detail = Detail.Editor("d_01"))))
        assertNull((decoded.detail as Detail.Editor).blockId)
    }

    @Test
    fun malformedOrMissingDetailFallsBackGracefully() {
        assertEquals(ShellState(), ShellStateCodec.decode(emptyList()))
        assertEquals(ShellState(), ShellStateCodec.decode(listOf("NOPE", "Project")))
        assertEquals(ShellState(TopDestination.LIBRARY, null), ShellStateCodec.decode(listOf("LIBRARY", "Pack", "id-only")))
        assertNull(ShellStateCodec.decode(listOf("LIBRARY", "Wat")).detail)
    }
}
