package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * A1 V2：导入离线队列（失败批次落盘，跨重启可重试）。
 *
 * 只存 uri/名字/失败原因，不存正文；上限 [MAX] 条、坏文件跳过。
 * 注意：SAF uri 的读权限可能随进程回收失效，重试失败时需用户重新选择文件（不伪造成功）。
 */
class ImportQueueStore(private val filesDir: File, private val now: () -> Long = System::currentTimeMillis) {
    data class Entry(val uri: String, val name: String, val error: String, val at: Long)

    companion object {
        const val MAX = 30
        const val SCHEMA = "nf-import-queue/1"
    }

    private fun file(): File = File(filesDir, "import-queue.json")

    fun load(): List<Entry> {
        val f = file()
        if (!f.isFile) return emptyList()
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != SCHEMA) return emptyList()
            (root["items"] as? JsonArray).orEmpty().mapNotNull { element ->
                val obj = element as? JsonObject ?: return@mapNotNull null
                Entry(
                    uri = obj["uri"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null,
                    name = obj["name"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                    error = obj["error"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                    at = obj["at"]?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L,
                )
            }
        }.getOrDefault(emptyList())
    }

    fun save(entries: List<Entry>) {
        val kept = entries.filter { it.uri.isNotBlank() }.take(MAX)
        val root = buildJsonObject {
            put("schema", SCHEMA)
            put("items", JsonArray(kept.map { entry ->
                buildJsonObject {
                    put("uri", entry.uri)
                    put("name", entry.name)
                    put("error", entry.error)
                    put("at", if (entry.at > 0) entry.at else now())
                }
            }))
        }
        AtomicFiles.writeText(file(), root.toString())
    }

    fun replace(uris: List<Pair<String, String>>, errors: List<String?>) {
        val entries = uris.mapIndexedNotNull { index, (uri, name) ->
            val error = errors.getOrNull(index)
            if (error == null) null else Entry(uri, name, error, now())
        }
        if (entries.isEmpty()) {
            file().delete()
        } else {
            save(entries)
        }
    }

    fun clear() {
        val f = file()
        if (f.isFile) f.delete()
    }
}
