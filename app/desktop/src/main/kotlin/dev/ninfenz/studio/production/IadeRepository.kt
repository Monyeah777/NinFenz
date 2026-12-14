package dev.ninfenz.studio.production

import java.io.File
import java.sql.Connection
import java.sql.DriverManager
import java.time.Instant

data class IadeBlockHistory(
    val id: Long,
    val blockId: String,
    val oldText: String,
    val createdAt: String,
)

data class IadeSearchHit(
    val block: IadeBlock,
    val documentId: String,
    val documentName: String,
)

data class IadeDocumentMeta(
    val id: String,
    val sourceId: String,
    val name: String,
    val textDigest: String,
    val createdAt: String,
)

/**
 * 本地 IADE 索引（SQLite + FTS5）。
 *
 * 只存元数据/块/标注；正文在 CAS。所有写操作走事务。
 */
class IadeRepository(home: File) : AutoCloseable {
    private val dbFile = File(File(home, "iade"), "index.sqlite")
    private val db: Connection

    init {
        dbFile.parentFile.mkdirs()
        Class.forName("org.sqlite.JDBC")
        db = DriverManager.getConnection("jdbc:sqlite:" + dbFile.absolutePath)
        db.createStatement().use { st ->
            st.execute("PRAGMA journal_mode=WAL")
            st.execute("PRAGMA foreign_keys=ON")
            st.execute("CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, name TEXT NOT NULL, digest TEXT NOT NULL, text_digest TEXT NOT NULL, license_status TEXT NOT NULL DEFAULT 'needs-review', tier TEXT NOT NULL DEFAULT 'C', imported_at TEXT NOT NULL, license TEXT NOT NULL DEFAULT 'unknown')")
            st.execute("CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY, source_id TEXT NOT NULL, name TEXT NOT NULL, text_digest TEXT NOT NULL, created_at TEXT NOT NULL)")
            st.execute("CREATE TABLE IF NOT EXISTS blocks(id TEXT PRIMARY KEY, document_id TEXT NOT NULL, ordinal INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, anchor TEXT NOT NULL, content_digest TEXT NOT NULL, level INTEGER NOT NULL DEFAULT 0)")
            st.execute("CREATE TABLE IF NOT EXISTS annotations(id TEXT PRIMARY KEY, document_id TEXT NOT NULL, block_id TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'candidate', created_at TEXT NOT NULL)")
            st.execute("CREATE TABLE IF NOT EXISTS block_history(id INTEGER PRIMARY KEY AUTOINCREMENT, block_id TEXT NOT NULL, document_id TEXT NOT NULL, old_text TEXT NOT NULL, created_at TEXT NOT NULL)")
            st.execute("CREATE TABLE IF NOT EXISTS iade_tombstones(kind TEXT NOT NULL, id TEXT NOT NULL, deleted_at TEXT NOT NULL, PRIMARY KEY(kind,id))")
            runCatching { st.execute("ALTER TABLE blocks ADD COLUMN level INTEGER NOT NULL DEFAULT 0") }
            runCatching { st.execute("ALTER TABLE sources ADD COLUMN license TEXT NOT NULL DEFAULT 'unknown'") }
            st.execute("CREATE VIRTUAL TABLE IF NOT EXISTS blocks_fts USING fts5(block_id UNINDEXED, text)")
        }
        migrateLegacyBlockIds()
    }

    private fun migrateLegacyBlockIds() {
        val rows = db.prepareStatement("SELECT id,document_id,ordinal FROM blocks").use { ps ->
            ps.executeQuery().use { rs ->
                buildList { while (rs.next()) add(Triple(rs.getString(1), rs.getString(2), rs.getInt(3))) }
            }
        }
        for ((oldId, docId, ordinal) in rows) {
            val newId = "b_" + docId.take(8) + "-" + (ordinal + 1)
            if (oldId == newId) continue
            val previous = db.autoCommit
            db.autoCommit = false
            try {
                db.prepareStatement("UPDATE blocks SET id=? WHERE id=?").use { ps -> ps.setString(1, newId); ps.setString(2, oldId); ps.executeUpdate() }
                db.prepareStatement("UPDATE blocks_fts SET block_id=? WHERE block_id=?").use { ps -> ps.setString(1, newId); ps.setString(2, oldId); ps.executeUpdate() }
                db.prepareStatement("UPDATE annotations SET block_id=? WHERE block_id=?").use { ps -> ps.setString(1, newId); ps.setString(2, oldId); ps.executeUpdate() }
                db.prepareStatement("UPDATE block_history SET block_id=? WHERE block_id=?").use { ps -> ps.setString(1, newId); ps.setString(2, oldId); ps.executeUpdate() }
                db.commit()
            } catch (e: Exception) {
                db.rollback()
            } finally {
                db.autoCommit = previous
            }
        }
    }

