package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.AppPrefs
import dev.ninfenz.mobile.data.FeatureGate
import dev.ninfenz.mobile.data.PromptCompileOutcome
import dev.ninfenz.mobile.data.PromptCompiler
import dev.ninfenz.mobile.model.CompiledPromptPack
import dev.ninfenz.mobile.share.ShareExporter
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import kotlinx.coroutines.launch

/** 提示词包对 Free 档的试用上限；Pro 不限。 */
internal const val PROMPT_PACK_FREE_TRIES = 3

/** 纯判据（供单测）：Pro 永远放行；Free 只有前 N 次。 */
internal fun promptTrialAllows(pro: Boolean, used: Int): Boolean = pro || used < PROMPT_PACK_FREE_TRIES

/**
 * 生成提示词包：把当前项目的 spec + 已填槽位交给核心编译成 nf-prompt-pack/1。
 * 只用本地核心（无网络权限）；失败必带 code/message/fix，写进 promptPackNote。
 */
internal fun DeliveryUiState.openPromptPack() {
    if (promptPackBusy) return
    // 用项目里的原始 spec JSON（保留 domain/constraints/acceptance/references 等字段）；
    // 只回写 MdSpec 会丢字段，核心 schema 校验直接红（真机实测 $.domain 缺失）。
    val spec = artifacts?.specJson
    if (spec == null || specMeta == null) {
        promptPackNote = context.getString(R.string.prompt_pack_need_spec)
        return
    }
    val prefs = AppPrefs(context)
    val pro = FeatureGate.allows("prompt.compile")
    if (!promptTrialAllows(pro, prefs.promptCompileUses)) {
        promptPackNote = context.getString(R.string.prompt_pack_trial_exhausted, PROMPT_PACK_FREE_TRIES)
        return
    }
    promptPackBusy = true
    promptPackNote = null
    scope.launch {
        try {
            val filled = inputs.filterValues { it.isNotBlank() }
            when (val outcome = PromptCompiler().compile(spec, filled)) {
                is PromptCompileOutcome.Ok -> {
                    promptPack = outcome.pack
                    showPromptPack = true
                    if (!pro) prefs.promptCompileUses = prefs.promptCompileUses + 1
                    promptPackNote = context.getString(
                        R.string.prompt_pack_ready,
                        outcome.pack.activeTasks().size
                    )
                }
                is PromptCompileOutcome.Failure -> {
                    promptPackNote = context.getString(R.string.prompt_pack_failed, outcome.message, outcome.fix)
                }
            }
        } finally {
            promptPackBusy = false
        }
    }
}

/** 提示词包预览：全文只读可选中，复制/分享后交给任意 AI；回填走同一页的「批量导入」。 */
@Composable
internal fun PromptPackDialog(pack: CompiledPromptPack, onDismiss: () -> Unit, onCopied: () -> Unit) {
    val context = LocalContext.current
    val clipboard = LocalClipboardManager.current
    val active = pack.activeTasks().size
    val skipped = pack.tasks.size - active
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.prompt_pack_title)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                Text(
                    stringResource(R.string.prompt_pack_meta, active, skipped, pack.bundleMarkdown.length),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                SelectionContainer {
                    Text(
                        pack.bundleMarkdown,
                        style = NfType.meta.copy(fontFamily = FontFamily.Monospace),
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(max = 360.dp)
                            .background(MaterialTheme.colorScheme.surfaceVariant)
                            .padding(NfSpacing.s)
                            .verticalScroll(rememberScrollState())
                    )
                }
                Text(
                    stringResource(R.string.prompt_pack_hint),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                    TextButton(onClick = {
                        clipboard.setText(AnnotatedString(pack.bundleMarkdown))
                        onCopied()
                    }) { Text(stringResource(R.string.prompt_pack_copy)) }
                    TextButton(onClick = {
                        runCatching {
                            val file = ShareExporter.writeSharedFile(context, "nf-prompt-pack", "md", pack.bundleMarkdown)
                            context.startActivity(
                                ShareExporter.shareFileIntent(
                                    context,
                                    file,
                                    "text/markdown",
                                    context.getString(R.string.prompt_pack_share_subject)
                                )
                            )
                        }
                    }) { Text(stringResource(R.string.prompt_pack_share)) }
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text(stringResource(android.R.string.ok)) } }
    )
}
