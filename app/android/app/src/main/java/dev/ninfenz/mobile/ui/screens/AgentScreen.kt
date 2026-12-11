package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.BuildConfig
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.data.AgentApprovalKind
import dev.ninfenz.mobile.data.AgentApprovalLedger
import dev.ninfenz.mobile.data.AgentApprovalStore
import dev.ninfenz.mobile.data.AgentContext
import dev.ninfenz.mobile.data.AgentPlanner
import dev.ninfenz.mobile.data.AgentPlannerOutcome
import dev.ninfenz.mobile.data.AgentPlanEditor
import dev.ninfenz.mobile.data.AgentPolicy
import dev.ninfenz.mobile.data.AgentRunOutcome
import dev.ninfenz.mobile.data.AgentRunRequest
import dev.ninfenz.mobile.data.AgentRunner
import dev.ninfenz.mobile.data.AgentSession
import dev.ninfenz.mobile.data.AgentSessionState
import dev.ninfenz.mobile.data.AgentTaskStore
import dev.ninfenz.mobile.data.AgentToolHostImpl
import dev.ninfenz.mobile.data.Asset
import dev.ninfenz.mobile.data.AssetStore
import dev.ninfenz.mobile.data.DraftCatalog
import dev.ninfenz.mobile.data.DraftStore
import dev.ninfenz.mobile.data.DraftSummary
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * Agent 工作台（v2 §1.1 四界面）：
 * ① Agent Bar（目标/模式/草稿）② Plan Card（步骤/风险/判定/跳过）
 * ③ Activity Stream（trace 事件）④ Artifacts（产物 + 整任务撤销）。
 *
 * 审批走页内卡片而不是弹窗：Dialog 里放 TextField 在 Robolectric 会空转，且弹窗会遮住 diff 上下文。
 */
