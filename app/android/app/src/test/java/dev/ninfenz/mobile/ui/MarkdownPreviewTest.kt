package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import dev.ninfenz.mobile.ui.components.MarkdownPreview
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class MarkdownPreviewTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun imageCarriesAltAsContentDescription() {
        // Robolectric 的 ShadowBitmapFactory 对任意字节都会解码成功，所以断 a11y 语义而非解码失败分支。
        compose.setContent {
            NfTheme {
                MarkdownPreview("![坏图](data:image/png;base64,AAAA)")
            }
        }
        compose.onNodeWithContentDescription("坏图").assertIsDisplayed()
    }

    @Test
    fun rendersMathAndDiagramDistinctly() {
        compose.setContent {
            NfTheme {
                MarkdownPreview(
                    "\$\$E=mc^2\$\$\n\n```mermaid\ngraph TD\nA-->B\n```"
                )
            }
        }
        // A11：数学/图表现在走自研渲染器（Canvas），语义上仍保留源文本。
        compose.onNodeWithTag("math_formula").assertExists()
        compose.onNodeWithContentDescription("E=mc^2").assertExists()
        compose.onNodeWithTag("diagram_canvas").assertExists()
    }

    @Test
    fun rendersHeadingsListsTablesAndCode() {
        compose.setContent {
            NfTheme {
                MarkdownPreview(
                    """
                    # 开篇
                    - 第一条
                    > 引用
                    ```
                    val x = 1
                    ```
                    | 列A | 列B |
                    | --- | --- |
                    | 1 | 2 |
                    """.trimIndent()
                )
            }
        }
        compose.onNodeWithText("开篇").assertIsDisplayed()
        compose.onNodeWithText("第一条").assertIsDisplayed()
        compose.onNodeWithText("引用").assertIsDisplayed()
        compose.onNodeWithText("val x = 1").assertIsDisplayed()
        compose.onNodeWithText("列A").assertIsDisplayed()
        compose.onNodeWithText("2").assertIsDisplayed()
    }

    @Test
    fun footnoteDefinitionRendersAsMeta() {
        compose.setContent { NfTheme { MarkdownPreview("[^b_1]: 这是脚注") } }
        compose.onNodeWithTag("markdown_footnote").assertIsDisplayed()
    }
}
