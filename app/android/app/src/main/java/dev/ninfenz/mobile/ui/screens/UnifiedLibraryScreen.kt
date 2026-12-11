package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.outlined.Star
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Checkbox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.AssetStore
import dev.ninfenz.mobile.data.LibraryItem
import dev.ninfenz.mobile.data.LibraryKind
import dev.ninfenz.mobile.data.UnifiedLibrary
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.EmptyState
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * C5 统一库：草稿 / 成品 / 素材 / 项目一张清单，本地搜索 + 收藏 + 标签；
 * 草稿进编辑器、项目进详情，成品/素材先只给路径与信息（无内置查看器）。
 */
@Composable
fun UnifiedLibraryScreen(
    filesDir: File,
    onBack: () -> Unit,
    onOpenEditor: (String) -> Unit = {},
    onOpenProject: (String) -> Unit = {},
    itemsOverride: List<LibraryItem>? = null,
    tagsOverride: Map<String, List<String>>? = null,
    archivedOverride: Set<String>? = null,
    coverIdOverride: Map<String, String>? = null,
    coverBytesOverride: ((String) -> ByteArray?)? = null
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val library = remember(filesDir) { UnifiedLibrary(filesDir) }
    var items by remember { mutableStateOf(itemsOverride.orEmpty()) }
    var favorites by remember { mutableStateOf<Set<String>>(emptySet()) }
    var query by remember { mutableStateOf("") }
    var kind by remember { mutableStateOf<LibraryKind?>(null) }
    var favoritesOnly by remember { mutableStateOf(false) }
    var tagTarget by remember { mutableStateOf<LibraryItem?>(null) }
    var tagDraft by remember { mutableStateOf("") }
    var tagRevision by remember { mutableStateOf(0) }
    var selectedTags by remember { mutableStateOf<Set<String>>(emptySet()) }
    var archived by remember { mutableStateOf(archivedOverride.orEmpty()) }
    var showArchived by remember { mutableStateOf(false) }
    var coverIds by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var loadedCovers by remember { mutableStateOf<Map<String, ByteArray?>>(emptyMap()) }
    var imageAssets by remember { mutableStateOf(emptyList<dev.ninfenz.mobile.data.Asset>()) }
    var coverTarget by remember { mutableStateOf<LibraryItem?>(null) }
    var coverRevision by remember { mutableStateOf(0) }
    var bulkMode by remember { mutableStateOf(false) }
    var knowledgeGraph by remember { mutableStateOf<dev.ninfenz.mobile.data.KnowledgeGraph.Graph?>(null) }
    var knowledgeBusy by remember { mutableStateOf(false) }
    var bulkSelected by remember { mutableStateOf<Set<String>>(emptySet()) }
    var bulkTag by remember { mutableStateOf("") }
    var bulkNotice by remember { mutableStateOf<String?>(null) }
    fun tagsOf(id: String): List<String> =
        tagsOverride?.get(id) ?: library.tagsOf(id)

    fun openItem(item: LibraryItem) {
        when (item.openKind) {
            "editor" -> onOpenEditor(item.openArg)
            "project" -> onOpenProject(item.openArg)
            else -> android.widget.Toast.makeText(
                context,
                context.getString(R.string.library_unified_path, item.openArg),
                android.widget.Toast.LENGTH_SHORT
            ).show()
        }
    }

    LaunchedEffect(filesDir, itemsOverride, archivedOverride) {
        favorites = withContext(Dispatchers.IO) { library.favorites() }
        archived = archivedOverride ?: withContext(Dispatchers.IO) { library.archivedIds() }
        if (itemsOverride == null) {
            items = withContext(Dispatchers.IO) { library.items() }
        }
    }

    LaunchedEffect(filesDir, items, coverIdOverride, coverRevision) {
        coverIds = coverIdOverride ?: withContext(Dispatchers.IO) { library.covers() }
        if (coverBytesOverride == null) {
            val assets = withContext(Dispatchers.IO) { AssetStore(filesDir) }
            loadedCovers = withContext(Dispatchers.IO) {
                coverIds.mapValues { (_, assetId) ->
                    runCatching { assets.bytes(assetId) }.getOrNull()
                }
            }
            imageAssets = withContext(Dispatchers.IO) {
                assets.list().filter { it.kind == "image" }
            }
        }
    }

    val visible = remember(
        items, query, kind, favoritesOnly, favorites, selectedTags, tagsOverride, tagRevision,
        archived, showArchived
    ) {
        val base = if (kind == null) items else items.filter { it.kind == kind }
        val filtered = if (favoritesOnly) base.filter { it.id in favorites } else base
        val tagged = dev.ninfenz.mobile.data.LibraryFilter.byTags(filtered, selectedTags) { tagsOf(it) }
        val notArchived = dev.ninfenz.mobile.data.LibraryFilter.byArchived(tagged, showArchived) { it.id in archived }
        library.search(notArchived, query)
    }

    val knownTags = remember(items, tagsOverride, tagRevision) {
        dev.ninfenz.mobile.data.LibraryFilter.allTags(items) { tagsOf(it) }
    }

    NfScaffold(title = stringResource(R.string.library_unified_title), onBack = onBack) {
        Column(modifier = Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
            OutlinedTextField(
                value = query,
                singleLine = true,
                label = { Text(stringResource(R.string.library_unified_search)) },
                onValueChange = { query = it },
                modifier = Modifier.fillMaxWidth().testTag("library_search")
            )
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                FilterChip(
                    selected = kind == null,
                    onClick = { kind = null },
                    label = { Text(stringResource(R.string.library_unified_all)) }
                )
                LibraryKind.entries.forEach { value ->
                    FilterChip(
                        selected = kind == value,
                        onClick = { kind = value },
                        label = { Text(kindLabel(value)) }
                    )
                }
                FilterChip(
                    selected = favoritesOnly,
                    onClick = { favoritesOnly = !favoritesOnly },
                    label = { Text(stringResource(R.string.library_unified_favorites)) }
                )
                FilterChip(
                    selected = showArchived,
                    onClick = { showArchived = !showArchived },
                    label = { Text(stringResource(R.string.library_unified_show_archived)) },
                    modifier = Modifier.testTag("library_filter_archived")
                )
            }
            TextButton(
                onClick = {
                    if (knowledgeBusy) return@TextButton
                    knowledgeBusy = true
                    scope.launch {
                        // C5 V2：个人知识图谱（草稿→素材→标签、草稿→项目），只读本机。
                        val drafts = items.filter { it.kind == LibraryKind.DRAFT }
                            .mapNotNull { item ->
                                dev.ninfenz.mobile.data.DraftStore(filesDir)
                                    .load(item.id.removePrefix("draft:"))
                            }
                        val assets = withContext(kotlinx.coroutines.Dispatchers.IO) {
                            dev.ninfenz.mobile.data.AssetStore(filesDir).list()
                        }
                        knowledgeGraph = dev.ninfenz.mobile.data.KnowledgeGraph.build(drafts, assets)
                        knowledgeBusy = false
                    }
                },
                modifier = Modifier.heightIn(min = 48.dp).testTag("library_knowledge_graph")
            ) {
                Text(stringResource(R.string.knowledge_graph_title))
            }
            knowledgeGraph?.let { graph ->
                AlertDialog(
                    onDismissRequest = { knowledgeGraph = null },
                    title = { Text(stringResource(R.string.knowledge_graph_title)) },
                    text = {
                        Column(modifier = Modifier.verticalScroll(rememberScrollState())) {
                            if (graph.isEmpty) {
                                Text(stringResource(R.string.knowledge_graph_empty))
                            } else {
                                Text(
                                    stringResource(
                                        R.string.knowledge_graph_summary,
                                        graph.nodes.size, graph.edges.size
                                    ),
                                    modifier = Modifier.testTag("knowledge_graph_summary")
                                )
                                graph.top(8).forEach { (node, degree) ->
                                    Text(
                                        stringResource(R.string.knowledge_graph_node, node.label, degree),
                                        style = NfType.meta
                                    )
                                }
                            }
                        }
                    },
                    confirmButton = {
                        TextButton(onClick = { knowledgeGraph = null }) {
                            Text(stringResource(R.string.action_close))
                        }
                    }
                )
            }
            TextButton(
                onClick = {
                    bulkMode = !bulkMode
                    bulkSelected = emptySet()
                    bulkNotice = null
                },
                modifier = Modifier.heightIn(min = 48.dp).testTag("library_bulk_toggle")
            ) {
                Text(
                    stringResource(
                        if (bulkMode) R.string.library_bulk_cancel else R.string.library_bulk_select
                    )
                )
            }
            if (bulkMode) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        stringResource(R.string.library_bulk_selected, bulkSelected.size),
                        style = NfType.meta,
                        modifier = Modifier.weight(1f)
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                    OutlinedTextField(
                        value = bulkTag,
                        onValueChange = { bulkTag = it },
                        label = { Text(stringResource(R.string.library_bulk_tag)) },
                        singleLine = true,
                        modifier = Modifier.weight(1f).testTag("library_bulk_tag")
                    )
                    val targetIds = bulkSelected.toList()
                    TextButton(
                        enabled = targetIds.isNotEmpty() && bulkTag.isNotBlank(),
                        onClick = {
                            targetIds.forEach { id -> library.addTag(id, bulkTag) }
                            tagRevision++
                            bulkNotice = context.getString(R.string.library_bulk_done, targetIds.size)
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("library_bulk_apply")
                    ) { Text(stringResource(R.string.library_bulk_apply)) }
                    TextButton(
                        enabled = targetIds.isNotEmpty() && bulkTag.isNotBlank(),
                        onClick = {
                            targetIds.forEach { id -> library.removeTag(id, bulkTag) }
                            tagRevision++
                            bulkNotice = context.getString(R.string.library_bulk_done, targetIds.size)
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("library_bulk_remove")
                    ) { Text(stringResource(R.string.library_bulk_remove)) }
                }
                bulkNotice?.let {
                    Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.primary)
                }
            }
            if (knownTags.isNotEmpty()) {
                Text(stringResource(R.string.library_unified_filter_tags), style = NfType.meta)
                androidx.compose.foundation.layout.FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs),
                    verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
                ) {
                    knownTags.forEach { tag ->
                        FilterChip(
                            selected = tag in selectedTags,
                            onClick = {
                                selectedTags = if (tag in selectedTags) selectedTags - tag else selectedTags + tag
                            },
                            label = { Text(tag) },
                            modifier = Modifier.testTag("library_filter_" + tag)
                        )
                    }
                }
            }
            val facets = remember(kind, favoritesOnly, selectedTags, showArchived, query) {
                dev.ninfenz.mobile.data.LibraryFilter.facets(
                    kind, favoritesOnly, selectedTags, showArchived, query
                )
            }
            if (facets.isNotEmpty()) {
                val sep = stringResource(R.string.library_filter_sep)
                val parts = facets.map { facet ->
                    when (facet.type) {
                        dev.ninfenz.mobile.data.LibraryFilter.FACET_KIND ->
                            kindLabel(LibraryKind.valueOf(facet.value))
                        dev.ninfenz.mobile.data.LibraryFilter.FACET_FAVORITES ->
                            stringResource(R.string.library_filter_favorites)
                        dev.ninfenz.mobile.data.LibraryFilter.FACET_TAG ->
                            stringResource(R.string.library_filter_tag, facet.value)
                        dev.ninfenz.mobile.data.LibraryFilter.FACET_ARCHIVED ->
                            stringResource(R.string.library_filter_archived)
                        else -> stringResource(R.string.library_filter_query, facet.value)
                    }
                }
                val summaryText = stringResource(R.string.library_filter_summary, parts.joinToString(sep))
                androidx.compose.foundation.layout.FlowRow(
                    modifier = Modifier
                        .fillMaxWidth()
                        .testTag("library_filter_summary")
                        .semantics { contentDescription = summaryText },
                    horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs),
                    verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
                ) {
                    facets.forEachIndexed { index, facet ->
                        AssistChip(
                            onClick = {
                                when (facet.type) {
                                    dev.ninfenz.mobile.data.LibraryFilter.FACET_KIND -> kind = null
                                    dev.ninfenz.mobile.data.LibraryFilter.FACET_FAVORITES -> favoritesOnly = false
                                    dev.ninfenz.mobile.data.LibraryFilter.FACET_TAG ->
                                        selectedTags = selectedTags - facet.value
                                    dev.ninfenz.mobile.data.LibraryFilter.FACET_ARCHIVED -> showArchived = false
                                    else -> query = ""
                                }
                            },
                            label = { Text(parts[index]) },
                            modifier = Modifier.testTag(facetTag(facet))
                        )
                    }
                    AssistChip(
                        onClick = {
                            kind = null
                            favoritesOnly = false
                            selectedTags = emptySet()
                            showArchived = false
                            query = ""
                        },
                        label = { Text(stringResource(R.string.library_clear_filters)) },
                        modifier = Modifier.testTag("library_clear_filters")
                    )
                }
            }
            if (visible.isEmpty()) {
                EmptyState(
                    stringResource(
                        if (items.isEmpty()) R.string.library_unified_empty else R.string.library_unified_no_match
                    )
                )
            }
            visible.forEach { item ->
                CardBox(title = item.title) {
                    if (bulkMode) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(
                                checked = item.id in bulkSelected,
                                onCheckedChange = { checked ->
                                    bulkSelected = if (checked) bulkSelected + item.id else bulkSelected - item.id
                                },
                                modifier = Modifier.heightIn(min = 48.dp)
                                    .testTag("library_select_" + item.id)
                            )
                        }
                    }
                    val coverAssetId = coverIds[item.id]
                    val coverBytes = coverAssetId?.let { id ->
                        coverBytesOverride?.invoke(id) ?: loadedCovers[id]
                    }
                    val coverBitmap = coverBytes?.let { bytes ->
                        remember(bytes) {
                            runCatching { android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size) }.getOrNull()
                        }
                    }
                    if (coverBitmap != null) {
                        Image(
                            bitmap = coverBitmap.asImageBitmap(),
                            contentDescription = null,
                            modifier = Modifier
                                .size(48.dp)
                                .clip(RoundedCornerShape(8.dp))
                                .testTag("library_cover_" + item.id)
                        )
                    }
                    Text(kindLabel(item.kind) + " · " + item.detail, style = NfType.meta)
                    val tags = remember(item.id, tagRevision) { library.tagsOf(item.id) }
                    if (tags.isNotEmpty()) {
                        Text(stringResource(R.string.library_unified_tags) + "：" + tags.joinToString("、"), style = NfType.meta)
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        TextButton(
                            onClick = { openItem(item) },
                            modifier = Modifier.heightIn(min = 48.dp)
                        ) { Text(stringResource(R.string.library_unified_open)) }
                        TextButton(
                            onClick = {
                                tagTarget = item
                                tagDraft = ""
                            },
                            modifier = Modifier.heightIn(min = 48.dp)
                        ) { Text(stringResource(R.string.library_unified_tags)) }
                        TextButton(
                            onClick = {
                                if (coverIds.containsKey(item.id)) {
                                    scope.launch {
                                        library.setCover(item.id, null)
                                        coverRevision++
                                    }
                                } else {
                                    coverTarget = item
                                }
                            },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("library_set_cover_" + item.id)
                        ) {
                            Text(
                                stringResource(
                                    if (coverIds.containsKey(item.id)) R.string.library_clear_cover
                                    else R.string.library_set_cover
                                )
                            )
                        }
                        TextButton(
                            onClick = {
                                val next = item.id !in archived
                                library.setArchived(item.id, next)
                                archived = library.archivedIds()
                            },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("library_archive_" + item.id)
                        ) {
                            Text(
                                stringResource(
                                    if (item.id in archived) R.string.library_unified_unarchive
                                    else R.string.library_unified_archive
                                )
                            )
                        }
                        androidx.compose.foundation.layout.Spacer(modifier = Modifier.weight(1f))
                        IconButton(
                            modifier = Modifier.testTag("fav_" + item.id),
                            onClick = {
                                library.toggleFavorite(item.id)
                                favorites = library.favorites()
                            }
                        ) {
                            Icon(
                                imageVector = if (item.id in favorites) Icons.Filled.Star else Icons.Outlined.Star,
                                contentDescription = stringResource(
                                    if (item.id in favorites) {
                                        R.string.library_unified_unfavorite
                                    } else {
                                        R.string.library_unified_favorite
                                    }
                                )
                            )
                        }
                    }
                }
            }
        }
    }

    coverTarget?.let { item ->
        AlertDialog(
            onDismissRequest = { coverTarget = null },
            title = { Text(stringResource(R.string.library_cover_pick)) },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
                ) {
                    if (imageAssets.isEmpty()) {
                        Text(
                            stringResource(R.string.library_cover_none_images),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    imageAssets.take(20).forEach { asset ->
                        TextButton(
                            onClick = {
                                library.setCover(item.id, asset.id)
                                coverTarget = null
                                coverRevision++
                            },
                            modifier = Modifier.fillMaxWidth().testTag("library_cover_option_" + asset.id)
                        ) { Text(asset.name) }
                    }
                    TextButton(
                        onClick = {
                            library.setCover(item.id, null)
                            coverTarget = null
                            coverRevision++
                        },
                        modifier = Modifier.testTag("library_cover_none")
                    ) { Text(stringResource(R.string.library_cover_none)) }
                }
            },
            confirmButton = {
                TextButton(onClick = { coverTarget = null }) {
                    Text(stringResource(android.R.string.cancel))
                }
            }
        )
    }
    tagTarget?.let { item ->
        AlertDialog(
            onDismissRequest = { tagTarget = null },
            title = { Text(stringResource(R.string.library_unified_tags)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    val tags = remember(item.id, tagRevision) { library.tagsOf(item.id) }
                    tags.forEach { tag ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(tag, style = NfType.meta, modifier = Modifier.weight(1f))
                            TextButton(onClick = {
                                library.removeTag(item.id, tag)
                                tagRevision++
                            }) { Text(stringResource(R.string.library_unified_tag_remove, tag)) }
                        }
                    }
                    OutlinedTextField(
                        value = tagDraft,
                        singleLine = true,
                        label = { Text(stringResource(R.string.library_unified_tag_add)) },
                        onValueChange = { tagDraft = it },
                        modifier = Modifier.fillMaxWidth().testTag("tag_input")
                    )
                }
            },
            confirmButton = {
                TextButton(
                    enabled = tagDraft.isNotBlank(),
                    onClick = {
                        library.addTag(item.id, tagDraft)
                        tagDraft = ""
                        tagRevision++
                    }
                ) { Text(stringResource(R.string.library_unified_tag_add)) }
            },
            dismissButton = {
                TextButton(onClick = { tagTarget = null }) {
                    Text(stringResource(android.R.string.cancel))
                }
            }
        )
    }
}

