package dev.ninfenz.mobile.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.data.FeatureGate
import dev.ninfenz.mobile.model.CommandCatalog
import dev.ninfenz.mobile.model.CommandNl
import dev.ninfenz.mobile.model.CommandPalette
import dev.ninfenz.mobile.model.SearchKeyboard
import dev.ninfenz.mobile.ui.shell.Detail
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** 外壳级对话框：关于、缺 Pack 提示、命令面板。 */
@Composable
internal fun NfShellDialogs(host: NfShellHost) {
    if (host.showAbout) NfAboutDialog(host)
    host.missingPackWarning?.let { (id, version) -> NfMissingPackDialog(host, id, version) }
}

@Composable
private fun NfAboutDialog(host: NfShellHost) {
    AlertDialog(
        onDismissRequest = { host.showAbout = false },
        title = { Text(stringResource(dev.ninfenz.mobile.R.string.about_title)) },
        text = {
            Text(
                stringResource(
                    dev.ninfenz.mobile.R.string.about_body,
                    dev.ninfenz.mobile.BuildConfig.VERSION_NAME,
                    dev.ninfenz.mobile.BuildConfig.VERSION_CODE
                )
            )
        },
        confirmButton = {
            TextButton(onClick = { host.showAbout = false }) {
                Text(stringResource(dev.ninfenz.mobile.R.string.action_close))
            }
        }
    )
}

@Composable
private fun NfMissingPackDialog(host: NfShellHost, id: String, version: String) {
    AlertDialog(
        onDismissRequest = { host.missingPackWarning = null },
        title = { Text(stringResource(dev.ninfenz.mobile.R.string.project_import_missing_pack_title)) },
        text = { Text(stringResource(dev.ninfenz.mobile.R.string.project_import_missing_pack_body, id, version)) },
        confirmButton = {
            TextButton(onClick = {
                host.missingPackWarning = null
                host.open(Detail.PackCenter)
            }) {
                Text(stringResource(dev.ninfenz.mobile.R.string.project_import_missing_pack_action))
            }
        },
        dismissButton = {
            TextButton(onClick = { host.missingPackWarning = null }) {
                Text(stringResource(dev.ninfenz.mobile.R.string.action_close))
            }
        }
    )
}

@Composable
internal fun NfCommandPaletteOverlay(host: NfShellHost) {
    val items = CommandCatalog.ALL
        .filter { spec -> !spec.auditOnly || FeatureGate.auditEnabled() }
        .map { spec -> CommandPalette.Item(spec.id, commandTitle(spec.id)) }
    CommandPalettePanel(
        items = CommandPalette.order(items, host.recentCommands),
        onDismiss = { host.showCommands = false },
        onRun = host::runCommand
    )
}

@Composable
private fun commandTitle(id: String): String = when (id) {
    "import" -> stringResource(dev.ninfenz.mobile.R.string.action_import)
    "inbox" -> stringResource(dev.ninfenz.mobile.R.string.inbox_title)
    "new_project" -> stringResource(dev.ninfenz.mobile.R.string.new_project_title)
    "quick" -> stringResource(dev.ninfenz.mobile.R.string.quick_title)
    "search" -> stringResource(dev.ninfenz.mobile.R.string.search_title)
    "library" -> stringResource(dev.ninfenz.mobile.R.string.library_unified_title)
    "recipes" -> stringResource(dev.ninfenz.mobile.R.string.recipe_title)
    "export_center" -> stringResource(dev.ninfenz.mobile.R.string.export_center_title)
    "portable" -> stringResource(dev.ninfenz.mobile.R.string.portable_title)
    "templates" -> stringResource(dev.ninfenz.mobile.R.string.template_gallery_title)
    "extensions" -> stringResource(dev.ninfenz.mobile.R.string.extensions_title)
    "assembly" -> stringResource(dev.ninfenz.mobile.R.string.assembly_pane)
    "pack_center" -> stringResource(dev.ninfenz.mobile.R.string.deliver_pack_center_title)
    "pack_update" -> stringResource(dev.ninfenz.mobile.R.string.pack_detail_update)
    "ccos" -> stringResource(dev.ninfenz.mobile.R.string.ccos_title)
    "settings" -> stringResource(dev.ninfenz.mobile.R.string.settings_title)
    "error_codes" -> stringResource(dev.ninfenz.mobile.R.string.error_codes_title)
    "project_import" -> stringResource(dev.ninfenz.mobile.R.string.project_import_command)
    "pro" -> stringResource(dev.ninfenz.mobile.R.string.pro_title)
    "about" -> stringResource(dev.ninfenz.mobile.R.string.me_about_title)
    "design_system" -> stringResource(dev.ninfenz.mobile.R.string.settings_design_system)
    "decision_log" -> stringResource(dev.ninfenz.mobile.R.string.settings_decision_log)
    "patch" -> stringResource(dev.ninfenz.mobile.R.string.settings_patch)
    "nf_doc_merge" -> stringResource(dev.ninfenz.mobile.R.string.settings_nfdoc_merge)
    else -> id
}

