package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class MetaRegistryTest {
    @get:Rule
    val tmp = TemporaryFolder()

    private val blockSpec = """
        {"schema":"nf-block-spec/1","id":"blk-case-card","version":"1.0.0","title":"案例卡","description":"d","type":"case-card","template":"## {{title}}\n\n{{text}}","fields":[],"exports":{"md":"## {{title}}\n\n{{text}}\n\n> 来源：{{source}}\n"}}
    """.trimIndent()
    private val blockDigest = "378f7ea95ae7e7a4659707c135a62e99dc93181489a962339bcf637dc8d976f1"
    private val transformSpec = """
        {"schema":"nf-transform/1","id":"tr-academic","version":"1.0.0","title":"学术","description":"d","kind":"tone","input":"selection","output":"suggestion","replacements":{"这个事儿":"该事项","咱们":"我们"},"forbid":["这个事儿","咱们"],"require":["该事项"]}
    """.trimIndent()
    private val transformDigest = "ce61fdfe39d8611500c60f71386a7efe13e015fc396e8db77ef867dbbf97916e"

    private fun spec(text: String): JsonObject = Json.parseToJsonElement(text).jsonObject

    private fun pack(vararg items: Pair<String, String>): JsonObject = buildJsonObject {
        put("schema", "nf-meta-pack/1")
        put("id", "mpk-demo")
        put("version", "1.0.0")
        put("created_at", "2026-12-06T00:00:00Z")
        put("items", kotlinx.serialization.json.JsonArray(items.map { (kind, text) ->
            buildJsonObject {
                put("kind", kind)
                put("id", spec(text)["id"]!!.toString().trim('"'))
                put("version", spec(text)["version"]!!.toString().trim('"'))
                put("digest", canonicalDigest(spec(text)))
                put("spec", spec(text))
                put("compiled", buildJsonObject { put("schema", "x/1") })
            }
        }))
    }

    @Test
    fun canonicalDigestMatchesPythonCanonical() {
        assertEquals(blockDigest, canonicalDigest(spec(blockSpec)))
        assertEquals(transformDigest, canonicalDigest(spec(transformSpec)))
    }

    @Test
    fun importsPackVerifiesDigestAndRollsBack() {
        val reg = MetaRegistry(tmp.root)
        assertEquals(2, reg.importPack(pack("block" to blockSpec, "transform" to transformSpec)))
        assertEquals("blk-case-card", reg.activeObject("block", "blk-case-card")?.id)
        assertEquals(2, reg.objects().size)

        val tampered = pack("block" to blockSpec)
        val bad = JsonObject(tampered.toMutableMap().apply {
            put("items", kotlinx.serialization.json.JsonArray(listOf(buildJsonObject {
                put("kind", "block")
                put("id", "blk-case-card")
                put("version", "1.0.0")
                put("digest", "0".repeat(64))
                put("spec", spec(blockSpec))
                put("compiled", buildJsonObject { })
            })))
        })
        var threw = false
        try {
            reg.importPack(bad)
        } catch (e: IllegalArgumentException) {
            threw = true
        }
        assertTrue(threw)
    }

    @Test
    fun rollbackMovesActiveToOlderVersion() {
        val reg = MetaRegistry(tmp.root)
        val v1 = blockSpec
        val v2 = blockSpec.replace("\"1.0.0\"", "\"1.1.0\"")
        reg.importPack(pack("block" to v1))
        reg.importPack(pack("block" to v2))
        assertEquals("1.1.0", reg.activeObject("block", "blk-case-card")?.version)
        val rolled = reg.rollback("block", "blk-case-card")
        assertEquals("1.0.0", rolled?.version)
    }

    @Test
    fun removeLastVersionClearsActive() {
        val reg = MetaRegistry(tmp.root)
        reg.importPack(pack("block" to blockSpec))
        assertEquals(1, reg.remove("block", "blk-case-card"))
        assertNull(reg.activeObject("block", "blk-case-card"))
    }
}
