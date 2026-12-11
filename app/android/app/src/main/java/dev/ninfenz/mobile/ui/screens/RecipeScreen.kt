package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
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
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.data.PackEntry
import dev.ninfenz.mobile.data.PackStore
import dev.ninfenz.mobile.data.RecipeCompiler
import dev.ninfenz.mobile.data.RecipeFactory
import dev.ninfenz.mobile.data.RecipePreflight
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
    val styleId: String,
    val weights: List<Pair<String, String>> = emptyList(),
    val params: List<Pair<String, String>> = emptyList()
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
    var projects by remember { mutableStateOf(emptyList<dev.ninfenz.mobile.data.ProjectEntry>()) }
    var showProjectPicker by remember { mutableStateOf(false) }
    var fromProjectBusy by remember { mutableStateOf(false) }
    var inductOpen by remember { mutableStateOf(false) }
    var inductSample by remember { mutableStateOf("") }
    var runNote by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var staleSteps by remember { mutableStateOf<Map<String, List<String>>>(emptyMap()) }

    LaunchedEffect(filesDir, installedPacks) {
        if (installedPacks == null) {
            packs = withContext(Dispatchers.IO) { PackStore(filesDir).scan().packs }
        }
        projects = withContext(Dispatchers.IO) {
            dev.ninfenz.mobile.data.LibraryStore(filesDir).loadProjects().projects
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
                    dev.ninfenz.mobile.data.RecipeOverridesCodec.apply(
                        factory.fromPack(
                            pack = pack,
                            title = d.title.trim(),
                            form = d.form,
                            presets = d.presets.sorted(),
                            styleId = d.styleId.trim().takeIf { it.isNotEmpty() },
                            id = d.id
                        ),
                        overridesOf(d)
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
                    val preflight = RecipePreflight.check(
                        r.json,
                        packs,
                        runCatching { dev.ninfenz.mobile.core.Core.bridge }.getOrNull()
                    )
                    val failedRefs = preflight.filter { !it.ok }
                    val preflightText = if (failedRefs.isEmpty()) {
                        context.getString(R.string.recipe_preflight_ok)
                    } else {
                        context.getString(R.string.recipe_preflight_failed, failedRefs.size) +
                            "\n" + failedRefs.take(4).joinToString("\n") { row ->
                                "· " + row.detail + (row.fix?.let { "（" + it + "）" } ?: "")
                            }
                    }
                    report(
                        r.id,
                        (if (verdict == "pass" || verdict == "warn") {
                            context.getString(R.string.recipe_validate_ok)
                        } else {
                            context.getString(R.string.recipe_validate_failed, lines.size) +
                                "\n" + lines.take(3).joinToString("\n")
                        }) + "\n" + preflightText
                    )
                }
                .onFailure { error = it.message ?: it.javaClass.simpleName }
            busyId = null
        }
    }

    suspend fun compilePlan(recipe: RecipeStore.Recipe): JsonObject {
        val refs = recipe.json["refs"] as? JsonObject
            ?: throw IllegalStateException(context.getString(R.string.recipe_compile_failed))
        val packRef = refs["pack"] as? JsonObject
            ?: throw IllegalStateException(context.getString(R.string.recipe_compile_failed))
        val packId = J.optString(packRef, "id").orEmpty()
        val packVersion = J.optString(packRef, "version").orEmpty()
        val pack = packs.firstOrNull { it.id == packId && it.version == packVersion }
            ?: throw IllegalStateException(context.getString(R.string.recipe_pack_missing, "$packId@$packVersion"))
        val artifacts = withContext(Dispatchers.IO) { PackArtifactsLoader.load(pack.dir) }
        return compiler.compile(recipe.json, artifacts.graph, artifacts.spec)
    }

    fun runAssembly(recipe: RecipeStore.Recipe, recompute: Boolean) {
        scope.launch {
            busyId = recipe.id
            error = null
            runCatching {
                val plan = compilePlan(recipe)
                val runner = dev.ninfenz.mobile.data.AssemblyRun(filesDir, recipe.id)
                val outcome = if (recompute) {
                    runner.resume(plan, recompute = true)
                } else {
                    runner.run(plan)
                }
                outcome to plan
            }.onSuccess { (outcome, _) ->
                if (outcome.ok) {
                    staleSteps = staleSteps - recipe.id
                    runNote = runNote + (recipe.id to context.getString(
                        R.string.recipe_run_ok, outcome.done, outcome.total
                    ))
                } else if (outcome.stale.isNotEmpty()) {
                    staleSteps = staleSteps + (recipe.id to outcome.stale)
                    runNote = runNote + (recipe.id to context.getString(
                        R.string.recipe_stale, outcome.stale.joinToString(", ")
                    ))
                } else {
                    runNote = runNote + (recipe.id to context.getString(
                        R.string.recipe_run_failed, outcome.message.orEmpty()
                    ))
                }
            }.onFailure {
                error = it.message ?: it.javaClass.simpleName
            }
            busyId = null
        }
    }

    /** A8 V1：产出预览——编译后按步列出「步 id:模块」，先看会怎么装配再决定用不用。 */
    fun preview(r: RecipeStore.Recipe) {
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
                val head = parsed.steps.take(4).joinToString(" → ") { step ->
                    step.id + ":" + step.module.ifBlank { step.stage }
                }
                context.getString(
                    R.string.recipe_preview_ok,
                    parsed.schema,
                    parsed.steps.size,
                    parsed.slots.size,
                    head.ifBlank { "—" }
                )
            }.onSuccess { report(r.id, it) }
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
                TextButton(
                    onClick = {
                        inductOpen = !inductOpen
                        inductSample = ""
                    },
                    enabled = packs.isNotEmpty(),
                    modifier = Modifier.heightIn(min = 48.dp).testTag("recipe_induct")
                ) { Text(stringResource(R.string.recipe_induct)) }
                if (inductOpen) {
                    Text(stringResource(R.string.recipe_induct_hint), style = NfType.meta)
                    OutlinedTextField(
                        value = inductSample,
                        onValueChange = { inductSample = it },
                        label = { Text(stringResource(R.string.recipe_induct_sample)) },
                        modifier = Modifier.fillMaxWidth().testTag("recipe_induct_sample")
                    )
                    TextButton(
                        onClick = {
                            val pack = packs.firstOrNull()
                            if (pack == null) {
                                error = context.getString(R.string.recipe_pack_missing, "")
                            } else {
                                inductOpen = false
                                fromProjectBusy = true
                                scope.launch {
                                    runCatching {
                                        val inferred = dev.ninfenz.mobile.data.RecipeInduction.infer(inductSample)
                                        val saved = factory.fromPack(
                                            pack = pack,
                                            title = context.getString(R.string.recipe_induct_title),
                                            form = inferred.form,
                                            presets = inferred.presets
                                        )
                                        store.save(saved)
                                        inferred
                                    }.onSuccess { inferred ->
                                        recipes = store.list()
                                        notice = context.getString(
                                            R.string.recipe_induct_done,
                                            inferred.form,
                                            inferred.reasons.joinToString("；")
                                        )
                                        error = null
                                    }.onFailure {
                                        error = it.message ?: it.javaClass.simpleName
                                    }
                                    fromProjectBusy = false
                                }
                            }
                        },
                        enabled = inductSample.isNotBlank() && !fromProjectBusy,
                        modifier = Modifier.heightIn(min = 48.dp).testTag("recipe_induct_apply")
                    ) { Text(stringResource(R.string.recipe_induct_apply)) }
                }
                TextButton(
                    onClick = { showProjectPicker = true },
                    enabled = !fromProjectBusy && projects.isNotEmpty(),
                    modifier = Modifier.heightIn(min = 48.dp).testTag("recipe_from_project")
                ) { Text(stringResource(R.string.recipe_from_project)) }
                if (showProjectPicker) {
                    AlertDialog(
                        onDismissRequest = { showProjectPicker = false },
                        title = { Text(stringResource(R.string.recipe_from_project_title)) },
                        text = {
                            Column(modifier = Modifier.verticalScroll(rememberScrollState())) {
                                projects.take(12).forEach { entry ->
                                    TextButton(
                                        onClick = {
                                            showProjectPicker = false
                                            fromProjectBusy = true
                                            scope.launch {
                                                runCatching {
                                                    val saved = factory.fromProject(
                                                        project = entry.project,
                                                        installedPacks = packs,
                                                        title = entry.project.title.ifBlank { entry.project.id } + context.getString(R.string.recipe_project_title_suffix),
                                                        form = "other",
                                                        presets = listOf("longform")
                                                    )
                                                    store.save(saved)
                                                }.onSuccess { saved ->
                                                    recipes = store.list()
                                                    notice = context.getString(R.string.recipe_from_project_done, saved.title)
                                                    error = null
                                                }.onFailure {
                                                    error = it.message ?: it.javaClass.simpleName
                                                }
                                                fromProjectBusy = false
                                            }
                                        },
                                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                            .testTag("recipe_project_" + entry.project.id)
                                    ) { Text(entry.project.title.ifBlank { entry.project.id }) }
                                }
                            }
                        },
                        confirmButton = {
                            TextButton(onClick = { showProjectPicker = false }) {
                                Text(stringResource(R.string.action_close))
                            }
                        }
                    )
                }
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
                        runNote[recipe.id]?.let {
                            Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        staleSteps[recipe.id]?.takeIf { it.isNotEmpty() }?.let { stale ->
                            Text(
                                stringResource(R.string.recipe_stale, stale.joinToString(", ")),
                                style = NfType.meta,
                                color = MaterialTheme.colorScheme.error,
                                modifier = Modifier.testTag("recipe_stale_" + recipe.id)
                            )
                            TextButton(
                                enabled = busyId == null,
                                onClick = { runAssembly(recipe, recompute = true) },
                                modifier = Modifier.testTag("recipe_recompute_" + recipe.id)
                            ) { Text(stringResource(R.string.recipe_recompute)) }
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
                                onClick = { preview(recipe) },
                                modifier = Modifier.testTag("recipe_preview_" + recipe.id)
                            ) { Text(stringResource(R.string.recipe_preview)) }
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
                                        styleId = J.optString(recipe.json, "style_id").orEmpty(),
                                        weights = dev.ninfenz.mobile.data.RecipeOverridesCodec
                                            .parse(recipe.json).weights.map { it.first to it.second.toString() },
                                        params = dev.ninfenz.mobile.data.RecipeOverridesCodec
                                            .parse(recipe.json).params
                                    )
                                }
                            ) { Text(stringResource(R.string.recipe_edit)) }
                            TextButton(
                                enabled = busyId == null,
                                onClick = { pendingDelete = recipe }
                            ) { Text(stringResource(R.string.recipe_delete)) }
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
                        ) {
                            TextButton(
                                enabled = busyId == null,
                                onClick = { runAssembly(recipe, recompute = false) },
                                modifier = Modifier.testTag("recipe_run_" + recipe.id)
                            ) { Text(stringResource(R.string.recipe_run)) }
                            TextButton(
                                enabled = busyId == null,
                                onClick = { runAssembly(recipe, recompute = true) },
                                modifier = Modifier.testTag("recipe_resume_" + recipe.id)
                            ) { Text(stringResource(R.string.recipe_resume)) }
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
            Text(stringResource(R.string.recipe_overrides_title), style = NfType.sectionTitle)
            Text(stringResource(R.string.recipe_weights_title), style = NfType.label)
            draft.weights.forEachIndexed { index, (key, value) ->
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                    OutlinedTextField(
                        value = key,
                        onValueChange = { next ->
                            onChange(draft.copy(weights = draft.weights.toMutableList().apply {
                                this[index] = next to this[index].second
                            }))
                        },
                        label = { Text(stringResource(R.string.recipe_override_key)) },
                        singleLine = true,
                        modifier = Modifier.weight(1f).testTag("recipe_weight_key_$index")
                    )
                    OutlinedTextField(
                        value = value,
                        onValueChange = { next ->
                            onChange(draft.copy(weights = draft.weights.toMutableList().apply {
                                this[index] = this[index].first to next.filter { ch -> ch.isDigit() }
                            }))
                        },
                        label = { Text(stringResource(R.string.recipe_override_value)) },
                        singleLine = true,
                        modifier = Modifier.weight(1f).testTag("recipe_weight_value_$index")
                    )
                    TextButton(
                        onClick = {
                            onChange(draft.copy(weights = draft.weights.filterIndexed { i, _ -> i != index }))
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("recipe_weight_delete_$index")
                    ) { Text(stringResource(R.string.recipe_override_delete)) }
                }
            }
            TextButton(
                onClick = { onChange(draft.copy(weights = draft.weights + ("" to ""))) },
                modifier = Modifier.heightIn(min = 48.dp).testTag("recipe_add_weight")
            ) { Text(stringResource(R.string.recipe_add_weight)) }
            Text(stringResource(R.string.recipe_params_title), style = NfType.label)
            draft.params.forEachIndexed { index, (key, value) ->
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                    OutlinedTextField(
                        value = key,
                        onValueChange = { next ->
                            onChange(draft.copy(params = draft.params.toMutableList().apply {
                                this[index] = next to this[index].second
                            }))
                        },
                        label = { Text(stringResource(R.string.recipe_override_key)) },
                        singleLine = true,
                        modifier = Modifier.weight(1f).testTag("recipe_param_key_$index")
                    )
                    OutlinedTextField(
                        value = value,
                        onValueChange = { next ->
                            onChange(draft.copy(params = draft.params.toMutableList().apply {
                                this[index] = this[index].first to next
                            }))
                        },
                        label = { Text(stringResource(R.string.recipe_override_value)) },
                        singleLine = true,
                        modifier = Modifier.weight(1f).testTag("recipe_param_value_$index")
                    )
                    TextButton(
                        onClick = {
                            onChange(draft.copy(params = draft.params.filterIndexed { i, _ -> i != index }))
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("recipe_param_delete_$index")
                    ) { Text(stringResource(R.string.recipe_override_delete)) }
                }
            }
            TextButton(
                onClick = { onChange(draft.copy(params = draft.params + ("" to ""))) },
                modifier = Modifier.heightIn(min = 48.dp).testTag("recipe_add_param")
            ) { Text(stringResource(R.string.recipe_add_param)) }
            if (weightInvalid(draft)) {
                Text(
                    stringResource(R.string.recipe_override_weight_invalid),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.error
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                Button(
                    enabled = !busy && draft.id.isNotBlank() && draft.title.isNotBlank() &&
                        draft.presets.isNotEmpty() && !weightInvalid(draft),
                    onClick = onSave
                ) { Text(stringResource(R.string.recipe_save)) }
                TextButton(enabled = !busy, onClick = onCancel) {
                    Text(stringResource(android.R.string.cancel))
                }
            }
        }
    }
}

