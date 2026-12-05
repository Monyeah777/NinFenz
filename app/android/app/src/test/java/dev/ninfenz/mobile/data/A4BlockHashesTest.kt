package dev.ninfenz.mobile.data

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class A4BlockHashesTest {
    private fun draft(vararg texts: String) = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d1")
        put("blocks", buildJsonArray {
            texts.forEachIndexed { i, text ->
                add(buildJsonObject { put("id", "b${i + 1}"); put("type", "paragraph"); put("text", text) })
            }
        })
    }

    private suspend fun fakeDigest(block: kotlinx.serialization.json.JsonObject): String =
        block["id"].toString() + ":" + block["text"].toString()

    @Test
    fun rootChangesWhenBlockOrOrderChanges() = runBlocking {
        val a = DraftBlockHashes.leaves(draft("甲", "乙"), ::fakeDigest)
        val b = DraftBlockHashes.leaves(draft("甲", "丙"), ::fakeDigest)
        val c = DraftBlockHashes.leaves(draft("乙", "甲"), ::fakeDigest)
        assertNotEquals(DraftBlockHashes.merkleRoot(a), DraftBlockHashes.merkleRoot(b))
        assertNotEquals(DraftBlockHashes.merkleRoot(a), DraftBlockHashes.merkleRoot(c))
        assertEquals(2, a.size)
        assertTrue(DraftBlockHashes.merkleRoot(a).matches(Regex("[0-9a-f]{64}")))
    }

    @Test
    fun identicalDraftsShareRoot() = runBlocking {
        val a = DraftBlockHashes.leaves(draft("甲", "乙"), ::fakeDigest)
        val b = DraftBlockHashes.leaves(draft("甲", "乙"), ::fakeDigest)
        assertTrue(DraftBlockHashes.sameRoot(a, b))
    }
}
