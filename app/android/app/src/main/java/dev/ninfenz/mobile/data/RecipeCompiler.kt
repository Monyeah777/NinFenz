package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** A8 配方编译/校验：把 nf-recipe/1 交给 core 既有 recipe-compile / recipe-validate。 */
class RecipeCompiler(private val bridge: CoreBridge = Core.bridge) {
    /** 校验配方（可选带 graph/spec 做引用对齐）；返回 nf-validate-report/1。 */
    suspend fun validate(
        recipe: JsonObject,
        graph: JsonObject? = null,
        spec: JsonObject? = null
    ): JsonObject = call(
        "recipe-validate",
        buildJsonObject {
            put("recipe", recipe)
            if (graph != null) put("graph", graph)
            if (spec != null) put("spec", spec)
        }
    )

    /** 编译成 nf-assembly-plan（复用 core graph-compile）。 */
    suspend fun compile(
        recipe: JsonObject,
        graph: JsonObject,
        spec: JsonObject? = null
    ): JsonObject = call(
        "recipe-compile",
        buildJsonObject {
            put("recipe", recipe)
            put("graph", graph)
            if (spec != null) put("spec", spec)
        }
    )

    private suspend fun call(op: String, payload: JsonObject): JsonObject {
        val response: CoreResponse = bridge.call(op, payload)
        val error = response.error
        if (!response.ok || error != null) {
            throw IllegalStateException("${error?.code ?: "NF-E-002"}: ${error?.message ?: "核心调用失败"}")
        }
        return response.resultObject() ?: error("核心响应缺 result object")
    }
}
