package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.security.MessageDigest
import java.time.Instant
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/**
 * P3 首片：把选中的块打包成本地资产 manifest + content.md。
 * 当前 sign 字段显式为 UNSIGNED；签名/发布门禁在后续步骤。
 */
class IadeAssetService(
    private val home: File,
    private val iade: IadeService,
    private val signing: IadeSigningService = IadeSigningService(home),
) {
    private val json = Json { prettyPrint = true }

    fun create(document: IadeDocument, blocks: List<IadeBlock>, outDir: File): CoreResponse {
        if (blocks.isEmpty()) return CoreResponse.failure("NF-E-003", "没有选中的块", "先选块", 2)
        val content = "# " + document.name + "\n\n" + blocks.joinToString("\n\n") { it.text }
        val contentDigest = sha256(content.toByteArray(Charsets.UTF_8))
        val id = "as_" + contentDigest.take(16)
        val source = iade.source(document.id)
        val payload = buildJsonObject {
            put("schema", "nf-iade-asset/1")
            put("id", id)
            put("version", "0.1.0")
            put("kind", "report")
            put("title", document.name)
            putJsonArray("source_ids") { add(kotlinx.serialization.json.JsonPrimitive(document.id)) }
            putJsonArray("files") {
                add(buildJsonObject {
                    put("path", "content.md")
                    put("digest", contentDigest)
                })
            }
            put("license", source?.license ?: "unknown")
            put("license_status", source?.licenseStatus ?: "needs-review")
            put("digest", contentDigest)
            put("created_at", Instant.now().toString())
        }
        val signature = signing.sign(payload.toString().toByteArray(Charsets.UTF_8))
        val manifest = buildJsonObject {
            for ((k, v) in payload) put(k, v)
            put("signature_alg", "Ed25519")
            put("public_key", signing.publicKeyBase64())
            put("signed_at", Instant.now().toString())
            put("signature", signature)
        }
        val dir = File(File(File(home, "iade"), "assets"), id)
        dir.mkdirs()
        File(dir, "content.md").writeText(content, Charsets.UTF_8)
        File(dir, "manifest.json").writeText(json.encodeToString(kotlinx.serialization.json.JsonObject.serializer(), manifest), Charsets.UTF_8)
        return CoreResponse.ok(manifest)
    }

    fun verify(manifestFile: File): CoreResponse {
        if (!manifestFile.isFile) return CoreResponse.failure("NF-E-004", "manifest 不存在", "选择 manifest.json", 2)
        val manifest = runCatching {
            json.parseToJsonElement(manifestFile.readText(Charsets.UTF_8)) as JsonObject
        }.getOrNull() ?: return CoreResponse.failure("NF-E-002", "manifest 解析失败", "检查 JSON", 1)
        val dir = manifestFile.parentFile
        val files = manifest["files"] as? JsonArray ?: JsonArray(emptyList())
        for (row in files) {
            val obj = row as? JsonObject ?: continue
            val path = obj["path"]?.jsonPrimitive?.content ?: continue
            val digest = obj["digest"]?.jsonPrimitive?.content ?: continue
            val file = File(dir, path)
            if (!file.isFile || sha256(file.readBytes()) != digest) {
                return CoreResponse.failure("NF-E-003", "资产内容摘要不符：$path", "重新打包", 1)
            }
        }
        val signature = manifest["signature"]?.jsonPrimitive?.content ?: ""
        val publicKey = manifest["public_key"]?.jsonPrimitive?.content ?: ""
        val signed = signature.isNotBlank() && signature != "UNSIGNED" && publicKey.isNotBlank()
        if (signed) {
            val payload = kotlinx.serialization.json.JsonObject(manifest.filterKeys {
                it !in setOf("signature", "public_key", "signature_alg", "signed_at")
            })
            if (!signing.verify(payload.toString().toByteArray(Charsets.UTF_8), signature, publicKey)) {
                return CoreResponse.failure("NF-E-003", "资产签名校验失败", "内容或签名被篡改", 1)
            }
        }
        return CoreResponse.ok(buildJsonObject { put("signed", signed); put("id", manifest["id"]?.jsonPrimitive?.content ?: "") })
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
