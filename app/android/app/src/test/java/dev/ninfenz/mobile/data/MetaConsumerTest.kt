package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class MetaConsumerTest {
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

    private fun pack(): JsonObject = buildJsonObject {
        put("schema", "nf-meta-pack/1")
        put("id", "mpk-demo")
        put("version", "1.0.0")
        put("created_at", "2026-12-06T00:00:00Z")
        put("items", kotlinx.serialization.json.JsonArray(listOf(
            item("block", blockSpec, blockDigest),
            item("transform", transformSpec, transformDigest)
        )))
    }

    private fun item(kind: String, text: String, digest: String): JsonObject = buildJsonObject {
        val doc = spec(text)
        put("kind", kind)
        put("id", doc["id"]!!.jsonPrimitive.content)
        put("version", doc["version"]!!.jsonPrimitive.content)
        put("digest", digest)
        put("spec", doc)
        put("compiled", buildJsonObject { put("schema", "x/1") })
    }

    private fun registry(): MetaRegistry {
        val reg = MetaRegistry(tmp.root)
        reg.importPack(pack())
        return reg
    }

    @Test
    fun expandsCustomBlockToBuiltinBlocks() {
        val draft = Json.parseToJsonElement(
            """{"schema":"nf-draft/1","id":"d_x","title":"t","lang":"zh","blocks":[{"id":"b_1","type":"case-card","title":"案例 A","text":"正文"}],"digest":"${"0".repeat(64)}"}"""
        ).jsonObject
        val expanded = MetaBlockExpander.expand(draft, registry())
        val blocks = expanded["blocks"]!!.jsonArray
        assertEquals(listOf("heading", "paragraph", "quote"), blocks.map { it.jsonObject["type"]!!.jsonPrimitive.content })
        assertTrue(blocks[0].jsonObject["text"]!!.jsonPrimitive.content.contains("案例 A"))
        assertEquals(2, blocks[0].jsonObject["level"]!!.jsonPrimitive.content.toInt())
    }

    @Test
    fun insertsCustomBlockForEditorPalette() {
        val spec = spec(blockSpec)
        val blocks = MetaBlockExpander.blocksFor(spec, mapOf("title" to "案例 A", "text" to "正文", "source" to "访谈"))
        assertEquals(listOf("heading", "paragraph", "quote"), blocks.map { it["type"]!!.jsonPrimitive.content })
        val existing = listOf(spec("""{"id":"b_1","type":"paragraph","text":"前文"}"""))
        val inserted = MetaBlockExpander.insert(existing, spec, mapOf("title" to "案例 B", "text" to "正文"), 1)
        assertEquals(1 + blocks.size, inserted.size)
        assertEquals("b_1", inserted[0]["id"]!!.jsonPrimitive.content)
        assertTrue(inserted[1]["text"]!!.jsonPrimitive.content.contains("案例 B"))
    }

    @Test
    fun transformRunnerProducesSuggestion() {
        val spec = spec(transformSpec)
        val result = MetaTransformRunner.apply(spec, "这个事儿挺好的，咱们得再研究。")
        assertEquals("该事项挺好的，我们得再研究。", result.text)
        assertTrue(result.ok)
        val suggestion = MetaTransformRunner.suggestion(spec, "d_x", "b_1", "paragraph", "这个事儿挺好的，咱们得再研究。")
        assertEquals("nf-suggestion/1", suggestion["schema"]!!.jsonPrimitive.content)
        assertEquals("tone", suggestion["kind"]!!.jsonPrimitive.content)
        assertEquals("该事项挺好的，我们得再研究。", suggestion["patch"]!!.jsonObject["block"]!!.jsonObject["text"]!!.jsonPrimitive.content)
    }

    @Test
    fun layoutSpecMapsToPrintLayout() {
        val layout = Json.parseToJsonElement(
            """{"schema":"nf-layout-spec/1","id":"lay-a4","version":"1.0.0","title":"A4","description":"d","page":{"size":"A4"},"margins":{"top":20,"bottom":20,"left":20,"right":20},"font":{"family":"Noto Serif CJK SC","size_pt":11},"line_height":160,"outputs":["screen","pdf"]}"""
        ).jsonObject
        val print = MetaLayoutSpec.toPrintLayout(layout)
        assertEquals("lay-a4", print.id)
        assertEquals(794, print.pageWidthDp)
        assertEquals(76, print.marginDp)
        assertEquals(1.0f, print.fontScale, 0.001f)
        assertEquals(1.6f, print.lineHeight, 0.001f)
        assertEquals(listOf("screen", "pdf"), MetaLayoutSpec.outputs(layout))
    }
}
