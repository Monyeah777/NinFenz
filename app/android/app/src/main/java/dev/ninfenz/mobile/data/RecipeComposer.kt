package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * A8 V2：配方正交组合（同 Pack/graph/spec 下合并两份配方的正交维度）。
 *
 * 允许组合：输出预设并集（保序去重）、overrides.weights/params 合并（overlay 覆盖 base）、
 * style_id（overlay 优先）。引用不同 Pack/graph/spec 摘要直接拒绝——正交组合不能跨内容底稿。
 */
object RecipeComposer {
    fun compose(
        base: JsonObject,
        overlay: JsonObject,
        id: String,
        title: String,
        version: String = "1.0.0",
    ): JsonObject {
        val a = refsOf(base)
        val b = refsOf(overlay)
        require(a == b) { "两份配方引用不同（Pack/graph/spec 摘要不一致），不能正交组合" }
        val presets = LinkedHashSet<String>()
        presetsOf(base).forEach { presets += it }
        presetsOf(overlay).forEach { presets += it }
        val weights = LinkedHashMap<String, Int>()
        weightsOf(base).forEach { (k, v) -> weights[k] = v }
        weightsOf(overlay).forEach { (k, v) -> weights[k] = v }
        val params = LinkedHashMap<String, JsonPrimitive>()
        paramsOf(base).forEach { (k, v) -> params[k] = v }
        paramsOf(overlay).forEach { (k, v) -> params[k] = v }

        val style = overlay["style_id"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() }
            ?: base["style_id"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() }
        return buildJsonObject {
            put("schema", RecipeStore.SCHEMA)
            put("id", id)
            put("version", version)
            put("title", title)
            put("form", base["form"]?.jsonPrimitive?.content ?: overlay["form"]?.jsonPrimitive?.content ?: "other")
            put("refs", a)
            put("output_presets", JsonArray(presets.map { JsonPrimitive(it) }))
            if (style != null) put("style_id", style)
            put("overrides", buildJsonObject {
                if (weights.isNotEmpty()) put("weights", buildJsonObject {
                    weights.toSortedMap().forEach { (k, v) -> put(k, v) }
                })
                if (params.isNotEmpty()) put("params", buildJsonObject {
                    params.toSortedMap().forEach { (k, v) -> put(k, v) }
                })
            })
        }
    }

    private fun refsOf(recipe: JsonObject): JsonObject {
        val refs = recipe["refs"] as? JsonObject ?: error("配方缺 refs")
        val pack = refs["pack"] as? JsonObject ?: error("配方缺 refs.pack")
        val graph = refs["graph"] as? JsonObject ?: error("配方缺 refs.graph")
        val spec = refs["spec"] as? JsonObject ?: error("配方缺 refs.spec")
        return buildJsonObject {
            put("pack", buildJsonObject {
                put("id", pack["id"] ?: JsonPrimitive(""))
                put("version", pack["version"] ?: JsonPrimitive(""))
                put("tree", pack["tree"] ?: JsonPrimitive(""))
            })
            put("graph", buildJsonObject {
                put("id", graph["id"] ?: JsonPrimitive(""))
                put("version", graph["version"] ?: JsonPrimitive(""))
                put("digest", graph["digest"] ?: JsonPrimitive(""))
            })
            put("spec", buildJsonObject {
                put("id", spec["id"] ?: JsonPrimitive(""))
                put("version", spec["version"] ?: JsonPrimitive(""))
                put("digest", spec["digest"] ?: JsonPrimitive(""))
            })
        }
    }

    private fun presetsOf(recipe: JsonObject): List<String> =
        (recipe["output_presets"] as? JsonArray).orEmpty()
            .mapNotNull { (it as? JsonPrimitive)?.content }.filter { it.isNotBlank() }

    private fun overridesOf(recipe: JsonObject): JsonObject =
        recipe["overrides"] as? JsonObject ?: JsonObject(emptyMap())

    private fun weightsOf(recipe: JsonObject): Map<String, Int> =
        (overridesOf(recipe)["weights"] as? JsonObject).orEmpty().mapNotNull { (k, v) ->
            val n = (v as? JsonPrimitive)?.content?.toIntOrNull() ?: return@mapNotNull null
            k to n.coerceIn(0, 100)
        }.toMap()

    private fun paramsOf(recipe: JsonObject): Map<String, JsonPrimitive> =
        (overridesOf(recipe)["params"] as? JsonObject).orEmpty().mapNotNull { (k, v) ->
            (v as? JsonPrimitive)?.let { k to it }
        }.toMap()
}
