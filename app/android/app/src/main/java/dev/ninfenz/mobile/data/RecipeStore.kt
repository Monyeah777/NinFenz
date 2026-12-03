package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** A8 配方档案（nf-recipe/1）的本地存取：一个配方一个文件。 */
class RecipeStore(private val filesDir: File) {
    data class Recipe(val id: String, val title: String, val form: String, val json: JsonObject)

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
        val id = json.textOrNull("id") ?: error("配方缺 id")
        require(id.matches(Regex("^[a-z][a-z0-9-]{1,63}$"))) { "配方 id 不合法：$id" }
        require(json.textOrNull("title")?.isNotBlank() == true) { "配方缺 title" }
        require(json["refs"] != null) { "配方缺 refs" }
        require(json["output_presets"] != null) { "配方缺 output_presets" }
        dir().mkdirs()
        AtomicFiles.writeText(File(dir(), "$id.json"), json.toString())
        return Recipe(
            id = id,
            title = json.textOrNull("title").orEmpty(),
            form = json.textOrNull("form").orEmpty(),
            json = json
        )
    }

    fun delete(id: String): Boolean = File(dir(), "$id.json").delete()

    companion object {
        /** 组装一个最小可编译的 nf-recipe/1（引用既有 pack/graph/spec；不复制结构）。 */
        fun build(
            id: String,
            title: String,
            form: String,
            packId: String,
            packVersion: String,
            graphId: String,
            graphVersion: String,
            specId: String,
            specVersion: String,
            presets: List<String> = listOf("longform")
        ): JsonObject = buildJsonObject {
            put("schema", "nf-recipe/1")
            put("id", id)
            put("version", "1.0.0")
            put("title", title)
            put("form", form)
            put("refs", buildJsonObject {
                put("pack", buildJsonObject { put("id", packId); put("version", packVersion) })
                put("graph", buildJsonObject { put("id", graphId); put("version", graphVersion) })
                put("spec", buildJsonObject { put("id", specId); put("version", specVersion) })
            })
            put("output_presets", JsonArray(presets.map { JsonPrimitive(it) }))
        }
    }
}
