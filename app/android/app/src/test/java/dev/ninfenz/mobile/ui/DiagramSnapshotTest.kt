package dev.ninfenz.mobile.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import app.cash.paparazzi.DeviceConfig
import app.cash.paparazzi.Paparazzi
import dev.ninfenz.mobile.ui.components.MermaidDiagram
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test

/** A11 图表渲染截图基线：flowchart TD 带判断节点与边标签。 */
class DiagramSnapshotTest {
    @get:Rule
    val paparazzi = Paparazzi(deviceConfig = DeviceConfig.PIXEL_5)

    @Test
    fun flowchart() = paparazzi.snapshot {
        NfTheme {
            Column(modifier = Modifier.padding(16.dp)) {
                MermaidDiagram(
                    "flowchart TD\n" +
                        "A[Start] --> B{OK?}\n" +
                        "B -->|yes| C[Do it]\n" +
                        "B -->|no| D[Stop]"
                )
            }
        }
    }
}
