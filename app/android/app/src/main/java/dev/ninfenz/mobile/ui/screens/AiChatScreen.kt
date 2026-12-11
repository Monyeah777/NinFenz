package dev.ninfenz.mobile.ui.screens

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.PasswordVisualTransformation
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.AiBudget
import dev.ninfenz.mobile.data.AiBudgetLedger
import dev.ninfenz.mobile.data.AiChatOutcome
import dev.ninfenz.mobile.data.AiClient
import dev.ninfenz.mobile.data.AiConfig
import dev.ninfenz.mobile.data.AiMessage
import dev.ninfenz.mobile.data.AiModel
import dev.ninfenz.mobile.data.AiRouter
import dev.ninfenz.mobile.data.AiStore
import dev.ninfenz.mobile.data.AiTask
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import kotlinx.coroutines.launch

/**
 * AI 对话与 B8 模型路由（**只在 online 变体出现**）。
 *
 * B8 口径：模型池（自带端点，支持多模型）→ 按任务选主模型 → 失败按池顺序回退 →
 * 按「字符/4」估算记当日 token 账 → 超日预算暂停（**不发请求**）、超单次上限拒绝。
 * 密钥只存本机 `nf_ai` prefs；`router` 可注入以便测试（生产默认用真实 `AiClient`）。
 */
