package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.share.ShareExporter
import dev.ninfenz.mobile.data.PlanReport
import dev.ninfenz.mobile.data.PlanReportLine
import dev.ninfenz.mobile.data.TraceReportLine
import dev.ninfenz.mobile.data.TracePanelModel
import dev.ninfenz.mobile.data.TracePanelIo
import dev.ninfenz.mobile.data.TraceField
import dev.ninfenz.mobile.data.ImportOutcome
import dev.ninfenz.mobile.data.TraceReport
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.foundation.layout.Row
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.data.ExecuteOutcome
import dev.ninfenz.mobile.data.ExecuteResult
import dev.ninfenz.mobile.data.PanelResponse
import dev.ninfenz.mobile.data.PlanCheckUi
import dev.ninfenz.mobile.data.CheckOutcome
import dev.ninfenz.mobile.data.TraceCheckUi
import dev.ninfenz.mobile.data.TraceFileLoader
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.safeCall
import dev.ninfenz.mobile.ui.theme.NfSpacing
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put

/**
 * D1 轨迹校验卡片（无状态）：粘贴 plan / trace → 校验 → 展示 verdict、计数、issues。
 *
 * 文案明确说明只校验轨迹与计划是否自洽，不校验工具是否真的执行过——没有执行器时不假装有。
 */
@Composable
internal fun AgentTraceCheckCard(
    planText: String,
    traceText: String,
    checking: Boolean,
    result: TraceCheckUi?,
    error: String?,
    onPlanChange: (String) -> Unit,
    onTraceChange: (String) -> Unit,
    onCheck: () -> Unit,
    onImportPlan: () -> Unit = {},
    onImportTrace: () -> Unit = {},
    onCopy: () -> Unit = {},
    onShare: () -> Unit = {},
    notice: String? = null,
    onExport: () -> Unit = {},
    planResult: PlanCheckUi? = null,
    onPlanCheck: () -> Unit = {},
    onPlanCopy: () -> Unit = {},
    onPlanShare: () -> Unit = {},
    onPlanExecute: () -> Unit = {}
) {
    CardBox(title = stringResource(R.string.trace_title)) {
        Text(
            stringResource(R.string.trace_hint),
            style = NfType.meta,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        OutlinedTextField(
            value = planText,
            onValueChange = onPlanChange,
            label = { Text(stringResource(R.string.trace_plan_label)) },
            minLines = 6,
            modifier = Modifier.fillMaxWidth().testTag("trace_plan_input"),
            trailingIcon = {
                ImportButton(
                    label = stringResource(R.string.trace_import_plan),
                    tag = "trace_import_plan",
                    enabled = !checking,
                    onClick = onImportPlan
                )
            }
        )
        OutlinedTextField(
            value = traceText,
            onValueChange = onTraceChange,
            label = { Text(stringResource(R.string.trace_trace_label)) },
            minLines = 6,
            modifier = Modifier.fillMaxWidth().testTag("trace_input"),
            trailingIcon = {
                ImportButton(
                    label = stringResource(R.string.trace_import_trace),
                    tag = "trace_import_trace",
                    enabled = !checking,
                    onClick = onImportTrace
                )
            }
        )
        Button(
            onClick = onCheck,
            enabled = !checking && planText.isNotBlank() && traceText.isNotBlank(),
            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("trace_check")
        ) {
            Text(
                stringResource(if (checking) R.string.trace_checking else R.string.trace_check)
            )
        }
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        planResult?.let { PlanCheckResultBlock(it, onPlanCopy, onPlanShare) }
        result?.let {
            TraceCheckResultBlock(it, onCopy = onCopy, onShare = onShare)
        }
        // 导出行放在卡片最末尾：放在 verdict/issues 上方会把结果区挤出 640dp 屏幕（已连续踩过两次）。
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
        ) {
            TextButton(
                onClick = onPlanCheck,
                enabled = !checking && planText.isNotBlank(),
                modifier = Modifier.heightIn(min = 48.dp).testTag("plan_check")
            ) { Text(stringResource(R.string.plan_check)) }
            TextButton(
                onClick = onExport,
                enabled = !checking && traceText.isNotBlank(),
                modifier = Modifier.heightIn(min = 48.dp).testTag("trace_export")
            ) { Text(stringResource(R.string.trace_export)) }
        }
        // 执行器入口单独一行放在卡片末尾：与上面两个按钮挤一行会在 360dp 下溢出。
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
        ) {
            TextButton(
                onClick = onPlanExecute,
                enabled = !checking && planText.isNotBlank(),
                modifier = Modifier.heightIn(min = 48.dp).testTag("plan_execute")
            ) { Text(stringResource(R.string.plan_execute)) }
        }
        Text(
            stringResource(R.string.plan_execute_scope),
            style = NfType.meta,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}

/**
 * 字段尾部的「导入」按钮：放在 trailingIcon 里是为了**不增加卡片高度**
 * （结果区在 640dp 高度下已经贴底，再加一整行按钮会把 verdict/issues 挤出屏幕）。
 */
@Composable
private fun ImportButton(label: String, tag: String, enabled: Boolean, onClick: () -> Unit) {
    TextButton(
        onClick = onClick,
        enabled = enabled,
        modifier = Modifier
            .testTag(tag)
            .semantics { contentDescription = label }
    ) {
        Text(stringResource(R.string.trace_import_short))
    }
}

@Composable
private fun TraceCheckResultBlock(
    result: TraceCheckUi,
    onCopy: () -> Unit = {},
    onShare: () -> Unit = {}
) {
    Text(
        stringResource(if (result.passed) R.string.trace_verdict_pass else R.string.trace_verdict_fail),
        style = NfType.itemTitle,
        color = if (result.passed) {
            MaterialTheme.colorScheme.primary
        } else {
            MaterialTheme.colorScheme.error
        },
        modifier = Modifier.testTag("trace_verdict")
    )
    Text(
        stringResource(
            R.string.trace_summary,
            result.steps,
            result.ok,
            result.failed,
            result.skipped,
            result.missing,
            result.unexpected,
            result.outOfOrder
        ),
        style = NfType.meta,
        color = MaterialTheme.colorScheme.onSurfaceVariant
    )
    if (result.toolMismatch > 0) {
        Text(
            stringResource(R.string.trace_tool_mismatch, result.toolMismatch),
            style = NfType.meta,
            color = MaterialTheme.colorScheme.error,
            modifier = Modifier.testTag("trace_tool_mismatch")
        )
    }
    if (result.issues.isNotEmpty()) {
        Text(stringResource(R.string.trace_issues_title), style = NfType.label)
        result.issues.take(10).forEachIndexed { index, issue ->
            val head = if (issue.stepId.isNullOrBlank()) issue.code else issue.code + " · " + issue.stepId
            Text(
                head + " · " + issue.message,
                style = NfType.meta,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.testTag("trace_issue_" + index)
            )
        }
    }    // 复制/分享放在结果块末尾：放在 verdict 同一行会把这行撑到 48dp，640dp 下会把 issues 挤出屏幕。
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
    ) {
        TextButton(
            onClick = onCopy,
            modifier = Modifier.heightIn(min = 48.dp).testTag("trace_copy")
        ) { Text(stringResource(R.string.trace_copy)) }
        TextButton(
            onClick = onShare,
            modifier = Modifier.heightIn(min = 48.dp).testTag("trace_share")
        ) { Text(stringResource(R.string.trace_share)) }
    }
}

