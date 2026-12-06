package dev.ninfenz.mobile.ui

import android.content.Context
import androidx.compose.runtime.mutableStateOf
import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.data.AppMode
import dev.ninfenz.mobile.data.AppPrefs
import dev.ninfenz.mobile.ui.shell.Detail
import dev.ninfenz.mobile.ui.shell.TopDestination
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * C2 V1/V2：切模式不丢状态、同一草稿跨模式继续。
 *
 * 规矩来自 v3 §7.1 / v4 C2：
 * - 切换只改「顶层能看见什么」，不改变数据与当前明细；
 * - 当前明细（编辑器）不被切换清掉；
 * - 只有「被新模式隐藏的顶层目的地」才回落到 Quick。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class NfShellHostModeTest {

    private lateinit var context: Context
    private lateinit var prefs: AppPrefs

    @Before
    fun setUp() {
        context = ApplicationProvider.getApplicationContext()
        prefs = AppPrefs(context)
        prefs.appMode = AppMode.EXPERT
        prefs.onboardingDone = true
    }

    private fun host(): NfShellHost {
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val host = NfShellHost(context, scope, prefs)
        host.bind(mutableStateOf(dev.ninfenz.mobile.ui.shell.ShellState()), mutableStateOf(false))
        return host
    }

    @Test
    fun switchingModeKeepsOpenEditorAndItsDraft() {
        val host = host()
        host.select(TopDestination.DELIVER)
        host.open(Detail.Editor("d_cross_mode"))

        host.setMode(AppMode.QUICK)

        assertEquals("模式必须落盘", AppMode.QUICK, prefs.appMode)
        assertEquals("当前明细不能被模式切换清掉", Detail.Editor("d_cross_mode"), host.shell.detail)
        assertEquals("有明细时不改顶层目的地", TopDestination.DELIVER, host.shell.destination)
    }

    @Test
    fun hiddenDestinationFallsBackOnlyWhenNoDetail() {
        val host = host()
        host.select(TopDestination.DELIVER)
        host.setMode(AppMode.STUDIO)
        assertEquals("DELIVER 在 Studio 不可见，回落到 Quick", TopDestination.QUICK, host.shell.destination)
        assertNull(host.shell.detail)

        host.select(TopDestination.FLOW)
        host.setMode(AppMode.EXPERT)
        assertEquals("FLOW 在 Expert 仍可见，保持不动", TopDestination.FLOW, host.shell.destination)
    }

    @Test
    fun sameDraftSurvivesModeRoundTrip() {
        val host = host()
        host.open(Detail.Editor("d_same"))
        host.setMode(AppMode.QUICK)
        host.setMode(AppMode.EXPERT)
        assertEquals(Detail.Editor("d_same"), host.shell.detail)
        assertTrue(host.appMode == AppMode.EXPERT)
    }
}