@Composable
fun AiChatScreen(onClose: () -> Unit, router: AiRouter? = null) {
    val context = LocalContext.current
    val prefs = remember {
        context.getSharedPreferences(AiStore.PREFS_NAME, Context.MODE_PRIVATE)
    }
    val store = remember { AiStore(prefs) }
    val ledger = remember { AiBudgetLedger(prefs) }

    var models by remember { mutableStateOf(store.models()) }
    var routes by remember { mutableStateOf(store.routes(models)) }
    var budget by remember { mutableStateOf(store.budget()) }
    var used by remember { mutableStateOf(ledger.used()) }
    var showSettings by remember { mutableStateOf(false) }
    var messages by remember { mutableStateOf(listOf<AiMessage>()) }
    var draft by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()

    val activeRouter = router ?: remember(models, routes, budget) {
        AiRouter(
            pool = models,
            routes = routes,
            budget = budget,
            ledger = ledger,
            chat = { model, msgs -> AiClient().chat(model.toConfig(), msgs) }
        )
    }
    val paused = budget.dailyTokens <= 0 || used >= budget.dailyTokens

    fun persistModels(next: List<AiModel>) {
        models = next
        store.saveModels(next)
        routes = store.routes(next)
        store.saveRoutes(routes)
    }

    Surface(color = MaterialTheme.colorScheme.background, modifier = Modifier.fillMaxSize()) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .statusBarsPadding()
                .navigationBarsPadding()
                .imePadding()
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = NfSpacing.page, vertical = NfSpacing.s),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    stringResource(if (showSettings) R.string.ai_settings_toggle else R.string.ai_title),
                    style = NfType.screenTitle,
                    modifier = Modifier.weight(1f)
                )
                TextButton(onClick = onClose) { Text(stringResource(R.string.ai_close)) }
            }

            when {
                models.isEmpty() -> Column(modifier = Modifier.weight(1f).fillMaxWidth()) {
                    AiSetupForm(
                        busy = busy,
                        onAdd = { cfg ->
                            val model = AiModel(
                                id = AiStore.nextId(models),
                                label = "",
                                endpoint = cfg.endpoint,
                                model = cfg.model,
                                apiKey = cfg.apiKey,
                                temperature = cfg.temperature
                            )
                            persistModels(listOf(model))
                            error = null
                        },
                        onTest = { cfg ->
                            busy = true
                            error = null
                            scope.launch {
                                val result = AiClient().chat(cfg, listOf(AiMessage("user", "ping")))
                                busy = false
                                result
                                    .onSuccess { reply ->
                                        error = context.getString(R.string.ai_test_ok, reply.take(120))
                                    }
                                    .onFailure { error = it.message }
                            }
                        }
                    )
                }

                showSettings -> AiSettingsPanel(
                    modifier = Modifier.weight(1f),
                    models = models,
                    routes = routes,
                    budget = budget,
                    used = used,
                    busy = busy,
                    hint = error,
                    onModels = { next -> persistModels(next) },
                    onRoutes = { next ->
                        routes = next
                        store.saveRoutes(next)
                    },
                    onBudget = { next ->
                        budget = next
                        store.saveBudget(next)
                        used = ledger.used()
                        error = null
                    },
                    onProbe = { model ->
                        busy = true
                        error = null
                        scope.launch {
                            val result = AiClient().chat(model.toConfig(), listOf(AiMessage("user", "ping")))
                            busy = false
                            result
                                .onSuccess { reply ->
                                    error = context.getString(R.string.ai_test_ok, reply.take(120))
                                }
                                .onFailure { error = it.message }
                        }
                    },
                    onReset = {
                        store.resetConfig()
                        models = emptyList()
                        routes = emptyMap()
                        budget = store.budget()
                        showSettings = false
                        error = null
                    }
                )

                else -> {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = NfSpacing.page),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            stringResource(R.string.ai_budget_line, used, budget.dailyTokens),
                            style = NfType.meta,
                            modifier = Modifier.weight(1f).testTag("ai_budget_line")
                        )
                        TextButton(
                            onClick = { showSettings = true; error = null },
                            modifier = Modifier.testTag("ai_settings_toggle")
                        ) { Text(stringResource(R.string.ai_settings_toggle)) }
                    }
                    if (paused) {
                        Column(modifier = Modifier.padding(horizontal = NfSpacing.page)) {
                            Text(
                                stringResource(R.string.ai_budget_paused, used, budget.dailyTokens),
                                style = NfType.meta,
                                color = MaterialTheme.colorScheme.error,
                                modifier = Modifier.testTag("ai_paused")
                            )
                            Text(
                                stringResource(R.string.ai_budget_paused_hint),
                                style = NfType.meta,
                                color = MaterialTheme.colorScheme.error
                            )
                        }
                    }

                    LazyColumn(
                        state = rememberLazyListState(),
                        modifier = Modifier.weight(1f).fillMaxWidth().padding(horizontal = NfSpacing.page),
                        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
                    ) {
                        items(messages) { message ->
                            val mine = message.role == "user"
                            Box(
                                modifier = Modifier.fillMaxWidth(),
                                contentAlignment = if (mine) Alignment.CenterEnd else Alignment.CenterStart
                            ) {
                                Text(
                                    message.content,
                                    style = NfType.body,
                                    modifier = Modifier
                                        .background(
                                            if (mine) MaterialTheme.colorScheme.primaryContainer
                                            else MaterialTheme.colorScheme.surfaceVariant
                                        )
                                        .padding(NfSpacing.s)
                                )
                            }
                        }
                    }

                    notice?.let {
                        Text(
                            it,
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.primary,
                            modifier = Modifier
                                .padding(horizontal = NfSpacing.page)
                                .testTag("ai_fallback_notice")
                        )
                    }
                    error?.let {
                        Text(
                            it,
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.error,
                            modifier = Modifier.padding(horizontal = NfSpacing.page).testTag("ai_error")
                        )
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth().padding(NfSpacing.page),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
                    ) {
                        OutlinedTextField(
                            value = draft,
                            onValueChange = { draft = it },
                            label = { Text(stringResource(R.string.ai_input_label)) },
                            modifier = Modifier.weight(1f).testTag("ai_input"),
                            maxLines = 4
                        )
                        if (busy) {
                            CircularProgressIndicator(modifier = Modifier.padding(NfSpacing.s))
                        } else {
                            OutlinedButton(
                                enabled = draft.isNotBlank() && !paused && models.isNotEmpty(),
                                onClick = {
                                    val text = draft.trim()
                                    if (text.isEmpty()) return@OutlinedButton
                                    draft = ""
                                    error = null
                                    notice = null
                                    busy = true
                                    val next = messages + AiMessage("user", text)
                                    messages = next
                                    scope.launch {
                                        val outcome = activeRouter.send(AiTask.CHAT, next)
                                        used = ledger.used()
                                        when (outcome) {
                                            is AiChatOutcome.Done -> {
                                                messages = messages + AiMessage("assistant", outcome.reply)
                                                if (outcome.attempts.isNotEmpty()) {
                                                    notice = context.getString(
                                                        R.string.ai_fallback_notice,
                                                        outcome.attempts.first().label,
                                                        outcome.model.displayName
                                                    )
                                                }
                                            }

                                            is AiChatOutcome.Paused -> error = context.getString(
                                                R.string.ai_budget_paused,
                                                outcome.usedTokens,
                                                outcome.dailyTokens
                                            )

                                            is AiChatOutcome.TooLarge -> error = context.getString(
                                                R.string.ai_budget_too_large,
                                                outcome.estimatedTokens,
                                                outcome.perCallTokens
                                            )

                                            is AiChatOutcome.NoModel -> error =
                                                context.getString(R.string.ai_no_model_configured)

                                            is AiChatOutcome.Failed -> error = context.getString(
                                                R.string.ai_failed_all,
                                                outcome.attempts.joinToString("; ") { attempt ->
                                                    attempt.label + ": " + attempt.error
                                                }
                                            )
                                        }
                                        busy = false
                                    }
                                },
                                modifier = Modifier.testTag("ai_send")
                            ) { Text(stringResource(R.string.ai_send)) }
                        }
                    }
                }
            }
        }
    }
}

