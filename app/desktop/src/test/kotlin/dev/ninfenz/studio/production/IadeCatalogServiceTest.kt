package dev.ninfenz.studio.production

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeCatalogServiceTest {
    private fun sha(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it.toInt() and 0xff) }

    @Test
    fun onlySignedClearedAssetsEnterCatalog() {
        val home = File.createTempFile("nf-catalog-", "").apply { delete(); mkdirs() }
        val signing = IadeSigningService(home)
        fun asset(id: String, signed: Boolean, licenseStatus: String) {
            val dir = File(File(File(home, "iade"), "assets"), id)
            dir.mkdirs()
            val content = "content " + id
            File(dir, "content.md").writeText(content, Charsets.UTF_8)
            val digest = sha(content)
            val payload = buildJsonObject {
                put("schema", "nf-iade-asset/1")
                put("id", id)
                put("version", "0.1.0")
                put("kind", "report")
                put("title", id)
                putJsonArray("source_ids") {}
                putJsonArray("files") {
                    add(buildJsonObject { put("path", "content.md"); put("digest", digest) })
                }
                put("license", "author-owned")
                put("license_status", licenseStatus)
                put("digest", digest)
            }
            val signature = if (signed) signing.sign(payload.toString().toByteArray(Charsets.UTF_8)) else "UNSIGNED"
            val manifest = buildJsonObject {
                for ((k, v) in payload) put(k, v)
                if (signed) {
                    put("signature_alg", "Ed25519")
                    put("public_key", signing.publicKeyBase64())
                    put("signed_at", "2026-12-08T00:00:00Z")
                }
                put("signature", signature)
            }
            File(dir, "manifest.json").writeText(manifest.toString(), Charsets.UTF_8)
        }
        asset("as_unsigned", false, "cleared")
        asset("as_signed", true, "cleared")
        asset("as_review", true, "needs-review")
        val response = IadeCatalogService(home).build()
        assertTrue(response.error?.message ?: "catalog failed", response.ok)
        assertEquals("1", response.resultObject()?.get("included")?.toString())
        assertEquals("2", response.resultObject()?.get("blocked")?.toString())
        val catalog = File(home, "iade/catalog.json").readText(Charsets.UTF_8)
        assertTrue(catalog.contains("as_signed"))
        assertTrue(catalog.contains("signature"))
        assertTrue(catalog.contains("fingerprint"))
        val out = File(home, "site-catalog").apply { mkdirs() }
        assertTrue(IadeCatalogService(home).export(out).ok)
        assertTrue(File(out, "catalog.json").isFile)
        assertTrue(!catalog.contains("as_unsigned"))
    }
}
