package dev.ninfenz.mobile.ui

import app.cash.paparazzi.DeviceConfig
import app.cash.paparazzi.Paparazzi
import dev.ninfenz.mobile.data.QuickState
import dev.ninfenz.mobile.ui.screens.QuickScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Rule
import org.junit.Test

/** QuickScreen 三态截图基线（JVM，无设备）。 */
class QuickScreenSnapshotTest {
    @get:Rule
    val paparazzi = Paparazzi(deviceConfig = DeviceConfig.PIXEL_5)

    @Test
    fun idle() = paparazzi.snapshot {
        NfTheme { QuickScreen(QuickState.Idle, onRun = {}, onReset = {}, onBack = {}) }
    }

    @Test
    fun done() = paparazzi.snapshot {
        NfTheme {
            QuickScreen(
                QuickState.Done(
                    buildJsonObject { put("id", "d_01") },
                    "# 标题\n\n正文",
                    outlineCount = 2,
                    previewFailed = false
                ),
                onRun = {}, onReset = {}, onBack = {}
            )
        }
    }
}
