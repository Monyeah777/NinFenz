package dev.ninfenz.mobile.ui.screens

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.AssetStore
import dev.ninfenz.mobile.data.LibraryItem
import dev.ninfenz.mobile.data.UnifiedLibrary
import dev.ninfenz.mobile.data.LibraryKind
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class UnifiedLibraryScreenTest {
    @get:Rule
    val compose = createComposeRule()

    private val items = listOf(
        LibraryItem("draft:d_a", LibraryKind.DRAFT, "阿尔法草稿", "3 块", 3L, "editor", "d_a"),
        LibraryItem("project:proj", LibraryKind.PROJECT, "项目一", "draft", 2L, "project", "proj"),
        LibraryItem("asset:a_1", LibraryKind.ASSET, "素材甲", "text · 8 B", 1L, "asset", "a_1")
    )

    private fun render(
        onOpenEditor: (String) -> Unit = {},
        onOpenProject: (String) -> Unit = {},
        archivedOverride: Set<String>? = null,
        coverIdOverride: Map<String, String>? = null,
        coverBytesOverride: ((String) -> ByteArray?)? = null
    ) {
        val filesDir = Files.createTempDirectory("nf-unified-ui").toFile()
        compose.setContent {
            NfTheme {
                UnifiedLibraryScreen(
                    filesDir = filesDir,
                    onBack = {},
                    onOpenEditor = onOpenEditor,
                    onOpenProject = onOpenProject,
                    itemsOverride = items,
                    tagsOverride = mapOf(
                        "draft:d_a" to listOf("会议"),
                        "project:proj" to listOf("客户")
                    ),
                    archivedOverride = archivedOverride,
                    coverIdOverride = coverIdOverride,
                    coverBytesOverride = coverBytesOverride
                )
            }
        }
    }

    @Test
    fun showsCoverWhenBytesAvailable() {
        render(
            coverIdOverride = mapOf("draft:d_a" to "a_img"),
            coverBytesOverride = { byteArrayOf(0x89.toByte(), 0x50, 0x4E, 0x47, 1, 2, 3) }
        )
        compose.onNodeWithTag("library_cover_draft:d_a").assertExists()
    }

    @Test
    fun hidesCoverWhenBytesMissing() {
        render(
            coverIdOverride = mapOf("draft:d_a" to "a_img"),
            coverBytesOverride = { null }
        )
        compose.onNodeWithTag("library_cover_draft:d_a").assertDoesNotExist()
    }

    @Test
    fun listsItemsAndOpensDraftFromEditor() {
        var opened: String? = null
        render(onOpenEditor = { opened = it })
        compose.onNodeWithText("阿尔法草稿").assertIsDisplayed()
        compose.onNodeWithText("项目一").assertIsDisplayed()
        compose.onAllNodesWithText("打开").onFirst().performClick()
        compose.waitForIdle()
        assertEquals("d_a", opened)
    }

    @Test
    fun filterSummaryShowsActiveConditionsAsChips() {
        render()
        // 无筛选时不显示摘要行
        compose.onNodeWithTag("library_filter_summary").assertDoesNotExist()
        compose.onNodeWithTag("library_filter_会议").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("library_filter_summary").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("library_facet_tag_会议").performScrollTo().assertExists()
        compose.onNodeWithText("收藏").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("library_facet_favorites").performScrollTo().assertExists()
    }

    @Test
    fun facetChipClearsItsCondition() {
        render()
        // 标签条件：点摘要里的「标签 会议」应移除该标签，列表恢复
        compose.onNodeWithTag("library_filter_会议").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("项目一").assertDoesNotExist()
        compose.onNodeWithTag("library_facet_tag_会议").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("library_filter_summary").assertDoesNotExist()
        compose.onNodeWithText("项目一").assertIsDisplayed()

        // 搜索条件：点「搜索…」应清空搜索框
        compose.onNodeWithTag("library_search").performTextInput("素材")
        compose.waitForIdle()
        compose.onNodeWithTag("library_facet_query").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("library_filter_summary").assertDoesNotExist()
        compose.onNodeWithText("阿尔法草稿").assertIsDisplayed()
        compose.onNodeWithText("项目一").assertIsDisplayed()
    }

    @Test
    fun kindFilterAndSearchNarrowResults() {
        render()
        compose.onNodeWithText("项目").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("项目一").assertIsDisplayed()
        compose.onNodeWithText("阿尔法草稿").assertDoesNotExist()
        compose.onNodeWithText("全部").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("library_search").performTextInput("素材")
        compose.waitForIdle()
        compose.onNodeWithText("素材甲").assertIsDisplayed()
        compose.onNodeWithText("项目一").assertDoesNotExist()
    }

    @Test
    fun tagFilterNarrowsResultsAndCombines() {
        render()
        compose.onNodeWithText("按标签筛选").assertIsDisplayed()
        compose.onNodeWithTag("library_filter_会议").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("阿尔法草稿").assertIsDisplayed()
        compose.onNodeWithText("项目一").assertDoesNotExist()

        compose.onNodeWithTag("library_filter_客户").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("项目一").assertIsDisplayed()

        compose.onNodeWithTag("library_filter_会议").performClick()
        compose.onNodeWithTag("library_filter_客户").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("阿尔法草稿").assertIsDisplayed()
        compose.onNodeWithText("项目一").assertIsDisplayed()
    }

    @Test
    fun favoriteToggleUpdatesDescription() {
        render()
        compose.onAllNodesWithContentDescription("收藏").onFirst().assertIsDisplayed()
        compose.onAllNodesWithContentDescription("收藏").onFirst().performClick()
        compose.waitForIdle()
        compose.onAllNodesWithContentDescription("取消收藏").onFirst().assertIsDisplayed()
    }

    @Test
    fun archivedItemsHideUntilToggle() {
        render(archivedOverride = setOf("project:proj"))
        compose.onNodeWithText("项目一").assertDoesNotExist()
        compose.onNodeWithTag("library_filter_archived").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("项目一").assertIsDisplayed()
    }

    @Test
    fun clearAllResetsEveryFilter() {
        render()
        // 没有任何筛选时不该出现「清空全部」
        compose.onNodeWithTag("library_clear_filters").assertDoesNotExist()

        compose.onNodeWithTag("library_filter_会议").performClick()
        compose.onNodeWithTag("library_search").performTextInput("素材")
        compose.waitForIdle()
        compose.onNodeWithTag("library_clear_filters").performScrollTo().performClick()
        compose.waitForIdle()

        compose.onNodeWithTag("library_filter_summary").assertDoesNotExist()
        compose.onNodeWithText("项目一").assertIsDisplayed()
        compose.onNodeWithText("阿尔法草稿").assertIsDisplayed()
        // 搜索框也被清空：摘要消失后两条都在，且再点无筛选的列表项仍可见
        compose.onNodeWithTag("library_clear_filters").assertDoesNotExist()
    }

    @Test
    fun bulkApplyAndRemoveTag() {
        val dir = Files.createTempDirectory("nf-bulk-tag").toFile()
        compose.setContent {
            NfTheme {
                UnifiedLibraryScreen(
                    filesDir = dir,
                    onBack = {},
                    itemsOverride = items
                )
            }
        }
        compose.onNodeWithTag("library_bulk_toggle").performScrollTo().performClick()
        compose.onNodeWithTag("library_select_draft:d_a").performScrollTo().performClick()
        compose.onNodeWithTag("library_select_project:proj").performScrollTo().performClick()
        compose.onNodeWithTag("library_bulk_tag").performTextInput("重点")
        compose.onNodeWithTag("library_bulk_apply").performScrollTo().performClick()
        compose.waitForIdle()

        val library = UnifiedLibrary(dir)
        assertTrue(library.tagsOf("draft:d_a").contains("重点"))
        assertTrue(library.tagsOf("project:proj").contains("重点"))

        compose.onNodeWithTag("library_bulk_remove").performScrollTo().performClick()
        compose.waitForIdle()
        assertTrue(!UnifiedLibrary(dir).tagsOf("draft:d_a").contains("重点"))
    }

    @Test
    fun coverPickerChoosesImageAsset() {
        val dir = Files.createTempDirectory("nf-cover-pick").toFile()
        val asset = AssetStore(dir).putBytes("封面.png", "image/png", byteArrayOf(1, 2, 3)).first
        compose.setContent {
            NfTheme {
                UnifiedLibraryScreen(
                    filesDir = dir,
                    onBack = {},
                    itemsOverride = items
                )
            }
        }
        compose.onNodeWithTag("library_set_cover_draft:d_a").performScrollTo().performClick()
        compose.waitUntil(5_000) {
            compose.onAllNodesWithTag("library_cover_option_" + asset.id).fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithTag("library_cover_option_" + asset.id).performClick()
        compose.waitForIdle()
        assertEquals(asset.id, UnifiedLibrary(dir).coverId("draft:d_a"))
    }
}
