package dev.ninfenz.mobile.ui

import app.cash.paparazzi.DeviceConfig
import app.cash.paparazzi.Paparazzi
import dev.ninfenz.mobile.data.ReaderState
import dev.ninfenz.mobile.ui.screens.ReaderScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test

class ReaderScreenSnapshotTest {
    @get:Rule
    val paparazzi = Paparazzi(deviceConfig = DeviceConfig.PIXEL_5)

    @Test
    fun reader() = paparazzi.snapshot {
        NfTheme {
            ReaderScreen(
                markdown = "# 标题\n\n正文段落。\n\n- 一\n- 二",
                state = ReaderState("d_01", percent = 42, fontScale = 110),
                onFontScale = {}, onBack = {}
            )
        }
    }
}
