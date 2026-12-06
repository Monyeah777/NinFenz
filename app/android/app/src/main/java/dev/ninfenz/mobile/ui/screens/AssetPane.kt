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
    isReferenced: (Asset) -> Boolean = { false },
    onSetTags: (Asset, List<String>) -> Unit = { _, _ -> },
    onPickImage: () -> Unit = {},
    onEmbedImage: (Asset) -> Unit = {},
    replaceTarget: String? = null,
    onCancelReplace: () -> Unit = {},
    onBulkAddTag: (List<Asset>, String) -> Unit = { _, _ -> }
) {
    var query by remember { mutableStateOf("") }
    var pendingDelete by remember { mutableStateOf<Asset?>(null) }
    var tagEditing by remember { mutableStateOf<String?>(null) }
    var tagDraft by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf(setOf<String>()) }
    var bulkTagOpen by remember { mutableStateOf(false) }
    var bulkTagDraft by remember { mutableStateOf("") }
    var favoriteOnly by remember { mutableStateOf(false) }
    val visibleAssets = if (favoriteOnly) assets.filter { dev.ninfenz.mobile.data.AssetTags.FAVORITE in it.tags } else assets
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("asset_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.assets_hint), style = NfType.meta)
        if (replaceTarget != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    stringResource(R.string.assets_replace_hint, replaceTarget),
                    style = NfType.meta,
                    modifier = Modifier.weight(1f)
                )
                TextButton(
                    onClick = onCancelReplace,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("asset_replace_cancel")
                ) { Text(stringResource(R.string.assets_replace_cancel)) }
            }
        }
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
        TextButton(
            onClick = onPickImage,
            modifier = Modifier.heightIn(min = 48.dp).testTag("asset_pick_image")
        ) { Text(stringResource(R.string.assets_import_image)) }
        // A1 V2：自动聚类（本地向量单链接），只列 ≥2 个素材的组。
        var clusters by remember { mutableStateOf(emptyList<dev.ninfenz.mobile.data.AssetClusters.Group>()) }
        var showClusters by remember { mutableStateOf(false) }
        TextButton(
            onClick = {
                clusters = dev.ninfenz.mobile.data.AssetClusters.cluster(visibleAssets)
                showClusters = true
            },
            modifier = Modifier.heightIn(min = 48.dp).testTag("asset_clusters")
        ) { Text(stringResource(R.string.assets_clusters)) }
        if (showClusters) {
            AlertDialog(
                onDismissRequest = { showClusters = false },
                title = { Text(stringResource(R.string.assets_clusters)) },
                text = {
                    Column(modifier = Modifier.verticalScroll(rememberScrollState())) {
                        if (clusters.isEmpty()) {
                            Text(stringResource(R.string.assets_clusters_empty))
                        } else {
                            clusters.take(8).forEachIndexed { index, group ->
                                Text(
                                    stringResource(
                                        R.string.assets_cluster_line,
                                        index + 1,
                                        group.names.joinToString(" / "),
                                        group.cohesion
                                    ),
                                    style = NfType.meta,
                                    modifier = Modifier.testTag("asset_cluster_" + index)
                                )
                            }
                        }
                    }
                },
                confirmButton = {
                    TextButton(onClick = { showClusters = false }) {
                        Text(stringResource(R.string.action_close))
                    }
                }
            )
        }
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
        ) {
            androidx.compose.material3.Checkbox(
                checked = favoriteOnly,
                onCheckedChange = { favoriteOnly = it },
                modifier = Modifier.heightIn(min = 48.dp).testTag("asset_favorite_filter")
            )
            Text(stringResource(R.string.assets_favorite_only), style = NfType.label)
        }
        if (selected.isNotEmpty()) {
            Text(
                stringResource(R.string.assets_bulk_selected, selected.size),
                style = NfType.meta,
                modifier = Modifier.testTag("asset_bulk_count")
            )
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                TextButton(
                    onClick = {
                        val picked = assets.filter { it.id in selected }
                        onBulkAddTag(picked, dev.ninfenz.mobile.data.AssetTags.FAVORITE)
                        selected = emptySet()
                    },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("asset_bulk_favorite")
                ) { Text(stringResource(R.string.assets_bulk_favorite)) }
                TextButton(
                    onClick = { bulkTagOpen = true },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("asset_bulk_tag")
                ) { Text(stringResource(R.string.assets_bulk_tag)) }
            }
        }
        if (bulkTagOpen) {
            AlertDialog(
                onDismissRequest = { bulkTagOpen = false },
                title = { Text(stringResource(R.string.assets_bulk_tag)) },
                text = {
                    OutlinedTextField(
                        value = bulkTagDraft,
                        onValueChange = { bulkTagDraft = it },
                        label = { Text(stringResource(R.string.assets_tags_label)) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().testTag("asset_bulk_tag_input")
                    )
                },
                confirmButton = {
                    TextButton(onClick = {
                        val tags = bulkTagDraft.split(Regex(""",|，|\s+"""))
                            .map { it.trim() }.filter { it.isNotEmpty() }.distinct()
                        val picked = assets.filter { it.id in selected }
                        tags.forEach { tag -> onBulkAddTag(picked, tag) }
                        bulkTagOpen = false
                        bulkTagDraft = ""
                        selected = emptySet()
                    }) { Text(stringResource(R.string.assets_bulk_tag_apply)) }
                },
                dismissButton = {
                    TextButton(onClick = { bulkTagOpen = false }) { Text(stringResource(R.string.action_cancel)) }
                }
            )
        }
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
        visibleAssets.forEach { asset ->
            Column(modifier = Modifier.fillMaxWidth().testTag("asset_${asset.id}")) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    androidx.compose.material3.Checkbox(
                        checked = asset.id in selected,
                        onCheckedChange = { on ->
                            selected = if (on) selected + asset.id else selected - asset.id
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("asset_select_" + asset.id)
                    )
                    Text(asset.name, style = NfType.itemTitle)
                }
                Text(
                    stringResource(R.string.assets_meta, asset.kind, asset.size),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                if (tagEditing == asset.id) {
                    OutlinedTextField(
                        value = tagDraft,
                        singleLine = true,
                        label = { Text(stringResource(R.string.assets_tags_label)) },
                        onValueChange = { tagDraft = it },
                        modifier = Modifier.fillMaxWidth().testTag("asset_tags_input")
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                        TextButton(
                            onClick = {
                                val tags = tagDraft.split(Regex(""",|，|\s+""")).map { it.trim() }.filter { it.isNotEmpty() }
                                onSetTags(asset, tags)
                                tagEditing = null
                            },
                            modifier = Modifier.heightIn(min = 48.dp)
                        ) { Text(stringResource(R.string.assets_tags_save)) }
                        TextButton(onClick = { tagEditing = null }, modifier = Modifier.heightIn(min = 48.dp)) {
                            Text(stringResource(R.string.action_cancel))
                        }
                    }
                } else {
                    if (asset.tags.isNotEmpty()) {
                        Text(asset.tags.joinToString(" · "), style = NfType.meta)
                    }
                    TextButton(
                        onClick = {
                            tagEditing = asset.id
                            tagDraft = asset.tags.joinToString(", ")
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("asset_tags_" + asset.id)
                    ) { Text(stringResource(R.string.assets_tags)) }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    TextButton(
                        onClick = { onInsert(asset) },
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) { Text(stringResource(R.string.assets_insert)) }
                    if (asset.kind == "image") {
                        TextButton(
                            onClick = { onEmbedImage(asset) },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("asset_embed_" + asset.id)
                        ) { Text(stringResource(R.string.assets_embed_image)) }
                    }
                    TextButton(
                        onClick = { pendingDelete = asset },
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) { Text(stringResource(R.string.assets_delete)) }
                }
            }
        }
    }
}
