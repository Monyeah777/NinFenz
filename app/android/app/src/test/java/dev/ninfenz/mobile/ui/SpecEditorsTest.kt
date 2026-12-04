package dev.ninfenz.mobile.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.ContractIrStore
import dev.ninfenz.mobile.model.MdSpec
import dev.ninfenz.mobile.model.SpecSection
import dev.ninfenz.mobile.model.SpecSlot
import dev.ninfenz.mobile.ui.screens.SpecSectionsEditor
import dev.ninfenz.mobile.ui.screens.SpecSlotsEditor
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A8 可视化 spec 编辑：章节必填/增删移、槽位约束/类型/所属章节。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class SpecEditorsTest {

    @get:Rule
    val compose = createComposeRule()

    private fun spec() = MdSpec(
        id = "demo-spec",
        title = "演示规范",
        version = "1.0.0",
        headingLevel = 2,
        sections = listOf(
            SpecSection("SEC-01", "开场", 1, true, listOf("SLT-01")),
            SpecSection("SEC-02", "正文", 2, true, emptyList())
        ),
        slots = listOf(
            SpecSlot("SLT-01", "角色", "SEC-01", "text", true, minChars = 2, maxChars = 300)
        ),
        domain = "demo"
    )

    private fun store() = ContractIrStore(Files.createTempDirectory("nf-contract").toFile(), "p_1")

    @Test
    fun sectionRequiredToggleAndAdd() {
        var current = spec()
        compose.setContent {
            NfTheme {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    SpecSectionsEditor(current) { current = it }
                }
            }
        }
        compose.onNodeWithTag("spec_section_required_SEC-01").performScrollTo().performClick()
        assertFalse(current.sections.first { it.id == "SEC-01" }.required)

        compose.onNodeWithTag("spec_section_add").performScrollTo().performClick()
        assertEquals(3, current.sections.size)
        assertEquals("SEC-03", current.sections.last().id)
    }

    @Test
    fun sectionDeleteOnlyAllowedWhenEmpty() {
        var current = spec()
        compose.setContent {
            NfTheme {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    SpecSectionsEditor(current) { current = it }
                }
            }
        }
        compose.onNodeWithTag("spec_section_delete_SEC-01").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("spec_section_delete_SEC-02").performScrollTo().performClick()
        assertEquals(listOf("SEC-01"), current.sections.map { it.id })
    }

    @Test
    fun slotBoundsAndPatternEditSpec() {
        var current = spec()
        compose.setContent {
            NfTheme {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    SpecSlotsEditor(
                        spec = current,
                        contractValues = emptyMap(),
                        capabilityRevision = -1,
                        contractStore = store(),
                        onApply = { current = it },
                        onContractValuesChange = {},
                        onContractNoteChange = {}
                    )
                }
            }
        }
        compose.onNodeWithTag("spec_slot_min_SLT-01").performScrollTo().performTextReplacement("5")
        assertEquals(5, current.slots[0].minChars)

        compose.onNodeWithTag("spec_slot_pattern_SLT-01").performScrollTo().performTextInput("[a-z]+")
        assertEquals("[a-z]+", current.slots[0].pattern)
    }

    @Test
    fun slotMovesToAnotherSection() {
        var current = spec()
        compose.setContent {
            NfTheme {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    SpecSlotsEditor(
                        spec = current,
                        contractValues = emptyMap(),
                        capabilityRevision = -1,
                        contractStore = store(),
                        onApply = { current = it },
                        onContractValuesChange = {},
                        onContractNoteChange = {}
                    )
                }
            }
        }
        compose.onNodeWithTag("spec_slot_section_SLT-01").performScrollTo().performClick()
        compose.onNodeWithText("SEC-02 · 正文").performClick()
        assertEquals("SEC-02", current.slots[0].section)
        assertTrue(current.sections.first { it.id == "SEC-02" }.slots.contains("SLT-01"))
    }
}
