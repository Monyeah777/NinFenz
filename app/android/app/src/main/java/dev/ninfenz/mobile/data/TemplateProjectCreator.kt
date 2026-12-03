package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.model.Project
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.put

/**
 * 从模板候选一键建项目：先用 Pack 的 protocol/graph 建基础项目，再把候选 spec 写成
 * authoring/spec-override.json；不复制 Pack 内容，不改 nf-project/1 的引用形状。
 */
class TemplateProjectCreator(
    private val filesDir: File,
    private val bridge: dev.ninfenz.mobile.core.CoreBridge? = null
) {
    suspend fun create(pack: PackEntry, title: String, candidate: File): CreateProjectResult =
        withContext(Dispatchers.IO) {
            if (!candidate.isFile) {
                return@withContext CreateProjectResult.Failure(
                    "NF-PRJ-001",
                    "模板候选不存在",
                    "重新导入模板并保存候选"
                )
            }
            val valid = runCatching {
                J.parseObject(candidate.readText(Charsets.UTF_8), "nf-md-spec/1")
            }.getOrElse {
                return@withContext CreateProjectResult.Failure(
                    "NF-PRJ-001",
                    "模板候选不是合法 JSON：" + (it.message ?: it.javaClass.simpleName),
                    "重新保存模板候选"
                )
            }
            if (valid["schema"]?.toString()?.trim('"') != "nf-md-spec/1") {
                return@withContext CreateProjectResult.Failure(
                    "NF-PRJ-001",
                    "模板候选不是 nf-md-spec/1",
                    "选择由规格页保存的模板候选"
                )
            }

            val created = ProjectCreator(filesDir, bridge).create(pack, title)
            if (created is CreateProjectResult.Success) {
                installOverride(filesDir, created.project.id, candidate)
            }
            created
        }

    companion object {
        fun overrideFile(filesDir: File, projectId: String): File =
            File(File(File(filesDir, "projects"), projectId), "authoring/spec-override.json")

        fun installOverride(filesDir: File, projectId: String, candidate: File) {
            val target = overrideFile(filesDir, projectId)
            target.parentFile?.mkdirs()
            AtomicFiles.writeText(target, candidate.readText(Charsets.UTF_8))
        }
    }
}

/** C3 模板 → 草稿的结果：项目 + 结构草稿（按 spec.sections 生成标题块）。 */
sealed interface TemplateDraftResult {
    data class Success(
        val project: dev.ninfenz.mobile.model.Project,
        val draftId: String
    ) : TemplateDraftResult

    data class Failure(val code: String, val message: String) : TemplateDraftResult
}

/**
 * C3：一次点击把模板变成「项目 + 结构草稿」——项目提供 Pack 绑定与 spec 覆盖，
 * 草稿按章节标题铺好骨架，直接进编辑器（模板 → 草稿不再停在项目页）。
 */
class TemplateDraftCreator(
    private val filesDir: File,
    private val bridge: dev.ninfenz.mobile.core.CoreBridge = dev.ninfenz.mobile.core.Core.bridge
) {
    suspend fun create(pack: PackEntry, title: String, candidate: File): TemplateDraftResult =
        withContext(Dispatchers.IO) {
            val projectResult = TemplateProjectCreator(filesDir, bridge).create(pack, title, candidate)
            val project = when (projectResult) {
                is CreateProjectResult.Failure ->
                    return@withContext TemplateDraftResult.Failure(projectResult.code, projectResult.message)
                is CreateProjectResult.Success -> projectResult.project
            }
            val spec = runCatching {
                J.parseObject(candidate.readText(Charsets.UTF_8), "nf-md-spec/1")
            }.getOrElse {
                return@withContext TemplateDraftResult.Failure(
                    "NF-PRJ-001",
                    "模板候选不是合法 JSON：" + (it.message ?: it.javaClass.simpleName)
                )
            }
            val blocks = blocksFromSpec(spec)
            if (blocks.isEmpty()) {
                return@withContext TemplateDraftResult.Failure("NF-PRJ-001", "模板没有章节，无法生成草稿")
            }
            runCatching {
                DraftStore(filesDir, bridge).createFromBlocks(title, blocks, project.id)
            }.fold(
                onSuccess = { draft ->
                    val id = draft["id"]?.toString()?.trim('"').orEmpty()
                    if (id.isBlank()) {
                        TemplateDraftResult.Failure("NF-E-002", "core 未返回草稿 id")
                    } else {
                        TemplateDraftResult.Success(project, id)
                    }
                },
                onFailure = { TemplateDraftResult.Failure("NF-E-002", it.message ?: it.javaClass.simpleName) }
            )
        }

    companion object {
        /** 章节 → 标题块（level 取 spec.heading_level，默认 2；id 连续 b_01…）。 */
        fun blocksFromSpec(spec: kotlinx.serialization.json.JsonObject): kotlinx.serialization.json.JsonArray {
            val level = (spec["heading_level"] as? kotlinx.serialization.json.JsonPrimitive)
                ?.content?.toIntOrNull()?.coerceIn(1, 6) ?: 2
            val sections = spec["sections"] as? kotlinx.serialization.json.JsonArray ?: return kotlinx.serialization.json.JsonArray(emptyList())
            val blocks = sections.mapNotNull { element ->
                val obj = element as? kotlinx.serialization.json.JsonObject ?: return@mapNotNull null
                val title = obj["title"]?.toString()?.trim('"')?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                title
            }.mapIndexed { index, title ->
                kotlinx.serialization.json.buildJsonObject {
                    put("id", "b_%02d".format(index + 1))
                    put("type", "heading")
                    put("text", title)
                    put("level", level)
                }
            }
            return kotlinx.serialization.json.JsonArray(blocks)
        }
    }
}
