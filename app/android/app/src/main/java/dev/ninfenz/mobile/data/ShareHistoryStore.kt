package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * C6 V1：分享历史与「撤回上次分享」。
 *
 * 只记**本机产物**（卡片图/导出文件）：撤回时删掉那个文件并移除记录。
 * 已发出去的文本无法真正撤回——所以文本分享不提供撤回，不假装能收回。
 */
class ShareHistoryStore(
    private val filesDir: File,
    /** 分享产物目录（App 用 cache/shared）；撤回只允许删这里面的文件。 */
    private val sharedDir: File = File(filesDir, "shared"),
    private val now: () -> Long = System::currentTimeMillis,
) {

    data class Entry(val at: Long, val kind: String, val label: String, val path: String?)

    companion object {
        const val MAX = 20
        const val SCHEMA = "nf-share-history/1"
    }

    private fun file(): File = File(filesDir, "share-history.json")

    fun load(): List<Entry> {
        val f = file()
        if (!f.isFile) return emptyList()
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != SCHEMA) return emptyList()
            (root["entries"] as? kotlinx.serialization.json.JsonArray).orEmpty().mapNotNull { element ->
                val obj = element as? kotlinx.serialization.json.JsonObject ?: return@mapNotNull null
                Entry(
                    at = obj["at"]?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L,
                    kind = obj["kind"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null,
                    label = obj["label"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                    path = obj["path"]?.jsonPrimitive?.contentOrNull,
                )
            }
        }.getOrDefault(emptyList()).take(MAX)
    }

    fun record(kind: String, label: String, path: String?): Entry {
        val entry = Entry(now(), kind, label, path)
        val next = (listOf(entry) + load()).take(MAX)
        save(next)
        return entry
    }

    /** 撤回最近一次**有文件产物**的分享：删文件 + 移除该记录；返回被撤回的条目。 */
    fun undoLast(): Entry? {
        val entries = load()
        val target = entries.firstOrNull { !it.path.isNullOrBlank() } ?: return null
        val file = target.path?.let { File(it) }
        if (file != null && file.isFile && isInsideShared(file)) {
            file.delete()
        }
        save(entries - target)
        return target
    }

    /** 只删自己产物目录里的文件，绝不按记录里的任意路径删。 */
    private fun isInsideShared(file: File): Boolean {
        val root = sharedDir.canonicalFile
        return runCatching { file.canonicalFile.toPath().startsWith(root.toPath()) }.getOrDefault(false)
    }

    private fun save(entries: List<Entry>) {
        val root = buildJsonObject {
            put("schema", SCHEMA)
            put("entries", buildJsonArray {
                entries.forEach { entry ->
                    add(buildJsonObject {
                        put("at", entry.at)
                        put("kind", entry.kind)
                        put("label", entry.label)
                        entry.path?.let { put("path", it) }
                    })
                }
            })
        }
        AtomicFiles.writeText(file(), root.toString())
    }
}
