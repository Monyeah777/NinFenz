package dev.ninfenz.mobile.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.data.DraftVariant
import dev.ninfenz.mobile.data.VariantOps
import dev.ninfenz.mobile.ui.screens.VariantPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class VariantPaneTest {
    @get:Rule
    val compose = createComposeRule()

    private fun block(type: String, text: String) = JsonObject(
        mapOf("id" to JsonPrimitive("b_01"), "type" to JsonPrimitive(type), "text" to JsonPrimitive(text))
    )

    private fun variant(kind: String, title: String) = DraftVariant(
        id = "var_$kind",
        kind = kind,
        title = title,
        blocks = listOf(block("heading", title), block("paragraph", "$title 正文")),
        chars = 20
    )

    @Test
    fun fidelityBadgeShowsMissingFactsAndBannedTerms() {
        compose.setContent {
            NfTheme {
                VariantPane(
                    building = false,
                    error = null,
                    notice = null,
                    variants = listOf(variant("summary", "摘要")),
                    onBuild = {},
                    onSave = {},
                    fidelity = mapOf(
                        "summary" to dev.ninfenz.mobile.data.VariantFidelity(
                            variantId = "summary",
                            missingFacts = listOf("2026", "90%"),
                            bannedHits = listOf("回头")
                        )
                    )
                )
            }
        }
        compose.onNodeWithTag("variant_fidelity_summary").assertIsDisplayed()
        compose.onNodeWithText("缺少 2 个事实 · 命中禁词 1 个").assertIsDisplayed()
        compose.onNodeWithText("· 缺失事实：2026").assertIsDisplayed()
    }

    @Test
    fun emptyStateAndBuildUseDefaultForms() {
        var captured: List<String>? = null
        compose.setContent {
            NfTheme {
                VariantPane(
                    building = false,
                    error = null,
                    notice = null,
                    variants = emptyList(),
                    onBuild = { captured = it },
                    onSave = {}
                )
            }
        }
        compose.onNodeWithText("还没有变体").assertIsDisplayed()
        compose.onNode(hasText("生成变体") and hasClickAction()).performClick()
        assertEquals(VariantOps.DEFAULT_FORMS, captured)
    }

    @Test
    fun rendersVariantsAndSaves() {
        var saved: DraftVariant? = null
        compose.setContent {
            NfTheme {
                VariantPane(
                    building = false,
                    error = null,
                    notice = "已另存为草稿：摘要",
                    variants = listOf(variant("summary", "摘要"), variant("cards", "卡片")),
                    onBuild = {},
                    onSave = { saved = it }
                )
            }
        }
        compose.onNodeWithText("已另存为草稿：摘要").assertIsDisplayed()
        compose.onNodeWithTag("variant_summary").assertIsDisplayed()
        compose.onNodeWithTag("variant_cards").assertIsDisplayed()
        compose.onAllNodes(hasText("另存为草稿") and hasClickAction())[0].performClick()
        assertEquals("summary", saved?.kind)
    }

    @Test
    fun compareTwoVariantsSideBySide() {
        compose.setContent {
            NfTheme {
                VariantPane(
                    building = false,
                    error = null,
                    notice = null,
                    variants = listOf(variant("summary", "摘要"), variant("qa", "问答")),
                    onBuild = {},
                    onSave = {}
                )
            }
        }
        compose.onNodeWithTag("variant_compare_summary").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("再点一个变体的「对比」做并排比较").assertIsDisplayed()
        compose.onNodeWithTag("variant_compare_qa").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("variant_compare_panel").assertIsDisplayed()
        compose.onNodeWithText("关闭对比").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("variant_compare_panel").assertDoesNotExist()
    }

    @Test
    fun exportSendsVariant() {
        var exported: DraftVariant? = null
        compose.setContent {
            NfTheme {
                VariantPane(
                    building = false,
                    error = null,
                    notice = null,
                    variants = listOf(variant("summary", "摘要")),
                    onBuild = {},
                    onSave = {},
                    onExport = { exported = it }
                )
            }
        }
        compose.onNodeWithText("导出").performClick()
        assertEquals("summary", exported?.kind)
    }
}
