package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.clickable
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
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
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
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.QualityFilter
import dev.ninfenz.mobile.data.QualityIssue
import dev.ninfenz.mobile.data.key
import dev.ninfenz.mobile.data.StyleProfile
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * A7 风格档案 + B7 质量建议面板。
 * 风格只喂给检查（禁词/术语/句长），不自动改写；问题只提示，导出不被拦。
 */
@Composable
internal fun QualityPane(
    styles: List<StyleProfile>,
    selected: StyleProfile?,
    issues: List<QualityIssue>,
    busy: Boolean,
    error: String?,
    notice: String?,
    onSelect: (StyleProfile?) -> Unit,
    onCheck: () -> Unit,
    onSaveStyle: (StyleProfile) -> Unit,
    onJump: (String) -> Unit = {},
    onAutoFix: () -> Unit = {},
    onApplyStyle: () -> Unit = {},
    onDeleteStyle: ((StyleProfile) -> Unit)? = null,
    ignored: Set<String> = emptySet(),
    onIgnore: (QualityIssue) -> Unit = {},
    onRestore: (QualityIssue) -> Unit = {},
    onIgnoreCode: ((String) -> Unit)? = null,
    coverage: dev.ninfenz.mobile.data.QualityCoverage? = null,
    stale: Boolean = false,
    fingerprint: dev.ninfenz.mobile.data.StyleFingerprint? = null,
    reviewBusy: Boolean = false,
    reviewNote: String? = null,
    onReview: (() -> Unit)? = null,
    onInduce: ((name: String, sample: String) -> Unit)? = null,
    score: dev.ninfenz.mobile.data.QualityScore.Result? = null,
    argument: dev.ninfenz.mobile.data.ArgumentGraph.Graph? = null,
    provenance: dev.ninfenz.mobile.data.DraftProvenance.Report? = null,
) {
    var styleMenu by remember { mutableStateOf(false) }
    var name by remember(selected) { mutableStateOf(selected?.name.orEmpty()) }
    var banned by remember(selected) { mutableStateOf(selected?.banned?.joinToString("，") ?: "") }
    var glossary by remember(selected) {
        mutableStateOf(
            selected?.glossary?.joinToString("\n") { (term, aliases) ->
                if (aliases.isEmpty()) term else "$term=${aliases.joinToString(",")}"
            } ?: ""
        )
    }
    var maxSentence by remember(selected) { mutableStateOf(selected?.maxSentence?.toString() ?: "") }
    var tone by remember(selected) { mutableStateOf(selected?.tone.orEmpty()) }
    var person by remember(selected) { mutableStateOf(selected?.person.orEmpty()) }
    val defaultName = stringResource(R.string.quality_default_name)
    var showIgnored by remember { mutableStateOf(false) }
    var induceOpen by remember { mutableStateOf(false) }
    var induceName by remember { mutableStateOf("") }
    var induceSample by remember { mutableStateOf("") }
    var severityFilter by remember { mutableStateOf<String?>(null) }
    val visibleIssues = remember(issues, ignored, showIgnored, severityFilter) {
        QualityFilter.visible(issues, ignored, showIgnored, severityFilter)
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("quality_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.quality_hint), style = NfType.meta)
        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Text(stringResource(R.string.quality_style), style = NfType.label)
            TextButton(onClick = { styleMenu = true }, modifier = Modifier.heightIn(min = 48.dp)) {
                Text(selected?.name ?: stringResource(R.string.quality_style_default))
            }
            DropdownMenu(expanded = styleMenu, onDismissRequest = { styleMenu = false }) {
                DropdownMenuItem(
                    text = { Text(stringResource(R.string.quality_style_default)) },
                    onClick = { styleMenu = false; onSelect(null) }
                )
                styles.forEach { style ->
                    DropdownMenuItem(
                        text = { Text(style.name) },
                        onClick = { styleMenu = false; onSelect(style) }
                    )
                }
            }
            OutlinedButton(
                onClick = onAutoFix,
                enabled = !busy,
                modifier = Modifier.height(48.dp).testTag("quality_auto_fix")
            ) { Text(stringResource(R.string.quality_auto_fix)) }
            Button(
                onClick = onCheck,
                enabled = !busy,
                modifier = Modifier.height(48.dp)
            ) {
                Text(
                    stringResource(if (busy) R.string.quality_checking else R.string.quality_check)
                )
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedButton(
                onClick = onApplyStyle,
                enabled = selected != null && !busy,
                modifier = Modifier.heightIn(min = 48.dp).testTag("quality_apply_style")
            ) { Text(stringResource(R.string.quality_apply_style)) }
            Text(
                stringResource(R.string.quality_apply_hint),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(start = NfSpacing.s).weight(1f)
            )
        }
        if (busy) CircularProgressIndicator(modifier = Modifier.size(24.dp))
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        fingerprint?.let { fp ->
            Text(
                stringResource(
                    R.string.quality_fingerprint,
                    fp.sentences, fp.meanSentence, (fp.longSentenceRatio * 100).toInt(),
                    fp.commaPer100, fp.dominantPerson ?: stringResource(R.string.quality_fingerprint_unknown),
                ),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("quality_fingerprint")
            )
            if (fp.mixedPerson) {
                Text(
                    stringResource(R.string.quality_fingerprint_mixed_person, fp.firstPerson, fp.secondPerson, fp.thirdPerson),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.testTag("quality_fingerprint_person")
                )
            }
        }
        if (onReview != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton(
                    onClick = onReview,
                    enabled = !reviewBusy,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("quality_ai_review")
                ) { Text(stringResource(if (reviewBusy) R.string.quality_ai_reviewing else R.string.quality_ai_review)) }
            }
            reviewNote?.let {
                Text(
                    it,
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.testTag("quality_ai_review_note")
                )
            }
        }
        if (stale) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth().testTag("quality_stale")
            ) {
                Text(
                    stringResource(R.string.quality_stale),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.error,
                    modifier = Modifier.weight(1f)
                )
                TextButton(
                    onClick = onCheck,
                    enabled = !busy,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("quality_recheck")
                ) { Text(stringResource(R.string.quality_recheck)) }
            }
        }
        coverage?.let { stats ->
            Text(
                stringResource(R.string.quality_coverage, stats.covered, stats.headings, stats.percent),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("quality_coverage")
            )
            if (stats.missing.isNotEmpty()) {
                Text(
                    stringResource(R.string.quality_coverage_missing, stats.missing.take(3).joinToString("、")),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.error
                )
            }
        }
        score?.let { result ->
            Text(
                stringResource(R.string.quality_score, result.score),
                style = NfType.itemTitle,
                color = if (result.score >= 80) MaterialTheme.colorScheme.primary
                else MaterialTheme.colorScheme.error,
                modifier = Modifier.testTag("quality_score")
            )
            result.components.forEach { component ->
                Text(
                    stringResource(
                        R.string.quality_score_component,
                        component.label,
                        component.delta,
                        component.reason
                    ),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        }
        provenance?.let { report ->
            val names = report.hits.map { it.source.name }.filter { it.isNotBlank() }.distinct()
            Text(
                if (names.isEmpty()) {
                    stringResource(R.string.quality_provenance_none, report.total)
                } else {
                    stringResource(
                        R.string.quality_provenance,
                        report.attributed,
                        report.total,
                        names.take(3).joinToString(" / ")
                    )
                },
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("quality_provenance")
            )
        }
        argument?.let { graph ->
            Text(
                stringResource(
                    R.string.quality_argument_graph,
                    graph.claims.size,
                    graph.evidenceCount,
                    graph.orphans
                ),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("quality_argument_graph")
            )
        }
        if (issues.isNotEmpty()) {
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                listOf(null to R.string.quality_severity_all, "error" to R.string.quality_severity_error,
                    "warn" to R.string.quality_severity_warn, "info" to R.string.quality_severity_info
                ).forEach { (value, label) ->
                    TextButton(
                        onClick = { severityFilter = value },
                        modifier = Modifier.heightIn(min = 48.dp)
                            .testTag("quality_severity_" + (value ?: "all"))
                    ) {
                        Text(
                            stringResource(label),
                            style = if (severityFilter == value) NfType.label else NfType.meta
                        )
                    }
                }
            }
        }
        if (ignored.isNotEmpty()) {
            TextButton(
                onClick = { showIgnored = !showIgnored },
                modifier = Modifier.heightIn(min = 48.dp).testTag("quality_toggle_ignored")
            ) {
                Text(
                    stringResource(
                        if (showIgnored) R.string.quality_hide_ignored
                        else R.string.quality_show_ignored,
                        ignored.size
                    )
                )
            }
        }
        if (visibleIssues.isEmpty()) {
            Text(
                stringResource(R.string.quality_empty),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        } else {
            Text(stringResource(R.string.quality_issues, visibleIssues.size), style = NfType.itemTitle)
            visibleIssues.take(30).forEach { issue ->
                val key = issue.key()
                val isIgnored = key in ignored
                Column(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        "${issue.code} · ${issue.blockId ?: "-"} · ${issue.message}",
                        modifier = Modifier
                            .fillMaxWidth()
                            .then(
                                if (issue.blockId != null) {
                                    Modifier.clickable { onJump(issue.blockId) }
                                } else {
                                    Modifier
                                }
                            ),
                        style = NfType.meta,
                        color = when {
                            isIgnored -> MaterialTheme.colorScheme.onSurfaceVariant
                            issue.severity == "error" -> MaterialTheme.colorScheme.error
                            else -> MaterialTheme.colorScheme.onSurfaceVariant
                        }
                    )
                    TextButton(
                        onClick = { if (isIgnored) onRestore(issue) else onIgnore(issue) },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("quality_ignore_" + key)
                    ) {
                        Text(
                            stringResource(
                                if (isIgnored) R.string.quality_restore else R.string.quality_ignore
                            )
                        )
                    }
                    if (!isIgnored && onIgnoreCode != null) {
                        TextButton(
                            onClick = { onIgnoreCode.invoke(issue.code) },
                            modifier = Modifier.heightIn(min = 48.dp)
                                .testTag("quality_ignore_code_" + key)
                        ) { Text(stringResource(R.string.quality_ignore_code)) }
                    }
                }
            }
        }
        Text(stringResource(R.string.quality_style), style = NfType.itemTitle)
        OutlinedTextField(
            value = name,
            onValueChange = { name = it },
            label = { Text(stringResource(R.string.quality_style_name)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("quality_style_name")
        )
        OutlinedTextField(
            value = tone,
            onValueChange = { tone = it },
            label = { Text(stringResource(R.string.quality_style_tone)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("quality_style_tone")
        )
        OutlinedTextField(
            value = person,
            onValueChange = { person = it },
            label = { Text(stringResource(R.string.quality_style_person)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("quality_style_person")
        )
        OutlinedTextField(
            value = banned,
            onValueChange = { banned = it },
            label = { Text(stringResource(R.string.quality_banned)) },
            modifier = Modifier.fillMaxWidth()
        )
        OutlinedTextField(
            value = glossary,
            onValueChange = { glossary = it },
            label = { Text(stringResource(R.string.quality_glossary)) },
            modifier = Modifier.fillMaxWidth()
        )
        OutlinedTextField(
            value = maxSentence,
            onValueChange = { it.filter(Char::isDigit).let { digits -> maxSentence = digits } },
            label = { Text(stringResource(R.string.quality_max_sentence)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )
        TextButton(
            onClick = {
                onSaveStyle(
                    StyleProfile(
                        // 编辑已有档案时保留 id，改名不等于新建；新档案才生成 id。
                        id = selected?.id ?: StyleProfile.styleId(name.trim().ifEmpty { defaultName }),
                        name = name.trim().ifEmpty { defaultName },
                        tone = tone.trim(),
                        person = person.trim(),
                        maxSentence = maxSentence.toIntOrNull(),
                        banned = parseList(banned),
                        glossary = parseGlossary(glossary)
                    )
                )
            },
            enabled = name.isNotBlank(),
            modifier = Modifier.fillMaxWidth().height(48.dp)
        ) {
            Text(stringResource(R.string.quality_save_style))
        }
        if (onInduce != null) {
            TextButton(
                onClick = {
                    induceOpen = true
                    induceName = name
                    induceSample = ""
                },
                modifier = Modifier.fillMaxWidth().height(48.dp).testTag("quality_induce")
            ) { Text(stringResource(R.string.quality_induce)) }
        }
        if (induceOpen) {
            Text(stringResource(R.string.quality_induce_hint), style = NfType.meta)
            OutlinedTextField(
                value = induceName,
                onValueChange = { induceName = it },
                label = { Text(stringResource(R.string.quality_induce_name)) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth().testTag("quality_induce_name")
            )
            OutlinedTextField(
                value = induceSample,
                onValueChange = { induceSample = it },
                label = { Text(stringResource(R.string.quality_induce_sample)) },
                modifier = Modifier.fillMaxWidth().testTag("quality_induce_sample")
            )
            TextButton(
                onClick = {
                    induceOpen = false
                    onInduce?.invoke(induceName, induceSample)
                },
                modifier = Modifier.fillMaxWidth().height(48.dp).testTag("quality_induce_apply")
            ) { Text(stringResource(R.string.quality_induce_apply)) }
        }
        if (selected != null && onDeleteStyle != null) {
            TextButton(
                onClick = { onDeleteStyle.invoke(selected) },
                modifier = Modifier.fillMaxWidth().height(48.dp).testTag("quality_delete_style")
            ) { Text(stringResource(R.string.quality_delete_style)) }
        }
    }
}

private fun parseList(raw: String): List<String> =
    raw.split(',', '，', '\n')
        .map { it.trim() }
        .filter { it.isNotEmpty() }

private fun parseGlossary(raw: String): List<Pair<String, List<String>>> =
    raw.split('\n').mapNotNull { line ->
        val trimmed = line.trim()
        if (trimmed.isEmpty()) return@mapNotNull null
        val parts = trimmed.split('=', limit = 2)
        val term = parts[0].trim()
        if (term.isEmpty()) return@mapNotNull null
        val aliases = if (parts.size > 1) parseList(parts[1]) else emptyList()
        term to aliases
    }
