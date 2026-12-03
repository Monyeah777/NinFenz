package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.ui.screens.AssetPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class AssetPaneImageTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun pickImageButtonCallsBack() {
        var picked = 0
        compose.setContent {
            NfTheme {
                AssetPane(
                    assets = emptyList(),
                    notice = null,
                    error = null,
                    onSearch = {},
                    onInsert = {},
                    onPickImage = { picked++ }
                )
            }
        }
        compose.onNodeWithTag("asset_pick_image").performClick()
        assertEquals(1, picked)
    }
}
