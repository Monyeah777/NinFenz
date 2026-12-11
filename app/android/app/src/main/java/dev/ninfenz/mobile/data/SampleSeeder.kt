package dev.ninfenz.mobile.data

import android.content.Context
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.util.orNullLogged
import java.io.File
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

sealed interface SeedResult {
    data class Installed(val id: String, val version: String, val files: Int) : SeedResult
    data class AlreadyPresent(val id: String, val version: String) : SeedResult
    data class Failed(val message: String, val fix: String) : SeedResult
}

/**
 * 首启种子：把 assets/creator-pack（内容交付产线包）复制到 app 私有库。
 * 幂等：目标已存在同 id/version 时直接返回 AlreadyPresent（不覆盖用户内容）。
 *
 * 安装清单 [SAMPLE_ROOT]/nf-pack.json 是唯一真源：先逐件按 manifest items 复制，
 * 再做一次 best-effort 的目录枚举补齐清单外附属文件。这样即使 AssetManager.list()
 * 在个别 ROM/打包形态下对目录返回空（旧实现会把它当文件 open() 而整体失败），
 * 「点一下就能装好」也不依赖目录枚举。
 */
class SampleSeeder(
    private val context: Context,
    private val filesDir: File,
    private val prefs: AppPrefs,
    /** 资产目录枚举；测试可注入空实现以复现 list() 不可用的真机形态。 */
    private val listAssets: (String) -> Array<String>? = { context.assets.list(it) }
) {
    /** 资产里随包声明的版本（读不到返回 null）。用于判断"已装的还是不是当前这份"。 */
    fun expectedVersion(): String? = runCatching {
        context.assets.open(SAMPLE_ROOT + "/nf-pack.json").use { input ->
            Json.parseToJsonElement(String(input.readBytes(), Charsets.UTF_8))
                .jsonObject["version"]?.jsonPrimitive?.content
        }
    }.orNullLogged("SampleSeeder")

    suspend fun seed(): SeedResult = withContext(Dispatchers.IO) {
        try {
            val stage = prepareStage()
            val manifestFile = File(stage, "nf-pack.json")
            copyAssetFile(SAMPLE_ROOT + "/nf-pack.json", manifestFile)

            val obj = try {
                Json.parseToJsonElement(manifestFile.readText(Charsets.UTF_8)).jsonObject
            } catch (t: Throwable) {
                throw IOException(
                    context.getString(R.string.seed_error_manifest_invalid, t.message ?: t.javaClass.simpleName),
                    t
                )
            }
            val id = obj["id"]?.jsonPrimitive?.content
                ?: throw IOException(context.getString(R.string.seed_error_manifest_id))
            val version = obj["version"]?.jsonPrimitive?.content
                ?: throw IOException(context.getString(R.string.seed_error_manifest_version))
            val items: List<JsonElement> = runCatching { obj["items"]?.jsonArray }.getOrNull() ?: emptyList()

            // 1 件 nf-pack.json + manifest 列出的每件内容。
            var fileCount = 1
            for (item in items) {
                val rel = item.jsonObject["path"]?.jsonPrimitive?.content ?: continue
                val dest = safeStageChild(stage, rel)
                copyAssetFile(SAMPLE_ROOT + "/" + rel, dest)
                fileCount++
            }
            // best-effort：目录枚举可用时补齐 manifest 未列出的附属文件（不阻断安装）。
            fileCount += copyUnlistedAssets(SAMPLE_ROOT, stage)

            val target = File(File(File(filesDir, "library/packs"), id), version)
            if (File(target, "nf-pack.json").isFile) {
                stage.deleteRecursively()
                prefs.sampleSeeded = true
                return@withContext SeedResult.AlreadyPresent(id, version)
            }
            PackInstaller.install(stage, target)
            PackStore(filesDir).invalidate()
            prefs.sampleSeeded = true
            SeedResult.Installed(id, version, fileCount.coerceAtLeast(items.size + 1))
        } catch (t: Throwable) {
            SeedResult.Failed(
                message = context.getString(R.string.seed_failed_message, t.message ?: t.javaClass.simpleName),
                fix = context.getString(R.string.seed_failed_fix)
            )
        }
    }

    private fun prepareStage(): File {
        val targetRoot = File(filesDir, "library/incoming")
        val stage = File(targetRoot, "creator-pack-stage")
        if (stage.exists() && !stage.deleteRecursively()) {
            throw IOException(context.getString(R.string.seed_error_stage_cleanup, stage.path))
        }
        if (!stage.mkdirs()) throw IOException(context.getString(R.string.seed_error_stage_dir))
        return stage
    }

    /** manifest 里的相对路径必须落在 staging 目录内（防目录穿越）。 */
    private fun safeStageChild(stage: File, rel: String): File {
        val dest = File(stage, rel).canonicalFile
        val root = stage.canonicalFile
        if (!dest.path.startsWith(root.path + File.separator)) {
            throw IOException(context.getString(R.string.seed_error_item_path, rel))
        }
        return dest
    }

    private fun copyAssetFile(assetPath: String, dest: File) {
        dest.parentFile?.mkdirs()
        try {
            context.assets.open(assetPath).use { input ->
                dest.outputStream().use { output -> input.copyTo(output) }
            }
        } catch (t: IOException) {
            throw IOException(context.getString(R.string.seed_error_asset_missing, assetPath), t)
        }
    }

    /** 枚举可用时补齐 manifest 未列出的文件；枚举不可用/失败一律返回 0，不阻断安装。 */
    private fun copyUnlistedAssets(assetPath: String, dest: File): Int {
        val children = runCatching { listAssets(assetPath) }.getOrNull()
        if (children.isNullOrEmpty()) return 0
        dest.mkdirs()
        var copied = 0
        for (child in children) {
            if (child.isBlank() || child.contains('/') || child == "." || child == "..") continue
            val childAsset = assetPath + "/" + child
            val childDest = File(dest, child)
            val grandChildren = runCatching { listAssets(childAsset) }.getOrNull()
            if (!grandChildren.isNullOrEmpty()) {
                copied += copyUnlistedAssets(childAsset, childDest)
            } else if (!childDest.isFile) {
                copied += runCatching {
                    copyAssetFile(childAsset, childDest)
                    1
                }.getOrDefault(0)
            }
        }
        return copied
    }

    private companion object {
        const val SAMPLE_ROOT = "creator-pack"
        const val SAMPLE_PACK_ID = "creator-pack"
    }
}
