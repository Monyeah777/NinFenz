package dev.ninfenz.mobile.ui.screens

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Surface
import androidx.compose.ui.Alignment
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.paneTitle
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.MarkdownOutline
import dev.ninfenz.mobile.data.ReaderState
import dev.ninfenz.mobile.ui.components.MarkdownPreviewLazy
import dev.ninfenz.mobile.ui.components.NfTopAppBar
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import kotlinx.coroutines.launch

/**
 * C4 阅读模式：Markdown 只读 + 字号 + 目录跳转 + 主题（跟随/深色/浅色）+ 专注；
 * 滚动位置按「元素下标」回传，由调用方持久化（ReaderStateStore）。
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ReaderScreen(
    markdown: String,
    state: ReaderState,
    onFontScale: (Int) -> Unit,
    onEdit: (() -> Unit)? = null,
    onBack: () -> Unit,
    onTheme: (String) -> Unit = {},
    onPosition: (Int, Int) -> Unit = { _, _ -> },
    onShareText: ((dev.ninfenz.mobile.data.ShareTextPreset, Int) -> Unit)? = null,
    onShareSelection: ((String) -> Unit)? = null,
    onShareCard: (() -> Unit)? = null,
    onBookmarks: (List<Int>) -> Unit = {},
    onShareFile: (() -> Unit)? = null,
    canUndoShare: Boolean = false,
    onUndoShare: (() -> Unit)? = null
) {
    val elements = remember(markdown) { MarkdownOutline.elements(markdown) }
    val headings = remember(elements) { MarkdownOutline.headings(elements) }
    val total = elements.size.coerceAtLeast(1)
    val listState = rememberLazyListState(initialFirstVisibleItemIndex = state.position.coerceIn(0, total - 1))
    val scope = rememberCoroutineScope()
    var showToc by remember { mutableStateOf(false) }
    var showShare by remember { mutableStateOf(false) }
    var shareLimit by remember { mutableStateOf(false) }
    var focus by remember { mutableStateOf(false) }
    // C4 V2：打印版式预览——整页按屏宽缩放，正文与打印共用同一版式模型。
    var printPreview by remember { mutableStateOf(false) }
    var showBookmarks by remember { mutableStateOf(false) }
    var bookmarks by remember(state.bookmarks) { mutableStateOf(state.bookmarks) }
    // C4 V1：段落级选区分享（点选连续/不连续段落，拼成分享文本）。
    var selectMode by remember { mutableStateOf(false) }
    var selected by remember { mutableStateOf(emptySet<Int>()) }
    val selectable = remember(markdown) {
        dev.ninfenz.mobile.data.MarkdownOutline.elements(markdown)
    }
    LaunchedEffect(state.bookmarks) { bookmarks = state.bookmarks }

    BackHandler(enabled = focus) { focus = false }
    LaunchedEffect(listState, total) {
        snapshotFlow { listState.firstVisibleItemIndex }.collect { index ->
            onPosition(index.coerceIn(0, total - 1), total)
        }
    }

    val percent = ((listState.firstVisibleItemIndex + 1) * 100 / total).coerceIn(0, 100)
    val dark = when (state.theme) {
        "dark" -> true
        "light" -> false
        else -> isSystemInDarkTheme()
    }
    val scheme = if (dark) darkColorScheme() else lightColorScheme()
    val readerTitle = stringResource(R.string.reader_title)

    MaterialTheme(
        colorScheme = scheme,
        typography = MaterialTheme.typography,
        shapes = MaterialTheme.shapes
    ) {
        if (focus) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .background(MaterialTheme.colorScheme.background)
                    .testTag("reader_focus")
            ) {
                TextButton(onClick = { focus = false }, modifier = Modifier.heightIn(min = 48.dp)) {
                    Text(stringResource(R.string.reader_focus_exit))
                }
                if (selectMode) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = NfSpacing.page),
                        horizontalArrangement = Arrangement.spacedBy(NfSpacing.s),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            stringResource(R.string.reader_share_selected, selected.size),
                            style = NfType.meta
                        )
                        TextButton(
                            enabled = selected.isNotEmpty(),
                            onClick = {
                                val text = selected.sorted()
                                    .mapNotNull { selectable.getOrNull(it) }
                                    .joinToString("\n\n") { dev.ninfenz.mobile.data.MarkdownOutline.text(it) }
                                onShareSelection?.invoke(text)
                                selectMode = false
                                selected = emptySet()
                            },
                            modifier = Modifier.heightIn(min = 48.dp)
                                .testTag("reader_share_selection_apply")
                        ) { Text(stringResource(R.string.reader_share_selected_apply)) }
                    }
                }
                MarkdownPreviewLazy(
                    markdown = markdown,
                    listState = listState,
                    modifier = Modifier.fillMaxWidth().weight(1f).padding(horizontal = NfSpacing.page),
                    selection = selected,
                    onToggleSelection = if (selectMode) {
                        { index ->
                            selected = if (index in selected) selected - index else selected + index
                        }
                    } else {
                        null
                    }
                )
            }
            return@MaterialTheme
        }
        Scaffold(
            modifier = Modifier.semantics { paneTitle = readerTitle },
            topBar = {
                NfTopAppBar(
                    title = readerTitle,
                    onBack = onBack,
                    actions = {
                        if (onShareSelection != null) {
                            TextButton(
                                onClick = {
                                    selectMode = !selectMode
                                    selected = emptySet()
                                },
                                modifier = Modifier.heightIn(min = 48.dp)
                                    .testTag("reader_share_select")
                            ) {
                                Text(
                                    stringResource(
                                        if (selectMode) R.string.reader_share_select_cancel
                                        else R.string.reader_share_select
                                    )
                                )
                            }
                        }
                        if (onEdit != null) {
                            TextButton(onClick = onEdit, modifier = Modifier.heightIn(min = 48.dp)) {
                                Text(stringResource(R.string.editor_title))
                            }
                        }
                        IconButton(
                            onClick = { onFontScale((state.fontScale - 10).coerceAtLeast(80)) },
                            modifier = Modifier.size(48.dp)
                        ) {
                            Icon(
                                Icons.Filled.KeyboardArrowDown,
                                contentDescription = stringResource(R.string.reader_font_smaller)
                            )
                        }
                        IconButton(
                            onClick = { onFontScale((state.fontScale + 10).coerceAtMost(200)) },
                            modifier = Modifier.size(48.dp)
                        ) {
                            Icon(
                                Icons.Filled.KeyboardArrowUp,
                                contentDescription = stringResource(R.string.reader_font_larger)
                            )
                        }
                    }
                )
            }
        ) { padding ->
            Column(modifier = Modifier.fillMaxSize().padding(padding)) {
                LazyRow(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = NfSpacing.page),
                    horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
                ) {
                    item {
                        FilterChip(
                            selected = false,
                            onClick = { showToc = true },
                            label = { Text(stringResource(R.string.reader_toc)) }
                        )
                    }
                    item {
                        FilterChip(
                            selected = false,
                            onClick = { showBookmarks = true },
                            label = { Text(stringResource(R.string.reader_bookmarks, bookmarks.size)) },
                            modifier = Modifier.testTag("reader_bookmarks_chip")
                        )
                    }
                    if (onShareText != null || onShareCard != null || onShareFile != null) {
                        item {
                            FilterChip(
                                selected = false,
                                onClick = { showShare = true },
                                label = { Text(stringResource(R.string.reader_share)) }
                            )
                        }
                    }
                    item {
                        FilterChip(
                            selected = focus,
                            onClick = { focus = true },
                            label = { Text(stringResource(R.string.reader_focus)) }
                        )
                    }
                    item {
                        FilterChip(
                            selected = state.theme == "system",
                            onClick = { onTheme("system") },
                            label = { Text(stringResource(R.string.reader_theme_system)) }
                        )
                    }
                    item {
                        FilterChip(
                            selected = state.theme == "dark",
                            onClick = { onTheme("dark") },
                            label = { Text(stringResource(R.string.reader_theme_dark)) }
                        )
                    }
                    item {
                        FilterChip(
                            selected = state.theme == "light",
                            onClick = { onTheme("light") },
                            label = { Text(stringResource(R.string.reader_theme_light)) }
                        )
                    }
                }
                Text(
                    stringResource(R.string.reader_progress, percent, state.fontScale),
                    style = NfType.meta,
                    modifier = Modifier.padding(horizontal = NfSpacing.page, vertical = NfSpacing.s)
                )
                androidx.compose.material3.FilterChip(
                    selected = printPreview,
                    onClick = { printPreview = !printPreview },
                    label = { Text(stringResource(R.string.reader_print_preview)) },
                    modifier = Modifier
                        .padding(horizontal = NfSpacing.page)
                        .heightIn(min = 48.dp)
                        .testTag("reader_print_preview")
                )
                if (printPreview) {
                    val screenWidth = androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp
                    val layout = dev.ninfenz.mobile.data.PrintLayout.A4
                    val zoom = dev.ninfenz.mobile.data.ReaderColumn.fitZoom(screenWidth, layout)
                    val pageWidth = (layout.pageWidthDp * zoom).dp
                    val pageMargin = (layout.marginDp * zoom).dp
                    Box(
                        modifier = Modifier.fillMaxWidth().weight(1f).testTag("reader_print_page"),
                        contentAlignment = Alignment.TopCenter
                    ) {
                        Surface(
                            modifier = Modifier.width(pageWidth).fillMaxHeight(),
                            color = MaterialTheme.colorScheme.surface
                        ) {
                            MarkdownPreviewLazy(
                                markdown = markdown,
                                listState = listState,
                                modifier = Modifier.fillMaxWidth().padding(horizontal = pageMargin)
                            )
                        }
                    }
                    Text(
                        stringResource(R.string.reader_print_layout_note, (zoom * 100).toInt()),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier
                            .padding(horizontal = NfSpacing.page)
                            .testTag("reader_print_note")
                    )
                } else {
                    if (selectMode) {
                        Row(
                            modifier = Modifier.fillMaxWidth().padding(horizontal = NfSpacing.page),
                            horizontalArrangement = Arrangement.spacedBy(NfSpacing.s),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                stringResource(R.string.reader_share_selected, selected.size),
                                style = NfType.meta
                            )
                            TextButton(
                                enabled = selected.isNotEmpty(),
                                onClick = {
                                    val text = selected.sorted()
                                        .mapNotNull { selectable.getOrNull(it) }
                                        .joinToString("\n\n") { dev.ninfenz.mobile.data.MarkdownOutline.text(it) }
                                    onShareSelection?.invoke(text)
                                    selectMode = false
                                    selected = emptySet()
                                },
                                modifier = Modifier.heightIn(min = 48.dp)
                                    .testTag("reader_share_selection_apply")
                            ) { Text(stringResource(R.string.reader_share_selected_apply)) }
                        }
                    }
                    MarkdownPreviewLazy(
                        markdown = markdown,
                        listState = listState,
                        modifier = Modifier
                            .fillMaxWidth()
                            .weight(1f)
                            .padding(horizontal = NfSpacing.page),
                        selection = selected,
                        onToggleSelection = if (selectMode) {
                            { index ->
                                selected = if (index in selected) selected - index else selected + index
                            }
                        } else {
                            null
                        }
                    )
                }
            }
        }

        if (showBookmarks) {
            AlertDialog(
                onDismissRequest = { showBookmarks = false },
                title = { Text(stringResource(R.string.reader_bookmarks_title)) },
                text = {
                    Column(
                        modifier = Modifier.verticalScroll(rememberScrollState()),
                        verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
                    ) {
                        val current = listState.firstVisibleItemIndex.coerceIn(0, total - 1)
                        Text(
                            stringResource(R.string.reader_bookmark_current, current + 1),
                            style = NfType.meta
                        )
                        TextButton(
                            onClick = {
                                val next = if (current in bookmarks) {
                                    bookmarks - current
                                } else {
                                    (bookmarks + current).distinct().sorted()
                                }
                                bookmarks = next
                                onBookmarks(next)
                            },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("reader_bookmark_toggle")
                        ) {
                            Text(
                                stringResource(
                                    if (current in bookmarks) R.string.reader_bookmark_remove
                                    else R.string.reader_bookmark_add
                                )
                            )
                        }
                        if (bookmarks.isEmpty()) {
                            Text(
                                stringResource(R.string.reader_bookmark_empty),
                                style = NfType.meta,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        bookmarks.forEach { position ->
                            TextButton(
                                onClick = {
                                    showBookmarks = false
                                    scope.launch {
                                        listState.scrollToItem(position.coerceIn(0, total - 1))
                                    }
                                },
                                modifier = Modifier.fillMaxWidth().testTag("reader_bookmark_item_$position")
                            ) {
                                Text(
                                    stringResource(
                                        R.string.reader_bookmark_item,
                                        position + 1,
                                        ((position + 1) * 100 / total).coerceIn(0, 100)
                                    )
                                )
                            }
                        }
                    }
                },
                confirmButton = {
                    TextButton(onClick = { showBookmarks = false }) {
                        Text(stringResource(android.R.string.cancel))
                    }
                }
            )
        }
        if (showShare) {
            AlertDialog(
                onDismissRequest = { showShare = false },
                title = { Text(stringResource(R.string.reader_share)) },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                        onShareText?.let { action ->
                            val limit = if (shareLimit) 280 else 0
                            FilterChip(
                                selected = shareLimit,
                                onClick = { shareLimit = !shareLimit },
                                label = { Text(stringResource(R.string.reader_share_limit)) },
                                modifier = Modifier.testTag("share_limit_280")
                            )
                            Button(
                                onClick = {
                                    showShare = false
                                    action(dev.ninfenz.mobile.data.ShareTextPreset.PLAIN, limit)
                                },
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                            ) { Text(stringResource(R.string.reader_share_text_plain)) }
                            Button(
                                onClick = {
                                    showShare = false
                                    action(dev.ninfenz.mobile.data.ShareTextPreset.TITLED, limit)
                                },
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                            ) { Text(stringResource(R.string.reader_share_text_titled)) }
                        }
                        onShareCard?.let { action ->
                            Button(
                                onClick = { showShare = false; action() },
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                            ) { Text(stringResource(R.string.reader_share_card)) }
                        }
                        onShareFile?.let { action ->
                            Button(
                                onClick = { showShare = false; action() },
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                    .testTag("reader_share_file")
                            ) { Text(stringResource(R.string.reader_share_file)) }
                        }
                        if (onUndoShare != null && canUndoShare) {
                            TextButton(
                                onClick = { showShare = false; onUndoShare() },
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                    .testTag("reader_share_undo")
                            ) { Text(stringResource(R.string.reader_share_undo)) }
                        }
                    }
                },
                confirmButton = {
                    TextButton(onClick = { showShare = false }) {
                        Text(stringResource(android.R.string.cancel))
                    }
                }
            )
        }

        if (showToc) {
            ModalBottomSheet(onDismissRequest = { showToc = false }) {
                Column(modifier = Modifier.fillMaxWidth().padding(NfSpacing.page)) {
                    Text(stringResource(R.string.reader_toc), style = NfType.sectionTitle)
                    if (headings.isEmpty()) {
                        Text(
                            stringResource(R.string.reader_toc_empty),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    LazyColumn(modifier = Modifier.fillMaxWidth().heightIn(max = 420.dp)) {
                        items(headings) { heading ->
                            TextButton(
                                onClick = {
                                    showToc = false
                                    scope.launch { listState.animateScrollToItem(heading.index) }
                                },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .heightIn(min = 48.dp)
                                    .testTag("toc_item_" + heading.index)
                            ) {
                                Text(
                                    (if (heading.level > 1) "  ".repeat(heading.level - 1) else "") + heading.title,
                                    style = if (heading.level <= 2) NfType.itemTitle else NfType.body
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}
