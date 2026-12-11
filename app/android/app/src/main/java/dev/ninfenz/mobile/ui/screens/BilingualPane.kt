package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.BilingualRow
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * A10 双语对照：左边源文、右边目标文，逐块「接受」把目标段插到源段后。
 *
 * 目标文默认由用户手填；`online=true`（online 变体且有可用模型）时额外提供
 * 「机器翻译/翻译全部」，失败原因由宿主展示，离线时完全不出现这两个入口。
 */
@Composable
internal fun BilingualPane(
    rows: List<BilingualRow>,
    targets: Map<String, String>,
    lang: String,
    notice: String? = null,
    error: String? = null,
    onLang: (String) -> Unit = {},
    onTargetChange: (String, String) -> Unit = { _, _ -> },
    onAccept: (BilingualRow) -> Unit = {},
    online: Boolean = false,
    busy: Boolean = false,
    onTranslate: (BilingualRow) -> Unit = {},
    onTranslateAll: (List<BilingualRow>) -> Unit = { _ -> },
    memory: Map<String, String> = emptyMap()
) {
    val rtl = lang in setOf("ar", "he", "fa", "ur")
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("bilingual_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.bilingual_hint), style = NfType.meta)
        if (busy) {
            Text(
                stringResource(R.string.bilingual_translating),
                style = NfType.meta,
                modifier = Modifier.testTag("bilingual_translating")
            )
        }
        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
            listOf(
                "en" to R.string.bilingual_lang_en,
                "ja" to R.string.bilingual_lang_ja,
                "ar" to R.string.bilingual_lang_ar
            ).forEach { (code, label) ->
                FilterChip(
                    selected = lang == code,
                    onClick = { onLang(code) },
                    label = { Text(stringResource(label)) },
                    modifier = Modifier.heightIn(min = 48.dp)
                )
            }
        }
        if (online && rows.isNotEmpty()) {
            TextButton(
                enabled = !busy,
                onClick = { onTranslateAll(rows) },
                modifier = Modifier.heightIn(min = 48.dp).testTag("bilingual_translate_all")
            ) { Text(stringResource(R.string.bilingual_machine_all)) }
        }
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        if (rows.isEmpty()) {
            Text(stringResource(R.string.bilingual_empty), style = NfType.meta, color = MaterialTheme.colorScheme.onSurfaceVariant)
            return@Column
        }
        rows.forEach { row ->
            Column(modifier = Modifier.fillMaxWidth().testTag("bilingual_row_" + row.blockId)) {
                Text(row.source, style = NfType.body)
                if (row.glossaryTerms.isNotEmpty()) {
                    Text(
                        stringResource(R.string.bilingual_terms, row.glossaryTerms.joinToString("、")),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.primary
                    )
                }
                OutlinedTextField(
                    value = targets[row.blockId].orEmpty(),
                    onValueChange = { onTargetChange(row.blockId, it) },
                    label = { Text(stringResource(R.string.bilingual_target)) },
                    textStyle = androidx.compose.ui.text.TextStyle(
                        textDirection = if (rtl) androidx.compose.ui.text.style.TextDirection.Rtl
                        else androidx.compose.ui.text.style.TextDirection.Ltr
                    ),
                    modifier = Modifier.fillMaxWidth().testTag("bilingual_target_" + row.blockId)
                )
                memory[row.blockId]?.takeIf { targets[row.blockId].isNullOrBlank() }?.let { remembered ->
                    TextButton(
                        onClick = { onTargetChange(row.blockId, remembered) },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("bilingual_memory_" + row.blockId)
                    ) {
                        Text(stringResource(R.string.bilingual_memory, remembered.take(24)))
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                    if (online) {
                        TextButton(
                            enabled = !busy,
                            onClick = { onTranslate(row) },
                            modifier = Modifier.heightIn(min = 48.dp)
                                .testTag("bilingual_translate_" + row.blockId)
                        ) { Text(stringResource(R.string.bilingual_machine)) }
                    }
                    TextButton(
                        enabled = targets[row.blockId]?.isNotBlank() == true,
                        onClick = { onAccept(row) },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("bilingual_accept_" + row.blockId)
                    ) { Text(stringResource(R.string.bilingual_accept)) }
                    TextButton(
                        enabled = targets[row.blockId]?.isNotBlank() == true,
                        onClick = { onTargetChange(row.blockId, "") },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("bilingual_reject_" + row.blockId)
                    ) { Text(stringResource(R.string.bilingual_reject)) }
                    val missing = dev.ninfenz.mobile.data.BilingualCheck.missingTerms(
                        targets[row.blockId].orEmpty(), row.glossaryTerms
                    )
                    if (missing.isNotEmpty()) {
                        Text(
                            stringResource(R.string.bilingual_missing_terms, missing.joinToString("、")),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.error,
                            modifier = Modifier.testTag("bilingual_missing_" + row.blockId)
                        )
                    }
                }
            }
        }
    }
}