    fun countSources(): Int = db.prepareStatement("SELECT COUNT(*) FROM sources").use { ps ->
        ps.executeQuery().use { rs -> if (rs.next()) rs.getInt(1) else 0 }
    }

    fun sources(): List<IadeSource> = db.prepareStatement("SELECT id,name,digest,text_digest,license_status,tier,imported_at,license FROM sources ORDER BY imported_at DESC").use { ps ->
        ps.executeQuery().use { rs ->
            buildList {
                while (rs.next()) add(IadeSource(
                    id = rs.getString(1), name = rs.getString(2), digest = rs.getString(3),
                    textDigest = rs.getString(4), licenseStatus = rs.getString(5),
                    tier = rs.getString(6), importedAt = rs.getString(7), license = rs.getString(8),
                ))
            }
        }
    }

    fun source(id: String): IadeSource? = sources().firstOrNull { it.id == id }

    fun documentMeta(id: String): IadeDocumentMeta? = db.prepareStatement("SELECT id,source_id,name,text_digest,created_at FROM documents WHERE id=?").use { ps ->
        ps.setString(1, id)
        ps.executeQuery().use { rs ->
            if (!rs.next()) null else IadeDocumentMeta(rs.getString(1), rs.getString(2), rs.getString(3), rs.getString(4), rs.getString(5))
        }
    }

    fun blocks(documentId: String): List<IadeBlock> = db.prepareStatement("SELECT id,kind,text,level FROM blocks WHERE document_id=? ORDER BY ordinal").use { ps ->
        ps.setString(1, documentId)
        ps.executeQuery().use { rs ->
            buildList { while (rs.next()) add(IadeBlock(rs.getString(1), rs.getString(2), rs.getString(3), rs.getInt(4))) }
        }
    }

    fun annotations(documentId: String): List<IadeAnnotation> = db.prepareStatement("SELECT id,block_id,text,created_at FROM annotations WHERE document_id=? ORDER BY created_at").use { ps ->
        ps.setString(1, documentId)
        ps.executeQuery().use { rs ->
            buildList { while (rs.next()) add(IadeAnnotation(rs.getString(1), rs.getString(2), rs.getString(3), rs.getString(4))) }
        }
    }

    fun insertImported(source: IadeSource, document: IadeDocument, documentMeta: IadeDocumentMeta, blocks: List<IadeBlock>) {
        val previous = db.autoCommit
        db.autoCommit = false
        try {
            db.prepareStatement("DELETE FROM iade_tombstones WHERE kind='document' AND id=?").use { ps -> ps.setString(1, documentMeta.id); ps.executeUpdate() }
            db.prepareStatement("INSERT OR REPLACE INTO sources(id,name,digest,text_digest,license_status,tier,imported_at,license) VALUES(?,?,?,?,?,?,?,?)").use { ps ->
                ps.setString(1, source.id); ps.setString(2, source.name); ps.setString(3, source.digest)
                ps.setString(4, source.textDigest); ps.setString(5, source.licenseStatus); ps.setString(6, source.tier)
                ps.setString(7, source.importedAt); ps.setString(8, source.license); ps.executeUpdate()
            }
            db.prepareStatement("INSERT OR REPLACE INTO documents(id,source_id,name,text_digest,created_at) VALUES(?,?,?,?,?)").use { ps ->
                ps.setString(1, documentMeta.id); ps.setString(2, documentMeta.sourceId); ps.setString(3, documentMeta.name)
                ps.setString(4, documentMeta.textDigest); ps.setString(5, documentMeta.createdAt); ps.executeUpdate()
            }
            db.prepareStatement("DELETE FROM blocks_fts WHERE block_id IN (SELECT id FROM blocks WHERE document_id=?)").use { ps -> ps.setString(1, document.id); ps.executeUpdate() }
            db.prepareStatement("DELETE FROM blocks WHERE document_id=?").use { ps -> ps.setString(1, document.id); ps.executeUpdate() }
            db.prepareStatement("INSERT INTO blocks(id,document_id,ordinal,kind,text,anchor,content_digest,level) VALUES(?,?,?,?,?,?,?,?)").use { ps ->
                for ((i, block) in blocks.withIndex()) {
                    ps.setString(1, block.id); ps.setString(2, document.id); ps.setInt(3, i)
                    ps.setString(4, block.kind); ps.setString(5, block.text); ps.setString(6, "/$i")
                    ps.setString(7, sha256(block.text.toByteArray(Charsets.UTF_8))); ps.setInt(8, block.level); ps.addBatch()
                }
                ps.executeBatch()
            }
            db.prepareStatement("INSERT INTO blocks_fts(block_id,text) VALUES(?,?)").use { ps ->
                for (block in blocks) { ps.setString(1, block.id); ps.setString(2, block.text); ps.addBatch() }
                ps.executeBatch()
            }
            db.commit()
        } catch (e: Exception) {
            db.rollback()
            throw e
        } finally {
            db.autoCommit = previous
        }
    }

