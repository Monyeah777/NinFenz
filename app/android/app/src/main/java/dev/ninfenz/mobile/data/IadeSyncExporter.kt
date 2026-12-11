package dev.ninfenz.mobile.data

import java.io.File
import java.time.Instant
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/** Android → 桌面 IADE 同步包：文档 + 标注；不传原始文件，不上传。 */
class IadeSyncExporter(
    private val filesDir: File,
    private val store: IadeSourceStore,
) {
    private val json = Json { prettyPrint = true }

    fun export(): File? {
        val docs = store.documents().take(200)
        val payload = buildJsonObject {
            put("schema", "nf-iade-sync/1")
            put("exported_at", Instant.now().toString())
            putJsonArray("documents") {
                for (doc in docs) {
                    add(buildJsonObject {
                        put("id", doc.id)
                        put("name", doc.name)
                        put("text", doc.text)
                        putJsonArray("annotations") {
                            for (annotation in store.annotations(doc.id)) {
                                add(buildJsonObject {
                                    put("block_id", annotation.blockId)
                                    put("kind", annotation.kind)
                                    put("text", annotation.text)
                                })
                            }
                        }
                    })
                }
            }
        }
        val out = File(File(filesDir, "iade"), "sync-export.json")
        out.parentFile?.mkdirs()
        return runCatching {
            out.writeText(json.encodeToString(kotlinx.serialization.json.JsonObject.serializer(), payload), Charsets.UTF_8)
            out
        }.getOrNull()
    }
}
