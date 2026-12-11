package dev.ninfenz.mobile.ui

import app.cash.paparazzi.DeviceConfig
import app.cash.paparazzi.Paparazzi
import dev.ninfenz.mobile.ui.screens.ProConsoleScreen
import dev.ninfenz.mobile.ui.screens.ProOp
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test

class ProConsoleSnapshotTest {
    @get:Rule
    val paparazzi = Paparazzi(deviceConfig = DeviceConfig.PIXEL_5)

    @Test
    fun console() = paparazzi.snapshot {
        NfTheme {
            ProConsoleScreen(
                backend = "native",
                abi = "nf-app-core/1",
                capabilities = listOf("audit", "ccos", "edit", "export", "import", "pack", "run", "trust"),
                ops = listOf(ProOp("assemble", "run"), ProOp("audit-append", "audit")),
                onBack = {}
            )
        }
    }
}