    fun addAnnotation(annotation: IadeAnnotation) {
        db.prepareStatement("DELETE FROM iade_tombstones WHERE kind='annotation' AND id=?").use { ps ->
            ps.setString(1, annotation.id); ps.executeUpdate()
        }
        db.prepareStatement("INSERT OR REPLACE INTO annotations(id,document_id,block_id,kind,text,status,created_at) VALUES(?,?,?,?,?,?,?)").use { ps ->
            ps.setString(1, annotation.id); ps.setString(2, annotation.documentId); ps.setString(3, annotation.blockId)
            ps.setString(4, annotation.kind); ps.setString(5, annotation.text); ps.setString(6, "candidate")
            ps.setString(7, annotation.createdAt); ps.executeUpdate()
        }
    }

    fun deleteDocument(id: String): Boolean {
        val previous = db.autoCommit
        db.autoCommit = false
        try {
            db.prepareStatement("DELETE FROM blocks_fts WHERE block_id IN (SELECT id FROM blocks WHERE document_id=?)").use { ps -> ps.setString(1, id); ps.executeUpdate() }
            db.prepareStatement("DELETE FROM annotations WHERE document_id=?").use { ps -> ps.setString(1, id); ps.executeUpdate() }
            db.prepareStatement("DELETE FROM block_history WHERE document_id=?").use { ps -> ps.setString(1, id); ps.executeUpdate() }
            db.prepareStatement("DELETE FROM blocks WHERE document_id=?").use { ps -> ps.setString(1, id); ps.executeUpdate() }
            db.prepareStatement("DELETE FROM documents WHERE id=?").use { ps -> ps.setString(1, id); ps.executeUpdate() }
            db.prepareStatement("DELETE FROM sources WHERE id=?").use { ps -> ps.setString(1, id); ps.executeUpdate() }
            db.prepareStatement("INSERT OR REPLACE INTO iade_tombstones(kind,id,deleted_at) VALUES('document',?,?)").use { ps -> ps.setString(1, id); ps.setString(2, Instant.now().toString()); ps.executeUpdate() }
            db.commit()
            return true
        } catch (e: Exception) {
            db.rollback(); throw e
        } finally {
            db.autoCommit = previous
        }
    }

    fun addTombstone(kind: String, id: String) {
        db.prepareStatement("INSERT OR REPLACE INTO iade_tombstones(kind,id,deleted_at) VALUES(?,?,?)").use { ps ->
            ps.setString(1, kind); ps.setString(2, id); ps.setString(3, Instant.now().toString()); ps.executeUpdate()
        }
    }

    fun tombstones(): List<Pair<String, String>> = db.prepareStatement("SELECT kind,id FROM iade_tombstones ORDER BY deleted_at").use { ps ->
        ps.executeQuery().use { rs -> buildList { while (rs.next()) add(rs.getString(1) to rs.getString(2)) } }
    }

    fun clearTombstones(tombstones: Set<Pair<String, String>>) {
        if (tombstones.isEmpty()) return
        db.autoCommit = false
        try {
            db.prepareStatement("DELETE FROM iade_tombstones WHERE kind=? AND id=?").use { ps ->
                for ((kind, id) in tombstones) { ps.setString(1, kind); ps.setString(2, id); ps.addBatch() }
                ps.executeBatch()
            }
            db.commit()
        } catch (e: Exception) { db.rollback(); throw e } finally { db.autoCommit = true }
    }

    fun countDocumentsByTextDigest(digest: String): Int =
        db.prepareStatement("SELECT COUNT(*) FROM documents WHERE text_digest=?").use { ps ->
            ps.setString(1, digest); ps.executeQuery().use { rs -> if (rs.next()) rs.getInt(1) else 0 }
        }

