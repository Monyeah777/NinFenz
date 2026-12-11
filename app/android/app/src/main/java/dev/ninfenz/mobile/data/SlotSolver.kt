package dev.ninfenz.mobile.data

/** 一个槽位的约束（B2 填槽求解输入）。 */
data class SlotConstraint(
    val id: String,
    val required: Boolean = false,
    val maxChars: Int? = null,
    val pattern: String? = null,
    val chapter: String? = null
)

/** 填充结果：值 + 来源（input/empty），便于 provenance。 */
data class SolvedSlot(val id: String, val value: String, val source: String)

data class SlotIssue(val id: String, val code: String, val message: String)

data class SlotSolveResult(
    val fills: List<SolvedSlot>,
    val violations: List<SlotIssue>,
    val filled: Int,
    val total: Int
) {
    val complete: Boolean get() = violations.isEmpty()
}

/**
 * B2 L5：槽位约束求解 + provenance。
 *
 * 约束：required（缺失记 violation）、maxChars（超长截断并记 violation）、pattern（不匹配记 violation）。
 * 只处理确定性规则；不生成正文（生成属 AI 工具）。
 */
object SlotSolver {

    fun solve(slotIds: List<String>, constraints: List<SlotConstraint>, inputs: Map<String, String>): SlotSolveResult {
        val byId = constraints.associateBy { it.id }
        val fills = mutableListOf<SolvedSlot>()
        val violations = mutableListOf<SlotIssue>()
        for (id in slotIds) {
            val constraint = byId[id]
            val raw = inputs[id]?.trim().orEmpty()
            if (raw.isEmpty()) {
                fills += SolvedSlot(id, "", "empty")
                if (constraint?.required == true) {
                    violations += SlotIssue(id, "NF-SLOT-001", "必填槽位为空：$id")
                }
                continue
            }
            val max = constraint?.maxChars
            if (max != null && raw.length > max) {
                violations += SlotIssue(id, "NF-SLOT-002", "槽位 $id 超过 $max 字（实际 ${raw.length}）")
                fills += SolvedSlot(id, raw.take(max), "input")
                continue
            }
            val pattern = constraint?.pattern
            if (pattern != null && !runCatching { Regex(pattern).containsMatchIn(raw) }.getOrDefault(false)) {
                violations += SlotIssue(id, "NF-SLOT-003", "槽位 $id 不匹配约束 $pattern")
            }
            fills += SolvedSlot(id, raw, "input")
        }
        return SlotSolveResult(fills, violations, fills.count { it.source != "empty" }, slotIds.size)
    }
}