@Composable
private fun kindLabel(kind: LibraryKind): String = stringResource(
    when (kind) {
        LibraryKind.DRAFT -> R.string.library_unified_drafts
        LibraryKind.PRODUCT -> R.string.library_unified_products
        LibraryKind.ASSET -> R.string.library_unified_assets
        LibraryKind.PROJECT -> R.string.library_unified_projects
    }
)

/** 条件芯片的 testTag（值里的空白换成 -，避免 tag 里出现空格）。 */
private fun facetTag(facet: dev.ninfenz.mobile.data.LibraryFilter.FilterFacet): String {
    val safe = facet.value.trim().replace(Regex("""\s+"""), "-")
    return when (facet.type) {
        dev.ninfenz.mobile.data.LibraryFilter.FACET_KIND -> "library_facet_kind"
        dev.ninfenz.mobile.data.LibraryFilter.FACET_FAVORITES -> "library_facet_favorites"
        dev.ninfenz.mobile.data.LibraryFilter.FACET_ARCHIVED -> "library_facet_archived"
        dev.ninfenz.mobile.data.LibraryFilter.FACET_QUERY -> "library_facet_query"
        dev.ninfenz.mobile.data.LibraryFilter.FACET_TAG ->
            if (safe.isEmpty()) "library_facet_tag" else "library_facet_tag_$safe"
        else -> "library_facet_" + safe.ifEmpty { "unknown" }
    }
}
