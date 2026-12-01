package dev.ninfenz.mobile.ui.screens

import dev.ninfenz.mobile.ui.design.NfType

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.data.PackEntry
import dev.ninfenz.mobile.data.PackSpec
import dev.ninfenz.mobile.data.PackSpecCatalog
import dev.ninfenz.mobile.ui.components.NfCard
import dev.ninfenz.mobile.ui.components.NfEmptyState
import dev.ninfenz.mobile.ui.components.NfSectionHeader
import dev.ninfenz.mobile.ui.components.NfTopAppBar
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** 新建项目向导（W2）：选 Pack → 标题 → 创建（core canonical + project-validate）。 */
@Composable
fun NewProjectScreen(
    packs: List<PackEntry>,
    creating: Boolean,
    error: String?,
    onBack: () -> Unit,
    onLoadSample: () -> Unit,
    onCreate: (PackEntry, String, List<String>) -> Unit
) {
    var selectedKey by rememberSaveable { mutableStateOf<String?>(null) }
    val selected = packs.firstOrNull { selectedKey == it.id + "@" + it.version } ?: packs.firstOrNull()
    var title by rememberSaveable { mutableStateOf("") }
    var packQuery by rememberSaveable { mutableStateOf("") }
    // 同一 Pack 内的多份 spec 可多选，一次建多个交付形态的项目。
    val specs: List<PackSpec> = selected?.let {
        androidx.compose.runtime.remember(it.id, it.version) { PackSpecCatalog.specs(it.dir) }
    }.orEmpty()
    var selectedSpecRels by androidx.compose.runtime.remember {
        androidx.compose.runtime.mutableStateOf(listOf(PackSpecCatalog.MAIN))
    }
    androidx.compose.runtime.LaunchedEffect(selected?.id, selected?.version) {
        val rels = PackSpecCatalog.specs(selected?.dir ?: return@LaunchedEffect).map { it.relPath }
        selectedSpecRels = if (rels.contains(PackSpecCatalog.MAIN)) listOf(PackSpecCatalog.MAIN) else rels.take(1)
    }

    Column(modifier = Modifier.fillMaxSize()) {
        NfTopAppBar(title = stringResource(dev.ninfenz.mobile.R.string.new_project_title), onBack = onBack)
        if (packs.isEmpty()) {
            NfEmptyState(
                icon = Icons.Filled.Add,
                title = stringResource(dev.ninfenz.mobile.R.string.new_project_no_pack_title),
                message = stringResource(dev.ninfenz.mobile.R.string.new_project_no_pack_body),
                actionLabel = stringResource(dev.ninfenz.mobile.R.string.new_project_load_sample),
                onAction = onLoadSample
            )
        } else {
            LazyColumn(
                contentPadding = androidx.compose.foundation.layout.PaddingValues(NfSpacing.page),
                verticalArrangement = Arrangement.spacedBy(NfSpacing.m)
            ) {
                newProjectPackSection(
                    packs = packs,
                    packQuery = packQuery,
                    onPackQueryChange = { packQuery = it },
                    selected = selected,
                    onSelect = { selectedKey = it.id + "@" + it.version }
                )
                newProjectFormSection(
                    title = title,
                    onTitleChange = { title = it },
                    error = error,
                    creating = creating,
                    selected = selected,
                    specs = specs,
                    selectedSpecRels = selectedSpecRels,
                    onToggleSpec = { rel ->
                        selectedSpecRels = if (selectedSpecRels.contains(rel)) {
                            (selectedSpecRels - rel).ifEmpty { listOf(rel) }
                        } else {
                            selectedSpecRels + rel
                        }
                    },
                    onCreate = onCreate,
                    onBack = onBack
                )
            }
        }
    }
}

