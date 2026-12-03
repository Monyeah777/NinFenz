package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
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
}
