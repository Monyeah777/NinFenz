package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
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
class AssetPaneTagsTest {
    @get:Rule
    val compose = createComposeRule()

    private fun asset(id: String, name: String, tags: List<String>) = Asset(
        id = id, kind = "text", name = name, digest = "a".repeat(64), size = 10,
        mime = "text/plain", tags = tags
    )

    @Test
    fun bulkFavoriteAddsTagToSelectedAssets() {
        val captured = mutableListOf<Pair<List<String>, String>>()
        compose.setContent {
            NfTheme {
                AssetPane(
                    assets = listOf(asset("a_1", "素材甲", emptyList()), asset("a_2", "素材乙", listOf("旧"))),
                    notice = null,
                    error = null,
                    onSearch = {},
                    onInsert = {},
                    onBulkAddTag = { list, tag -> captured += list.map { it.id } to tag }
                )
            }
        }
        compose.onNodeWithTag("asset_select_a_1").performClick()
        compose.onNodeWithTag("asset_select_a_2").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("asset_bulk_count").assertIsDisplayed()
        compose.onNodeWithTag("asset_bulk_favorite").performClick()
        assertEquals(listOf(listOf("a_1", "a_2") to "收藏"), captured)
    }

    @Test
    fun favoriteFilterHidesUnstarredAssets() {
        compose.setContent {
            NfTheme {
                AssetPane(
                    assets = listOf(asset("a_1", "素材甲", listOf("收藏")), asset("a_2", "素材乙", emptyList())),
                    notice = null,
                    error = null,
                    onSearch = {},
                    onInsert = {}
                )
            }
        }
        compose.onNodeWithTag("asset_a_2").assertIsDisplayed()
        compose.onNodeWithTag("asset_favorite_filter").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("asset_a_1").assertIsDisplayed()
        compose.onNodeWithTag("asset_a_2").assertDoesNotExist()
    }

    @Test
    fun editTagsSendsParsedList() {
        var captured: Pair<String, List<String>>? = null
        compose.setContent {
            NfTheme {
                AssetPane(
                    assets = listOf(asset("a_1", "素材甲", listOf("旧"))),
                    notice = null,
                    error = null,
                    onSearch = {},
                    onInsert = {},
                    onSetTags = { a, tags -> captured = a.id to tags }
                )
            }
        }
        compose.onNodeWithTag("asset_tags_a_1").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("asset_tags_input").performTextClearance()
        compose.onNodeWithTag("asset_tags_input").performTextInput("会议，评审, 会议")
        compose.onNodeWithText("保存标签").performClick()
        compose.waitForIdle()
        assertEquals("a_1" to listOf("会议", "评审", "会议"), captured)
    }
}
