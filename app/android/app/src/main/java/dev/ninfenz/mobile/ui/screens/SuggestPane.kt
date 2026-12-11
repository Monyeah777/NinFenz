package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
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
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.CapturedSelection
import dev.ninfenz.mobile.data.MetaSummary
import dev.ninfenz.mobile.data.SuggestAction
import dev.ninfenz.mobile.data.SuggestionDraft
import dev.ninfenz.mobile.data.TextSelection
import dev.ninfenz.mobile.data.text
import dev.ninfenz.mobile.data.blockId
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import kotlinx.serialization.json.JsonObject
import androidx.compose.ui.text.withStyle

/**
 * A5 行内建议面板：选块 → 选动作 → 生成建议 → 原文/建议 diff → 采纳/拒绝。
 * 采纳才落盘（suggestion-apply）；拒绝只清预览。
 */
@Composable
internal fun SuggestPane(
    blocks: List<JsonObject>,
    suggestion: SuggestionDraft?,
    busy: Boolean,
    error: String?,
    notice: String?,
    presetBlockId: String? = null,
    captured: CapturedSelection? = null,
    onClearCaptured: () -> Unit = {},
    onGenerate: (blockId: String, action: SuggestAction, selection: TextSelection?) -> Unit,
    onAccept: () -> Unit,
    onReject: () -> Unit,
    /** A5 选区部分采纳：只把建议片段写回选区；null 表示不提供入口。 */
    onAcceptFragment: ((blockId: String) -> Unit)? = null,
    /** A5 V1 批量改：在线时对多块批量润色并逐条采纳；null 表示离线不可用。 */
    onBatchPolish: (() -> Unit)? = null,
    /** v5 6.2：已安装的自定义变换（rules 模式）；空列表不显示入口。 */
    customTransforms: List<MetaSummary> = emptyList(),
    onCustomTransform: (blockId: String, specId: String) -> Unit = { _, _ -> },
) {
    val candidates = remember(blocks) { blocks.filter { it.text().isNotBlank() } }
    var blockIndex by remember(candidates.size, presetBlockId) {
        mutableStateOf(
            candidates.indexOfFirst { it.blockId() == presetBlockId }.takeIf { it >= 0 } ?: 0
        )
    }
    var blockMenu by remember { mutableStateOf(false) }
    var action by remember { mutableStateOf(SuggestAction.SUMMARIZE) }
    var selectionFragment by remember { mutableStateOf("") }
    var selectionOnly by remember { mutableStateOf(false) }
    androidx.compose.runtime.LaunchedEffect(captured) {
        val picked = captured ?: return@LaunchedEffect
        selectionFragment = picked.text
        selectionOnly = true
        val index = candidates.indexOfFirst { it.blockId() == picked.blockId }
        if (index >= 0) blockIndex = index
    }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("suggest_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.suggest_hint), style = NfType.meta)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.suggest_block), style = NfType.label)
            TextButton(onClick = { blockMenu = true }, modifier = Modifier.heightIn(min = 48.dp)) {
                val current = candidates.getOrNull(blockIndex)
                Text(
                    current?.let { "${it.blockId()} · ${it.text().take(12)}" }
                        ?: "-"
                )
            }
            DropdownMenu(expanded = blockMenu, onDismissRequest = { blockMenu = false }) {
                candidates.forEachIndexed { index, candidate ->
                    DropdownMenuItem(
                        text = { Text("${candidate.blockId()} · ${candidate.text().take(20)}") },
                        onClick = { blockMenu = false; blockIndex = index }
                    )
                }
            }
        }
        Row(
            modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
        ) {
            SuggestAction.entries.forEach { candidate ->
                FilterChip(
                    selected = candidate == action,
                    onClick = { action = candidate },
                    label = { Text(stringResource(candidate.labelRes)) },
                    modifier = Modifier.heightIn(min = 48.dp)
                )
            }
        }
        if (customTransforms.isNotEmpty()) {
            Text(stringResource(R.string.suggest_custom_transforms), style = NfType.meta)
            Row(
                modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
            ) {
                customTransforms.forEach { item ->
                    FilterChip(
                        selected = false,
                        onClick = {
                            val block = candidates.getOrNull(blockIndex) ?: return@FilterChip
                            onCustomTransform(block.blockId(), item.id)
                        },
                        label = { Text(item.title) },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("suggest_custom_${item.id}")
                    )
                }
            }
        }
        // A5 选区：片段来源是粘贴/输入后在该块内定位，不是正文内拖选（见 changelog）。
        val currentBlock = candidates.getOrNull(blockIndex)
        val currentText = currentBlock?.text().orEmpty()
        // 真划选优先：块匹配且区间仍然有效就用捕获区间；否则退回片段首次定位。
        val capturedRange = captured
            ?.takeIf { it.blockId == currentBlock?.blockId() }
            ?.let { TextSelection(it.start, it.end).takeIf { sel -> sel.isValidFor(currentText) } }
        val located = capturedRange ?: TextSelection.locate(currentText, selectionFragment)
        OutlinedTextField(
            value = selectionFragment,
            onValueChange = { selectionFragment = it },
            singleLine = true,
            label = { Text(stringResource(R.string.suggest_selection_label)) },
            modifier = Modifier.fillMaxWidth().testTag("suggest_selection")
        )
        if (captured != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    stringResource(R.string.suggest_selection_captured, captured.length),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.weight(1f).testTag("suggest_selection_captured")
                )
                TextButton(
                    onClick = onClearCaptured,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("suggest_selection_clear")
                ) { Text(stringResource(R.string.suggest_selection_clear)) }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            FilterChip(
                selected = selectionOnly,
                onClick = { selectionOnly = !selectionOnly },
                label = { Text(stringResource(R.string.suggest_selection_only)) },
                modifier = Modifier.heightIn(min = 48.dp).testTag("suggest_selection_only")
            )
            Spacer(Modifier.width(NfSpacing.s))
            Text(
                when {
                    selectionFragment.isBlank() -> stringResource(R.string.suggest_selection_none)
                    located == null -> stringResource(R.string.suggest_selection_missing)
                    else -> stringResource(
                        R.string.suggest_selection_found, located.length
                    )
                },
                style = NfType.meta,
                color = if (selectionOnly && located == null) MaterialTheme.colorScheme.error
                else MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        val selection = if (selectionOnly) located else null
        Button(
            onClick = {
                val block = candidates.getOrNull(blockIndex) ?: return@Button
                onGenerate(block.blockId(), action, selection)
            },
            enabled = !busy && candidates.isNotEmpty() && (!selectionOnly || located != null),
            modifier = Modifier.fillMaxWidth().height(48.dp).testTag("suggest_generate")
        ) {
            Text(stringResource(R.string.suggest_generate))
        }
        onBatchPolish?.let { batch ->
            TextButton(
                enabled = !busy,
                onClick = batch,
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                    .testTag("suggest_batch_polish")
            ) { Text(stringResource(R.string.suggest_batch_polish)) }
        }
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        if (suggestion == null) return@Column
        Text(stringResource(R.string.suggest_before), style = NfType.itemTitle)
        val (leftSpans, rightSpans) = remember(suggestion.before, suggestion.after) {
            dev.ninfenz.mobile.data.WordDiff.diff(suggestion.before, suggestion.after)
        }
        Text(
            diffText(suggestion.before, leftSpans, removed = true),
            style = NfType.body,
            modifier = Modifier.testTag("suggest_diff_before")
        )
        Text(stringResource(R.string.suggest_after), style = NfType.itemTitle)
        Text(
            diffText(suggestion.after, rightSpans, removed = false),
            style = NfType.body,
            color = MaterialTheme.colorScheme.primary,
            modifier = Modifier.testTag("suggest_diff_after")
        )
        Text(suggestion.rationale, style = NfType.meta)
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
        ) {
            Button(
                onClick = onAccept,
                enabled = !busy,
                modifier = Modifier.weight(1f).height(48.dp)
            ) { Text(stringResource(R.string.suggest_accept)) }
            TextButton(
                onClick = onReject,
                modifier = Modifier.weight(1f).height(48.dp)
            ) { Text(stringResource(R.string.suggest_reject)) }
        }
        if (onAcceptFragment != null && suggestion.fragment != null) {
            Button(
                onClick = {
                    val block = candidates.getOrNull(blockIndex) ?: return@Button
                    onAcceptFragment(block.blockId())
                },
                enabled = !busy,
                modifier = Modifier.fillMaxWidth().height(48.dp).testTag("suggest_accept_fragment")
            ) { Text(stringResource(R.string.suggest_accept_fragment)) }
        }
    }
}

@androidx.compose.runtime.Composable
private fun diffText(
    text: String,
    spans: List<dev.ninfenz.mobile.data.DiffSpan>,
    removed: Boolean
): androidx.compose.ui.text.AnnotatedString = androidx.compose.runtime.remember(text, spans, removed) {
    androidx.compose.ui.text.buildAnnotatedString {
        val highlight = androidx.compose.ui.text.SpanStyle(
            background = if (removed) {
                androidx.compose.ui.graphics.Color(0x33F44336)
            } else {
                androidx.compose.ui.graphics.Color(0x333F51B5)
            },
            textDecoration = if (removed) {
                androidx.compose.ui.text.style.TextDecoration.LineThrough
            } else {
                null
            },
            fontWeight = if (removed) null else androidx.compose.ui.text.font.FontWeight.SemiBold
        )
        spans.forEach { span ->
            if (span.kind == dev.ninfenz.mobile.data.DiffKind.SAME) {
                append(span.text)
            } else {
                withStyle(highlight) { append(span.text) }
            }
        }
    }
}