private fun overridesOf(draft: RecipeDraft): dev.ninfenz.mobile.data.RecipeOverrides =
    dev.ninfenz.mobile.data.RecipeOverrides(
        weights = draft.weights.mapNotNull { (key, value) ->
            val clean = key.trim()
            val number = value.trim().toIntOrNull()
            if (clean.isEmpty() || number == null) null else clean to number
        },
        params = draft.params.mapNotNull { (key, value) ->
            key.trim().takeIf { it.isNotEmpty() }?.let { it to value }
        }
    )

private fun weightInvalid(draft: RecipeDraft): Boolean = draft.weights.any { (key, value) ->
    if (key.isBlank() && value.isBlank()) return@any false
    val number = value.trim().toIntOrNull()
    number == null || number !in 0..100
}

private fun editFields(original: JsonObject, draft: RecipeDraft): JsonObject {
    val fields = original.toMutableMap()
    fields["title"] = JsonPrimitive(draft.title.trim())
    fields["form"] = JsonPrimitive(draft.form)
    fields["output_presets"] = JsonArray(draft.presets.sorted().map { JsonPrimitive(it) })
    if (draft.styleId.isBlank()) fields.remove("style_id") else fields["style_id"] = JsonPrimitive(draft.styleId.trim())
    return dev.ninfenz.mobile.data.RecipeOverridesCodec.apply(JsonObject(fields), overridesOf(draft))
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
