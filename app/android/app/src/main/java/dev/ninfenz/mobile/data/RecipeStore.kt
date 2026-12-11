package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.jsonObject

/**
 * A8 配方档案（nf-recipe/1）的本地存取：一个配方一个文件。
 *
 * 配方只存引用与选择（Pack/Graph/Spec + overrides + 输出预设），不复制结构/正文。
 * 本地校验与 `app/schema/nf-recipe.schema.json` 同口径（id/版本/形态/引用摘要/output_presets），
 * 保存前 fail-closed；权威校验仍走 core `recipe-validate`。
 */
class RecipeStore(private val filesDir: File) {
    data class Recipe(val id: String, val title: String, val form: String, val json: JsonObject)

    /** 本地校验问题；path 用 RFC 6901，与 core 报告同形。 */
    data class Issue(val path: String, val message: String)

    private fun dir(): File = File(filesDir, "recipes")

    fun list(): List<Recipe> {
        val files = dir().listFiles { f -> f.isFile && f.name.endsWith(".json") } ?: return emptyList()
        return files.sortedBy { it.name }.mapNotNull { f ->
            runCatching {
                val obj = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
                val id = obj.textOrNull("id") ?: return@runCatching null
                Recipe(
                    id = id,
                    title = obj.textOrNull("title").orEmpty(),
                    form = obj.textOrNull("form").orEmpty(),
                    json = obj
                )
            }.getOrNull()
        }
    }

    fun get(id: String): Recipe? = list().firstOrNull { it.id == id }

    fun save(json: JsonObject): Recipe {
        val issues = validate(json)
        require(issues.isEmpty()) {
            issues.joinToString("；") { "${it.path}: ${it.message}" }
        }
        val id = json.textOrNull("id") ?: error("配方缺 id")
        dir().mkdirs()
        AtomicFiles.writeText(File(dir(), "$id.json"), json.toString())
        return Recipe(
            id = id,
            title = json.textOrNull("title").orEmpty(),
            form = json.textOrNull("form").orEmpty(),
            json = json
        )
    }

    /** 只接受安全文件名；`../` 这类 id 一律拒绝（不做路径逃逸）。 */
    fun delete(id: String): Boolean {
        if (!SAFE_NAME.matches(id)) return false
        return File(dir(), "$id.json").delete()
    }

