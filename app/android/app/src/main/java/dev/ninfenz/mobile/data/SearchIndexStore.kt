package dev.ninfenz.mobile.data

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

/** SQLite FTS5 搜索索引；FTS5 不可用时自动回退普通表 LIKE。 */
class SearchIndexStore(
    context: Context,
    dbName: String = "search-index.db"
) {
    private val helper = object : SQLiteOpenHelper(context, dbName, null, 2) {
        override fun onCreate(db: SQLiteDatabase) {
            db.execSQL("CREATE TABLE hits_flat (kind TEXT,title TEXT,detail TEXT,pack_id TEXT,pack_version TEXT,project_id TEXT,body TEXT,draft_id TEXT)")
            ftsAvailable = runCatching {
                db.execSQL("CREATE VIRTUAL TABLE hits_fts USING fts5(kind,title,detail,pack_id,pack_version,project_id,body,draft_id)")
            }.isSuccess
        }

        override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
            db.execSQL("DROP TABLE IF EXISTS hits_fts")
            db.execSQL("DROP TABLE IF EXISTS hits_flat")
            onCreate(db)
        }
    }

    @Volatile
    private var ftsAvailable: Boolean = true

    fun rebuild(hits: List<SearchHit>) {
        val db = helper.writableDatabase
        db.beginTransaction()
        try {
            db.delete("hits_flat", null, null)
            runCatching { db.delete("hits_fts", null, null) }
            db.execSQL("CREATE TABLE IF NOT EXISTS index_meta (kind TEXT PRIMARY KEY, digest TEXT)")
            db.delete("index_meta", null, null)
            insertRows(db, hits)
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    /**
     * D2 增量刷新：按 kind 算摘要，摘要没变的 kind 不重写；只替换变化的 kind。
     * 返回是否真的写了库（全量未变时 false，调用方无需刷新结果）。
     */
    fun refresh(hits: List<SearchHit>): Boolean {
        val db = helper.writableDatabase
        db.execSQL("CREATE TABLE IF NOT EXISTS index_meta (kind TEXT PRIMARY KEY, digest TEXT)")
        var changed = false
        db.beginTransaction()
        try {
            hits.groupBy { it.kind }.forEach { (kind, group) ->
                val digest = digestOf(group)
                val old = db.rawQuery(
                    "SELECT digest FROM index_meta WHERE kind=?",
                    arrayOf(kind.name)
                ).use { cursor -> if (cursor.moveToFirst()) cursor.getString(0) else null }
                if (old == digest) return@forEach
                db.delete("hits_flat", "kind=?", arrayOf(kind.name))
                if (ftsAvailable) runCatching { db.delete("hits_fts", "kind=?", arrayOf(kind.name)) }
                insertRows(db, group)
                db.execSQL(
                    "INSERT OR REPLACE INTO index_meta(kind,digest) VALUES(?,?)",
                    arrayOf(kind.name, digest)
                )
                changed = true
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
        return changed
    }

    private fun insertRows(db: SQLiteDatabase, hits: List<SearchHit>) {
        for (hit in hits) {
            val values = ContentValues().apply {
                put("kind", hit.kind.name)
                put("title", hit.title)
                put("detail", hit.detail)
                put("pack_id", hit.packId)
                put("pack_version", hit.packVersion)
                put("project_id", hit.projectId)
                put("body", hit.body)
                put("draft_id", hit.draftId)
            }
            db.insert("hits_flat", null, values)
            if (ftsAvailable) runCatching { db.insert("hits_fts", null, values) }
        }
    }

    private fun digestOf(hits: List<SearchHit>): String {
        val md = java.security.MessageDigest.getInstance("SHA-256")
        hits.sortedWith(compareBy({ it.kind.name }, { it.title }, { it.detail })).forEach { hit ->
            md.update(hit.kind.name.toByteArray())
            md.update(0)
            md.update(hit.title.toByteArray())
            md.update(0)
            md.update(hit.detail.toByteArray())
            md.update(0)
            md.update(hit.body.toByteArray())
            md.update(0)
            md.update((hit.draftId ?: "").toByteArray())
            md.update(0)
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    fun search(query: String, limit: Int = 200): List<SearchHit> {
        if (query.isBlank()) return emptyList()
        val db = helper.readableDatabase
        if (ftsAvailable) {
            val safe = query.replace("\"", "").trim()
            if (safe.isNotEmpty()) {
                runCatching {
                    db.rawQuery(
                        "SELECT kind,title,detail,pack_id,pack_version,project_id,body,draft_id FROM hits_fts WHERE hits_fts MATCH ? LIMIT ?",
                        arrayOf(safe + "*", limit.toString())
                    ).use { readAll(it) }
                }.getOrNull()?.let { return it }
            }
        }
        val like = "%" + query.trim() + "%"
        return db.rawQuery(
            "SELECT kind,title,detail,pack_id,pack_version,project_id,body,draft_id FROM hits_flat WHERE title LIKE ? OR detail LIKE ? OR body LIKE ? LIMIT ?",
            arrayOf(like, like, like, limit.toString())
        ).use { readAll(it) }
    }

    private fun readAll(cursor: Cursor): List<SearchHit> {
        val out = mutableListOf<SearchHit>()
        while (cursor.moveToNext()) {
            val kind = runCatching { SearchKind.valueOf(cursor.getString(0)) }.getOrDefault(SearchKind.PROJECT)
            out += SearchHit(
                kind = kind,
                title = cursor.getString(1).orEmpty(),
                detail = cursor.getString(2).orEmpty(),
                packId = cursor.getString(3),
                packVersion = cursor.getString(4),
                projectId = cursor.getString(5),
                body = cursor.getString(6).orEmpty(),
                draftId = cursor.getString(7)
            )
        }
        return out
    }

    fun close() = helper.close()
}
