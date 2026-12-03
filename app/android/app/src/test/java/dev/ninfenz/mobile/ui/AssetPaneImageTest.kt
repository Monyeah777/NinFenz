package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.data.Asset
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

    private fun imageAsset() = Asset(
        id = "a_img", kind = "image", name = "首页.png", digest = "a".repeat(64),
        size = 10, mime = "image/png"
    )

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

    @Test
    fun imageRowOffersEmbed() {
        var embedded: String? = null
        compose.setContent {
            NfTheme {
                AssetPane(
                    assets = listOf(imageAsset()),
                    notice = null,
                    error = null,
                    onSearch = {},
                    onInsert = {},
                    onEmbedImage = { embedded = it.id }
                )
            }
        }
        compose.onNodeWithTag("asset_embed_a_img").performClick()
        assertEquals("a_img", embedded)
    }
}
