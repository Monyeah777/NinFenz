package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AppModeTest {
    @Test
    fun defaultsToQuickAndPersists() {
        val prefs = AppPrefs(ApplicationProvider.getApplicationContext<Context>())
        assertEquals(AppMode.QUICK, prefs.appMode)
        prefs.appMode = AppMode.EXPERT
        assertEquals(AppMode.EXPERT, AppPrefs(ApplicationProvider.getApplicationContext()).appMode)
        prefs.appMode = AppMode.STUDIO
        assertEquals(AppMode.STUDIO, AppPrefs(ApplicationProvider.getApplicationContext()).appMode)
    }
}
