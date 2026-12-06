package dev.ninfenz.mobile.data

import java.io.File

/** 一条对账结果：产物文件名 + 是否与 manifest 一致 + 可读说明。 */
data class ExportAuditRow(val file: String, val ok: Boolean, val detail: String)

/**
 * F12 导出对账（v3 §5.5/§9.1-6）：导出后用 manifest 逐文件复核 bytes/sha256。
 *
 * 只在有 manifest 与落点时执行；文件名必须落在本次导出目录内（拒绝 ../ 逃逸），
 * 不一致就明说哪一件、差在哪，不把失败藏起来。
 */
object ExportAudit {
    fun verify(run: ExportRun): List<ExportAuditRow> {
        val manifest = run.manifest?.takeIf { it.isNotBlank() } ?: return emptyList()
        val dir = run.outDir?.takeIf { it.isNotBlank() }?.let { File(it) } ?: return emptyList()
        val root = runCatching { dir.canonicalFile }.getOrNull() ?: return emptyList()
        return run.artifacts.filter { it.status == "ok" }.flatMap { artifact ->
            artifact.files.map { name ->
                val file = File(root, name)
                val canonical = runCatching { file.canonicalFile }.getOrNull()
                if (canonical == null || !canonical.path.startsWith(root.path + File.separator)) {
                    ExportAuditRow(name, false, "产物路径越界，拒绝校验")
                } else {
                    val result = ExportVerifier.verify(canonical, manifest)
                    ExportAuditRow(name, result.ok, result.message)
                }
            }
        }
    }

    fun passed(rows: List<ExportAuditRow>): Int = rows.count { it.ok }
}
