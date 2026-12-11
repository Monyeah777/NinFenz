package dev.ninfenz.mobile.ui.screens

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.io.File
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class TemplateGalleryScreenTest {
    @get:Rule
    val compose = createComposeRule()

    private val spec = """
        {"schema":"nf-md-spec/1","id":"spec-demo","title":"报告模板","domain":"报告",
         "heading_level":2,
         "sections":[{"id":"SEC-01","title":"摘要","order":1,"required":true,"slots":[]},
                     {"id":"SEC-02","title":"正文","order":2,"required":true,"slots":[]}],
         "slots":[{"id":"SLT-01","section":"SEC-01","kind":"text","label":"一句话"}]}
    """.trimIndent()

    private fun seedTemplate(): File {
        val dir = File(RuntimeEnvironment.getApplication().filesDir, "templates").apply { mkdirs() }
        File(dir, "candidate-report.json").writeText(spec, Charsets.UTF_8)
        return dir
    }

    @Test
    fun cardShowsMetaSectionsAndSearchFilters() {
        seedTemplate()
        compose.setContent {
            NfTheme {
                TemplateGalleryScreen(onBack = {})
            }
        }
        compose.onNodeWithText("报告模板").assertIsDisplayed()
        compose.onNodeWithText("报告 · 2 节 · 1 槽").assertIsDisplayed()
        compose.onNodeWithText("看章节").performClick()
        compose.onNodeWithText("· 摘要").assertIsDisplayed()
        compose.onNodeWithText("· 正文").assertIsDisplayed()

        compose.onNodeWithTag("template_search").performTextInput("不存在的词")
        compose.waitForIdle()
        compose.onNodeWithText("没有匹配的模板").assertIsDisplayed()
    }

    @Test
    fun domainFacetFiltersAndVersionIsShown() {
        val dir = seedTemplate()
        File(dir, "candidate-novel.json").writeText(
            spec.replace("spec-demo", "spec-novel").replace("报告模板", "小说模板").replace("\"报告\"", "\"小说\""),
            Charsets.UTF_8
        )
        compose.setContent {
            NfTheme {
                TemplateGalleryScreen(onBack = {})
            }
        }
        compose.onNodeWithText("报告模板").assertIsDisplayed()
        compose.onNodeWithText("小说模板").assertIsDisplayed()
        compose.onNodeWithTag("template_version_candidate-report.json").assertIsDisplayed()

        compose.onNodeWithText("小说").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("报告模板").assertDoesNotExist()
        compose.onNodeWithText("小说模板").assertIsDisplayed()

        compose.onNodeWithTag("template_domain_all").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("报告模板").assertIsDisplayed()
    }

    @Test
    fun useTemplateIsDisabledWithoutPacks() {
        seedTemplate()
        compose.setContent {
            NfTheme {
                TemplateGalleryScreen(onBack = {}, packs = emptyList())
            }
        }
        compose.onNodeWithText("使用模板").assertIsNotEnabled()
    }
}
