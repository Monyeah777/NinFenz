package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** B1 配方参数覆盖：weights（0..100 整数）与 params（自定义参数）。 */
data class RecipeOverrides(
    val weights: List<Pair<String, Int>> = emptyList(),
    val params: List<Pair<String, String>> = emptyList()
) {
    val isEmpty: Boolean get() = weights.isEmpty() && params.isEmpty()
}

object RecipeOverridesCodec {
    fun parse(json: JsonObject): RecipeOverrides {
        val overrides = json["overrides"] as? JsonObject ?: return RecipeOverrides()
        val weights = (overrides["weights"] as? JsonObject).orEmptyMap()
            .mapNotNull { (key, value) ->
                val number = (value as? JsonPrimitive)?.content?.toIntOrNull() ?: return@mapNotNull null
                if (key.isBlank()) null else key to number
            }
        val params = (overrides["params"] as? JsonObject).orEmptyMap()
            .mapNotNull { (key, value) ->
                val text = (value as? JsonPrimitive)?.content ?: return@mapNotNull null
                if (key.isBlank()) null else key to text
            }
        return RecipeOverrides(weights, params)
    }

    /** 写回 overrides；配置为空时删除该键，避免空对象留在配方里。 */
    fun apply(json: JsonObject, overrides: RecipeOverrides): JsonObject {
        val fields = json.toMutableMap()
        if (overrides.isEmpty) {
            fields.remove("overrides")
        } else {
            fields["overrides"] = buildJsonObject {
                if (overrides.weights.isNotEmpty()) {
                    put("weights", buildJsonObject {
                        overrides.weights.forEach { (key, value) -> put(key, value.coerceIn(0, 100)) }
                    })
                }
                if (overrides.params.isNotEmpty()) {
                    put("params", buildJsonObject {
                        overrides.params.forEach { (key, value) -> put(key, value) }
                    })
                }
            }
        }
        return JsonObject(fields)
    }

    private fun JsonObject?.orEmptyMap(): Map<String, kotlinx.serialization.json.JsonElement> =
        this?.entries?.associate { it.key to it.value }.orEmpty()
}