/** 计划预校验结果：只报计划自身的结构与风险问题，不涉及是否执行过。 */
@Composable
private fun PlanCheckResultBlock(
    result: PlanCheckUi,
    onCopy: () -> Unit = {},
    onShare: () -> Unit = {}
) {
    Text(
        stringResource(if (result.passed) R.string.trace_verdict_pass else R.string.trace_verdict_fail),
        style = NfType.itemTitle,
        color = if (result.passed) {
            MaterialTheme.colorScheme.primary
        } else {
            MaterialTheme.colorScheme.error
        },
        modifier = Modifier.testTag("plan_verdict")
    )
    Text(
        stringResource(R.string.plan_summary, result.steps, result.risky, result.irreversible, result.scopes),
        style = NfType.meta,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = Modifier.testTag("plan_summary")
    )
    result.issues.take(5).forEachIndexed { index, issue ->
        val head = if (issue.stepId.isNullOrBlank()) issue.code else issue.code + " · " + issue.stepId
        Text(
            head + " · " + issue.message,
            style = NfType.meta,
            color = MaterialTheme.colorScheme.error,
            modifier = Modifier.testTag("plan_issue_" + index)
        )
    }
    // 复制/分享放计划结果块末尾：这张卡已三次因「往结果区上方塞按钮」把 640dp 下的内容挤出屏幕。
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
    ) {
        TextButton(
            onClick = onCopy,
            modifier = Modifier.heightIn(min = 48.dp).testTag("plan_copy")
        ) { Text(stringResource(R.string.plan_copy)) }
        TextButton(
            onClick = onShare,
            modifier = Modifier.heightIn(min = 48.dp).testTag("plan_share")
        ) { Text(stringResource(R.string.plan_share)) }
    }
}

