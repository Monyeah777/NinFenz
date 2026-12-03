package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.ui.components.MarkdownPreview
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * B1 成品面板：草稿 → 装配预览 → 导出 Markdown。
 * 装配/导出失败都保留草稿；重试只是一次新调用，不改正文。
 */
@Composable
internal fun AssemblyPane(
    markdown: String?,
    busy: Boolean,
    error: String?,
    notice: String?,
    onGenerate: () -> Unit,
    onExport: () -> Unit,
    onExportPreset: (String) -> Unit = {},
    fills: dev.ninfenz.mobile.data.SlotFillResult? = null,
    onAutoFill: () -> Unit = {},
    onInsertFills: () -> Unit = {},
    slotValues: Map<String, String> = emptyMap(),
    onSlotValueChange: (String, String) -> Unit = { _, _ -> },
    sections: List<Pair<String, String>> = emptyList(),
    sectionResult: String? = null,
    sectionDiff: List<dev.ninfenz.mobile.data.DiffSegment> = emptyList(),
    sectionOutsideUnchanged: Boolean = true,
    onRecomputeSection: (String) -> Unit = {}
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("assembly_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.assembly_hint), style = NfType.meta)
        Button(
            onClick = onGenerate,
            enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(48.dp)
        ) {
            Text(
                stringResource(
                    if (busy) R.string.assembly_generating else R.string.assembly_generate
                )
            )
        }
        if (busy) CircularProgressIndicator(modifier = Modifier.size(24.dp))
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        if (markdown.isNullOrBlank()) {
            Text(
                stringResource(R.string.assembly_empty),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            return@Column
        }
        Text(stringResource(R.string.assembly_ready), style = NfType.itemTitle)
        MarkdownPreview(markdown = markdown, modifier = Modifier.fillMaxWidth())
        TextButton(
            onClick = onExport,
            modifier = Modifier.fillMaxWidth().height(48.dp)
        ) {
            Text(stringResource(R.string.assembly_pane_export))
        }
        sections.take(6).forEach { (id, title) ->
            TextButton(
                onClick = { onRecomputeSection(id) },
                enabled = !busy,
                modifier = Modifier.fillMaxWidth().height(48.dp)
            ) {
                Text(stringResource(R.string.assembly_section_recompute, title))
            }
        }
        if (sectionDiff.isNotEmpty()) {
            Text(stringResource(R.string.assembly_section_result), style = NfType.itemTitle)
            Text(
                stringResource(
                    if (sectionOutsideUnchanged) {
                        R.string.assembly_section_bytes_kept
                    } else {
                        R.string.assembly_section_bytes_changed
                    }
                ),
                style = NfType.meta,
                color = if (sectionOutsideUnchanged) {
                    MaterialTheme.colorScheme.onSurfaceVariant
                } else {
                    MaterialTheme.colorScheme.error
                }
            )
            val addColor = MaterialTheme.colorScheme.primaryContainer
            val removeColor = MaterialTheme.colorScheme.errorContainer
            Text(
                buildAnnotatedString {
                    sectionDiff.forEach { segment ->
                        val background = when (segment.op) {
                            dev.ninfenz.mobile.data.SectionDiff.ADD -> addColor
                            dev.ninfenz.mobile.data.SectionDiff.REMOVE -> removeColor
                            else -> Color.Transparent
                        }
                        withStyle(SpanStyle(background = background)) {
                            append(
                                when (segment.op) {
                                    dev.ninfenz.mobile.data.SectionDiff.ADD -> "+ "
                                    dev.ninfenz.mobile.data.SectionDiff.REMOVE -> "− "
                                    else -> "  "
                                }
                            )
                            append(segment.text)
                        }
                        append("\n")
                    }
                },
                style = NfType.body
            )
        } else {
            sectionResult?.let { text ->
                Text(stringResource(R.string.assembly_section_result), style = NfType.itemTitle)
                Text(text, style = NfType.body)
            }
        }
        TextButton(
            onClick = onAutoFill,
            enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(48.dp)
        ) { Text(stringResource(R.string.assembly_autofill)) }
        fills?.let { result ->
            if (result.fills.isEmpty()) {
                Text(stringResource(R.string.assembly_fill_empty), style = NfType.meta)
            } else {
                Text(
                    stringResource(R.string.assembly_fill_coverage, result.coverage, result.fills.size),
                    style = NfType.itemTitle
                )
                TextButton(
                    onClick = onInsertFills,
                    enabled = !busy,
                    modifier = Modifier.fillMaxWidth().height(48.dp)
                ) { Text(stringResource(R.string.assembly_fill_insert)) }
                if (result.accepted) {
                    Text(stringResource(R.string.assembly_fill_ok), style = NfType.meta)
                }
                result.fills.take(12).forEach { fill ->
                    OutlinedTextField(
                        value = slotValues[fill.slotId] ?: fill.text,
                        onValueChange = { onSlotValueChange(fill.slotId, it) },
                        label = {
                            Text(
                                stringResource(
                                    R.string.assembly_fill_slot,
                                    fill.slotName.ifBlank { fill.slotId },
                                    fill.confidence
                                )
                            )
                        },
                        modifier = Modifier.fillMaxWidth().testTag("slot_edit_" + fill.slotId)
                    )
                }
            }
        }
        Text(stringResource(R.string.assembly_pane), style = NfType.meta)
        listOf(
            "longform" to R.string.assembly_preset_longform,
            "report" to R.string.assembly_preset_report,
            "course" to R.string.assembly_preset_course
        ).forEach { (preset, label) ->
            TextButton(
                onClick = { onExportPreset(preset) },
                enabled = !busy,
                modifier = Modifier.fillMaxWidth().height(48.dp)
            ) {
                Text(stringResource(label))
            }
        }
    }
}
