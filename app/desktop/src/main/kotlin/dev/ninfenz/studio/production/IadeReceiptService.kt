package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.security.MessageDigest
import java.time.Instant
import java.util.UUID
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * nf-iade-receipt/1：操作/资产回执。
 * 只证明字节未被篡改；签名是本机密钥，不是第三方身份背书。
 */
class IadeReceiptService(
    private val home: File,
    private val signing: IadeSigningService = IadeSigningService(home),
) {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }
    private val dir = File(File(home, "iade"), "receipts")

    fun create(subjectDigest: String, operation: String, actor: String): CoreResponse {
        if (!subjectDigest.matches(Regex("^[0-9a-f]{64}$"))) {
            return CoreResponse.failure("NF-E-003", "subject_digest 非法", "使用 sha256", 2)
        }
        if (operation.isBlank() || actor.isBlank()) {
            return CoreResponse.failure("NF-E-003", "operation/actor 不能为空", "补充字段", 2)
        }
        val payload = buildJsonObject {
            put("schema", "nf-iade-receipt/1")
            put("id", "r_" + UUID.randomUUID().toString())
            put("subject_digest", subjectDigest)
            put("operation", operation)
            put("actor", actor)
            put("created_at", Instant.now().toString())
            put("payload_digest", sha256("$subjectDigest\n$operation\n$actor".toByteArray(Charsets.UTF_8)))
        }
        val signature = signing.sign(signingText(payload).toByteArray(Charsets.UTF_8))
        val receipt = buildJsonObject {
            for ((k, v) in payload) put(k, v)
            put("signature", signature)
        }
        dir.mkdirs()
        val id = receipt["id"]!!.jsonPrimitive.content
        File(dir, "$id.json").writeText(json.encodeToString(JsonObject.serializer(), receipt), Charsets.UTF_8)
        return CoreResponse.ok(receipt)
    }

    fun verify(receipt: JsonObject): Boolean {
        val signature = receipt["signature"]?.jsonPrimitive?.content ?: return false
        val payload = JsonObject(receipt.filterKeys { it != "signature" })
        val expected = payload["payload_digest"]?.jsonPrimitive?.content ?: return false
        val actual = sha256(
            (payload["subject_digest"]!!.jsonPrimitive.content + "\n" +
                payload["operation"]!!.jsonPrimitive.content + "\n" +
                payload["actor"]!!.jsonPrimitive.content).toByteArray(Charsets.UTF_8)
        )
        if (expected != actual) return false
        return signing.verify(signingText(payload).toByteArray(Charsets.UTF_8), signature, signing.publicKeyBase64())
    }

    private fun signingText(receipt: JsonObject): String =
        listOf("schema", "id", "subject_digest", "operation", "actor", "created_at", "payload_digest")
            .joinToString("\n") { receipt[it]?.jsonPrimitive?.content ?: "" }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
