package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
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
}
