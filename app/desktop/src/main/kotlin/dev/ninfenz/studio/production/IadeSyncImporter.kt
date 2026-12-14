package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.buildJsonObject

/** 导入 Android 导出的 nf-iade-sync/1：文档 + 标注；不覆盖已有文档。 */
class IadeSyncImporter(private val service: IadeService) {
    private val json = Json { ignoreUnknownKeys = true }

    fun import(file: File): CoreResponse {
        if (!file.isFile) return CoreResponse.failure("NF-E-004", "同步包不存在", "重新选择", 2)
        if (file.length() > 20L * 1024 * 1024) return CoreResponse.failure("NF-E-004", "同步包超过 20MB", "拆分导出", 2)
        val root = runCatching { json.parseToJsonElement(file.readText(Charsets.UTF_8)) as JsonObject }.getOrNull()
            ?: return CoreResponse.failure("NF-E-002", "同步包解析失败", "检查 JSON", 1)
        if (root["schema"]?.jsonPrimitive?.content != "nf-iade-sync/1") {
            return CoreResponse.failure("NF-E-003", "同步包 schema 不对", "需要 nf-iade-sync/1", 2)
        }
        val documentTombstones = mutableSetOf<String>()
        val annotationTombstones = mutableSetOf<String>()
        for (row in (root["tombstones"] as? JsonArray) ?: JsonArray(emptyList())) {
            val obj = row as? JsonObject ?: continue
            val kind = obj["kind"]?.jsonPrimitive?.content ?: continue
            val id = obj["id"]?.jsonPrimitive?.content ?: continue
            if (kind == "document") {
                documentTombstones.add(id)
                val doc = service.document(id)
                if (doc != null) service.deleteDocument(doc) else service.addTombstone("document", id)
            } else if (kind == "annotation") {
                annotationTombstones.add(id)
                if (!service.deleteAnnotation(id)) service.addTombstone("annotation", id)
            }
        }
        var docs = 0
        var annotations = 0
        for (row in ((root["documents"] as? JsonArray) ?: JsonArray(emptyList())).take(200)) {
            val obj = row as? JsonObject ?: continue
            val id = obj["id"]?.jsonPrimitive?.content ?: continue
            if (id in documentTombstones) continue
            val name = obj["name"]?.jsonPrimitive?.content ?: "Android 资料"
            val text = obj["text"]?.jsonPrimitive?.content ?: continue
            val response = service.importTextBundle(id, name, text)
            if (!response.ok) return response
            docs++
            val existing = service.annotations(id).map { it.blockId + "\u0000" + it.text }.toSet()
            for (annotation in (obj["annotations"] as? JsonArray) ?: JsonArray(emptyList())) {
                val a = annotation as? JsonObject ?: continue
                val annotationId = a["id"]?.jsonPrimitive?.content
                if (annotationId != null && annotationId in annotationTombstones) continue
                val blockId = a["block_id"]?.jsonPrimitive?.content ?: continue
                val body = a["text"]?.jsonPrimitive?.content ?: continue
                if ((blockId + "\u0000" + body) in existing) continue
                if (service.addAnnotation(id, blockId, body, a["kind"]?.jsonPrimitive?.content ?: "evidence")) annotations++
            }
        }
        return CoreResponse.ok(buildJsonObject { put("documents", docs); put("annotations", annotations) })
    }
}
