package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.security.MessageDigest
import java.time.Instant
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/**
 * P3/P4 发布门禁：只把已签名且许可 cleared 的资产放进目录。
 * UNSIGNED / needs-review / licensed-only 全部 blocked，不静默发布。
 */
class IadeCatalogService(
    private val home: File,
    private val signing: IadeSigningService = IadeSigningService(home),
) {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }

    fun build(): CoreResponse {
        val assetsDir = File(File(home, "iade"), "assets")
        val included = mutableListOf<JsonObject>()
        var blocked = 0
        assetsDir.listFiles { f -> f.isDirectory }?.forEach { dir ->
            val manifestFile = File(dir, "manifest.json")
            if (!manifestFile.isFile) return@forEach
            val manifest = runCatching {
                json.parseToJsonElement(manifestFile.readText(Charsets.UTF_8)) as JsonObject
            }.getOrNull() ?: return@forEach
            val signature = manifest["signature"]?.jsonPrimitive?.content ?: ""
            val license = manifest["license"]?.jsonPrimitive?.content ?: "unknown"
            val licenseStatus = manifest["license_status"]?.jsonPrimitive?.content ?: license
            val files = manifest["files"] as? JsonArray ?: JsonArray(emptyList())
            val contentOk = files.all { row ->
                val obj = row as? JsonObject ?: return@all false
                val path = obj["path"]?.jsonPrimitive?.content ?: return@all false
                val digest = obj["digest"]?.jsonPrimitive?.content ?: return@all false
                val file = File(dir, path)
                file.isFile && sha256(file.readBytes()) == digest
            }
            var signatureOk = false
            if (signature.isNotBlank() && signature != "UNSIGNED") {
                val publicKey = manifest["public_key"]?.jsonPrimitive?.content ?: ""
                val payload = JsonObject(manifest.filterKeys {
                    it !in setOf("signature", "public_key", "signature_alg", "signed_at")
                })
                signatureOk = publicKey.isNotBlank() &&
                    signing.verify(payload.toString().toByteArray(Charsets.UTF_8), signature, publicKey)
            }
            if (!signatureOk || licenseStatus != "cleared" || !contentOk) {
                blocked++
                return@forEach
            }
            included += buildJsonObject {
                put("id", manifest["id"]?.jsonPrimitive?.content ?: dir.name)
                put("digest", manifest["digest"]?.jsonPrimitive?.content ?: "")
                put("license", license)
                put("license_status", licenseStatus)
                put("title", manifest["title"]?.jsonPrimitive?.content ?: dir.name)
            }
        }
        val payload = buildJsonObject {
            put("schema", "nf-iade-catalog/1")
            put("generated_at", Instant.now().toString())
            putJsonArray("assets") { included.forEach { add(it) } }
        }
        val signature = signing.sign(payload.toString().toByteArray(Charsets.UTF_8))
        val catalog = buildJsonObject {
            for ((k, v) in payload) put(k, v)
            put("public_key", signing.publicKeyBase64())
            put("fingerprint", signing.fingerprint())
            put("signature", signature)
        }
        val root = File(home, "iade")
        root.mkdirs()
        File(root, "catalog.json").writeText(json.encodeToString(JsonObject.serializer(), catalog), Charsets.UTF_8)
        return CoreResponse.ok(buildJsonObject {
            put("schema", "nf-iade-catalog/1")
            put("included", included.size)
            put("blocked", blocked)
        })
    }

    fun export(outDir: File): CoreResponse {
        val built = build()
        if (!built.ok) return built
        val local = File(File(home, "iade"), "catalog.json")
        if (!local.isFile) return CoreResponse.failure("NF-E-002", "本地目录不存在", "先生成目录", 1)
        outDir.mkdirs()
        local.copyTo(File(outDir, "catalog.json"), overwrite = true)
        return built
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