/**
 * 设置页里的宿主：持有输入与结果，校验走统一桥调用 `agent-trace-check`。
 * 只读 op，不需要能力闸；失败原样显示 core 错误码与文案。
 */
@Composable
internal fun SettingsAgentTraceCard() {
    var planText by remember { mutableStateOf("") }
    var traceText by remember { mutableStateOf("") }
    var checking by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf<TraceCheckUi?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    var planResult by remember { mutableStateOf<PlanCheckUi?>(null) }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val clipboard = LocalClipboardManager.current
    val reportTitle = stringResource(R.string.trace_title)
    val report = result?.let { traceReportText(it) }.orEmpty()
    val planReport = planResult?.let { planReportText(it) }.orEmpty()
    val invalidJson = stringResource(R.string.trace_invalid_json)
    val unreadable = stringResource(R.string.trace_result_unreadable)
    val importFailed = stringResource(R.string.trace_import_failed)
    val exportFailed = stringResource(R.string.trace_export_failed)
    val exportedTemplate = stringResource(R.string.trace_export_done)
    val executedTemplate = stringResource(R.string.plan_execute_done)

    fun readPicked(uri: android.net.Uri): String? = runCatching {
        context.contentResolver.openInputStream(uri)?.use { TraceFileLoader.decode(it.readBytes()) }
    }.getOrNull()

    // 用 */* 而不是 application/json：不少文件提供方把 .json 标成 text/plain 或 octet-stream，
    // 只按 mime 过滤会让用户看不到自己的文件。内容合法性由 TraceFileLoader 与 JSON 解析兜底。
    val planPicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) {
            when (val outcome = TracePanelIo.importOutcome(TraceField.PLAN, readPicked(uri))) {
                ImportOutcome.Invalid -> error = importFailed
                is ImportOutcome.Target -> {
                    planText = outcome.text
                    error = null
                }
            }
        }
    }
    val tracePicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) {
            when (val outcome = TracePanelIo.importOutcome(TraceField.TRACE, readPicked(uri))) {
                ImportOutcome.Invalid -> error = importFailed
                is ImportOutcome.Target -> {
                    traceText = outcome.text
                    error = null
                }
            }
        }
    }

    AgentTraceCheckCard(
        planText = planText,
        traceText = traceText,
        checking = checking,
        result = result,
        planResult = planResult,
        error = error,
        notice = notice,
        onPlanChange = { planText = it },
        onTraceChange = { traceText = it },
        onImportPlan = { planPicker.launch("*/*") },
        onImportTrace = { tracePicker.launch("*/*") },
        onExport = {
            val request = TracePanelIo.exportRequest(traceText, System.currentTimeMillis())
            if (request == null) {
                error = exportFailed
                notice = null
            } else {
                val target = java.io.File(ShareExporter.sharedDir(context), request.fileName)
                val written = runCatching {
                    target.parentFile?.mkdirs()
                    target.writeBytes(request.bytes)
                }.isSuccess
                if (written) {
                    error = null
                    notice = String.format(exportedTemplate, target.absolutePath)
                } else {
                    notice = null
                    error = exportFailed
                }
            }
        },
        onPlanCheck = {
            scope.launch {
                checking = true
                error = null
                planResult = null
                notice = null
                val outcome = TracePanelModel.checkPlan(planText) { plan ->
                    val response = safeCall("agent-plan-check", buildJsonObject { put("plan", plan) })
                    PanelResponse(response.ok, response.resultObject(), coreErrorText(response, unreadable))
                }
                when (outcome) {
                    CheckOutcome.InvalidInput -> error = invalidJson
                    is CheckOutcome.CoreFailed -> error = outcome.error ?: unreadable
                    CheckOutcome.Unreadable -> error = unreadable
                    is CheckOutcome.Done -> planResult = outcome.value
                }
                checking = false
            }
        },
        onPlanExecute = {
            scope.launch {
                checking = true
                error = null
                planResult = null
                notice = null
                val outcome = TracePanelModel.executePlan(planText) { plan ->
                    val response = safeCall(
                        "agent-plan-execute",
                        buildJsonObject {
                            put("plan", plan)
                            put("max_steps", 50)
                            put("start_at_ms", 0)
                        }
                    )
                    PanelResponse(response.ok, response.resultObject(), coreErrorText(response, unreadable))
                }
                when (outcome) {
                    ExecuteOutcome.InvalidPlan -> error = invalidJson
                    is ExecuteOutcome.CoreFailed -> error = outcome.error ?: unreadable
                    ExecuteOutcome.Unreadable -> error = unreadable
                    is ExecuteOutcome.Done -> {
                        traceText = outcome.traceText
                        notice = String.format(
                            executedTemplate,
                            outcome.executed,
                            outcome.skipped,
                            outcome.blocked
                        )
                    }
                }
                checking = false
            }
        },
        onPlanCopy = { TracePanelIo.copyTarget(planReport)?.let { clipboard.setText(AnnotatedString(it)) } },
        onPlanShare = {
            ShareExporter.launchChooser(
                context,
                ShareExporter.shareTextIntent(planReport, reportTitle),
                reportTitle
            )
        },
        onCopy = { TracePanelIo.copyTarget(report)?.let { clipboard.setText(AnnotatedString(it)) } },
        onShare = {
            ShareExporter.launchChooser(
                context,
                ShareExporter.shareTextIntent(report, reportTitle),
                reportTitle
            )
        },
        onCheck = {
            scope.launch {
                checking = true
                error = null
                result = null
                val outcome = TracePanelModel.checkTrace(planText, traceText) { plan, trace ->
                    val response = safeCall(
                        "agent-trace-check",
                        buildJsonObject {
                            put("plan", plan)
                            put("trace", trace)
                        }
                    )
                    PanelResponse(response.ok, response.resultObject(), coreErrorText(response, unreadable))
                }
                when (outcome) {
                    CheckOutcome.InvalidInput -> error = invalidJson
                    is CheckOutcome.CoreFailed -> error = outcome.error ?: unreadable
                    CheckOutcome.Unreadable -> error = unreadable
                    is CheckOutcome.Done -> result = outcome.value
                }
                checking = false
            }
        }
    )
}

