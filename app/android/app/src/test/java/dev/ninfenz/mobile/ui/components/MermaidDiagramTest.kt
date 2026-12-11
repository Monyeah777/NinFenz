package dev.ninfenz.mobile.ui.components

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A11 图表渲染的用户可见行为：子集画图，不支持时降级源码+提示。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class MermaidDiagramTest {

    @get:Rule
    val compose = createComposeRule()

    private val sample = "flowchart TD\nA[Start] --> B{OK?}\nB -->|yes| C[Do]"

    @Test
    fun supportedFlowchartRendersCanvas() {
        compose.setContent { NfTheme { MermaidDiagram(sample) } }
        compose.onNodeWithTag("diagram_canvas").assertExists()
        compose.onNodeWithContentDescription(sample).assertExists()
    }

    @Test
    fun unsupportedFallsBackToSourceAndNote() {
        val bad = "sequenceDiagram\nA->>B: hi"
        compose.setContent { NfTheme { MermaidDiagram(bad) } }
        compose.onNodeWithTag("diagram_unsupported").assertIsDisplayed()
        compose.onNodeWithText("图表语法暂不支持，已显示源码").assertIsDisplayed()
    }

    @Test
    fun markdownPreviewUsesDiagramRenderer() {
        val markdown = "```mermaid\nflowchart LR\nA --> B\n```"
        compose.setContent { NfTheme { MarkdownPreview(markdown) } }
        compose.onNodeWithTag("diagram_canvas").assertExists()
    }
}
