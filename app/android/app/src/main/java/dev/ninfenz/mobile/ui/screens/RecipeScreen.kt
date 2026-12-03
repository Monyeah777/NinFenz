package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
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
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.data.PackEntry
import dev.ninfenz.mobile.data.PackStore
import dev.ninfenz.mobile.data.RecipeCompiler
import dev.ninfenz.mobile.data.RecipeFactory
import dev.ninfenz.mobile.data.RecipeStore
import dev.ninfenz.mobile.data.PackArtifactsLoader
import dev.ninfenz.mobile.model.PlanModel
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.EmptyState
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 编辑器里的草稿：新建时从 Pack 组装，编辑时只改标题/形态/预设/风格。 */
private data class RecipeDraft(
    val existing: RecipeStore.Recipe?,
    val id: String,
    val title: String,
    val form: String,
    val packIndex: Int,
    val presets: Set<String>,
    val styleId: String
)

/**
 * A8 配方编辑器：列表 + 新建（从 Pack 引用 graph/spec）+ 编辑 + 校验 + 试编译 + 删除。
 * 配方只存引用；试编译用引用 Pack 的 main graph/spec，不读项目私有覆盖。
 */
@Composable
fun RecipeScreen(
    filesDir: File,
    onBack: () -> Unit,
    compiler: RecipeCompiler = RecipeCompiler(),
    factory: RecipeFactory = RecipeFactory(),
    installedPacks: List<PackEntry>? = null
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val store = remember(filesDir) { RecipeStore(filesDir) }
    var recipes by remember { mutableStateOf(store.list()) }
    var packs by remember { mutableStateOf(installedPacks.orEmpty()) }
    var draft by remember { mutableStateOf<RecipeDraft?>(null) }
    var status by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var busyId by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    var pendingDelete by remember { mutableStateOf<RecipeStore.Recipe?>(null) }

    LaunchedEffect(filesDir, installedPacks) {
        if (installedPacks == null) {
            packs = withContext(Dispatchers.IO) { PackStore(filesDir).scan().packs }
        }
    }

    fun report(id: String, text: String) {
        status = status + (id to text)
    }

    fun save(d: RecipeDraft) {
        scope.launch {
            busyId = "save"
            error = null
            runCatching {
                val json: JsonObject = if (d.existing == null) {
                    val pack = packs.getOrNull(d.packIndex)
                        ?: throw IllegalStateException(context.getString(R.string.recipe_no_packs))
                    factory.fromPack(
                        pack = pack,
                        title = d.title.trim(),
                        form = d.form,
                        presets = d.presets.sorted(),
                        styleId = d.styleId.trim().takeIf { it.isNotEmpty() },
                        id = d.id
                    )
                } else {
                    editFields(d.existing.json, d)
                }
                store.save(json)
            }.onSuccess { saved ->
                recipes = store.list()
                draft = null
                notice = context.getString(R.string.recipe_saved, saved.title.ifBlank { saved.id })
            }.onFailure { error = it.message ?: it.javaClass.simpleName }
            busyId = null
        }
    }

    fun validate(r: RecipeStore.Recipe) {
        scope.launch {
            busyId = r.id
            error = null
            runCatching { compiler.validate(r.json) }
                .onSuccess { report ->
                    val verdict = J.optString(report, "verdict").orEmpty()
                    val issues = (report["issues"] as? JsonArray)
                        ?.mapNotNull { el -> el as? JsonObject }
                        .orEmpty()
                    val lines = issues.mapNotNull { issue ->
                        val path = J.optString(issue, "path").orEmpty()
                        val message = J.optString(issue, "message").orEmpty()
                        "· $path $message"
                    }
                    report(
                        r.id,
                        if (verdict == "pass" || verdict == "warn") {
                            context.getString(R.string.recipe_validate_ok)
                        } else {
                            context.getString(R.string.recipe_validate_failed, lines.size) +
                                "\n" + lines.take(3).joinToString("\n")
                        }
                    )
                }
                .onFailure { error = it.message ?: it.javaClass.simpleName }
            busyId = null
        }
    }

    fun compile(r: RecipeStore.Recipe) {
        scope.launch {
            busyId = r.id
            error = null
            runCatching {
                val refs = r.json["refs"] as? JsonObject
                    ?: throw IllegalStateException(context.getString(R.string.recipe_compile_failed))
                val packRef = refs["pack"] as? JsonObject
                    ?: throw IllegalStateException(context.getString(R.string.recipe_compile_failed))
                val packId = J.optString(packRef, "id").orEmpty()
                val packVersion = J.optString(packRef, "version").orEmpty()
                val pack = packs.firstOrNull { it.id == packId && it.version == packVersion }
                    ?: throw IllegalStateException(context.getString(R.string.recipe_pack_missing, "$packId@$packVersion"))
                val artifacts = withContext(Dispatchers.IO) { PackArtifactsLoader.load(pack.dir) }
                val plan = compiler.compile(r.json, artifacts.graph, artifacts.spec)
                val parsed = PlanModel.parse(plan)
                context.getString(R.string.recipe_compile_ok, parsed.steps.size, parsed.slots.size)
            }.onSuccess { report(r.id, it) }
                .onFailure { error = it.message ?: it.javaClass.simpleName }
            busyId = null
        }
    }

    NfScaffold(title = stringResource(R.string.recipe_title), onBack = onBack) {
        val editing = draft
        if (editing == null) {
            Column(
                modifier = Modifier.fillMaxWidth(),
                verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
            ) {
                notice?.let {
                    Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.primary)
                }
                error?.let { Notice(it, Tone.ERROR) }
                Button(
                    enabled = busyId == null,
                    modifier = Modifier.heightIn(min = 48.dp),
                    onClick = {
                        notice = null
                        error = null
                        val packIndex = packs.indices.firstOrNull() ?: -1
                        if (packIndex < 0) {
                            error = context.getString(R.string.recipe_no_packs)
                        } else {
                            draft = RecipeDraft(
                                existing = null,
                                id = RecipeStore.defaultId(""),
                                title = "",
                                form = "longform",
                                packIndex = packIndex,
                                presets = setOf("longform"),
                                styleId = ""
                            )
                        }
                    }
                ) { Text(stringResource(R.string.recipe_new)) }
                if (recipes.isEmpty()) {
                    EmptyState(stringResource(R.string.recipe_empty))
                }
                recipes.forEach { recipe ->
                    CardBox(title = recipe.title) {
                        Text("${recipe.id} · ${formLabel(recipe.form)}", style = NfType.meta)
                        val refs = recipe.json["refs"] as? JsonObject
                        val pack = refs?.get("pack") as? JsonObject
                        val graph = refs?.get("graph") as? JsonObject
                        if (pack != null && graph != null) {
                            Text(
                                stringResource(
                                    R.string.recipe_refs_line,
                                    J.optString(pack, "id").orEmpty(),
                                    J.optString(pack, "version").orEmpty(),
                                    J.optString(graph, "id").orEmpty()
                                ),
                                style = NfType.meta
                            )
                        }
                        Text(presetsLabel(recipe.json), style = NfType.meta)
                        status[recipe.id]?.let {
                            Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.primary)
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
                        ) {
                            TextButton(
                                enabled = busyId == null,
                                onClick = { validate(recipe) }
                            ) { Text(stringResource(R.string.recipe_validate)) }
                            TextButton(
                                enabled = busyId == null,
                                onClick = { compile(recipe) }
                            ) { Text(stringResource(R.string.recipe_compile)) }
                            TextButton(
                                enabled = busyId == null,
                                onClick = {
                                    notice = null
                                    error = null
                                    draft = RecipeDraft(
                                        existing = recipe,
                                        id = recipe.id,
                                        title = recipe.title,
                                        form = recipe.form,
                                        packIndex = -1,
                                        presets = presetsOf(recipe.json),
                                        styleId = J.optString(recipe.json, "style_id").orEmpty()
                                    )
                                }
                            ) { Text(stringResource(R.string.recipe_edit)) }
                            TextButton(
                                enabled = busyId == null,
                                onClick = { pendingDelete = recipe }
                            ) { Text(stringResource(R.string.recipe_delete)) }
                        }
                    }
                }
            }
        } else {
            DraftForm(
                draft = editing,
                packs = packs,
                busy = busyId != null,
                notice = notice,
                error = error,
                onChange = { draft = it },
                onSave = { save(editing) },
                onCancel = { draft = null }
            )
        }
    }

    pendingDelete?.let { recipe ->
        AlertDialog(
            onDismissRequest = { pendingDelete = null },
            title = { Text(stringResource(R.string.recipe_delete)) },
            text = { Text(stringResource(R.string.recipe_delete_confirm, recipe.title.ifBlank { recipe.id })) },
            confirmButton = {
                TextButton(onClick = {
                    pendingDelete = null
                    if (store.delete(recipe.id)) {
                        recipes = store.list()
                        notice = context.getString(R.string.recipe_deleted, recipe.title.ifBlank { recipe.id })
                    } else {
                        error = context.getString(R.string.recipe_delete_failed)
                    }
                }) { Text(stringResource(R.string.recipe_delete)) }
            },
            dismissButton = {
                TextButton(onClick = { pendingDelete = null }) {
                    Text(stringResource(android.R.string.cancel))
                }
            }
        )
    }
}

