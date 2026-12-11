package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.model.ModuleCandidate
import dev.ninfenz.mobile.model.ModuleRecall
import dev.ninfenz.mobile.ui.components.NfCard
import dev.ninfenz.mobile.ui.components.NfSectionHeader
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * 模块候选面板（C3）：最多 5 个候选，每条一行理由（来自 core `module-recall`）。
 *
 * 两件必须显式说的事：
 * - 缺信号（没有 history）就写「只按需求命中排序」，不假装是「成功率最高」；
 * - 被拒数量写出来，让人知道不是「只有这几个模块」。
 */
@Composable
internal fun ModuleCandidatePanel(
    recall: ModuleRecall,
    onPick: (ModuleCandidate) -> Unit
) {
    NfSectionHeader(stringResource(R.string.module_candidates_title))
    val shown = recall.candidates.take(5)
    if (shown.isEmpty()) {
        Text(
            stringResource(R.string.module_candidates_empty),
            style = NfType.meta,
            modifier = Modifier.padding(horizontal = NfSpacing.page)
        )
    } else {
        Column(
            verticalArrangement = Arrangement.spacedBy(NfSpacing.xs),
            modifier = Modifier.padding(horizontal = NfSpacing.page)
        ) {
            shown.forEach { candidate ->
                NfCard(
                    modifier = Modifier
                        .testTag("module-candidate-" + candidate.id)
                        .clickable { onPick(candidate) }
                ) {
                    Text(candidate.title.ifBlank { candidate.id }, style = NfType.itemTitle)
                    Text(
                        stringResource(R.string.module_candidate_line, candidate.score, candidate.reason),
                        style = NfType.meta
                    )
                }
            }
        }
    }
    if (recall.rejected.isNotEmpty()) {
        Text(
            stringResource(R.string.module_candidates_rejected, recall.rejected.size),
            style = NfType.meta,
            modifier = Modifier.padding(horizontal = NfSpacing.page)
        )
    }
    if (recall.signalsMissing.isNotEmpty()) {
        Text(
            stringResource(R.string.module_candidates_missing, recall.signalsMissing.joinToString(",")),
            style = NfType.meta,
            color = MaterialTheme.colorScheme.secondary,
            modifier = Modifier.padding(horizontal = NfSpacing.page)
        )
    }
}
