package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive

/**
 * A3 大纲锁：锁住某节后，拖拽/上移/下移/合并/拆分/删除/改名都不执行。
 *
 * 锁按草稿分文件存本机（`outline-locks/<draft>.json`），不进草稿 schema；
 * 坏文件当空锁（fail-closed），不影响正文与大纲落盘。
 */
class OutlineLockStore(private val filesDir: File) {

    fun file(draftId: String): File =
        File(File(filesDir, "outline-locks"), safe(draftId) + ".json")

    fun load(draftId: String): Set<String> {
        val f = file(draftId)
        if (!f.isFile) return emptySet()
        return runCatching {
            Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonArray
                .mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
                .filter { it.isNotBlank() }
                .toSet()
        }.getOrDefault(emptySet())
    }

    fun save(draftId: String, ids: Set<String>) {
        file(draftId).parentFile?.mkdirs()
        AtomicFiles.writeText(
            file(draftId),
            JsonArray(ids.sorted().map { JsonPrimitive(it) }).toString()
        )
    }

    fun toggle(draftId: String, itemId: String): Set<String> {
        val next = load(draftId).toMutableSet()
        if (!next.add(itemId)) next.remove(itemId)
        save(draftId, next)
        return next
    }

    private fun safe(id: String): String =
        id.filter { it.isLetterOrDigit() || it == '_' || it == '-' }.ifBlank { "draft" }
}
