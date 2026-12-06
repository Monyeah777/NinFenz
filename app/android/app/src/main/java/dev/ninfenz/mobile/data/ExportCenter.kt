package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/** 一条导出产物（nf-export-preset/1 的 files[] 项）。 */
data class ExportArtifact(
    val format: String,
    val status: String,
    val files: List<String>,
    val message: String?,
    val exit: Int?
)

/** 一次交付预设导出的结果：产物 + 端上负责的平台格式 + manifest。 */
data class ExportRun(
    val preset: String,
    val draftId: String,
    val artifacts: List<ExportArtifact>,
    val platform: List<String>,
    val manifest: String?,
    /** 产物落点（绝对路径）；旧调用可缺省，缺省时不做对账。 */
    val outDir: String? = null
) {
    val ok: Int get() = artifacts.count { it.status == "ok" }
    val failed: Int get() = artifacts.count { it.status != "ok" }

    companion object {
        fun parse(result: JsonObject, draftId: String, preset: String, outDir: String? = null): ExportRun {
            val artifacts = (result["files"] as? JsonArray).orEmpty().mapNotNull { element ->
                val obj = element as? JsonObject ?: return@mapNotNull null
                val format = obj["format"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
                ExportArtifact(
                    format = format,
                    status = obj["status"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                    files = (obj["files"] as? JsonArray).orEmpty()
                        .mapNotNull { it.jsonPrimitive.contentOrNull },
                    message = obj["message"]?.jsonPrimitive?.contentOrNull,
                    exit = obj["exit"]?.jsonPrimitive?.contentOrNull?.toIntOrNull()
                )
            }
            return ExportRun(
                preset = preset,
                draftId = draftId,
                artifacts = artifacts,
                platform = (result["platform"] as? JsonArray).orEmpty()
                    .mapNotNull { it.jsonPrimitive.contentOrNull },
                manifest = result["manifest"]?.jsonPrimitive?.contentOrNull,
                outDir = outDir
            )
        }
    }
}

/**
 * C7 导出中心：选草稿 + 交付预设 → core export-preset 产多格式包 → 记录历史（带草稿/预设）→ 一键重导。
 * 失败格式保留 message/exit，列表里能说清「为什么失败」。
 */
class ExportCenter(
    private val filesDir: File,
    private val bridge: CoreBridge = Core.bridge,
    private val now: () -> Long = { System.currentTimeMillis() }
) {
    private val jobStore = JobStore(filesDir)
    private val recorder = ExportJobRecorder(jobStore)
    companion object {
        val PRESETS = listOf("longform", "report", "course")
    }

    fun drafts(limit: Int = 50): List<DraftSummary> = DraftCatalog(filesDir).recent(limit)

    fun history(): List<ExportHistoryStore.Entry> = ExportHistoryStore(filesDir).load()

    /** C7 两源合并：任务记录（JobStore）与文件记录一起供 UI 合成时间线。 */
    fun jobs(): List<JobStore.Job> = jobStore.list()

    fun removeHistory(path: String) = ExportHistoryStore(filesDir).remove(path)

    fun clearHistory(): Boolean = ExportHistoryStore(filesDir).clear()

    /** 导出一次；成功/失败格式都写历史，返回运行结果与错误文案。 */
    suspend fun run(
        draftId: String,
        preset: String,
        pkg: ExportPackage? = null
    ): Pair<ExportRun?, String?> {
        if (preset !in PRESETS) return Pair(null, "未知交付预设：$preset（longform/report/course）")
        val store = DraftStore(filesDir, bridge)
        val draft = store.load(draftId) ?: return Pair(null, "草稿不存在：$draftId")
        val outDir = File(File(filesDir, "exports"), "center/$draftId-$preset-${now()}")
        // C7：导出中心也留任务记录，并用 job_id 把文件记录挂到这次任务上（两源可合并）。
        val jobId = recorder.start(draftId, now())
        recorder.markRunning(jobId)
        return try {
            val exportDraft = pkg?.let { ExportPackageWriter.applyTitle(draft, it) } ?: draft
            val result = store.exportPreset(exportDraft, preset, outDir)
            val run = ExportRun.parse(result, draftId, preset, outDir.absolutePath)
            record(run, outDir, jobId)
            pkg?.let { ExportPackageWriter.write(filesDir, outDir, it, preset) }
            val firstArtifact = run.artifacts
                .firstOrNull { it.status == "ok" && it.files.isNotEmpty() }
                ?.files?.firstOrNull()
                ?.let { File(outDir, it).takeIf { file -> file.isFile }?.absolutePath }
            // 只要有一个格式产出文件就算任务完成；全失败才记 failed（部分失败的格式仍能在文件行里看到原因）。
            val produced = run.ok > 0
            recorder.finish(
                jobId,
                ok = produced,
                error = if (produced) null else (
                    run.artifacts.firstOrNull { it.status != "ok" && !it.message.isNullOrBlank() }?.message
                        ?: "导出未产出文件"
                    ),
                artifactPath = firstArtifact
            )
            Pair(run, null)
        } catch (t: Throwable) {
            val message = t.message ?: t.javaClass.simpleName
            recorder.finish(jobId, ok = false, error = message)
            Pair(null, message)
        }
    }

    /** 一键重导：用历史里记录的草稿 + 预设重跑；旧记录（无草稿）如实拒绝。 */
    suspend fun rerun(entry: ExportHistoryStore.Entry): Pair<ExportRun?, String?> {
        val draftId = entry.draftId ?: return Pair(null, "该记录没有来源草稿，无法重导")
        return run(draftId, entry.preset ?: "longform")
    }

    private fun record(run: ExportRun, outDir: File, jobId: String) {
        val history = ExportHistoryStore(filesDir)
        run.artifacts.forEach { artifact ->
            if (artifact.status == "ok") {
                artifact.files.forEach { name ->
                    val file = File(outDir, name)
                    if (file.isFile) {
                        history.record(
                            format = artifact.format,
                            file = file,
                            sha256 = sha256(file.readBytes()),
                            ok = true,
                            draftId = run.draftId,
                            preset = run.preset,
                            jobId = jobId
                        )
                    }
                }
            } else {
                val reason = artifact.message
                    ?: artifact.exit?.let { "exit $it" }
                    ?: artifact.status
                history.record(
                    format = artifact.format,
                    file = File(outDir, "${artifact.format}.failed"),
                    sha256 = "",
                    ok = false,
                    message = reason,
                    draftId = run.draftId,
                    preset = run.preset,
                    jobId = jobId
                )
            }
        }
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
}