    fun updateDocumentText(id: String, textDigest: String): Boolean =
        db.prepareStatement("UPDATE documents SET text_digest=? WHERE id=?").use { ps ->
            ps.setString(1, textDigest); ps.setString(2, id); ps.executeUpdate() > 0
        }

    fun updateBlock(id: String, text: String): Boolean {
        val documentId = db.prepareStatement("SELECT document_id FROM blocks WHERE id=?").use { ps ->
            ps.setString(1, id); ps.executeQuery().use { rs -> if (rs.next()) rs.getString(1) else null }
        } ?: return false
        val previous = db.autoCommit
        db.autoCommit = false
        try {
            val oldText = db.prepareStatement("SELECT text FROM blocks WHERE id=?").use { ps ->
                ps.setString(1, id); ps.executeQuery().use { rs -> if (rs.next()) rs.getString(1) else "" }
            }
            db.prepareStatement("INSERT INTO block_history(block_id,document_id,old_text,created_at) VALUES(?,?,?,?)").use { ps ->
                ps.setString(1, id); ps.setString(2, documentId); ps.setString(3, oldText); ps.setString(4, java.time.Instant.now().toString()); ps.executeUpdate()
            }
            db.prepareStatement("DELETE FROM blocks_fts WHERE block_id=?").use { ps -> ps.setString(1, id); ps.executeUpdate() }
            db.prepareStatement("UPDATE blocks SET text=?,content_digest=? WHERE id=?").use { ps ->
                ps.setString(1, text); ps.setString(2, sha256(text.toByteArray(Charsets.UTF_8))); ps.setString(3, id); ps.executeUpdate()
            }
            db.prepareStatement("INSERT INTO blocks_fts(block_id,text) VALUES(?,?)").use { ps ->
                ps.setString(1, id); ps.setString(2, text); ps.executeUpdate()
            }
            db.commit()
            return true
        } catch (e: Exception) {
            db.rollback(); throw e
        } finally {
            db.autoCommit = previous
        }
    }

    fun blockHistory(blockId: String): List<IadeBlockHistory> =
        db.prepareStatement("SELECT id,block_id,old_text,created_at FROM block_history WHERE block_id=? ORDER BY id DESC LIMIT 20").use { ps ->
            ps.setString(1, blockId)
            ps.executeQuery().use { rs ->
                buildList { while (rs.next()) add(IadeBlockHistory(rs.getLong(1), rs.getString(2), rs.getString(3), rs.getString(4))) }
            }
        }

    fun deleteAnnotation(id: String): Boolean {
        val deleted = db.prepareStatement("DELETE FROM annotations WHERE id=?").use { ps ->
            ps.setString(1, id); ps.executeUpdate() > 0
        }
        if (deleted) addTombstone("annotation", id)
        return deleted
    }

    fun setLicense(id: String, status: String, tier: String, license: String? = null) {
        if (license == null) {
            db.prepareStatement("UPDATE sources SET license_status=?,tier=? WHERE id=?").use { ps ->
                ps.setString(1, status); ps.setString(2, tier); ps.setString(3, id); ps.executeUpdate()
            }
        } else {
            db.prepareStatement("UPDATE sources SET license_status=?,tier=?,license=? WHERE id=?").use { ps ->
                ps.setString(1, status); ps.setString(2, tier); ps.setString(3, license); ps.setString(4, id); ps.executeUpdate()
            }
        }
    }

    fun search(query: String): List<IadeBlock> = searchHits(query).map { it.block }

    fun searchHits(query: String): List<IadeSearchHit> {
        if (query.isBlank()) return emptyList()
        return db.prepareStatement("SELECT b.id,b.kind,b.text,d.id,d.name FROM blocks_fts f JOIN blocks b ON b.id=f.block_id JOIN documents d ON d.id=b.document_id WHERE blocks_fts MATCH ? LIMIT 50").use { ps ->
            ps.setString(1, query)
            runCatching {
                ps.executeQuery().use { rs ->
                    buildList {
                        while (rs.next()) add(IadeSearchHit(
                            IadeBlock(rs.getString(1), rs.getString(2), rs.getString(3)),
                            rs.getString(4), rs.getString(5)
                        ))
                    }
                }
            }.getOrDefault(emptyList())
        }
    }

    override fun close() { db.close() }

    private fun sha256(bytes: ByteArray): String =
        java.security.MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
