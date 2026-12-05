package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * 跨步结果引用（v2 §1.5 的数据流）：步骤 args 里可写
 * `{"$from_step": "s2", "path": "outline"}`，执行前由本类替换成 s2 结果里的值。
 *
 * 纪律：
 * - 只认结构化引用对象（不解析字符串模板，避免把正文当模板求值）；
 * - 引用的步骤必须已成功、路径必须存在；任何缺失都返回 missing，由 runner 判失败；
 * - 递归处理对象/数组；`path` 用点号分段，数字段可索引数组。
 */
object AgentArgsResolver {

    data class Resolved(val args: JsonObject, val missing: List<String>)

    fun resolve(args: JsonObject, results: Map<String, JsonObject>): Resolved {
        val missing = mutableListOf<String>()
        val out = resolveObject(args, results, missing)
        return Resolved(out, missing)
    }

    private fun resolveObject(
        obj: JsonObject,
        results: Map<String, JsonObject>,
        missing: MutableList<String>
    ): JsonObject = buildJsonObject {
        obj.forEach { (key, value) ->
            val before = missing.size
            when (val resolved = resolveElement(value, results, missing)) {
                null -> if (missing.size == before) missing += key
                else -> put(key, resolved)
            }
        }
    }

    private fun resolveElement(
        element: JsonElement,
        results: Map<String, JsonObject>,
        missing: MutableList<String>
    ): JsonElement? = when (element) {
        is JsonObject -> {
            val stepId = element["\$from_step"]?.jsonPrimitive?.contentOrNull
            if (stepId != null) {
                val path = element["path"]?.jsonPrimitive?.contentOrNull.orEmpty()
                val root = results[stepId]
                if (root == null) {
                    missing += "\$$stepId"
                    null
                } else {
                    val found = navigate(root, path)
                    if (found == null) missing += "\$$stepId.$path"
                    found
                }
            } else {
                resolveObject(element, results, missing)
            }
        }
        is JsonArray -> buildJsonArray {
            element.forEach { item ->
                val before = missing.size
                when (val resolved = resolveElement(item, results, missing)) {
                    null -> if (missing.size == before) missing += "[]"
                    else -> add(resolved)
                }
            }
        }
        else -> element
    }

    private fun navigate(root: JsonElement, path: String): JsonElement? {
        if (path.isBlank()) return root
        var current: JsonElement = root
        for (segment in path.split('.')) {
            if (segment.isEmpty()) return null
            current = when (val cur = current) {
                is JsonObject -> cur[segment] ?: return null
                is JsonArray -> segment.toIntOrNull()?.let { index -> cur.getOrNull(index) } ?: return null
                else -> return null
            }
        }
        return current
    }
}

/** 便捷构造：`ref("s2", "outline")`。 */
fun ref(stepId: String, path: String? = null): JsonObject = buildJsonObject {
    put("\$from_step", JsonPrimitive(stepId))
    if (!path.isNullOrBlank()) put("path", JsonPrimitive(path))
}
