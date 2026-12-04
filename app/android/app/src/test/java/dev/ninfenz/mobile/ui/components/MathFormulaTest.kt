package dev.ninfenz.mobile.ui.components

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.ui.Modifier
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

/** A11 数学渲染的用户可见行为：支持子集画公式，不支持时降级为源码+提示。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class MathFormulaTest {

    @get:Rule
    val compose = createComposeRule()

    @Test
    fun supportedFormulaRendersWithSourceDescription() {
        compose.setContent {
            NfTheme { MathFormula("\\frac{a}{b}", Modifier.fillMaxWidth()) }
        }
        compose.onNodeWithTag("math_formula").assertExists()
        compose.onNodeWithContentDescription("\\frac{a}{b}").assertExists()
    }

    @Test
    fun unsupportedFallsBackToSourceAndNote() {
        compose.setContent { NfTheme { MathFormula("\\unknown{x}") } }
        compose.onNodeWithTag("math_unsupported").assertIsDisplayed()
        compose.onNodeWithText("\\unknown{x}").assertIsDisplayed()
        compose.onNodeWithText("公式语法暂不支持，已显示源码").assertIsDisplayed()
    }

    @Test
    fun markdownPreviewUsesFormulaRenderer() {
        compose.setContent {
            NfTheme { MarkdownPreview("```math\n\\frac{1}{2}\n```") }
        }
        compose.onNodeWithTag("math_formula").assertExists()
    }
}
