package dev.ninfenz.mobile.ui

import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.data.AppMode
import dev.ninfenz.mobile.data.AppPrefs
import dev.ninfenz.mobile.ui.shell.Detail
import dev.ninfenz.mobile.ui.shell.TopDestination
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** v3 §7.1：模式切换只改呈现密度，不丢当前详情/选择；被隐藏的顶层按 ModePolicy 回落。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class ModeSwitchStateTest {

    private fun host(): NfShellHost {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        return NfShellHost(context, CoroutineScope(Dispatchers.Unconfined), AppPrefs(context))
    }

    @Test
    fun switchingModeKeepsOpenDetail() {
        val host = host()
        val editor = Detail.Editor("d_01", "b_002")
        host.open(editor)
        assertEquals(editor, host.shell.detail)

        host.setMode(AppMode.STUDIO)
        assertEquals(editor, host.shell.detail)
        host.setMode(AppMode.EXPERT)
        assertEquals(editor, host.shell.detail)
        host.setMode(AppMode.QUICK)
        assertEquals(editor, host.shell.detail)
        assertEquals(AppMode.QUICK, host.prefs.appMode)
    }

    @Test
    fun hiddenDestinationFallsBackToQuick() {
        val host = host()
        host.setMode(AppMode.EXPERT)
        host.select(TopDestination.DELIVER)
        host.setMode(AppMode.QUICK)
        assertEquals(TopDestination.QUICK, host.shell.destination)
        assertTrue(host.shell.detail == null)
    }

    @Test
    fun switchingBackRestoresExpertDestinations() {
        val host = host()
        host.setMode(AppMode.EXPERT)
        host.select(TopDestination.DELIVER)
        assertEquals(TopDestination.DELIVER, host.shell.destination)
        host.setMode(AppMode.QUICK)
        assertEquals(TopDestination.QUICK, host.shell.destination)
    }
}
