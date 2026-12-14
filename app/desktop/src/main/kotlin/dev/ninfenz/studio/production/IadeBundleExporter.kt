package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.time.Instant
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/** 桌面 → Android IADE 同步包：文档 + 标注；不传原始文件。 */
class IadeBundleExporter(private val service: IadeService) {
    private val json = Json { prettyPrint = true }

    fun export(file: File): CoreResponse {
        val docs = service.sources().take(200).mapNotNull { source ->
            service.document(source.id)?.let { doc -> source to doc }
        }
        val payload = buildJsonObject {
            put("schema", "nf-iade-sync/1")
            put("exported_at", Instant.now().toString())
            putJsonArray("documents") {
                for ((_, doc) in docs) {
                    add(buildJsonObject {
                        put("id", doc.id)
                        put("name", doc.name)
                        put("text", doc.text)
                        putJsonArray("annotations") {
                            for (annotation in service.annotations(doc.id)) {
                                add(buildJsonObject {
                                    put("id", annotation.id)
                                    put("block_id", annotation.blockId)
                                    put("kind", annotation.kind)
                                    put("text", annotation.text)
                                })
                            }
                        }
                    })
                }
            }
            putJsonArray("tombstones") {
                for ((kind, id) in service.tombstones()) {
                    add(buildJsonObject {
                        put("kind", kind)
                        put("id", id)
                    })
                }
            }
        }
        file.parentFile?.mkdirs()
        return runCatching {
            file.writeText(json.encodeToString(JsonObject.serializer(), payload), Charsets.UTF_8)
            CoreResponse.ok(buildJsonObject { put("documents", docs.size) })
        }.getOrElse { e -> CoreResponse.failure("NF-E-004", "同步包写入失败：" + (e.message ?: "unknown"), "检查路径", 2) }
    }
}
