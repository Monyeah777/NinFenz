package dev.ninfenz.studio.production

import java.io.File
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeWorkspaceMigratorTest {
    @Test
    fun migratesV0AndIsIdempotent() {
        val home = File.createTempFile("nf-iade-ws-", "").apply { delete(); mkdirs() }
        val root = File(home, "iade")
        File(root, "documents").mkdirs()
        File(root, "annotations").mkdirs()
        File(root, "index.json").writeText(
            """{"sources":[{"id":"abc","name":"a.md","digest":"abc","textDigest":"def","importedAt":"2026-12-07T00:00:00Z"}]}""",
            Charsets.UTF_8
        )
        File(root, "documents/abc.json").writeText("""{"id":"abc","name":"a.md","text":"hello"}""", Charsets.UTF_8)
        File(root, "annotations/abc.json").writeText(
            """{"annotations":[{"id":"a_1","blockId":"b1","kind":"evidence","text":"check","createdAt":"2026-12-07T00:00:00Z"}]}""",
            Charsets.UTF_8
        )
        val migrator = IadeWorkspaceMigrator(home)
        assertTrue(migrator.migrate())
        assertFalse(migrator.migrate())
        assertTrue(File(root, "index.v0.json").isFile)
        val ws = Json { ignoreUnknownKeys = true }.decodeFromString(
            IadeWorkspaceV1.serializer(), File(root, "workspace.json").readText(Charsets.UTF_8)
        )
        assertEquals("nf-iade-workspace/1", ws.schema)
        assertEquals(1, ws.sources.size)
        assertEquals(1, ws.documents.size)
        assertEquals(1, ws.annotations.size)
        assertEquals("abc", ws.annotations.single().documentId)
    }
}