@Composable
private fun DraftForm(
    draft: RecipeDraft,
    packs: List<PackEntry>,
    busy: Boolean,
    notice: String?,
    error: String?,
    onChange: (RecipeDraft) -> Unit,
    onSave: () -> Unit,
    onCancel: () -> Unit
) {
    var packMenu by remember { mutableStateOf(false) }
    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        notice?.let {
            Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.primary)
        }
        error?.let { Notice(it, Tone.ERROR) }
        CardBox(title = stringResource(if (draft.existing == null) R.string.recipe_new else R.string.recipe_edit)) {
            OutlinedTextField(
                value = draft.id,
                enabled = draft.existing == null,
                singleLine = true,
                label = { Text(stringResource(R.string.recipe_field_id)) },
                onValueChange = { onChange(draft.copy(id = it)) },
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = draft.title,
                singleLine = true,
                label = { Text(stringResource(R.string.recipe_field_title)) },
                onValueChange = { value ->
                    onChange(
                        draft.copy(
                            title = value,
                            id = if (draft.existing == null && draft.id.startsWith("rcp-")) {
                                RecipeStore.defaultId(value)
                            } else {
                                draft.id
                            }
                        )
                    )
                },
                modifier = Modifier.fillMaxWidth()
            )
            Text(stringResource(R.string.recipe_field_form), style = NfType.sectionTitle)
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                RecipeStore.FORMS.forEach { form ->
                    FilterChip(
                        selected = draft.form == form,
                        label = { Text(formLabel(form)) },
                        onClick = { onChange(draft.copy(form = form)) }
                    )
                }
            }
            if (draft.existing == null) {
                Text(stringResource(R.string.recipe_field_pack), style = NfType.sectionTitle)
                Box {
                    Button(onClick = { packMenu = true }, enabled = packs.isNotEmpty() && !busy) {
                        Text(
                            packs.getOrNull(draft.packIndex)
                                ?.let { it.id + " · " + it.version }
                                ?: stringResource(R.string.recipe_no_packs)
                        )
                    }
                    DropdownMenu(expanded = packMenu, onDismissRequest = { packMenu = false }) {
                        packs.forEachIndexed { index, pack ->
                            DropdownMenuItem(
                                text = { Text(pack.title + " · " + pack.id + " · " + pack.version) },
                                onClick = {
                                    packMenu = false
                                    onChange(draft.copy(packIndex = index))
                                }
                            )
                        }
                    }
                }
            } else {
                val refs = draft.existing.json["refs"] as? JsonObject
                val pack = refs?.get("pack") as? JsonObject
                val graph = refs?.get("graph") as? JsonObject
                val spec = refs?.get("spec") as? JsonObject
                if (pack != null && graph != null && spec != null) {
                    Text(
                        stringResource(
                            R.string.recipe_refs_line,
                            J.optString(pack, "id").orEmpty(),
                            J.optString(pack, "version").orEmpty(),
                            J.optString(graph, "id").orEmpty()
                        ),
                        style = NfType.meta
                    )
                    Text(
                        stringResource(R.string.recipe_spec_line, J.optString(spec, "id").orEmpty()),
                        style = NfType.meta
                    )
                }
            }
            Text(stringResource(R.string.recipe_field_presets), style = NfType.sectionTitle)
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                RecipeStore.PRESETS.forEach { preset ->
                    FilterChip(
                        selected = preset in draft.presets,
                        label = { Text(presetLabel(preset)) },
                        onClick = {
                            onChange(draft.copy(presets = toggle(draft.presets, preset)))
                        }
                    )
                }
            }
            OutlinedTextField(
                value = draft.styleId,
                singleLine = true,
                label = { Text(stringResource(R.string.recipe_field_style)) },
                onValueChange = { onChange(draft.copy(styleId = it)) },
                modifier = Modifier.fillMaxWidth()
            )
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                Button(
                    enabled = !busy && draft.id.isNotBlank() && draft.title.isNotBlank() && draft.presets.isNotEmpty(),
                    onClick = onSave
                ) { Text(stringResource(R.string.recipe_save)) }
                TextButton(enabled = !busy, onClick = onCancel) {
                    Text(stringResource(android.R.string.cancel))
                }
            }
        }
    }
}