/** 把结构化报告行拼成可复制/可分享的纯文本；文案全部走字符串资源。 */
@Composable
private fun traceReportText(result: TraceCheckUi): String {
    val verdict = stringResource(
        if (result.passed) R.string.trace_verdict_pass else R.string.trace_verdict_fail
    )
    val noIssues = stringResource(R.string.trace_report_no_issues)
    val body = TraceReport.lines(result).mapNotNull { line ->
        when (line) {
            is TraceReportLine.Verdict -> verdict
            is TraceReportLine.Counts -> stringResource(
                R.string.trace_summary,
                line.steps,
                line.ok,
                line.failed,
                line.skipped,
                line.missing,
                line.unexpected,
                line.outOfOrder
            )
            is TraceReportLine.Issue -> {
                val head = if (line.stepId.isNullOrBlank()) line.code else line.code + " · " + line.stepId
                head + " · " + line.message
            }
            TraceReportLine.NoIssues -> noIssues
        }
    }
    return body.joinToString("\n")
}

/** 把计划校验报告行拼成纯文本；文案全部走字符串资源。 */
@Composable
private fun planReportText(result: PlanCheckUi): String {
    val verdict = stringResource(
        if (result.passed) R.string.trace_verdict_pass else R.string.trace_verdict_fail
    )
    val noIssues = stringResource(R.string.trace_report_no_issues)
    val body = PlanReport.lines(result).mapNotNull { line ->
        when (line) {
            is PlanReportLine.Verdict -> verdict
            is PlanReportLine.Counts -> stringResource(
                R.string.plan_summary,
                line.steps,
                line.risky,
                line.irreversible,
                line.scopes
            )
            is PlanReportLine.Issue -> {
                val head = if (line.stepId.isNullOrBlank()) line.code else line.code + " · " + line.stepId
                head + " · " + line.message
            }
            PlanReportLine.NoIssues -> noIssues
        }
    }
    return body.joinToString("\n")
}

private fun parseObject(text: String): JsonObject? =
    runCatching { Json.parseToJsonElement(text).jsonObject }.getOrNull()

private fun coreErrorText(response: CoreResponse, fallback: String): String {
    val error = response.error
    return when {
        error == null -> fallback
        error.message.isBlank() -> error.code
        else -> error.code + "：" + error.message
    }
}
