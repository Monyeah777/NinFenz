package dev.ninfenz.shared

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AppOpsTest {
    @Test
    fun containsDocumentedAppOps() {
        assertEquals(67, AppOps.appFacing.size)
        assertTrue("canonical" in AppOps.appFacing)
        assertTrue("sync-export" in AppOps.appFacing)
        assertTrue("sync-apply" in AppOps.appFacing)
    }

    @Test
    fun excludesEngineOnlyLikeRun() {
        assertTrue("run" !in AppOps.appFacing)
    }
}
