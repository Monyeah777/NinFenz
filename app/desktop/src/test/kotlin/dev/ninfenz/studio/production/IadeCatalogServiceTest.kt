package dev.ninfenz.studio.production

import java.io.File
import java.security.MessageDigest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeCatalogServiceTest {
    private fun sha(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it.toInt() and 0xff) }

    @Test
    fun onlySignedClearedAssetsEnterCatalog() {
        val home = File.createTempFile("nf-catalog-", "").apply { delete(); mkdirs() }
        fun asset(id: String, signature: String, license: String) {
            val dir = File(File(File(home, "iade"), "assets"), id)
            dir.mkdirs()
            val content = "content " + id
            File(dir, "content.md").writeText(content, Charsets.UTF_8)
            val digest = sha(content)
            File(dir, "manifest.json").writeText(
                """{"schema":"nf-iade-asset/1","id":"$id","version":"0.1.0","kind":"report","title":"$id","source_ids":[],"files":[{"path":"content.md","digest":"$digest"}],"license":"$license","digest":"$digest","signature":"$signature"}""",
                Charsets.UTF_8
            )
        }
        asset("as_unsigned", "UNSIGNED", "cleared")
        asset("as_signed", "sig_test", "cleared")
        asset("as_review", "sig_test", "needs-review")
        val response = IadeCatalogService(home).build()
        assertTrue(response.error?.message ?: "catalog failed", response.ok)
        assertEquals("1", response.resultObject()?.get("included")?.toString())
        assertEquals("2", response.resultObject()?.get("blocked")?.toString())
        val catalog = File(home, "iade/catalog.json").readText(Charsets.UTF_8)
        assertTrue(catalog.contains("as_signed"))
        assertTrue(!catalog.contains("as_unsigned"))
    }
}
