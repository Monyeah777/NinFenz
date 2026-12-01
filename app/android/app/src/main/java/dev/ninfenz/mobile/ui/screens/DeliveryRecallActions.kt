package dev.ninfenz.mobile.ui.screens

import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.model.ModuleCandidate
import dev.ninfenz.mobile.model.ModuleRecallModel
import dev.ninfenz.mobile.model.PlanEdit
import dev.ninfenz.mobile.model.PlanModel
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import dev.ninfenz.mobile.ui.safeCall

/**
 * C3 接线：召回候选 → 选中模块 → 三方合并 → 只重算下游。
 *
 * 三处刻意保留的诚实：
 * - 召回失败**不**清空已有候选以外的状态，只把错误挂出来（`recallError`），不假装「没有模块」；
 * - 换了模块之后不自动重跑装配——重算下游由执行器的 stale 机制决定（`NF-ASM-011` + recompute），
 *   UI 只把计划更新掉；
 * - 计划里有用户手改过的步时，核心会回 `NF-ASM-014`（要人裁决），UI 原样显示，
 *   不替用户选一边。
 */
internal suspend fun DeliveryUiState.recallModules() {
    val current = plan ?: return
    val need = project.title.ifBlank { current.pipelineId }
    val response = safeCall(
        "module-recall",
        PlanEdit.recallRequest(
            need = need,
            pipeline = current.pipelineId,
            packRoot = pack?.dir?.absolutePath
        )
    )
    val obj = response.resultObject()
    if (response.ok && obj != null) {
        moduleRecall = runCatching { ModuleRecallModel.parse(obj) }.getOrNull()
        recallError = null
    } else {
        moduleRecall = null
        recallError = response.error
    }
}

internal suspend fun DeliveryUiState.applyCandidate(candidate: ModuleCandidate) {
    val art = artifacts ?: return
    val current = plan ?: return
    val raw = rawPlan ?: return
    val nodeId = selectedStep
        ?.let { id -> current.steps.firstOrNull { it.id == id }?.node }
        ?: PlanEdit.firstModuleNode(current)
        ?: return
    busy = true
    error = null
    try {
        val graph = PlanEdit.replaceModuleInGraph(art.graphJson, nodeId, candidate.id, candidate.version)
        val compiled = safeCall("graph-compile", buildJsonObject {
            put("graph", graph)
            put("spec", art.specJson)
        })
        val newPlan = compiled.resultObject()
        if (!compiled.ok || newPlan == null) {
            error = compiled.error
            return
        }
        val replaced = safeCall("plan-replace", PlanEdit.planReplaceRequest(raw, newPlan))
        val mergedObj = replaced.resultObject()
        if (!replaced.ok || mergedObj == null) {
            // NF-ASM-014：有步两边都改过，需要人裁决。UI 不替用户选。
            error = replaced.error
            return
        }
        val merged = PlanModel.parse(mergedObj)
        plan = merged
        rawPlan = mergedObj
        draftStore.save(project.id, inputs, mergedObj)
        draftNote = context.getString(R.string.delivery_module_replaced, candidate.title.ifBlank { candidate.id })
        // 替换后重算下游由执行器 stale 机制负责：这里先让旧的装配结果失效。
        markdown = null
        report = null
        needsRevalidate = false
        exportedFile = null
        manifestText = null
    } catch (t: Throwable) {
        error = dev.ninfenz.mobile.core.CoreResponse.failure(
            "NF-ASM-003",
            context.getString(R.string.delivery_module_replace_failed, t.message ?: t.javaClass.simpleName),
            context.getString(R.string.delivery_module_replace_failed_fix),
            1
        ).error
    } finally {
        busy = false
    }
    recallModules()
}

/** 计划卡被点中：记录替换目标（null 表示回到默认的「第一个模块步」）。 */
internal fun DeliveryUiState.selectStep(stepId: String) {
    selectedStep = if (selectedStep == stepId) null else stepId
}
