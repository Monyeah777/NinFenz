package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** C10 引导开关与本地统计。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class GuidePrefsTest {
    private fun context(): Context = ApplicationProvider.getApplicationContext<Context>()

    private fun prefs(): GuidePrefs {
        val ctx = context()
        ctx.getSharedPreferences(GuidePrefs.NAME, Context.MODE_PRIVATE).edit().clear().commit()
        return GuidePrefs(ctx)
    }

    @Test
    fun defaultsOn() {
        assertTrue(prefs().enabled())
    }

    @Test
    fun togglePersists() {
        prefs().setEnabled(false)
        assertFalse(GuidePrefs(context()).enabled())
        GuidePrefs(context()).setEnabled(true)
        assertTrue(GuidePrefs(context()).enabled())
    }

    @Test
    fun scenePersistsAndDefaultsToGeneral() {
        assertEquals(GuideScene.GENERAL, prefs().scene())
        prefs().setScene(GuideScene.NOVEL)
        assertEquals(GuideScene.NOVEL, GuidePrefs(context()).scene())
        GuidePrefs(context()).setScene(GuideScene.REPORT)
        assertEquals(GuideScene.REPORT, GuidePrefs(context()).scene())
    }

    @Test
    fun countersIncrement() {
        val p = prefs()
        p.recordOpen()
        p.recordOpen()
        p.recordInsert()
        assertEquals(2, p.opens())
        assertEquals(1, p.inserts())
    }
}