/**
 * C8 命令面板：全屏覆盖层（不是 Dialog——文本输入放在 Dialog 里在 Robolectric 下会空转）。
 * ↑/↓ 移动、Enter 执行、点条目执行；查询实时过滤，最近命令由 CommandPalette.order 前置。
 */
@Composable
internal fun CommandPalettePanel(
    items: List<CommandPalette.Item>,
    onDismiss: () -> Unit,
    onRun: (String) -> Unit
) {
    var query by rememberSaveable { mutableStateOf("") }
    var selected by remember { mutableStateOf(0) }
    // C8 V1：一句话命中时置顶该命令（Enter 直接执行）；未命中仍按标题/ID 过滤。
    val nlHit = CommandNl.resolve(query)?.let { id -> items.firstOrNull { it.id == id } }
    val filtered = if (nlHit != null) {
        listOf(nlHit) + CommandPalette.filter(items, query).filterNot { it.id == nlHit.id }
    } else {
        CommandPalette.filter(items, query)
    }
    val focusRequester = remember { FocusRequester() }
    LaunchedEffect(query) { selected = 0 }
    LaunchedEffect(Unit) { runCatching { focusRequester.requestFocus() } }
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(androidx.compose.ui.graphics.Color.Black.copy(alpha = 0.45f))
            .clickable(onClick = onDismiss)
    ) {
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .padding(NfSpacing.page)
                .align(Alignment.TopCenter),
            shape = MaterialTheme.shapes.large,
            tonalElevation = 6.dp
        ) {
            Column(modifier = Modifier.padding(NfSpacing.m)) {
                OutlinedTextField(
                    value = query,
                    onValueChange = { query = it },
                    modifier = Modifier
                        .fillMaxWidth()
                        .focusRequester(focusRequester)
                        .testTag("command_query")
                        .onPreviewKeyEvent { event ->
                            if (event.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                            when (event.key) {
                                Key.DirectionDown -> {
                                    selected = SearchKeyboard.move(selected, filtered.size, 1)
                                    true
                                }
                                Key.DirectionUp -> {
                                    selected = SearchKeyboard.move(selected, filtered.size, -1)
                                    true
                                }
                                Key.Enter -> {
                                    filtered.getOrNull(selected)?.let { onRun(it.id) }
                                    true
                                }
                                else -> false
                            }
                        },
                    placeholder = { Text(stringResource(dev.ninfenz.mobile.R.string.commands_placeholder)) },
                    singleLine = true
                )
                if (nlHit != null) {
                    Text(
                        stringResource(dev.ninfenz.mobile.R.string.commands_nl_hit, nlHit.title),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.padding(horizontal = NfSpacing.m, vertical = NfSpacing.s)
                            .testTag("command_nl_hint")
                    )
                }
                if (filtered.isEmpty()) {
                    Text(
                        stringResource(dev.ninfenz.mobile.R.string.commands_no_result),
                        modifier = Modifier.padding(NfSpacing.m)
                    )
                } else {
                    Column(
                        modifier = Modifier
                            .heightIn(max = 360.dp)
                            .verticalScroll(rememberScrollState())
                    ) {
                        filtered.forEachIndexed { index, item ->
                            Text(
                                item.title,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .background(
                                        if (index == selected) {
                                            MaterialTheme.colorScheme.secondaryContainer
                                        } else {
                                            androidx.compose.ui.graphics.Color.Transparent
                                        }
                                    )
                                    .clickable { onRun(item.id) }
                                    .padding(horizontal = NfSpacing.m, vertical = 12.dp)
                                    .testTag("command_item_" + item.id)
                            )
                        }
                    }
                }
                TextButton(onClick = onDismiss, modifier = Modifier.padding(top = NfSpacing.xs)) {
                    Text(stringResource(dev.ninfenz.mobile.R.string.action_close))
                }
            }
        }
    }
}
