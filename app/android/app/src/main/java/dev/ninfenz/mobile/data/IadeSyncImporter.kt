package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive

/** 导入桌面导出的 nf-iade-sync/1：文档 + 标注；不覆盖已存在文档。 */
class IadeSyncImporter(private val store: IadeSourceStore) {
    private val json = Json { ignoreUnknownKeys = true }

    fun import(file: File): Pair<Int, String?> {
        if (!file.isFile) return 0 to "同步包不存在"
        if (file.length() > 20L * 1024 * 1024) return 0 to "同步包超过 20MB"
        val root = runCatching { json.parseToJsonElement(file.readText(Charsets.UTF_8)) as JsonObject }.getOrNull()
            ?: return 0 to "同步包解析失败"
        if (root["schema"]?.jsonPrimitive?.content != "nf-iade-sync/1") return 0 to "同步包 schema 不对"
        var count = 0
        for (row in ((root["documents"] as? JsonArray) ?: JsonArray(emptyList())).take(200)) {
            val obj = row as? JsonObject ?: continue
            val id = obj["id"]?.jsonPrimitive?.content ?: continue
            val name = obj["name"]?.jsonPrimitive?.content ?: "桌面资料"
            val text = obj["text"]?.jsonPrimitive?.content ?: continue
            val (doc, error) = store.importBundle(id, name, text)
            if (error != null) return count to error
            if (doc != null) count++
            val existing = store.annotations(id).map { it.blockId + "\u0000" + it.text }.toSet()
            for (annotation in (obj["annotations"] as? JsonArray) ?: JsonArray(emptyList())) {
                val a = annotation as? JsonObject ?: continue
                val blockId = a["block_id"]?.jsonPrimitive?.content ?: continue
                val body = a["text"]?.jsonPrimitive?.content ?: continue
                if ((blockId + "\u0000" + body) in existing) continue
                store.addAnnotation(id, blockId, body)
            }
        }
        return count to null
    }
}
