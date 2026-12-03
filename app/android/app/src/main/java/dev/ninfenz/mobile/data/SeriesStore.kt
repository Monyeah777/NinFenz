package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** B5 系列落盘：`files/series/<id>.json`（nf-series/1）。 */
class SeriesStore(private val filesDir: File) {
    data class Series(val id: String, val title: String, val jobs: Int, val json: JsonObject)

    private fun dir(): File = File(filesDir, "series")

    fun list(): List<Series> {
        val files = dir().listFiles { f -> f.isFile && f.name.endsWith(".json") } ?: return emptyList()
        return files.sortedBy { it.name }.mapNotNull { f ->
            runCatching { parse(Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject) }.getOrNull()
        }
    }

    fun get(id: String): Series? = list().firstOrNull { it.id == id }

    fun save(json: JsonObject): Series {
        val series = parse(json) ?: error("系列缺 id")
        dir().mkdirs()
        AtomicFiles.writeText(File(dir(), "${series.id}.json"), json.toString())
        return series
    }

    fun delete(id: String): Boolean = File(dir(), "$id.json").delete()

    private fun parse(obj: JsonObject): Series? {
        val id = obj["id"]?.jsonPrimitive?.contentOrNull ?: return null
        return Series(
            id = id,
            title = obj["title"]?.jsonPrimitive?.contentOrNull ?: id,
            jobs = (obj["jobs"] as? JsonArray)?.size ?: 0,
            json = obj
        )
    }
}
