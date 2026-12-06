package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.Alignment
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
    slotSpec: kotlinx.serialization.json.JsonObject? = null,
    sections: List<Pair<String, String>> = emptyList(),
    sectionResult: String? = null,
    sectionDiff: List<dev.ninfenz.mobile.data.DiffSegment> = emptyList(),
    sectionOutsideUnchanged: Boolean = true,
    sectionReused: Boolean = false,
    lockedSections: Set<String> = emptySet(),
    onToggleSectionLock: (String) -> Unit = {},
    sectionStaleHint: String? = null,
    onRecomputeSection: (String) -> Unit = {}
) {
    // 折叠的组（按组 index）；只影响组内编排，不影响覆盖率与跨组配额。
    var collapsedGroups by remember { mutableStateOf(emptySet<Int>()) }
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
            val locked = id in lockedSections
            Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                TextButton(
                    onClick = { onRecomputeSection(id) },
                    enabled = !busy && !locked,
                    modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                        .testTag("section_recompute_$id")
                ) {
                    Text(stringResource(R.string.assembly_section_recompute, title))
                }
                TextButton(
                    onClick = { onToggleSectionLock(id) },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("section_lock_$id")
                ) {
                    Text(
                        stringResource(
                            if (locked) R.string.assembly_section_unlock else R.string.assembly_section_lock
                        )
                    )
                }
            }
        }
        if (sectionStaleHint != null) {
            Text(
                sectionStaleHint,
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("section_stale_hint")
            )
        }
        if (lockedSections.isNotEmpty()) {
            Text(
                stringResource(R.string.assembly_section_locked_note, lockedSections.size),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        if (sectionReused) {
            Text(
                stringResource(R.string.assembly_section_reused),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.primary,
                modifier = Modifier.testTag("section_reused")
            )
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
                val conflicts = SlotConflicts.check(slotSpec, result.fills, slotValues)
                if (conflicts.isNotEmpty()) {
                    val oversized = conflicts.count { it.kind == SlotConflicts.OVERSIZED }
                    val missing = conflicts.count { it.kind == SlotConflicts.MISSING }
                    Text(
                        stringResource(R.string.assembly_slot_conflict_summary, conflicts.size, oversized, missing),
                        style = NfType.itemTitle,
                        color = MaterialTheme.colorScheme.error,
                        modifier = Modifier.testTag("slot_conflict_summary")
                    )
                    conflicts.forEach { conflict ->
                        Text(
                            if (conflict.kind == SlotConflicts.MISSING) {
                                stringResource(
                                    R.string.assembly_slot_conflict_missing,
                                    conflict.slotName.ifBlank { conflict.slotId }
                                )
                            } else {
                                stringResource(
                                    R.string.assembly_slot_conflict_over,
                                    conflict.slotName.ifBlank { conflict.slotId },
                                    conflict.maxChars,
                                    conflict.actual
                                )
                            },
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.error,
                            modifier = Modifier.testTag("slot_conflict_" + conflict.slotId)
                        )
                    }
                }
                // 按章分组渲染；跨组总量仍限制 12 条，保持原有可预期性。
                // 折叠状态只影响该组槽位编辑行，覆盖率与标题始终可见。
                var remaining = 12
                dev.ninfenz.mobile.data.SlotGroups.stats(slotSpec, result.fills, slotValues)
                    .forEachIndexed { index, group ->
                        if (remaining <= 0) return@forEachIndexed
                        val shown = group.fills.take(remaining)
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(
                                group.title ?: stringResource(R.string.slot_group_ungrouped),
                                style = NfType.itemTitle,
                                modifier = Modifier.weight(1f).testTag("slot_group_$index")
                            )
                            TextButton(
                                onClick = {
                                    collapsedGroups = if (index in collapsedGroups) {
                                        collapsedGroups - index
                                    } else {
                                        collapsedGroups + index
                                    }
                                },
                                modifier = Modifier.heightIn(min = 48.dp).testTag("slot_group_toggle_$index")
                            ) {
                                Text(
                                    stringResource(
                                        if (index in collapsedGroups) R.string.slot_group_expand
                                        else R.string.slot_group_collapse
                                    )
                                )
                            }
                        }
                        Text(
                            stringResource(
                                R.string.slot_group_coverage,
                                group.filled,
                                group.total,
                                group.percent
                            ),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.testTag("slot_group_coverage_$index")
                        )
                        if (index !in collapsedGroups) shown.forEach { fill ->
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
                        // 折叠组仍占用跨组配额：折叠不应让后续组多出槽位。
                        remaining -= shown.size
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

/** B2 槽位冲突：只用 spec 里已有的 required 与 budget.max_chars，不自造阈值。 */
internal object SlotConflicts {
    const val OVERSIZED = "oversized"
    const val MISSING = "missing"

    data class Conflict(
        val slotId: String,
        val slotName: String,
        val kind: String,
        val maxChars: Int = 0,
        val actual: Int = 0
    )

    fun check(
        spec: kotlinx.serialization.json.JsonObject?,
        fills: List<dev.ninfenz.mobile.data.SlotFill>,
        values: Map<String, String>
    ): List<Conflict> {
        spec ?: return emptyList()
        val slots = (spec["slots"] as? kotlinx.serialization.json.JsonArray) ?: return emptyList()
        val byId = slots.mapNotNull { it as? kotlinx.serialization.json.JsonObject }
            .associateBy {
                (it["id"] as? kotlinx.serialization.json.JsonPrimitive)?.content.orEmpty()
            }
        return fills.mapNotNull { fill ->
            val slot = byId[fill.slotId] ?: return@mapNotNull null
            val text = values[fill.slotId] ?: fill.text
            val required = (slot["required"] as? kotlinx.serialization.json.JsonPrimitive)
                ?.content?.toBoolean() ?: false
            val maxChars = ((slot["budget"] as? kotlinx.serialization.json.JsonObject)
                ?.get("max_chars") as? kotlinx.serialization.json.JsonPrimitive)
                ?.content?.toIntOrNull() ?: 0
            val len = text.codePointCount(0, text.length)
            when {
                required && text.isBlank() -> Conflict(fill.slotId, fill.slotName, MISSING)
                maxChars > 0 && len > maxChars -> Conflict(fill.slotId, fill.slotName, OVERSIZED, maxChars, len)
                else -> null
            }
        }
    }
}
