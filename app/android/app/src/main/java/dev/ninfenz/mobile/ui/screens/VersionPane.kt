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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.DraftDiff
import dev.ninfenz.mobile.data.DraftVersion
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * A9 版本面板：保存快照、对比任意版本、恢复（恢复前自动存当前）。
 * diff 由 core draft-diff 计算；恢复走 session.restoreVersion。
 */
@Composable
internal fun VersionPane(
    versions: List<DraftVersion>,
    diff: DraftDiff?,
    diffTarget: String?,
    notice: String?,
    error: String?,
    onSave: () -> Unit,
    onDiff: (String) -> Unit,
    onRestore: (String) -> Unit
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("version_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.versions_hint), style = NfType.meta)
        Button(
            onClick = onSave,
            modifier = Modifier.fillMaxWidth().height(48.dp)
        ) { Text(stringResource(R.string.versions_save)) }
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        if (versions.isEmpty()) {
            Text(
                stringResource(R.string.versions_empty),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            return@Column
        }
        versions.asReversed().forEach { version ->
            Column(modifier = Modifier.fillMaxWidth().testTag("version_${version.id}")) {
                Text(
                    stringResource(
                        R.string.versions_blocks,
                        version.blocks,
                        version.digest.take(8)
                    ),
                    style = NfType.itemTitle
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(version.id, style = NfType.meta, modifier = Modifier.weight(1f))
                    TextButton(
                        onClick = { onDiff(version.id) },
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) { Text(stringResource(R.string.versions_diff)) }
                    TextButton(
                        onClick = { onRestore(version.id) },
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) { Text(stringResource(R.string.versions_restore)) }
                }
                if (diff != null && diffTarget == version.id) {
                    Text(
                        stringResource(
                            R.string.versions_diff_summary,
                            diff.added, diff.removed, diff.changed, diff.moved
                        ),
                        style = NfType.meta
                    )
                    diff.changes.take(8).forEach { change ->
                        val text = change.after ?: change.before ?: ""
                        Text(
                            "${change.op} · ${change.blockId} · ${text.take(16)}",
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
            }
        }
    }
}
