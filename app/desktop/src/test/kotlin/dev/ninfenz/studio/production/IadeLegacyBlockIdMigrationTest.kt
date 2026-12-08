package dev.ninfenz.studio.production

import java.io.File
import java.sql.DriverManager
import org.junit.Assert.assertEquals
import org.junit.Test

class IadeLegacyBlockIdMigrationTest {
    @Test
    fun renamesLegacyBlockIdsAndReferences() {
        val home = File.createTempFile("nf-legacy-", "").apply { delete(); mkdirs() }
        val dbFile = File(File(home, "iade"), "index.sqlite").apply { parentFile.mkdirs() }
        DriverManager.getConnection("jdbc:sqlite:" + dbFile.absolutePath).use { db ->
            db.createStatement().use { st ->
                st.execute("CREATE TABLE blocks(id TEXT PRIMARY KEY, document_id TEXT NOT NULL, ordinal INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, anchor TEXT NOT NULL, content_digest TEXT NOT NULL)")
                st.execute("CREATE TABLE annotations(id TEXT PRIMARY KEY, document_id TEXT NOT NULL, block_id TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'candidate', created_at TEXT NOT NULL)")
                st.execute("CREATE VIRTUAL TABLE blocks_fts USING fts5(block_id UNINDEXED, text)")
                st.execute("INSERT INTO blocks VALUES('b1','abcdef123456',0,'paragraph','old','/0','${"a".repeat(64)}')")
                st.execute("INSERT INTO blocks_fts VALUES('b1','old')")
                st.execute("INSERT INTO annotations VALUES('a1','abcdef123456','b1','evidence','check','candidate','t')")
            }
        }
        val repo = IadeRepository(home)
        assertEquals("b_abcdef12-1", repo.blocks("abcdef123456").single().id)
        assertEquals("b_abcdef12-1", repo.annotations("abcdef123456").single().blockId)
        repo.close()
    }
}
