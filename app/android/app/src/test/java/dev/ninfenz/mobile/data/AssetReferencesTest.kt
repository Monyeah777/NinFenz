package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AssetReferencesTest {
    private fun draft(id: String, refs: List<String>) = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", id)
        put("blocks", JsonArray(refs.mapIndexed { index, asset ->
            buildJsonObject {
                put("id", "b_0${index + 1}")
                put("type", "image")
                put("text", "alt")
                put("source_refs", JsonArray(listOf(buildJsonObject { put("asset_id", asset) })))
            }
        }))
    }

    @Test
    fun auditFindsMissingAndReferenced() {
        val report = AssetReferences.audit(
            listOf("d1" to draft("d1", listOf("a_1", "a_missing"))),
            existing = setOf("a_1", "a_2")
        )
        assertEquals(1, report.missing.size)
        assertEquals("a_missing", report.missing.single().assetId)
        assertEquals(setOf("a_1", "a_missing"), report.referenced)
        assertFalse(report.ok)
    }

    @Test
    fun emptyDraftsAreClean() {
        val report = AssetReferences.audit(emptyList(), emptySet())
        assertTrue(report.ok)
        assertTrue(report.referenced.isEmpty())
    }
}