private fun androidx.compose.foundation.lazy.LazyListScope.newProjectPackSection(
    packs: List<PackEntry>,
    packQuery: String,
    onPackQueryChange: (String) -> Unit,
    selected: PackEntry?,
    onSelect: (PackEntry) -> Unit
) {
    item { NfSectionHeader(stringResource(dev.ninfenz.mobile.R.string.new_project_select_pack)) }
    item {
        OutlinedTextField(
            value = packQuery,
            onValueChange = onPackQueryChange,
            label = { Text(stringResource(dev.ninfenz.mobile.R.string.pack_search)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )
    }
    val filteredPacks = packs.filter { packQuery.isBlank() || it.title.contains(packQuery, true) || it.id.contains(packQuery, true) }
    items(filteredPacks.size) { index ->
        val pack = filteredPacks[index]
        NfCard(onClick = { onSelect(pack) }) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                RadioButton(selected = selected?.id == pack.id && selected?.version == pack.version, onClick = { onSelect(pack) })
                Column(modifier = Modifier.weight(1f)) {
                    Text(pack.title, style = NfType.itemTitle)
                    Text(
                        pack.id + " · " + pack.version + " · " + stringResource(dev.ninfenz.mobile.R.string.pack_item_count, pack.itemCount),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
        }
    }
}

private fun androidx.compose.foundation.lazy.LazyListScope.newProjectFormSection(
    title: String,
    onTitleChange: (String) -> Unit,
    error: String?,
    creating: Boolean,
    selected: PackEntry?,
    specs: List<PackSpec>,
    selectedSpecRels: List<String>,
    onToggleSpec: (String) -> Unit,
    onCreate: (PackEntry, String, List<String>) -> Unit,
    onBack: () -> Unit
) {
    item {
        OutlinedTextField(
            value = title,
            onValueChange = onTitleChange,
            label = { Text(stringResource(dev.ninfenz.mobile.R.string.new_project_field_title)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
            supportingText = { Text(stringResource(dev.ninfenz.mobile.R.string.new_project_field_hint)) }
        )
    }
    if (specs.size > 1) {
        item { NfSectionHeader(stringResource(dev.ninfenz.mobile.R.string.new_project_select_spec)) }
        item {
            Text(
                stringResource(dev.ninfenz.mobile.R.string.new_project_spec_multi_hint),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        items(specs.size) { index ->
            val spec = specs[index]
            NfCard(onClick = { onToggleSpec(spec.relPath) }) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    Checkbox(checked = selectedSpecRels.contains(spec.relPath), onCheckedChange = { onToggleSpec(spec.relPath) })
                    Column(modifier = Modifier.weight(1f)) {
                        Text(spec.title, style = NfType.itemTitle)
                        Text(spec.relPath + " · " + spec.version, style = NfType.meta, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
    }
    if (error != null) {
        item {
            Surface(color = MaterialTheme.colorScheme.errorContainer, shape = MaterialTheme.shapes.medium) {
                Column(modifier = Modifier.padding(NfSpacing.m), verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                    Text(error, style = NfType.meta, color = MaterialTheme.colorScheme.onErrorContainer)
                    Text(
                        stringResource(dev.ninfenz.mobile.R.string.new_project_error_kept),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onErrorContainer
                    )
                }
            }
        }
    }
    item {
        val unnamedTitle = stringResource(dev.ninfenz.mobile.R.string.unnamed_project)
        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s), verticalAlignment = Alignment.CenterVertically) {
            Button(
                onClick = {
                    selected?.let {
                        val rels = if (specs.isEmpty()) listOf(PackSpecCatalog.MAIN) else selectedSpecRels
                        onCreate(it, title.ifBlank { unnamedTitle }, rels)
                    }
                },
                enabled = selected != null && !creating
            ) {
                if (creating) {
                    CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                } else {
                    Text(stringResource(dev.ninfenz.mobile.R.string.new_project_create))
                }
            }
            TextButton(onClick = onBack) { Text(stringResource(dev.ninfenz.mobile.R.string.new_project_cancel)) }
        }
    }
}
