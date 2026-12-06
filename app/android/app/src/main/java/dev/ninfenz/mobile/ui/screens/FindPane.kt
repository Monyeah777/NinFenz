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
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.CrossDraftSearch
import dev.ninfenz.mobile.data.FindReplace
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import kotlinx.serialization.json.JsonObject

/** A12 查找面板状态：由编辑器持有（rememberSaveable），切走再回来不丢查询。 */
data class FindPaneState(
    val query: String = "",
    val replacement: String = "",
    val regex: Boolean = false,
    val caseSensitive: Boolean = false,
    val wholeWord: Boolean = false
)

/** 进程死亡恢复用的 Saver（5 个基本值，不引入 Parcelable）。 */
internal val FindPaneStateSaver: androidx.compose.runtime.saveable.Saver<FindPaneState, Any> =
    androidx.compose.runtime.saveable.listSaver(
        save = { listOf(it.query, it.replacement, it.regex, it.caseSensitive, it.wholeWord) },
        restore = {
            FindPaneState(
                query = it[0] as String,
                replacement = it[1] as String,
                regex = it[2] as Boolean,
                caseSensitive = it[3] as Boolean,
                wholeWord = it[4] as Boolean
            )
        }
    )

/**
 * A12 查找/替换面板：跨块查找、正则、全部替换、批量统一标题层级。
 * 匹配在本地即时计算；替换进撤销栈并触发自动保存。
 */
