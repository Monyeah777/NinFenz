package dev.ninfenz.mobile.ui

import dev.ninfenz.mobile.data.AppMode
import dev.ninfenz.mobile.ui.shell.ModePolicy
import dev.ninfenz.mobile.ui.shell.TopDestination
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ModePolicyTest {
    @Test
    fun quickHidesStudioAndExpertSurfaces() {
        val quick = ModePolicy.destinations(AppMode.QUICK)
        assertEquals(listOf(TopDestination.QUICK, TopDestination.LIBRARY, TopDestination.ME), quick)
        assertTrue(TopDestination.FLOW !in quick)
        assertTrue(TopDestination.CREATE !in quick)
        assertTrue(TopDestination.DELIVER !in quick)
    }

    @Test
    fun studioAddsWorkflowButNotAuthoring() {
        val studio = ModePolicy.destinations(AppMode.STUDIO)
        assertTrue(TopDestination.FLOW in studio)
        assertTrue(TopDestination.CREATE !in studio)
        assertTrue(TopDestination.DELIVER !in studio)
    }

    @Test
    fun expertShowsAllFive() {
        assertEquals(TopDestination.entries.size, ModePolicy.destinations(AppMode.EXPERT).size)
    }

    @Test
    fun fallbackWhenDestinationHidden() {
        assertEquals(
            TopDestination.QUICK,
            ModePolicy.fallback(AppMode.QUICK, TopDestination.FLOW)
        )
        assertEquals(
            TopDestination.FLOW,
            ModePolicy.fallback(AppMode.STUDIO, TopDestination.FLOW)
        )
    }
}
