package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import dev.ninfenz.mobile.data.GuideCard
import dev.ninfenz.mobile.ui.screens.GuidePane
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class GuidePaneTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun showsCardsAndInsertsOpeningLine() {
        var inserted: String? = null
        compose.setContent {
            NfTheme {
                GuidePane(
                    cards = listOf(
                        GuideCard("opening", "这篇想写给谁看？", "例：写给刚入行的编辑。", "先写一句你最想让读者记住的话。"),
                        GuideCard("detail", "要不要补一个细节？", "例：把「很快」换成「十分钟」。", "给上一段补一个数字。")
                    ),
                    notice = "已追加",
                    onInsert = { inserted = it }
                )
            }
        }
        compose.onNodeWithText("这篇想写给谁看？").assertIsDisplayed()
        compose.onNodeWithText("已追加").assertIsDisplayed()
        compose.onAllNodesWithText("用这句开头")[0].performClick()
        assertEquals("先写一句你最想让读者记住的话。", inserted)
    }

    @Test
    fun showsNextBestActionReason() {
        compose.setContent {
            NfTheme {
                GuidePane(
                    cards = emptyList(),
                    nextBest = dev.ninfenz.mobile.data.NextBestAction("outline", "正文已有但没大纲：先生成/保存大纲再写")
                )
            }
        }
        compose.onNodeWithText("下一步建议").assertIsDisplayed()
        compose.onNodeWithTag("guide_next_best", useUnmergedTree = true)
            .assertTextEquals("正文已有但没大纲：先生成/保存大纲再写")
    }

    @Test
    fun sceneChipsSwitchAndReportChoice() {
        var picked: dev.ninfenz.mobile.data.GuideScene? = null
        compose.setContent {
            NfTheme {
                GuidePane(
                    cards = emptyList(),
                    scene = dev.ninfenz.mobile.data.GuideScene.GENERAL,
                    onSceneChange = { picked = it }
                )
            }
        }
        compose.onNodeWithTag("guide_scene_report").performScrollTo().performClick()
        assertEquals(dev.ninfenz.mobile.data.GuideScene.REPORT, picked)
        compose.onNodeWithTag("guide_scene_novel").assertExists()
    }

    @Test
    fun showsStatsAndDisableEntry() {
        var disabled = 0
        compose.setContent {
            NfTheme {
                GuidePane(
                    cards = emptyList(),
                    opens = 3,
                    inserts = 2,
                    onDisable = { disabled++ }
                )
            }
        }
        compose.onNodeWithText("打开 3 次 · 插入 2 段").assertIsDisplayed()
        compose.onNodeWithTag("guide_disable").performClick()
        assertEquals(1, disabled)
    }
}
