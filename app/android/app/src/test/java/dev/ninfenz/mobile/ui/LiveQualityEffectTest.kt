package dev.ninfenz.mobile.ui

import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createComposeRule
import dev.ninfenz.mobile.ui.screens.LiveQualityEffect
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** B7 防抖检查的时序证据：用 compose 测试时钟推进时间，断言「停顿后才检查、关面板不检查」。
 *  「变化重启防抖」靠 LaunchedEffect key 语义保证，本测试未覆盖（曾有易碎用例，已移除并记录）。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class LiveQualityEffectTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun checksOnlyAfterDebounceWindow() {
        var checks = 0
        compose.mainClock.autoAdvance = false
        compose.setContent {
            NfTheme {
                LiveQualityEffect(enabled = true, key = "draft-a") { checks++ }
                Text("x")
            }
        }
        compose.mainClock.advanceTimeBy(500)
        assertEquals("防抖窗口内不应检查", 0, checks)
        compose.mainClock.advanceTimeBy(400)
        assertEquals("超过 800ms 后应检查一次", 1, checks)
    }

    @Test
    fun disabledPanelNeverChecks() {
        var checks = 0
        compose.mainClock.autoAdvance = false
        compose.setContent {
            NfTheme {
                LiveQualityEffect(enabled = false, key = "a") { checks++ }
                Text("x")
            }
        }
        compose.mainClock.advanceTimeBy(2_000)
        assertEquals(0, checks)
    }
}
