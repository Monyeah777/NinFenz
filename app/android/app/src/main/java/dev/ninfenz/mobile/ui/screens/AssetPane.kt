package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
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
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.Asset
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** A6 素材面板：搜索 → 列表 → 插入为带 digest 的引用块。 */
@Composable
internal fun AssetPane(
    assets: List<Asset>,
    notice: String?,
    error: String?,
    onSearch: (String) -> Unit,
    onInsert: (Asset) -> Unit,
    onSaveCurrent: () -> Unit = {},
    onDelete: (Asset) -> Unit = {},
    isReferenced: (Asset) -> Boolean = { false }
) {
    var query by remember { mutableStateOf("") }
    var pendingDelete by remember { mutableStateOf<Asset?>(null) }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("asset_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.assets_hint), style = NfType.meta)
        OutlinedTextField(
            value = query,
            onValueChange = { query = it; onSearch(it) },
            label = { Text(stringResource(R.string.assets_search)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("asset_search")
        )
        TextButton(
            onClick = onSaveCurrent,
            modifier = Modifier.heightIn(min = 48.dp)
        ) { Text(stringResource(R.string.assets_save_current)) }
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        if (assets.isEmpty()) {
            Text(
                stringResource(R.string.assets_empty),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            return@Column
        }
        pendingDelete?.let { target ->
            AlertDialog(
                onDismissRequest = { pendingDelete = null },
                title = { Text(stringResource(R.string.assets_delete)) },
                text = {
                    Column {
                        Text(stringResource(R.string.assets_delete_confirm, target.name))
                        if (isReferenced(target)) {
                            Text(stringResource(R.string.assets_referenced_warning))
                        }
                    }
                },
                confirmButton = {
                    TextButton(onClick = { pendingDelete = null; onDelete(target) }) {
                        Text(stringResource(R.string.action_confirm))
                    }
                },
                dismissButton = {
                    TextButton(onClick = { pendingDelete = null }) {
                        Text(stringResource(R.string.action_cancel))
                    }
                }
            )
        }
        assets.forEach { asset ->
            Column(modifier = Modifier.fillMaxWidth().testTag("asset_${asset.id}")) {
                Text(asset.name, style = NfType.itemTitle)
                Text(
                    stringResource(R.string.assets_meta, asset.kind, asset.size),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                if (asset.tags.isNotEmpty()) {
                    Text(asset.tags.joinToString(" · "), style = NfType.meta)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    TextButton(
                        onClick = { onInsert(asset) },
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) { Text(stringResource(R.string.assets_insert)) }
                    TextButton(
                        onClick = { pendingDelete = asset },
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) { Text(stringResource(R.string.assets_delete)) }
                }
            }
        }
    }
}
