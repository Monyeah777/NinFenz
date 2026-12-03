package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.FindReplace
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import kotlinx.serialization.json.JsonObject

/**
 * A12 查找/替换面板：跨块查找、正则、全部替换、批量统一标题层级。
 * 匹配在本地即时计算；替换进撤销栈并触发自动保存。
 */
@Composable
internal fun FindPane(
    blocks: List<JsonObject>,
    onReplaceAll: (query: String, replacement: String, regex: Boolean, ignoreCase: Boolean, wholeWord: Boolean) -> Int,
    onSetHeadingLevel: (level: Int) -> Int
) {
    var query by remember { mutableStateOf("") }
    var replacement by remember { mutableStateOf("") }
    var regex by remember { mutableStateOf(false) }
    var caseSensitive by remember { mutableStateOf(false) }
    var wholeWord by remember { mutableStateOf(false) }
    var notice by remember { mutableStateOf<String?>(null) }
    var levelMenu by remember { mutableStateOf(false) }
    val context = LocalContext.current
    val matches = remember(blocks, query, regex, caseSensitive, wholeWord) {
        FindReplace.find(blocks, query, regex, ignoreCase = !caseSensitive, wholeWord = wholeWord)
    }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("find_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.find_hint), style = NfType.meta)
        OutlinedTextField(
            value = query,
            onValueChange = { query = it; notice = null },
            label = { Text(stringResource(R.string.find_query)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("find_query")
        )
        OutlinedTextField(
            value = replacement,
            onValueChange = { replacement = it },
            label = { Text(stringResource(R.string.find_replacement)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("find_replacement")
        )
        Row(verticalAlignment = Alignment.CenterVertically) {
            Checkbox(
                checked = regex,
                onCheckedChange = { regex = it },
                modifier = Modifier.heightIn(min = 48.dp)
            )
            Text(stringResource(R.string.find_regex), style = NfType.label)
            Checkbox(
                checked = caseSensitive,
                onCheckedChange = { caseSensitive = it },
                modifier = Modifier.heightIn(min = 48.dp)
            )
            Text(stringResource(R.string.find_case_sensitive), style = NfType.label)
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Checkbox(
                checked = wholeWord,
                onCheckedChange = { wholeWord = it },
                modifier = Modifier.heightIn(min = 48.dp).testTag("find_whole_word")
            )
            Text(stringResource(R.string.find_whole_word), style = NfType.label)
        }
        val matchLabel = if (query.isBlank()) {
            stringResource(R.string.find_no_match)
        } else {
            stringResource(R.string.find_matches, matches.size)
        }
        Text(matchLabel, style = NfType.meta)
        notice?.let { Notice(it, Tone.INFO) }
        matches.take(20).forEach { match ->
            Text(
                "${match.blockId} · ${match.snippet}",
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        Button(
            onClick = {
                val count = onReplaceAll(query, replacement, regex, !caseSensitive, wholeWord)
                notice = if (count > 0) {
                    context.getString(R.string.find_replaced, count)
                } else {
                    context.getString(R.string.find_no_match)
                }
            },
            enabled = query.isNotBlank() && matches.isNotEmpty(),
            modifier = Modifier.fillMaxWidth().height(48.dp)
        ) {
            Text(stringResource(R.string.find_replace_all))
        }
        Column {
            TextButton(
                onClick = { levelMenu = true },
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
            ) {
                Text(stringResource(R.string.find_heading_menu))
            }
            DropdownMenu(expanded = levelMenu, onDismissRequest = { levelMenu = false }) {
                (1..6).forEach { candidate ->
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.find_heading_apply, candidate)) },
                        onClick = {
                            levelMenu = false
                            val changed = onSetHeadingLevel(candidate)
                            notice = context.getString(R.string.find_heading_changed, changed)
                        }
                    )
                }
            }
        }
    }
}
