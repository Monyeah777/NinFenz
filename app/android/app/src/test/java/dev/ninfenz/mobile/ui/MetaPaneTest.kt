package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import dev.ninfenz.mobile.data.MetaSummary
import dev.ninfenz.mobile.ui.screens.MetaPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class MetaPaneTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun showsInstalledMetaObjects() {
        compose.setContent {
            NfTheme {
                MetaPane(
                    objects = listOf(
                        MetaSummary("block", "blk-case-card", "1.0.0", "案例卡", true),
                        MetaSummary("transform", "tr-academic", "1.0.0", "学术语气", false)
                    )
                )
            }
        }
        compose.onNodeWithTag("meta_item_block_blk-case-card_1.0.0").assertIsDisplayed()
        compose.onNodeWithTag("meta_item_transform_tr-academic_1.0.0").assertIsDisplayed()
    }

    @Test
    fun emptyStateIsExplicit() {
        compose.setContent { NfTheme { MetaPane(objects = emptyList()) } }
        compose.onNodeWithTag("meta_empty").assertIsDisplayed()
    }
}
