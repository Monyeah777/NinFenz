package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 本机同步基线：上次成功导入/导出后的对象（project/draft payload + asset digest）。 */
class SyncBaseStore(private val filesDir: File) {
    private val file = File(filesDir, "sync-base.json")

    fun load(): List<JsonObject> {
        if (!file.isFile) return emptyList()
        return runCatching {
            val root = Json.parseToJsonElement(file.readText(Charsets.UTF_8))
            (root as? JsonArray)?.mapNotNull { it as? JsonObject } ?: emptyList()
        }.getOrDefault(emptyList())
    }

    fun save(objects: List<JsonObject>) {
        val rows = objects.mapNotNull { obj ->
            val kind = obj["kind"]?.jsonPrimitive?.content ?: return@mapNotNull null
            val id = obj["id"]?.jsonPrimitive?.content ?: return@mapNotNull null
            val digest = obj["digest"]?.jsonPrimitive?.content ?: return@mapNotNull null
            kotlinx.serialization.json.buildJsonObject {
                put("kind", kind)
                put("id", id)
                put("digest", digest)
                if (kind != "asset") {
                    (obj["payload"] as? JsonObject)?.let { put("payload", it) }
                }
            }
        }
        filesDir.mkdirs()
        file.writeText(JsonArray(rows).toString(), Charsets.UTF_8)
    }
}
