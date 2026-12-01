package dev.ninfenz.mobile.model

/**
 * 计划卡的展示映射（纯函数，可单测；Compose 只负责画）。
 *
 * 放在 model 里的理由：这些字段怎么取、要不要标红，属于契约口径，不属于排版。
 * 写成 composable 里的 if 就再也测不动了。
 */
data class PlanStepCard(
    val id: String,
    /** 有 module 用它，没有就退回 executor（v2 的 operation/gate 步没有 module）。 */
    val label: String,
    val executor: String,
    val gatePrompt: String?,
    /** 输入摘要前 8 位；没有就空串（执行器会现算，UI 不编造）。 */
    val digestShort: String,
    val isGate: Boolean,
    /** 该步没有任何摘要信息时提示「执行器会现算」，避免看起来像缺数据。 */
    val digestDerived: Boolean
)

object PlanStepCards {
    private const val SHORT = 8

    fun of(plan: AssemblyPlan): List<PlanStepCard> = plan.steps.map { step ->
        val label = if (step.module.isNotBlank()) step.module else step.executor ?: step.id
        PlanStepCard(
            id = step.id,
            label = label,
            executor = step.executor ?: "module",
            gatePrompt = step.gate?.prompt,
            digestShort = step.inputsDigest?.take(SHORT) ?: "",
            isGate = step.executor == "gate" || step.gate != null,
            digestDerived = step.inputsDigest.isNullOrEmpty()
        )
    }

    /** 深度开关：paragraph/slot 置 true 时执行器会 fail-closed（NF-ASM-013），UI 必须先说。 */
    fun deepGranularityRequested(plan: AssemblyPlan): Boolean =
        plan.granularity?.let { it.paragraph || it.slot } == true
}
