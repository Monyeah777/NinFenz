package dev.ninfenz.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import app.cash.paparazzi.DeviceConfig
import app.cash.paparazzi.Paparazzi
import dev.ninfenz.mobile.ui.components.MathFormula
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test

/** A11 数学渲染截图基线：分数/根式/求和/积分/定界符。 */
class MathSnapshotTest {
    @get:Rule
    val paparazzi = Paparazzi(deviceConfig = DeviceConfig.PIXEL_5)

    @Test
    fun formulas() = paparazzi.snapshot {
        NfTheme {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                MathFormula("\\frac{a+b}{2}")
                MathFormula("x^2 + \\sqrt{y}")
                MathFormula("\\sum_{i=1}^{n} i = \\frac{n(n+1)}{2}")
                MathFormula("\\int_0^1 f(x)\\,dx")
                MathFormula("\\left( \\frac{1}{2} \\right)")
            }
        }
    }
}
