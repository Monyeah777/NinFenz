package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.DraftVariant
import dev.ninfenz.mobile.data.VariantOps
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * B4 变体面板：选形态 → 生成 → 预览 → 另存为草稿。
 * 变体由 core `variant-build` 做确定性结构变换，不是二次生成。
 */
@Composable
internal fun VariantPane(
    building: Boolean,
    error: String?,
    notice: String?,
    variants: List<DraftVariant>,
    onBuild: (List<String>) -> Unit,
    onSave: (DraftVariant) -> Unit
) {
    var selected by rememberSaveable {
        mutableStateOf(VariantOps.DEFAULT_FORMS.toSet())
    }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("variant_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.variant_hint), style = NfType.meta)
        Row(
            modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
        ) {
            VariantOps.FORMS.forEach { form ->
                FilterChip(
                    selected = form in selected,
                    onClick = {
                        selected = if (form in selected) selected - form else selected + form
                    },
                    label = { Text(stringResource(kindLabel(form))) },
                    modifier = Modifier.heightIn(min = 48.dp)
                )
            }
        }
        Button(
            onClick = { onBuild(VariantOps.FORMS.filter { it in selected }) },
            enabled = !building && selected.isNotEmpty(),
            modifier = Modifier.fillMaxWidth().height(48.dp)
        ) {
            Text(
                stringResource(
                    if (building) R.string.variant_building else R.string.variant_build
                )
            )
        }
        if (building) CircularProgressIndicator(modifier = Modifier.size(24.dp))
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        if (variants.isEmpty()) {
            Text(
                stringResource(R.string.variant_empty),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            return@Column
        }
        variants.forEach { variant ->
            Column(
                modifier = Modifier.fillMaxWidth().testTag("variant_${variant.kind}"),
                verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
            ) {
                Text(
                    stringResource(kindLabel(variant.kind)),
                    style = NfType.itemTitle
                )
                Text(
                    stringResource(R.string.variant_chars, variant.chars),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                VariantOps.preview(variant).forEach { line ->
                    Text(line, style = NfType.body, maxLines = 2)
                }
                TextButton(
                    onClick = { onSave(variant) },
                    modifier = Modifier.heightIn(min = 48.dp)
                ) {
                    Text(stringResource(R.string.variant_save))
                }
            }
        }
    }
}

private fun kindLabel(kind: String): Int = when (kind) {
    "summary" -> R.string.variant_kind_summary
    "qa" -> R.string.variant_kind_qa
    "cards" -> R.string.variant_kind_cards
    "report" -> R.string.variant_kind_report
    "outline" -> R.string.variant_kind_outline
    "long" -> R.string.variant_kind_long
    else -> R.string.variant_kind_summary
}