@Composable
internal fun FindPane(
    blocks: List<JsonObject>,
    onReplaceAll: (query: String, replacement: String, regex: Boolean, ignoreCase: Boolean, wholeWord: Boolean) -> Int,
    onSetHeadingLevel: (level: Int) -> Int,
    onReplaceFirst: (query: String, replacement: String, regex: Boolean, ignoreCase: Boolean, wholeWord: Boolean) -> Boolean = { _, _, _, _, _ -> false },
    initialState: FindPaneState = FindPaneState(),
    onStateChange: (FindPaneState) -> Unit = {},
    crossResults: dev.ninfenz.mobile.data.CrossDraftResult? = null,
    crossBusy: Boolean = false,
    crossReplaceBusy: Boolean = false,
    crossReplaceNotice: String? = null,
    onSearchAll: ((query: String, regex: Boolean, ignoreCase: Boolean, wholeWord: Boolean) -> Unit)? = null,
    onReplaceAllDrafts: ((query: String, replacement: String, regex: Boolean, ignoreCase: Boolean, wholeWord: Boolean) -> Unit)? = null,
    onOpenHit: ((draftId: String, blockId: String) -> Unit)? = null,
    forceOffline: Boolean = false,
    onForceOfflineChange: (Boolean) -> Unit = {},
    onJumpBlock: ((String) -> Unit)? = null
) {
    var query by remember { mutableStateOf(initialState.query) }
    var replacement by remember { mutableStateOf(initialState.replacement) }
    var regex by remember { mutableStateOf(initialState.regex) }
    var caseSensitive by remember { mutableStateOf(initialState.caseSensitive) }
    var wholeWord by remember { mutableStateOf(initialState.wholeWord) }
    var structural by remember { mutableStateOf(false) }
    androidx.compose.runtime.LaunchedEffect(query, replacement, regex, caseSensitive, wholeWord) {
        onStateChange(FindPaneState(query, replacement, regex, caseSensitive, wholeWord))
    }
    var notice by remember { mutableStateOf<String?>(null) }
    var localConfirm by remember { mutableStateOf(false) }
    var levelMenu by remember { mutableStateOf(false) }
    var crossScope by remember { mutableStateOf(false) }
    var crossConfirm by remember { mutableStateOf(false) }
    androidx.compose.runtime.LaunchedEffect(query, replacement, crossScope) {
        crossConfirm = false
    }
    val context = LocalContext.current
    val matches = remember(blocks, query, regex, caseSensitive, wholeWord, structural) {
        if (structural) emptyList()
        else FindReplace.find(blocks, query, regex, ignoreCase = !caseSensitive, wholeWord = wholeWord)
    }
    val structHits = remember(blocks, query, structural) {
        if (structural) dev.ninfenz.mobile.data.BlockQuery.match(blocks, query) else emptyList()
    }
    // A12：替换一处后给出「还剩多少处」。只有「替换返回 true 且新匹配数正好少 1」才敢报剩余，
    // 否则（同时改了正文 / 替换文本与查询相同）只给中性的「当前匹配 N 处」，不去猜。
    var pendingReplaceBefore by remember { mutableStateOf<Int?>(null) }
    androidx.compose.runtime.LaunchedEffect(blocks) {
        val before = pendingReplaceBefore ?: return@LaunchedEffect
        pendingReplaceBefore = null
        notice = context.getString(
            if (matches.size == before - 1) {
                R.string.find_replaced_one_remaining
            } else {
                R.string.find_remaining_current
            },
            matches.size
        )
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
        Row(verticalAlignment = Alignment.CenterVertically) {
            Checkbox(
                checked = structural,
                onCheckedChange = { structural = it; notice = null },
                modifier = Modifier.heightIn(min = 48.dp).testTag("find_structural")
            )
            Text(stringResource(R.string.find_structural), style = NfType.label)
        }
        if (structural) {
            Text(
                stringResource(R.string.find_structural_hits, structHits.size),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("find_structural_count")
            )
            structHits.take(20).forEach { hit ->
                TextButton(
                    onClick = { onJumpBlock?.invoke(hit.blockId) },
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                        .testTag("find_struct_hit_" + hit.blockId)
                ) {
                    val label = when {
                        hit.type == "heading" && hit.level != null -> "H${hit.level} " + hit.text
                        else -> hit.type + " · " + hit.text
                    }
                    Text(label, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
        val matchLabel = if (query.isBlank()) {
            stringResource(R.string.find_no_match)
        } else {
            stringResource(R.string.find_matches, matches.size)
        }
        Text(matchLabel, style = NfType.meta)
        // A12 替换预览：查询非空时明确「会替换几处」，0 处时按钮同时被禁用。
        if (query.isNotBlank()) {
            val previewLabel = if (matches.isEmpty()) {
                stringResource(R.string.find_preview_none)
            } else {
                stringResource(R.string.find_preview_count, matches.size)
            }
            Text(
                previewLabel,
                style = NfType.meta,
                color = if (matches.isEmpty()) {
                    MaterialTheme.colorScheme.onSurfaceVariant
                } else {
                    MaterialTheme.colorScheme.primary
                },
                modifier = Modifier.testTag("find_preview")
            )
            val sample = remember(blocks, query, replacement, regex, caseSensitive, wholeWord) {
                FindReplace.sampleReplacement(
                    blocks, query, replacement, regex,
                    ignoreCase = !caseSensitive, wholeWord = wholeWord
                )
            }
            if (sample != null) {
                Text(
                    stringResource(R.string.find_sample_format, sample.before, sample.after),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.testTag("find_replace_sample")
                )
            }
            // A12 V2：影响面预览——替换前先看会影响哪些块，可逐个跳过去核对。
            if (matches.isNotEmpty()) {
                val affected = matches.map { it.blockId }.distinct()
                Text(
                    stringResource(R.string.find_impact_count, affected.size),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.testTag("find_impact_count")
                )
                matches.distinctBy { it.blockId }.take(5).forEach { match ->
                    TextButton(
                        onClick = { onJumpBlock?.invoke(match.blockId) },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                            .testTag("find_impact_" + match.blockId)
                    ) {
                        Text(
                            match.blockId + " · " + match.snippet,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }
            }
        }
        notice?.let { Notice(it, Tone.INFO) }
        if (onSearchAll != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(
                    checked = crossScope,
                    onCheckedChange = { crossScope = it },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("find_scope_all")
                )
                Text(stringResource(R.string.find_scope_all), style = NfType.label)
                TextButton(
                    onClick = { onSearchAll(query, regex, !caseSensitive, wholeWord) },
                    enabled = query.isNotBlank() && !crossBusy,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("find_search_all")
                ) { Text(stringResource(if (crossBusy) R.string.find_searching else R.string.find_search_all)) }
            }
            if (crossScope) {
                FilterChip(
                    selected = forceOffline,
                    onClick = { onForceOfflineChange(!forceOffline) },
                    label = { Text(stringResource(R.string.find_force_offline)) },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("find_force_offline")
                )
                val cross = crossResults
                if (cross != null) {
                    val truncatedSuffix = if (cross.truncated) stringResource(R.string.find_cross_truncated) else ""
                    val sourceSuffix = if (cross.source == dev.ninfenz.mobile.data.SearchSource.OFFLINE) {
                        stringResource(R.string.find_cross_offline)
                    } else {
                        ""
                    }
                    val suffix = truncatedSuffix + sourceSuffix
                    Text(
                        if (cross.empty) {
                            stringResource(R.string.find_cross_empty)
                        } else {
                            stringResource(R.string.find_cross_summary, cross.hits.size, cross.draftCount) + suffix
                        },
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.testTag("find_cross_summary")
                    )
                    if (!cross.empty && replacement.isNotBlank() && onReplaceAllDrafts != null) {
                        if (!crossConfirm) {
                            OutlinedButton(
                                onClick = { crossConfirm = true },
                                enabled = !crossReplaceBusy,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(48.dp)
                                    .testTag("find_cross_replace_all")
                            ) { Text(stringResource(R.string.find_cross_replace_all)) }
                        } else {
                            Text(
                                stringResource(
                                    R.string.find_cross_replace_confirm_hint,
                                    cross.totalHits,
                                    cross.draftCount
                                ),
                                style = NfType.meta
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                                OutlinedButton(
                                    onClick = { crossConfirm = false },
                                    enabled = !crossReplaceBusy,
                                    modifier = Modifier
                                        .weight(1f)
                                        .height(48.dp)
                                        .testTag("find_cross_replace_cancel")
                                ) { Text(stringResource(R.string.find_cross_replace_cancel)) }
                                Button(
                                    onClick = {
                                        crossConfirm = false
                                        onReplaceAllDrafts(
                                            query,
                                            replacement,
                                            regex,
                                            !caseSensitive,
                                            wholeWord
                                        )
                                    },
                                    enabled = !crossReplaceBusy,
                                    modifier = Modifier
                                        .weight(1f)
                                        .height(48.dp)
                                        .testTag("find_cross_replace_confirm")
                                ) { Text(stringResource(R.string.find_cross_replace_confirm)) }
                            }
                        }
                    }
                    if (crossReplaceBusy) {
                        Text(
                            stringResource(R.string.find_cross_replacing),
                            style = NfType.meta,
                            modifier = Modifier.testTag("find_cross_replacing")
                        )
                    }
                    crossReplaceNotice?.let {
                        Text(
                            it,
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.testTag("find_cross_replace_notice")
                        )
                    }
                    cross.hits.take(20).forEach { hit ->
                        TextButton(
                            onClick = { onOpenHit?.invoke(hit.draftId, hit.blockId) },
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(min = 48.dp)
                                .testTag("find_cross_hit_" + hit.draftId + "_" + hit.blockId)
                        ) {
                            val line = stringResource(R.string.find_cross_hit, hit.draftTitle, hit.snippet)
                            val offset = line.indexOf(hit.snippet)
                            val ranges = if (offset >= 0) {
                                CrossDraftSearch.highlightRanges(
                                    hit.snippet,
                                    query,
                                    regex = regex,
                                    ignoreCase = !caseSensitive,
                                    wholeWord = wholeWord
                                ).map { (it.first + offset)..(it.last + offset) }
                            } else {
                                emptyList()
                            }
                            Text(
                                highlightRanges(line, ranges, MaterialTheme.colorScheme.primary.copy(alpha = 0.22f)),
                                style = NfType.meta
                            )
                        }
                    }
                }
            }
        }
        matches.take(20).forEach { match ->
            Text(
                "${match.blockId} · ${match.snippet}",
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        OutlinedButton(
            onClick = {
                val before = matches.size
                val replaced = onReplaceFirst(query, replacement, regex, !caseSensitive, wholeWord)
                if (replaced) {
                    pendingReplaceBefore = before
                    notice = context.getString(R.string.find_replaced_one)
                } else {
                    pendingReplaceBefore = null
                    notice = context.getString(R.string.find_no_match)
                }
            },
            enabled = query.isNotBlank() && matches.isNotEmpty(),
            modifier = Modifier.fillMaxWidth().height(48.dp).testTag("find_replace_one")
        ) {
            Text(stringResource(R.string.find_replace_one))
        }
        Button(
            onClick = {
                if (matches.size > 20 && !localConfirm) {
                    localConfirm = true
                    return@Button
                }
                localConfirm = false
                val count = onReplaceAll(query, replacement, regex, !caseSensitive, wholeWord)
                notice = if (count > 0) {
                    context.getString(R.string.find_replaced, count)
                } else {
                    context.getString(R.string.find_no_match)
                }
            },
            enabled = query.isNotBlank() && matches.isNotEmpty(),
            modifier = Modifier.fillMaxWidth().height(48.dp).testTag("find_replace_all")
        ) {
            Text(stringResource(R.string.find_replace_all))
        }
        if (localConfirm) {
            Text(
                stringResource(R.string.find_replace_confirm_hint, matches.size),
                style = NfType.meta,
                modifier = Modifier.testTag("find_replace_confirm_hint")
            )
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                OutlinedButton(
                    onClick = { localConfirm = false },
                    modifier = Modifier.weight(1f).height(48.dp).testTag("find_replace_cancel")
                ) { Text(stringResource(R.string.find_replace_cancel)) }
                Button(
                    onClick = {
                        localConfirm = false
                        val count = onReplaceAll(query, replacement, regex, !caseSensitive, wholeWord)
                        notice = if (count > 0) {
                            context.getString(R.string.find_replaced, count)
                        } else {
                            context.getString(R.string.find_no_match)
                        }
                    },
                    modifier = Modifier.weight(1f).height(48.dp).testTag("find_replace_confirm")
                ) { Text(stringResource(R.string.find_replace_confirm)) }
            }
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

/** 把闭区间列表画成底色高亮；区间越界自动裁剪，不改变文本内容。 */
private fun highlightRanges(text: String, ranges: List<IntRange>, color: Color): AnnotatedString =
    buildAnnotatedString {
        append(text)
        ranges.forEach { range ->
            val start = range.first.coerceIn(0, text.length)
            val end = (range.last + 1).coerceIn(start, text.length)
            if (end > start) addStyle(SpanStyle(background = color), start, end)
        }
    }