private fun editFields(original: JsonObject, draft: RecipeDraft): JsonObject {
    val fields = original.toMutableMap()
    fields["title"] = JsonPrimitive(draft.title.trim())
    fields["form"] = JsonPrimitive(draft.form)
    fields["output_presets"] = JsonArray(draft.presets.sorted().map { JsonPrimitive(it) })
    if (draft.styleId.isBlank()) fields.remove("style_id") else fields["style_id"] = JsonPrimitive(draft.styleId.trim())
    return JsonObject(fields)
}

private fun toggle(set: Set<String>, value: String): Set<String> =
    if (value in set) set - value else set + value

private fun presetsOf(json: JsonObject): Set<String> =
    (json["output_presets"] as? JsonArray)
        ?.mapNotNull { (it as? JsonPrimitive)?.content }
        ?.toSet()
        .orEmpty()

private fun presetsLabel(json: JsonObject): String =
    presetsOf(json).sorted().joinToString(" / ")

@Composable
private fun formLabel(form: String): String = stringResource(
    when (form) {
        "longform" -> R.string.recipe_form_longform
        "report" -> R.string.recipe_form_report
        "tutorial" -> R.string.recipe_form_tutorial
        "qa" -> R.string.recipe_form_qa
        "cards" -> R.string.recipe_form_cards
        "script" -> R.string.recipe_form_script
        "paper" -> R.string.recipe_form_paper
        else -> R.string.recipe_form_other
    }
)

@Composable
private fun presetLabel(preset: String): String = stringResource(
    when (preset) {
        "longform" -> R.string.recipe_preset_longform
        "report" -> R.string.recipe_preset_report
        else -> R.string.recipe_preset_course
    }
)