/** 首次使用 / 模型池清空后的添加表单：端点、模型名、密钥；可选「测试连接」。 */
@Composable
private fun AiSetupForm(
    busy: Boolean,
    onAdd: (AiConfig) -> Unit,
    onTest: (AiConfig) -> Unit
) {
    var endpoint by remember { mutableStateOf("") }
    var model by remember { mutableStateOf("") }
    var apiKey by remember { mutableStateOf("") }
    var localError by remember { mutableStateOf<String?>(null) }
    val invalid = stringResource(R.string.ai_model_invalid)
    val current = AiConfig(endpoint = endpoint.trim(), model = model.trim(), apiKey = apiKey.trim())

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = NfSpacing.page)
            .verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.ai_config_hint), style = NfType.meta)
        OutlinedTextField(
            value = endpoint,
            onValueChange = { endpoint = it },
            label = { Text(stringResource(R.string.ai_endpoint)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("ai_setup_endpoint")
        )
        OutlinedTextField(
            value = model,
            onValueChange = { model = it },
            label = { Text(stringResource(R.string.ai_model)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("ai_setup_model")
        )
        OutlinedTextField(
            value = apiKey,
            onValueChange = { apiKey = it },
            label = { Text(stringResource(R.string.ai_api_key)) },
            singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth().testTag("ai_setup_key")
        )
        Text(stringResource(R.string.ai_key_note), style = NfType.meta)
        localError?.let {
            Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.error)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s), modifier = Modifier.fillMaxWidth()) {
            OutlinedButton(
                enabled = current.isConfigured && !busy,
                onClick = { onTest(current) },
                modifier = Modifier.weight(1f).testTag("ai_setup_test")
            ) { Text(stringResource(R.string.ai_test)) }
            OutlinedButton(
                enabled = !busy,
                onClick = {
                    if (!current.isConfigured) {
                        localError = invalid
                    } else {
                        localError = null
                        onAdd(current)
                    }
                },
                modifier = Modifier.weight(1f).testTag("ai_setup_add")
            ) { Text(stringResource(R.string.ai_save)) }
        }
    }
}