@Composable
internal fun AgentScreen(
    filesDir: File,
    onBack: () -> Unit,
    manualMode: Boolean = false
) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val aiPrefs = remember {
        context.getSharedPreferences(dev.ninfenz.mobile.data.AiStore.PREFS_NAME, android.content.Context.MODE_PRIVATE)
    }
    val aiStore = remember { dev.ninfenz.mobile.data.AiStore(aiPrefs) }
    val aiLedger = remember { dev.ninfenz.mobile.data.AiBudgetLedger(aiPrefs) }
    val agentAi = remember {
        val models = aiStore.models()
        if (manualMode || !BuildConfig.NF_AI_ENABLED || models.none { it.isConfigured }) {
            null
        } else {
            val router = dev.ninfenz.mobile.data.AiRouter(
                pool = models,
                routes = aiStore.routes(models),
                budget = aiStore.budget(),
                ledger = aiLedger,
                chat = { model, messages -> dev.ninfenz.mobile.data.AiClient().chat(model.toConfig(), messages) }
            )
            object : dev.ninfenz.mobile.data.AgentAi {
                override suspend fun complete(
                    task: dev.ninfenz.mobile.data.AiTask,
                    messages: List<dev.ninfenz.mobile.data.AiMessage>
                ) = router.send(task, messages)
            }
        }
    }
    val drafts = remember { DraftStore(filesDir) }
    val catalog = remember { DraftCatalog(filesDir) }
    val assets = remember { AssetStore(filesDir) }
    val memoryLine = remember { dev.ninfenz.mobile.data.AgentMemory(filesDir).summary() }
    val overridesStore = remember { dev.ninfenz.mobile.data.AgentToolOverrides(filesDir) }
    val overrides = remember { overridesStore.load() }
    val approvalStore = remember { AgentApprovalStore(filesDir) }
    val ledger = remember {
        AgentApprovalLedger({ System.currentTimeMillis() }).also { approvalStore.restoreInto(it) }
    }
    val tasks = remember { AgentTaskStore(filesDir) }
    val planStore = remember { dev.ninfenz.mobile.data.AgentPlanStore(filesDir) }
    val host = remember(agentAi) { AgentToolHostImpl(drafts, Core.bridge, File(filesDir, "exports/agent"), agentAi) }
    val bridge = Core.bridge
    val cancelFlag = remember { java.util.concurrent.atomic.AtomicBoolean(false) }
    val runner = remember {
        AgentRunner(
            host = host,
            now = { System.currentTimeMillis() },
            digestPlan = { plan ->
                val response = bridge.call("canonical", buildJsonObject { put("value", plan) })
                response.resultObject()?.get("digest")?.jsonPrimitive?.contentOrNull.orEmpty()
            },
            isCancelled = { cancelFlag.get() },
            restoreSnapshot = { snapshot -> snapshot.forEach { (_, draft) -> drafts.save(draft) } },
            artifactExists = { path -> dev.ninfenz.mobile.data.AgentVerifier.fileExists(path) }
        )
    }

    var goal by rememberSaveable { mutableStateOf("") }
    var mode by rememberSaveable { mutableStateOf("co_pilot") }
    var draftId by rememberSaveable { mutableStateOf("") }
    var assetId by rememberSaveable { mutableStateOf("") }
    var recent by remember { mutableStateOf(emptyList<DraftSummary>()) }
    var assetList by remember { mutableStateOf(emptyList<Asset>()) }
    val seeded = remember { dev.ninfenz.mobile.data.AgentSeed.take() }
    var selection by remember { mutableStateOf(seeded.second.orEmpty()) }
    var session by remember { mutableStateOf(AgentSessionState()) }
    var clarify by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var snapshot by remember { mutableStateOf<Map<String, JsonObject>>(emptyMap()) }
    var diffs by remember { mutableStateOf(emptyList<dev.ninfenz.mobile.data.AgentDraftDiff>()) }
    var history by remember { mutableStateOf(emptyList<dev.ninfenz.mobile.data.AgentTask>()) }
    var replay by remember { mutableStateOf<JsonObject?>(null) }
    var savedPlans by remember { mutableStateOf(emptyList<dev.ninfenz.mobile.data.SavedAgentPlan>()) }
    var metrics by remember { mutableStateOf(dev.ninfenz.mobile.data.AgentMetrics.from(emptyList(), emptyList())) }
    var argEditing by remember { mutableStateOf<String?>(null) }
    var argText by remember { mutableStateOf("") }
    val undoDoneText = stringResource(R.string.agent_undo_done)
    val runFailedText = stringResource(R.string.agent_run_failed)

    LaunchedEffect(Unit) {
        recent = withContext(Dispatchers.IO) { catalog.recent() }
        assetList = withContext(Dispatchers.IO) { assets.list() }
        history = withContext(Dispatchers.IO) { tasks.list() }
        savedPlans = withContext(Dispatchers.IO) { planStore.list() }
        metrics = withContext(Dispatchers.IO) { dev.ninfenz.mobile.data.AgentMetrics.from(history, history.mapNotNull { tasks.trace(it.planId) }) }
        if (draftId.isBlank()) draftId = seeded.first ?: recent.firstOrNull()?.id.orEmpty()
    }

    fun applyMode(plan: JsonObject, next: String): JsonObject {
        val permissions = plan["permissions"] as? JsonObject ?: JsonObject(emptyMap())
        return JsonObject(
            plan + ("mode" to JsonPrimitive(next)) +
                ("permissions" to JsonObject(permissions + ("profile" to JsonPrimitive(next))))
        )
    }

    fun capture(plan: JsonObject): Map<String, JsonObject> {
        val ids = mutableSetOf<String>()
        (plan["context"] as? JsonObject)?.get("draft_id")?.jsonPrimitive?.contentOrNull?.let { ids += it }
        (plan["steps"] as? JsonArray)?.forEach { element ->
            val args = (element as? JsonObject)?.get("args") as? JsonObject ?: return@forEach
            args["draft_id"]?.jsonPrimitive?.contentOrNull?.let { ids += it }
        }
        return ids.mapNotNull { id -> drafts.load(id)?.let { id to it } }.toMap()
    }

    fun planId(plan: JsonObject?): String? =
        plan?.get("id")?.jsonPrimitive?.contentOrNull

    fun statusFor(outcome: AgentRunOutcome): String = when (outcome) {
        is AgentRunOutcome.Completed -> "done"
        is AgentRunOutcome.AwaitingApproval -> "awaiting"
        is AgentRunOutcome.Paused -> "paused"
        is AgentRunOutcome.Denied -> "failed"
        is AgentRunOutcome.Failed -> "failed"
        is AgentRunOutcome.BudgetExceeded -> "paused"
        is AgentRunOutcome.Cancelled -> "idle"
    }

    fun run(resumeFrom: Int, approvals: Map<String, AgentApprovalKind>, stopAfter: Int? = null) {
        val plan = session.plan ?: return
        val id = planId(plan) ?: return
        scope.launch {
            busy = true
            cancelFlag.set(false)
            val snap = if (snapshot.isEmpty()) capture(plan) else snapshot
            val outcome = runCatching {
                runner.run(
                    AgentRunRequest(
                        plan = plan,
                        profile = AgentPolicy.profileOf(plan),
                        scopes = AgentPolicy.scopesOf(plan),
                        approvals = approvals,
                        overrides = overrides,
                        resumeFrom = resumeFrom,
                        stopAfterStep = stopAfter,
                        snapshot = snap
                    )
                )
            }.getOrElse {
                busy = false
                session = AgentSession.note(session, it.message ?: runFailedText)
                return@launch
            }
            snapshot = snap
            session = AgentSession.applied(session, outcome)
            runCatching {
                tasks.start(plan, snap, System.currentTimeMillis())
                tasks.saveTrace(id, outcome.trace)
                tasks.finish(id, statusFor(outcome))
                tasks.prune()
            }
            history = tasks.list()
            metrics = dev.ninfenz.mobile.data.AgentMetrics.from(history, history.mapNotNull { tasks.trace(it.planId) })
            diffs = snap.mapNotNull { (draftId, before) ->
                drafts.load(draftId)?.let { after -> dev.ninfenz.mobile.data.AgentDiffs.summarize(bridge, draftId, before, after) }
            }
            busy = false
        }
    }

    NfScaffold(title = stringResource(R.string.agent_title), onBack = onBack) { padding ->
        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
        ) {
            // ① Agent Bar
            if (memoryLine.isNotBlank()) {
                Text(stringResource(R.string.agent_memory_line, memoryLine), style = NfType.meta)
            }
            OutlinedTextField(
                value = goal,
                onValueChange = { goal = it },
                label = { Text(stringResource(R.string.agent_goal_label)) },
                singleLine = false,
                modifier = Modifier.fillMaxWidth().testTag("agent_goal")
            )
            Text(
                stringResource(R.string.agent_draft_label) + ": " +
                    draftId.ifBlank { stringResource(R.string.agent_draft_none) },
                style = NfType.meta
            )
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                recent.take(3).forEach { draft ->
                    TextButton(
                        onClick = { draftId = draft.id },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("agent_pick_${draft.id}")
                    ) { Text(draft.title.ifBlank { draft.id }, maxLines = 1) }
                }
            }
            Text(
                stringResource(R.string.agent_asset_label) + ": " +
                    (assetList.firstOrNull { it.id == assetId }?.name ?: stringResource(R.string.agent_asset_none)),
                style = NfType.meta
            )
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                assetList.take(3).forEach { asset ->
                    TextButton(
                        onClick = { assetId = asset.id },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("agent_asset_${asset.id}")
                    ) { Text(asset.name.ifBlank { asset.id }, maxLines = 1) }
                }
            }
            Text(stringResource(R.string.agent_mode), style = NfType.meta)
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                listOf("suggest", "co_pilot", "autopilot", "custom").forEach { candidate ->
                    FilterChip(
                        selected = mode == candidate,
                        onClick = {
                            mode = candidate
                            session.plan?.let { current ->
                                val edited = applyMode(current, candidate)
                                session = AgentSession.planned(edited, AgentPolicy.decisions(edited, ledger.active(), overrides))
                            }
                        },
                        label = { Text(candidate) },
                        modifier = Modifier.testTag("agent_mode_$candidate")
                    )
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                TextButton(
                    onClick = {
                        scope.launch {
                            busy = true
                            clarify = null
                            when (val planned = AgentPlanner.plan(goal, AgentContext(draftId = draftId.ifBlank { null }, assetId = assetId.ifBlank { null }, selection = selection.ifBlank { null }))) {
                                is AgentPlannerOutcome.Clarify -> {
                                    clarify = planned.question
                                    session = AgentSessionState()
                                }
                                is AgentPlannerOutcome.Plan -> {
                                    val plan = applyMode(planned.plan, mode)
                                    snapshot = capture(plan)
                                    session = AgentSession.planned(plan, AgentPolicy.decisions(plan, ledger.active(), overrides))
                                }
                            }
                            busy = false
                        }
                    },
                    enabled = !busy,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("agent_plan")
                ) { Text(stringResource(R.string.agent_plan_action)) }
                TextButton(
                    onClick = { run(resumeFrom = session.nextStep, approvals = ledger.active()) },
                    enabled = session.canRun && !busy,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("agent_run")
                ) { Text(stringResource(R.string.agent_run_action)) }
                TextButton(
                    onClick = { run(resumeFrom = session.nextStep, approvals = ledger.active(), stopAfter = 1) },
                    enabled = session.plan != null && !busy && session.pending == null,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("agent_step_once")
                ) { Text(stringResource(R.string.agent_step_once)) }
                TextButton(
                    onClick = { cancelFlag.set(true) },
                    enabled = busy,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("agent_cancel")
                ) { Text(stringResource(R.string.agent_cancel)) }
                TextButton(
                    onClick = {
                        session.plan?.let { planStore.save(it) }
                        savedPlans = planStore.list()
                    },
                    enabled = session.plan != null && !busy,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("agent_save_plan")
                ) { Text(stringResource(R.string.agent_save_plan)) }
                TextButton(
                    onClick = {
                        val id = planId(session.plan) ?: return@TextButton
                        val task = tasks.load(id) ?: return@TextButton
                        task.snapshot.forEach { (_, draft) -> drafts.save(draft) }
                        session = AgentSession.note(session, undoDoneText)
                    },
                    enabled = session.plan != null && !busy,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("agent_undo")
                ) { Text(stringResource(R.string.agent_undo_action)) }
            }

            clarify?.let {
                Text(stringResource(R.string.agent_clarify) + ": " + it, style = NfType.meta)
            }
            session.message?.let {
                Text(stringResource(R.string.agent_status, it), style = NfType.meta)
            }

            // 审批卡（页内，不弹窗）
            val pendingApproval = session.pending
            if (pendingApproval != null) {
                val deniedMessage = stringResource(R.string.agent_denied, pendingApproval.tool)
                OutlinedCard(modifier = Modifier.fillMaxWidth().testTag("agent_approval")) {
                    Column(Modifier.padding(NfSpacing.s), verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                        Text(
                            stringResource(R.string.agent_approval) + ": " + pendingApproval.tool,
                            style = MaterialTheme.typography.titleSmall
                        )
                        val pendingStep = (session.plan?.get("steps") as? JsonArray)
                            ?.getOrNull(pendingApproval.stepIndex) as? JsonObject
                        val pendingArgs = pendingStep?.get("args") as? JsonObject
                        if (pendingArgs != null) {
                            val impact = dev.ninfenz.mobile.data.AgentApprovalImpact.describe(pendingApproval.tool, pendingArgs)
                            val text = when (impact.kind) {
                                dev.ninfenz.mobile.data.AgentApprovalImpact.Kind.DRAFT ->
                                    stringResource(R.string.agent_impact_draft, impact.target ?: "—")
                                dev.ninfenz.mobile.data.AgentApprovalImpact.Kind.ASSET ->
                                    stringResource(R.string.agent_impact_asset, impact.target ?: "—")
                                dev.ninfenz.mobile.data.AgentApprovalImpact.Kind.EXPORT ->
                                    stringResource(R.string.agent_impact_export)
                                dev.ninfenz.mobile.data.AgentApprovalImpact.Kind.BATCH ->
                                    impact.target?.let { stringResource(R.string.agent_impact_batch_draft, it) }
                                        ?: stringResource(R.string.agent_impact_batch)
                                dev.ninfenz.mobile.data.AgentApprovalImpact.Kind.TASK ->
                                    stringResource(R.string.agent_impact_task)
                            }
                            Text(text, style = NfType.meta)
                        }
                        val approvalSpec = dev.ninfenz.mobile.data.AgentToolRegistry.find(pendingApproval.tool)
                        if (approvalSpec != null) {
                            Text(
                                stringResource(
                                    R.string.agent_approval_detail,
                                    approvalSpec.risk,
                                    approvalSpec.effect
                                ),
                                style = NfType.meta
                            )
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                            approvalButton("once", R.string.agent_approve_once, pendingApproval.tool, ledger, approvalStore) {
                                run(pendingApproval.stepIndex, ledger.active())
                            }
                            approvalButton("session", R.string.agent_approve_session, pendingApproval.tool, ledger, approvalStore) {
                                run(pendingApproval.stepIndex, ledger.active())
                            }
                            approvalButton("always", R.string.agent_approve_always, pendingApproval.tool, ledger, approvalStore) {
                                run(pendingApproval.stepIndex, ledger.active())
                            }
                            approvalButton("deny", R.string.agent_approve_deny, pendingApproval.tool, ledger, approvalStore) {
                                session = AgentSession.note(session, deniedMessage)
                            }
                        }
                    }
                }
            }

            // ② Plan Card
            val currentPlan = session.plan
            if (currentPlan == null) {
                Text(stringResource(R.string.agent_no_plan), style = NfType.meta)
            } else {
                Text(stringResource(R.string.agent_steps), style = MaterialTheme.typography.titleSmall)
                val steps = currentPlan["steps"] as? JsonArray ?: JsonArray(emptyList())
                val decisions = session.decisions.associateBy { it.id }
                steps.forEach { element ->
                    val step = element as? JsonObject ?: return@forEach
                    val id = step["id"]?.jsonPrimitive?.contentOrNull.orEmpty()
                    val tool = step["tool"]?.jsonPrimitive?.contentOrNull.orEmpty()
                    val risk = step["risk"]?.jsonPrimitive?.contentOrNull.orEmpty()
                    val decision = decisions[id]?.decision?.name?.lowercase() ?: "allow"
                    fun applyEdited(edited: JsonObject?) {
                        if (edited != null) {
                            session = AgentSession.planned(edited, AgentPolicy.decisions(edited, ledger.active(), overrides))
                        }
                    }
                    val locked = step["locked"]?.jsonPrimitive?.contentOrNull == "true"
                    Column(verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                            Text(
                                stringResource(R.string.agent_step_line, id, tool, risk, decision),
                                style = NfType.meta,
                                modifier = Modifier.weight(1f)
                            )
                            TextButton(
                                onClick = { applyEdited(AgentPlanEditor.setStatus(currentPlan, id, "skipped")) },
                                enabled = !locked,
                                modifier = Modifier.heightIn(min = 48.dp).testTag("agent_skip_$id")
                            ) { Text(stringResource(R.string.agent_skip)) }
                        }
                        Row(
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
                        ) {
                            TextButton(
                                onClick = { applyEdited(AgentPlanEditor.move(currentPlan, id, (steps.indexOf(element)) - 1)) },
                                enabled = !locked && steps.indexOf(element) > 0,
                                modifier = Modifier.heightIn(min = 48.dp).testTag("agent_move_up_$id")
                            ) { Text("↑") }
                            TextButton(
                                onClick = { applyEdited(AgentPlanEditor.move(currentPlan, id, steps.indexOf(element) + 1)) },
                                enabled = !locked && steps.indexOf(element) < steps.size - 1,
                                modifier = Modifier.heightIn(min = 48.dp).testTag("agent_move_down_$id")
                            ) { Text("↓") }
                            TextButton(
                                onClick = {
                                    val ids = dev.ninfenz.mobile.data.AgentToolRegistry.TOOLS.map { it.id }
                                    val next = ids[(ids.indexOf(tool) + 1).mod(ids.size)]
                                    applyEdited(AgentPlanEditor.replaceTool(currentPlan, id, next))
                                },
                                enabled = !locked,
                                modifier = Modifier.heightIn(min = 48.dp).testTag("agent_cycle_tool_$id")
                            ) { Text(stringResource(R.string.agent_cycle_tool)) }
                            TextButton(
                                onClick = { applyEdited(AgentPlanEditor.setLocked(currentPlan, id, !locked)) },
                                modifier = Modifier.heightIn(min = 48.dp).testTag("agent_lock_$id")
                            ) { Text(stringResource(if (locked) R.string.agent_unlock else R.string.agent_lock)) }
                            TextButton(
                                onClick = {
                                    argEditing = if (argEditing == id) null else id
                                    argText = (step["args"] ?: JsonObject(emptyMap())).toString()
                                },
                                enabled = !locked,
                                modifier = Modifier.heightIn(min = 48.dp).testTag("agent_args_$id")
                            ) { Text(stringResource(R.string.agent_args)) }
                            TextButton(
                                onClick = { applyEdited(AgentPlanEditor.removeStep(currentPlan, id)) },
                                enabled = !locked && steps.size > 1,
                                modifier = Modifier.heightIn(min = 48.dp).testTag("agent_delete_$id")
                            ) { Text(stringResource(R.string.agent_delete)) }
                        }
                    }
                    if (argEditing == id) {
                        OutlinedTextField(
                            value = argText,
                            onValueChange = { argText = it },
                            label = { Text(stringResource(R.string.agent_args)) },
                            modifier = Modifier.fillMaxWidth().testTag("agent_args_field_$id")
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                            TextButton(
                                onClick = {
                                    val parsed = runCatching { Json.parseToJsonElement(argText).jsonObject }.getOrNull()
                                    if (parsed != null) {
                                        applyEdited(AgentPlanEditor.setArgs(currentPlan, id, parsed))
                                        argEditing = null
                                    }
                                },
                                modifier = Modifier.heightIn(min = 48.dp).testTag("agent_args_save_$id")
                            ) { Text(stringResource(R.string.agent_save)) }
                            TextButton(
                                onClick = { argEditing = null },
                                modifier = Modifier.heightIn(min = 48.dp)
                            ) { Text(stringResource(android.R.string.cancel)) }
                        }
                    }
                }
            }

            // ③ Activity Stream
            Text(stringResource(R.string.agent_activity), style = MaterialTheme.typography.titleSmall)
            val events = (session.trace?.get("events") as? JsonArray)?.toList().orEmpty()
            if (events.isEmpty()) {
                Text(stringResource(R.string.agent_empty_activity), style = NfType.meta)
            } else {
                events.takeLast(20).forEach { element ->
                    val event = element as? JsonObject ?: return@forEach
                    val type = event["type"]?.jsonPrimitive?.contentOrNull.orEmpty()
                    val step = event["step_id"]?.jsonPrimitive?.contentOrNull.orEmpty()
                    val status = event["status"]?.jsonPrimitive?.contentOrNull.orEmpty()
                    Text(listOf(type, step, status).filter { it.isNotBlank() }.joinToString(" · "), style = NfType.meta)
                }
            }

            // ④ Artifacts
            Text(stringResource(R.string.agent_artifacts), style = MaterialTheme.typography.titleSmall)
            if (session.artifacts.isEmpty() && diffs.isEmpty()) {
                Text(stringResource(R.string.agent_empty_artifacts), style = NfType.meta)
            } else {
                session.artifacts.forEach { Text(it, style = NfType.meta) }
                diffs.forEach { diff ->
                    Text(
                        stringResource(R.string.agent_diff_line, diff.draftId, diff.added, diff.removed, diff.changed),
                        style = NfType.meta
                    )
                }
            }

            Text(
                stringResource(R.string.agent_metrics, metrics.tasks, metrics.successRate, metrics.approvals),
                style = NfType.meta
            )
            Text(stringResource(R.string.agent_plans), style = MaterialTheme.typography.titleSmall)
            if (savedPlans.isEmpty()) {
                Text(stringResource(R.string.agent_empty_activity), style = NfType.meta)
            } else {
                savedPlans.take(3).forEach { saved ->
                    TextButton(
                        onClick = {
                            planStore.load(saved.id)?.let { loaded ->
                                session = AgentSession.planned(loaded, AgentPolicy.decisions(loaded, ledger.active(), overrides))
                            }
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("agent_load_plan_${saved.id}")
                    ) { Text(saved.goal.ifBlank { saved.id }, maxLines = 1) }
                }
            }
            Text(stringResource(R.string.agent_history), style = MaterialTheme.typography.titleSmall)
            if (history.isEmpty()) {
                Text(stringResource(R.string.agent_empty_activity), style = NfType.meta)
            } else {
                history.take(5).forEach { task ->
                    Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                        Text(task.planId + " · " + task.status, style = NfType.meta, modifier = Modifier.weight(1f))
                        TextButton(
                            onClick = {
                                replay = tasks.trace(task.planId)
                                session = session.copy(trace = replay)
                            },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("agent_replay_${task.planId}")
                        ) { Text(stringResource(R.string.agent_replay)) }
                    }
                }
            }
        }
    }
}

@Composable
private fun approvalButton(
    kind: String,
    labelRes: Int,
    tool: String,
    ledger: AgentApprovalLedger,
    store: AgentApprovalStore,
    onDecided: () -> Unit
) {
    TextButton(
        onClick = {
            val parsed = dev.ninfenz.mobile.data.AgentApprovalActions.parse(kind) ?: return@TextButton
            ledger.grant(tool, parsed)
            store.persistFrom(ledger)
            onDecided()
        },
        modifier = Modifier.heightIn(min = 48.dp).testTag("agent_approve_$kind")
    ) { Text(stringResource(labelRes)) }
}
