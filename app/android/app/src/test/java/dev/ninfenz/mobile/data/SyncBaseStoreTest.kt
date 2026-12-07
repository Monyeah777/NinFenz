package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncBaseStoreTest {
    @Test
    fun roundtripsProjectPayload() {
        val dir = File.createTempFile("nf-sync-base-", "").apply { delete(); mkdirs() }
        val store = SyncBaseStore(dir)
        store.save(listOf(buildJsonObject {
            put("kind", "project")
            put("id", "demo-project")
            put("digest", "a".repeat(64))
            put("payload", buildJsonObject { put("schema", "nf-project/1") })
        }))
        assertTrue(File(dir, "sync-base.json").isFile)
        val loaded = store.load()
        assertTrue(loaded.size == 1)
        assertTrue(loaded.first()["payload"] != null)
    }
}