/** 模型池 / 任务路由 / 预算设置页（页面内视图，不用 Dialog —— Dialog 里的输入框在 Robolectric 下会空转）。 */
@Composable
private fun AiSettingsPanel(
    modifier: Modifier = Modifier,
    models: List<AiModel>,
    routes: Map<AiTask, String?>,
    budget: AiBudget,
    used: Int,
    busy: Boolean,
    hint: String?,
    onModels: (List<AiModel>) -> Unit,
    onRoutes: (Map<AiTask, String?>) -> Unit,
    onBudget: (AiBudget) -> Unit,
    onProbe: (AiModel) -> Unit,
    onReset: () -> Unit
) {
    var daily by remember(budget) { mutableStateOf(budget.dailyTokens.toString()) }
    var perCall by remember(budget) { mutableStateOf(budget.perCallTokens.toString()) }
    var saved by remember { mutableStateOf(false) }
    var profileId by remember { mutableStateOf<String?>(null) }

    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = NfSpacing.page)
            .verticalScroll(rememberScrollState())
            .testTag("ai_settings_panel"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.ai_models_title), style = NfType.sectionTitle)
        Text(
            stringResource(R.string.ai_models_hint, AiStore.MAX_MODELS),
            style = NfType.meta
        )
        models.forEach { model ->
            Row(
                modifier = Modifier.fillMaxWidth().testTag("ai_model_row_" + model.id),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(model.displayName, style = NfType.itemTitle)
                    Text(
                        model.endpoint + " · " + model.model,
                        style = NfType.meta
                    )
                }
                TextButton(
                    onClick = {
                        if (!busy) {
                            onProbe(model)
                        }
                    },
                    enabled = !busy
                ) { Text(stringResource(R.string.ai_test)) }
                TextButton(
                    onClick = {
                        if (!busy) onModels(models.filterNot { it.id == model.id })
                    },
                    enabled = !busy
                ) { Text(stringResource(R.string.ai_model_delete)) }
                TextButton(
                    onClick = { profileId = if (profileId == model.id) null else model.id },
                    modifier = Modifier.testTag("ai_model_profile_" + model.id)
                ) { Text(stringResource(R.string.ai_profile)) }
            }
            if (profileId == model.id) {
                var q by remember(model.id, model.quality) { mutableStateOf(model.quality?.toString().orEmpty()) }
                var c by remember(model.id, model.costPer1k) { mutableStateOf(model.costPer1k?.toString().orEmpty()) }
                var l by remember(model.id, model.latencyMs) { mutableStateOf(model.latencyMs?.toString().orEmpty()) }
                Column(
                    modifier = Modifier.fillMaxWidth().testTag("ai_profile_editor_" + model.id),
                    verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
                ) {
                    Text(stringResource(R.string.ai_profile_hint), style = NfType.meta)
                    Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                        OutlinedTextField(
                            value = q, onValueChange = { q = it },
                            label = { Text(stringResource(R.string.ai_quality)) },
                            singleLine = true,
                            modifier = Modifier.weight(1f).testTag("ai_quality_" + model.id)
                        )
                        OutlinedTextField(
                            value = c, onValueChange = { c = it },
                            label = { Text(stringResource(R.string.ai_cost)) },
                            singleLine = true,
                            modifier = Modifier.weight(1f).testTag("ai_cost_" + model.id)
                        )
                        OutlinedTextField(
                            value = l, onValueChange = { l = it },
                            label = { Text(stringResource(R.string.ai_latency)) },
                            singleLine = true,
                            modifier = Modifier.weight(1f).testTag("ai_latency_" + model.id)
                        )
                    }
                    TextButton(
                        onClick = {
                            onModels(
                                models.map {
                                    if (it.id == model.id) {
                                        it.copy(
                                            quality = q.trim().toDoubleOrNull(),
                                            costPer1k = c.trim().toDoubleOrNull(),
                                            latencyMs = l.trim().toIntOrNull()
                                        )
                                    } else it
                                }
                            )
                            profileId = null
                        },
                        enabled = !busy,
                        modifier = Modifier.testTag("ai_profile_save_" + model.id)
                    ) { Text(stringResource(R.string.ai_profile_save)) }
                }
            }
        }

        if (models.size < AiStore.MAX_MODELS) {
            AiAddModelRow(busy = busy, onAdd = { cfg ->
                onModels(
                    models + AiModel(
                        id = AiStore.nextId(models),
                        label = "",
                        endpoint = cfg.endpoint,
                        model = cfg.model,
                        apiKey = cfg.apiKey,
                        temperature = cfg.temperature
                    )
                )
            })
        }

        Text(stringResource(R.string.ai_routes_title), style = NfType.sectionTitle)
        Text(stringResource(R.string.ai_routes_hint), style = NfType.meta)
        AiTask.values().forEach { task ->
            val configured = models.filter { it.isConfigured }
            val selected = configured.firstOrNull { it.id == routes[task] } ?: configured.firstOrNull()
            AiRouteRow(
                task = task,
                models = configured,
                selected = selected,
                onSelect = { picked ->
                    onRoutes(routes + (task to picked.id))
                }
            )
        }

        Text(stringResource(R.string.ai_budget_title), style = NfType.sectionTitle)
        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
            OutlinedTextField(
                value = daily,
                onValueChange = { daily = it.filter { ch -> ch.isDigit() }.take(8) },
                label = { Text(stringResource(R.string.ai_budget_daily)) },
                singleLine = true,
                modifier = Modifier.weight(1f).testTag("ai_budget_daily")
            )
            OutlinedTextField(
                value = perCall,
                onValueChange = { perCall = it.filter { ch -> ch.isDigit() }.take(8) },
                label = { Text(stringResource(R.string.ai_budget_per_call)) },
                singleLine = true,
                modifier = Modifier.weight(1f).testTag("ai_budget_per_call")
            )
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                stringResource(R.string.ai_budget_line, used, budget.dailyTokens),
                style = NfType.meta,
                modifier = Modifier.weight(1f).testTag("ai_budget_used")
            )
            OutlinedButton(
                onClick = {
                    onBudget(
                        AiBudget(
                            dailyTokens = daily.toIntOrNull() ?: 0,
                            perCallTokens = perCall.toIntOrNull() ?: 0
                        )
                    )
                    saved = true
                },
                modifier = Modifier.testTag("ai_budget_save")
            ) { Text(stringResource(R.string.ai_budget_save)) }
        }
        if (saved) {
            Text(
                stringResource(R.string.ai_budget_saved),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.primary
            )
        }
        Text(stringResource(R.string.ai_budget_note), style = NfType.meta)
        hint?.let {
            Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.error)
        }
        TextButton(onClick = onReset) { Text(stringResource(R.string.ai_reset_config)) }
    }
}

