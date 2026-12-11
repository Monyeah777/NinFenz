package dev.ninfenz.mobile.ui.screens

import dev.ninfenz.mobile.util.orNullLogged
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.FilterChip
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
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
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.PackEntry
import dev.ninfenz.mobile.data.TemplateCandidateStore
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.EmptyState
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * C3 模板库：卡片（形态/章节数/槽数/适合什么）+ 搜索 + 章节预览 + 一键用（→ 项目 + 结构草稿）。
 * 模板只是 nf-md-spec/1 候选；正文不复制进模板。
 */
@Composable
fun TemplateGalleryScreen(
    onBack: () -> Unit,
    packs: List<PackEntry> = emptyList(),
    onUse: (File, PackEntry, String) -> Unit = { _, _, _ -> }
) {
    val context = LocalContext.current
    val clipboard = LocalClipboardManager.current
    val store = remember { TemplateCandidateStore(context.filesDir) }
    var items by remember { mutableStateOf(store.list()) }
    var note by remember { mutableStateOf<String?>(null) }
    var pendingUse by remember { mutableStateOf<File?>(null) }
    var query by remember { mutableStateOf("") }

    val cards = remember(items) {
        items.map { file -> TemplateCard(file, store.titleOf(file), store.revisionOf(file)) }
    }
    var domainFilter by remember { mutableStateOf<String?>(null) }
    val domains = remember(cards) { cards.map { it.spec.domain.ifBlank { "-" } }.distinct() }
    val filtered = cards.filter { card ->
        val q = query.trim().lowercase()
        val domain = card.spec.domain.ifBlank { "-" }
        (domainFilter == null || domain == domainFilter) && (
            q.isEmpty() || card.spec.title.lowercase().contains(q) ||
                card.spec.domain.lowercase().contains(q) ||
                card.spec.sections.any { it.lowercase().contains(q) }
            )
    }

    NfScaffold(title = stringResource(R.string.template_gallery_title), onBack = onBack) {
        Column(modifier = Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
            OutlinedTextField(
                value = query,
                singleLine = true,
                label = { Text(stringResource(R.string.template_gallery_search)) },
                onValueChange = { query = it },
                modifier = Modifier.fillMaxWidth().testTag("template_search")
            )
            if (items.isEmpty()) {
                EmptyState(stringResource(R.string.template_gallery_empty))
                return@Column
            }
            if (domains.size > 1) {
                Row(
                    modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
                ) {
                    FilterChip(
                        selected = domainFilter == null,
                        onClick = { domainFilter = null },
                        label = { Text(stringResource(R.string.template_gallery_all_domains)) },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("template_domain_all")
                    )
                    domains.forEachIndexed { index, domain ->
                        FilterChip(
                            selected = domainFilter == domain,
                            onClick = { domainFilter = if (domainFilter == domain) null else domain },
                            label = { Text(domain) },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("template_domain_$index")
                        )
                    }
                }
            }
            note?.let {
                Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.primary)
            }
            if (filtered.isEmpty()) {
                EmptyState(stringResource(R.string.template_gallery_no_match))
            }
            filtered.forEach { card ->
                var showSections by remember(card.file) { mutableStateOf(false) }
                CardBox(title = card.spec.title) {
                    val domain = card.spec.domain
                    Text(
                        if (domain.isBlank()) {
                            stringResource(R.string.template_gallery_meta, card.spec.sections.size, card.spec.slots)
                        } else {
                            stringResource(
                                R.string.template_gallery_domain,
                                domain,
                                card.spec.sections.size,
                                card.spec.slots
                            )
                        },
                        style = NfType.meta
                    )
                    Text(
                        stringResource(R.string.template_gallery_version, card.revision),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.testTag("template_version_" + card.file.name)
                    )
                    if (card.spec.sections.isNotEmpty()) {
                        TextButton(
                            onClick = { showSections = !showSections },
                            modifier = Modifier.padding(0.dp)
                        ) {
                            Text(
                                stringResource(
                                    if (showSections) {
                                        R.string.template_gallery_hide_sections
                                    } else {
                                        R.string.template_gallery_show_sections
                                    }
                                )
                            )
                        }
                        if (showSections) {
                            card.spec.sections.take(8).forEach { title ->
                                Text("· $title", style = NfType.meta)
                            }
                        }
                    }
                    Row(modifier = Modifier.fillMaxWidth()) {
                        TextButton(onClick = {
                            clipboard.setText(AnnotatedString(card.raw.orEmpty()))
                            note = context.getString(R.string.template_gallery_copied)
                        }) { Text(stringResource(R.string.template_gallery_copy)) }
                        TextButton(
                            enabled = packs.isNotEmpty(),
                            onClick = { pendingUse = card.file }
                        ) { Text(stringResource(R.string.template_gallery_use)) }
                        TextButton(onClick = {
                            store.delete(card.file)
                            items = store.list()
                        }) { Text(stringResource(R.string.template_gallery_delete)) }
                    }
                }
            }
        }
    }

    pendingUse?.let { file ->
        val title = cards.firstOrNull { it.file == file }?.spec?.title ?: store.titleOf(file)
        AlertDialog(
            onDismissRequest = { pendingUse = null },
            title = { Text(stringResource(R.string.template_gallery_choose_pack)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    Text(title, style = NfType.sectionTitle)
                    if (packs.isEmpty()) {
                        Text(
                            stringResource(R.string.template_gallery_no_packs),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    } else {
                        packs.forEach { pack ->
                            Button(onClick = {
                                pendingUse = null
                                onUse(file, pack, title)
                            }) { Text(pack.id + " · " + pack.version) }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { pendingUse = null }) { Text(stringResource(android.R.string.cancel)) }
            }
        )
    }
}

/** 卡片需要的 spec 摘要（只读；坏文件降级为文件名）。 */
private data class TemplateSpec(
    val title: String,
    val domain: String,
    val sections: List<String>,
    val slots: Int
)

private class TemplateCard(val file: File, fallbackTitle: String, val revision: Int = 1) {
    val raw: String? = runCatching { file.readText(Charsets.UTF_8) }.orNullLogged("TemplateGalleryScreen")
    val spec: TemplateSpec = raw?.let { text ->
        runCatching {
            val root = Json.parseToJsonElement(text).jsonObject
            TemplateSpec(
                title = root.stringOr("title").ifBlank { fallbackTitle },
                domain = root.stringOr("domain"),
                sections = sectionTitles(root),
                slots = (root["slots"] as? kotlinx.serialization.json.JsonArray)?.size ?: 0
            )
        }.orNullLogged("TemplateGalleryScreen")
    } ?: TemplateSpec(fallbackTitle, "", emptyList(), 0)
}

private fun sectionTitles(root: JsonObject): List<String> =
    (root["sections"] as? kotlinx.serialization.json.JsonArray).orEmpty().mapNotNull { element ->
        (element as? JsonObject)?.get("title")?.jsonPrimitive?.content?.takeIf { it.isNotBlank() }
    }

private fun JsonObject.stringOr(key: String): String =
    this[key]?.jsonPrimitive?.content ?: ""
