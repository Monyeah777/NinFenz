package dev.ninfenz.mobile.ui

import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assert
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import dev.ninfenz.mobile.data.ReaderState
import dev.ninfenz.mobile.ui.screens.ReaderScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class ReaderScreenTest {
    @get:Rule
    val compose = createComposeRule()

    private val markdown = "# 第一章\n\n开场正文。\n\n## 第二节\n\n中段。\n\n### 第三节\n\n结尾。"

    @Test
    fun tocListsHeadingsAndClosesOnPick() {
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {}
                )
            }
        }
        compose.onNodeWithText("目录").performClick()
        compose.waitForIdle()
        compose.onAllNodesWithText("第一章").onFirst().assertIsDisplayed()
        compose.onAllNodesWithText("第二节").onFirst().assertIsDisplayed()
        compose.onAllNodesWithText("第三节").onFirst().assertIsDisplayed()
        compose.onNodeWithTag("toc_item_4").performClick()
        // 选完关闭目录：只剩标题栏下的「目录」chip
        compose.waitUntil(5_000) {
            compose.onAllNodesWithText("目录").fetchSemanticsNodes().size == 1
        }
    }

    @Test
    fun selectionShareCollectsChosenBlocks() {
        var shared: String? = null
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {},
                    onShareSelection = { shared = it }
                )
            }
        }
        compose.onNodeWithTag("reader_share_select").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("md_select_1", useUnmergedTree = true).performClick()
        compose.onNodeWithTag("reader_share_selection_apply").performClick()
        compose.waitForIdle()
        assertTrue("应分享所选段落：$shared", shared.orEmpty().contains("开场正文"))
    }

    @Test
    fun printPreviewShowsPageFrameAndNote() {
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {}
                )
            }
        }
        compose.onNodeWithTag("reader_print_page").assertDoesNotExist()
        compose.onNodeWithTag("reader_print_preview").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("reader_print_page").assertIsDisplayed()
        compose.onNodeWithTag("reader_print_note").assertIsDisplayed()
        compose.onNodeWithTag("reader_print_preview").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("reader_print_page").assertDoesNotExist()
    }

    @Test
    fun themeChipsReportChoice() {
        var theme: String? = null
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {},
                    onTheme = { theme = it }
                )
            }
        }
        compose.onNodeWithText("夜间").performClick()
        compose.waitForIdle()
        assertEquals("dark", theme)
        compose.onNodeWithText("日间").performClick()
        compose.waitForIdle()
        assertEquals("light", theme)
    }

    @Test
    fun focusModeHidesChromeAndExits() {
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {}
                )
            }
        }
        compose.onNodeWithText("专注").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("退出专注").assertIsDisplayed()
        // 专注态不应再露出字号按钮
        assertEquals(0, compose.onAllNodesWithText("缩小字号").fetchSemanticsNodes().size)
        compose.onNodeWithText("退出专注").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("目录").assertIsDisplayed()
    }

    @Test
    fun shareDialogOffersUndoWhenLocalFileExists() {
        var undone = 0
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {},
                    onShareCard = {},
                    canUndoShare = true,
                    onUndoShare = { undone++ }
                )
            }
        }
        compose.onNodeWithText("分享").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("reader_share_undo").assertIsDisplayed().performClick()
        compose.waitForIdle()
        assertEquals(1, undone)
    }

    @Test
    fun shareDialogHidesUndoWithoutLocalFile() {
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {},
                    onShareCard = {},
                    canUndoShare = false,
                    onUndoShare = {}
                )
            }
        }
        compose.onNodeWithText("分享").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("reader_share_undo").assertDoesNotExist()
    }

    @Test
    fun shareChipOffersTextAndCard() {
        var text = 0
        var presets = mutableListOf<dev.ninfenz.mobile.data.ShareTextPreset>()
        var limits = mutableListOf<Int>()
        var card = 0
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {},
                    onShareText = { preset, limit -> presets += preset; limits += limit; text++ },
                    onShareCard = { card++ }
                )
            }
        }
        compose.onNodeWithText("分享").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("分享纯文本").assertIsDisplayed()
        compose.onNodeWithText("分享带标题").assertIsDisplayed()
        compose.onNodeWithText("分享图片卡片").assertIsDisplayed()
        compose.onNodeWithTag("share_limit_280").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("分享带标题").performClick()
        compose.waitForIdle()
        assertEquals(listOf(dev.ninfenz.mobile.data.ShareTextPreset.TITLED), presets)
        assertEquals(listOf(280), limits)
        assertEquals(1, text)
        assertEquals(0, card)
        compose.onNodeWithText("分享").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("分享图片卡片").performClick()
        compose.waitForIdle()
        assertEquals(1, card)
    }

    @Test
    fun positionCallbackReportsIndexAndTotal() {
        val positions = mutableListOf<Pair<Int, Int>>()
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {},
                    onPosition = { index, total -> positions += index to total }
                )
            }
        }
        compose.waitUntil(5_000) { positions.isNotEmpty() }
        assertEquals(0, positions.first().first)
        assertTrue(positions.first().second >= 4)
    }

    @Test
    fun exposesPaneTitleForTalkBack() {
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {}
                )
            }
        }
        compose.onNode(SemanticsMatcher.expectValue(SemanticsProperties.PaneTitle, "阅读")).assertExists()
    }

    @Test
    fun emptyDocumentShowsEmptyTocMessage() {
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = "只有一段正文。",
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {}
                )
            }
        }
        compose.onNodeWithText("目录").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("文中没有标题").assertIsDisplayed()
    }

    @Test
    fun progressReflectsStoredPosition() {
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01", position = 2, percent = 50, fontScale = 120),
                    onFontScale = {},
                    onBack = {}
                )
            }
        }
        compose.onAllNodesWithText("已读", substring = true).onFirst().assertIsDisplayed()
    }

    @Test
    fun bookmarkToggleReportsPositions() {
        var saved: List<Int>? = null
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {},
                    onBookmarks = { saved = it }
                )
            }
        }
        compose.onNodeWithTag("reader_bookmarks_chip").performScrollTo().performClick()
        compose.onNodeWithTag("reader_bookmark_toggle").performClick()
        assertEquals(listOf(0), saved)
    }

    @Test
    fun bookmarkedPositionsAreListedAndJumpable() {
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01", bookmarks = listOf(2)),
                    onFontScale = {},
                    onBack = {}
                )
            }
        }
        compose.onNodeWithTag("reader_bookmarks_chip").performScrollTo().performClick()
        compose.onNodeWithTag("reader_bookmark_item_2").assertIsDisplayed().performClick()
        // 点击后对话框关闭（书签入口仍在）。
        compose.waitForIdle()
        compose.onNodeWithTag("reader_bookmarks_chip").assertExists()
    }

    @Test
    fun shareDialogOffersMarkdownFile() {
        var shared = 0
        compose.setContent {
            NfTheme {
                ReaderScreen(
                    markdown = markdown,
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {},
                    onShareFile = { shared++ }
                )
            }
        }
        compose.onNodeWithText("分享").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("reader_share_file").performClick()
        assertEquals(1, shared)
    }
}