/** 设置页里的「添加模型」：三个输入 + 添加按钮（提交按钮可测）。 */
@Composable
private fun AiAddModelRow(busy: Boolean, onAdd: (AiConfig) -> Unit) {
    var endpoint by remember { mutableStateOf("") }
    var model by remember { mutableStateOf("") }
    var apiKey by remember { mutableStateOf("") }
    var localError by remember { mutableStateOf<String?>(null) }
    val invalid = stringResource(R.string.ai_model_invalid)
    val current = AiConfig(endpoint = endpoint.trim(), model = model.trim(), apiKey = apiKey.trim())

    Column(verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
        OutlinedTextField(
            value = endpoint,
            onValueChange = { endpoint = it },
            label = { Text(stringResource(R.string.ai_endpoint)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("ai_add_endpoint")
        )
        OutlinedTextField(
            value = model,
            onValueChange = { model = it },
            label = { Text(stringResource(R.string.ai_model)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth().testTag("ai_add_model")
        )
        OutlinedTextField(
            value = apiKey,
            onValueChange = { apiKey = it },
            label = { Text(stringResource(R.string.ai_api_key)) },
            singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth().testTag("ai_add_key")
        )
        localError?.let { Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.error) }
        OutlinedButton(
            enabled = !busy,
            onClick = {
                if (!current.isConfigured) {
                    localError = invalid
                } else {
                    localError = null
                    onAdd(current)
                    endpoint = ""
                    model = ""
                    apiKey = ""
                }
            },
            modifier = Modifier.testTag("ai_model_add")
        ) { Text(stringResource(R.string.ai_model_add)) }
    }
}

/** 单个任务的主模型选择：按钮 + 下拉菜单。 */
@Composable
private fun AiRouteRow(
    task: AiTask,
    models: List<AiModel>,
    selected: AiModel?,
    onSelect: (AiModel) -> Unit
) {
    var expanded by remember { mutableStateOf(false) }
    Row(
        modifier = Modifier.fillMaxWidth().testTag("ai_route_row_" + task.key),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Text(stringResource(task.labelRes), style = NfType.body, modifier = Modifier.weight(1f))
        Box {
            TextButton(
                onClick = { expanded = true },
                enabled = models.isNotEmpty(),
                modifier = Modifier.testTag("ai_route_button_" + task.key)
            ) {
                Text(selected?.displayName ?: stringResource(R.string.ai_model_none))
            }
            DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                models.forEach { model ->
                    DropdownMenuItem(
                        text = { Text(model.displayName) },
                        modifier = Modifier.testTag("ai_route_option_" + task.key + "_" + model.id),
                        onClick = {
                            expanded = false
                            onSelect(model)
                        }
                    )
                }
            }
        }
    }
}