    companion object {
        const val SCHEMA = "nf-recipe/1"

        /** nf-recipe/1 允许的形态（schema form enum）。 */
        val FORMS = listOf("longform", "report", "tutorial", "qa", "cards", "script", "paper", "other")

        /** core export-preset 认识的交付预设（app/core/src/ops/production.rs）。 */
        val PRESETS = listOf("longform", "report", "course")

        private val ID = Regex("^rcp-[a-z0-9][a-z0-9-]{1,62}$")
        private val PACK_ID = Regex("^[a-z][a-z0-9-]{1,63}$")
        private val VERSION = Regex("^(0|[1-9][0-9]*)\\.[0-9]+\\.[0-9]+$")
        private val HEX64 = Regex("^[0-9a-f]{64}$")
        private val SAFE_NAME = Regex("^[A-Za-z0-9._-]{1,64}$")

        /** 由标题生成合法配方 id：非 ASCII（如中文标题）退化为时间戳后缀。 */
        fun defaultId(title: String, now: Long = System.currentTimeMillis()): String {
            val slug = title.lowercase()
                .replace(Regex("[^a-z0-9]+"), "-")
                .trim('-')
                .take(48)
            val body = if (slug.length >= 2) slug else "r" + now.toString(36)
            return "rcp-" + body
        }

        /** 保存前本地校验：与 nf-recipe/1 的 required/pattern/enum 对齐。 */
        fun validate(json: JsonObject): List<Issue> {
            val issues = mutableListOf<Issue>()
            fun issue(path: String, message: String) { issues += Issue(path, message) }

            if (json.textOrNull("schema") != SCHEMA) issue("/schema", "应为 $SCHEMA")
            if (!ID.matches(json.textOrNull("id").orEmpty())) {
                issue("/id", "应为 rcp-<小写字母/数字/连字符>")
            }
            if (!VERSION.matches(json.textOrNull("version").orEmpty())) {
                issue("/version", "应为 x.y.z")
            }
            if (json.textOrNull("title")?.isBlank() != false) issue("/title", "标题不能为空")
            if (json.textOrNull("form") !in FORMS) {
                issue("/form", "形态应为 " + FORMS.joinToString("/"))
            }
            val refs = json["refs"] as? JsonObject
            if (refs == null) {
                issue("/refs", "缺 refs")
                return issues
            }
            val pack = refs["pack"] as? JsonObject
            if (pack == null) {
                issue("/refs/pack", "缺 pack 引用")
            } else {
                if (!PACK_ID.matches(pack.textOrNull("id").orEmpty())) issue("/refs/pack/id", "Pack id 不合法")
                if (!VERSION.matches(pack.textOrNull("version").orEmpty())) issue("/refs/pack/version", "应为 x.y.z")
                if (!HEX64.matches(pack.textOrNull("tree").orEmpty())) issue("/refs/pack/tree", "应为 64 位十六进制")
            }
            for (key in listOf("graph", "spec")) {
                val ref = refs[key] as? JsonObject
                if (ref == null) {
                    issue("/refs/$key", "缺 $key 引用")
                    continue
                }
                if (ref.textOrNull("id").isNullOrBlank()) issue("/refs/$key/id", "$key id 不能为空")
                if (!HEX64.matches(ref.textOrNull("digest").orEmpty())) issue("/refs/$key/digest", "应为 64 位十六进制")
            }
            val presets = json["output_presets"] as? JsonArray
            if (presets == null || presets.isEmpty()) {
                issue("/output_presets", "至少一个输出预设")
            } else if (presets.any { (it as? JsonPrimitive)?.isString != true }) {
                issue("/output_presets", "预设必须是字符串")
            } else if (presets.any { (it as JsonPrimitive).content.isBlank() }) {
                issue("/output_presets", "预设不能为空")
            }
            val overrides = json["overrides"]
            if (overrides != null) {
                if (overrides !is JsonObject) {
                    issue("/overrides", "应为 object")
                } else {
                    overrides.keys.filter { it !in setOf("weights", "params") }
                        .forEach { issue("/overrides/$it", "只允许 weights/params") }
                    val weights = overrides["weights"]
                    if (weights != null && weights !is JsonObject) {
                        issue("/overrides/weights", "应为 object")
                    } else if (weights is JsonObject) {
                        weights.forEach { (key, value) ->
                            val number = (value as? JsonPrimitive)?.content?.toIntOrNull()
                            if (key.isBlank()) issue("/overrides/weights", "键不能为空")
                            if (number == null || number !in 0..100) {
                                issue("/overrides/weights/$key", "应为 0..100 整数")
                            }
                        }
                    }
                    val params = overrides["params"]
                    if (params != null && params !is JsonObject) {
                        issue("/overrides/params", "应为 object")
                    }
                }
            }
            val style = json["style_id"]
            if (style != null && (style !is JsonPrimitive || !style.isString || style.content.isBlank())) {
                issue("/style_id", "风格 id 不能为空")
            }
            return issues
        }

        /** 组装一个可编译的 nf-recipe/1（引用既有 pack/graph/spec；不复制结构）。 */
        fun build(
            id: String,
            title: String,
            form: String,
            packId: String,
            packVersion: String,
            packTree: String,
            graphId: String,
            graphVersion: String,
            graphDigest: String,
            specId: String,
            specVersion: String,
            specDigest: String,
            presets: List<String> = listOf("longform"),
            styleId: String? = null,
            version: String = "1.0.0"
        ): JsonObject = buildJsonObject {
            put("schema", SCHEMA)
            put("id", id)
            put("version", version)
            put("title", title)
            put("form", form)
            put("refs", buildJsonObject {
                put("pack", buildJsonObject {
                    put("id", packId)
                    put("version", packVersion)
                    put("tree", packTree)
                })
                put("graph", buildJsonObject {
                    put("id", graphId)
                    put("version", graphVersion)
                    put("digest", graphDigest)
                })
                put("spec", buildJsonObject {
                    put("id", specId)
                    put("version", specVersion)
                    put("digest", specDigest)
                })
            })
            put("output_presets", JsonArray(presets.map { JsonPrimitive(it) }))
            if (styleId != null) put("style_id", styleId)
        }
    }
}
