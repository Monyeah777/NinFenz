package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.core.ModelException
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * C3 接线用的纯函数：构造 `module-recall` / `plan-replace` 的请求，改图中的模块引用。
 *
 * 放纯函数是为了能单测：这些请求体的字段名一旦写错，核心会回 NF-E-003，
 * 而 UI 上只会看到「调用失败」，排查成本很高。
 */
object PlanEdit {

    /** `module-recall` 请求：模块来源用已安装 Pack 的目录（pack_root），App 不内联模块表。 */
    fun recallRequest(
        need: String,
        pipeline: String,
        packRoot: String?,
        assets: List<String> = emptyList(),
        limit: Int = 10
    ): JsonObject = buildJsonObject {
        put("need", need)
        put("pipeline", pipeline)
        if (assets.isNotEmpty()) put("assets", buildJsonArray { assets.forEach { add(JsonPrimitive(it)) } })
        if (!packRoot.isNullOrBlank()) put("pack_root", packRoot)
        put("limit", limit)
    }

    /** `plan-replace` 请求：edited/decisions 只在非空时带，保持请求字节稳定。 */
    fun planReplaceRequest(
        old: JsonObject,
        new: JsonObject,
        edited: List<String> = emptyList(),
        decisions: Map<String, Boolean> = emptyMap()
    ): JsonObject = buildJsonObject {
        put("old", old)
        put("new", new)
        if (edited.isNotEmpty()) put("edited", buildJsonArray { edited.forEach { add(JsonPrimitive(it)) } })
        if (decisions.isNotEmpty()) {
            put("decisions", buildJsonObject { decisions.forEach { (k, v) -> put(k, v) } })
        }
    }

    /**
     * 把图里某个 module 节点的 `module_ref` 换成候选模块。
     *
     * 只改模块引用，不动 ports/edges——端口契约由模块自己声明，改端口是另一件事，
     * 混在一起会让「换模块」变成「重构管线」。
     */
    fun replaceModuleInGraph(
        graph: JsonObject,
        nodeId: String,
        moduleId: String,
        version: String
    ): JsonObject {
        val nodes = graph["nodes"] as? JsonArray
            ?: throw ModelException("NF-E-002", "/nodes", "图里没有 nodes 数组", "重新载入管线")
        var found = false
        val updated = buildJsonArray {
            nodes.forEach { el ->
                val node = el as? JsonObject
                    ?: throw ModelException("NF-E-002", "/nodes", "节点应为对象", "重新载入管线")
                if (J.optString(node, "id") != nodeId) {
                    add(node)
                    return@forEach
                }
                found = true
                val kind = J.optString(node, "kind") ?: ""
                if (kind != "module") {
                    throw ModelException(
                        "NF-ASM-003", "/nodes/" + nodeId,
                        "只能替换 module 节点，实际 kind=" + kind,
                        "换一个模块步，或先改图结构"
                    )
                }
                add(buildJsonObject {
                    node.forEach { (k, v) ->
                        if (k != "module_ref") put(k, v)
                    }
                    put("module_ref", buildJsonObject {
                        put("id", moduleId)
                        put("version", version)
                    })
                })
            }
        }
        if (!found) {
            throw ModelException(
                "NF-ASM-003", "/nodes/" + nodeId, "图里没有节点 " + nodeId,
                "重新编译计划后再试"
            )
        }
        return buildJsonObject {
            graph.forEach { (k, v) ->
                if (k == "nodes") put("nodes", updated) else put(k, v)
            }
        }
    }

    /** 计划里第一个 module 执行器步的 node id（没有就 null）——用于默认替换目标。 */
    fun firstModuleNode(plan: AssemblyPlan): String? =
        plan.steps.firstOrNull { it.executor == "module" }?.node
}

/** 替换冲突：整条候选 + 需要人裁决的步骤 id（来自 `nf-plan-replace-conflict/1`）。 */
data class PendingReplace(
    val candidate: ModuleCandidate,
    val conflicts: List<String>
) {
    val candidateTitle: String get() = candidate.title.ifBlank { candidate.id }

    companion object {
        /** 只认结构化字段；缺 conflicts 或空数组一律当「不是冲突」，不猜。 */
        fun parse(candidate: ModuleCandidate, result: JsonObject?): PendingReplace? {
            val raw = result?.get("conflicts") as? JsonArray ?: return null
            val ids = raw.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }
            if (ids.isEmpty()) return null
            return PendingReplace(candidate, ids)
        }
    }
}
