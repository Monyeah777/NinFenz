package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.data.MetaSummary
import dev.ninfenz.mobile.ui.screens.SuggestPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class SuggestPaneCustomTransformTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun customTransformChipInvokesCallback() {
        var called: Pair<String, String>? = null
        val block = Json.parseToJsonElement("""{"id":"b_01","type":"paragraph","text":"这个事儿"}""").jsonObject
        compose.setContent {
            NfTheme {
                SuggestPane(
                    blocks = listOf(block),
                    suggestion = null,
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = { _, _, _ -> },
                    onAccept = {},
                    onReject = {},
                    customTransforms = listOf(MetaSummary("transform", "tr-academic", "1.0.0", "学术语气", true)),
                    onCustomTransform = { blockId, specId -> called = blockId to specId }
                )
            }
        }
        compose.onNodeWithTag("suggest_custom_tr-academic").performClick()
        assertEquals("b_01" to "tr-academic", called)
    }
}
