package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class MetaCatalogTest {
    @get:Rule
    val tmp = TemporaryFolder()

    private fun item(kind: String, id: String, title: String): JsonObject {
        val spec = buildJsonObject {
            put("schema", "nf-$kind/1")
            put("id", id)
            put("version", "1.0.0")
            put("title", title)
        }
        return buildJsonObject {
            put("kind", kind)
            put("id", id)
            put("version", "1.0.0")
            put("digest", canonicalDigest(spec))
            put("spec", spec)
            put("compiled", buildJsonObject { put("schema", "x/1") })
        }
    }

    @Test
    fun listsAllKindsForProAndFiltersDailyBlocks() {
        val reg = MetaRegistry(tmp.root)
        val pack = buildJsonObject {
            put("schema", "nf-meta-pack/1")
            put("id", "mpk-demo")
            put("version", "1.0.0")
            put("created_at", "2026-12-06T00:00:00Z")
            put("items", kotlinx.serialization.json.JsonArray(listOf(
                item("block", "blk-case-card", "案例卡"),
                item("transform", "tr-academic", "学术语气"),
                item("tool", "tool-weekly", "周报工具"),
                item("skill", "skl-weekly", "周报 Skill"),
                item("eval", "eval-academic", "学术评估"),
                item("policy", "pol-pack", "Pack 写保护")
            )))
        }
        assertEquals(6, reg.importPack(pack))
        val all = MetaCatalog.proObjects(reg)
        assertEquals(6, all.size)
        assertTrue(all.any { it.title == "案例卡" && it.active })
        assertEquals(listOf("block"), MetaCatalog.dailyBlocks(reg).map { it.kind }.distinct())
        assertEquals(1, MetaCatalog.counts(reg)["block"])
        assertEquals(1, MetaCatalog.counts(reg)["policy"])
    }
}
