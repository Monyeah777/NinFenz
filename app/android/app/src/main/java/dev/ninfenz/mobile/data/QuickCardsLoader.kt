package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** §4.3 步骤：Graph 节点的标题与类型（stage/module/gate），只做投影。 */
data class QuickStep(val title: String, val kind: String)

/** §4.2 模块卡：标题 + 类型 + 首条约束（场景/约束来自 Pack 的 modules 条目）。 */
data class QuickModule(val id: String, val title: String, val kind: String, val constraint: String?)

/**
 * Quick 的「卡片」数据：同一个 Project/Pack 的只读投影（v3 §2.3/§4.2/§4.3/§4.4）。
 *
 * 不复制结构：节数来自 spec、步骤/模块来自 graph、素材数来自同一 `nf-asset/1` 索引。
 * 任何一件读不到就返回 null（宁可不显示卡片，也不显示假的计数）。
 */
data class QuickCards(
    val projectId: String,
    val projectTitle: String,
    val packId: String,
    val packVersion: String,
    val specTitle: String,
    val sections: Int,
    val steps: Int,
    val modules: Int,
    val assets: Int,
    /** §4.3 步骤条：Graph 节点标题（按图内顺序），只做投影。 */
    val stepTitles: List<String> = emptyList(),
    /** §4.2 模块卡：Graph 引用的模块标题（读 Pack 的 modules 目录），回退 id。 */
    val moduleTitles: List<String> = emptyList(),
    val stepDetails: List<QuickStep> = emptyList(),
    val moduleDetails: List<QuickModule> = emptyList(),
    val sectionTitles: List<String> = emptyList()
)

object QuickCardsLoader {
    fun load(filesDir: File, projectId: String, packs: List<PackEntry>): QuickCards? {
        val project = read(File(File(filesDir, "projects"), "$projectId.nfproject.json")) ?: return null
        val refs = project["refs"]?.jsonObject ?: return null
        val basePack = refs["base_pack"]?.jsonObject ?: return null
        val packId = basePack["id"]?.jsonPrimitive?.contentOrNull ?: return null
        val packVersion = basePack["version"]?.jsonPrimitive?.contentOrNull ?: return null
        val pack = packs.firstOrNull { it.id == packId && it.version == packVersion } ?: return null
        val spec = read(File(pack.dir, "spec/main.nfspec.json")) ?: return null
        val graph = read(File(pack.dir, "pipeline/main.nfg.json")) ?: return null
        val sections = spec["sections"]?.jsonArray ?: return null
        val nodes = graph["nodes"]?.jsonArray ?: return null
        val stepDetails = nodes.mapNotNull { node ->
            val row = node.jsonObject
            val title = row["title"]?.jsonPrimitive?.contentOrNull ?: row["id"]?.jsonPrimitive?.contentOrNull
            if (title == null) null else QuickStep(title, row["kind"]?.jsonPrimitive?.contentOrNull.orEmpty())
        }
        val stepTitles = stepDetails.map { it.title }
        val moduleIds = nodes.mapNotNull { node ->
            node.jsonObject["module_ref"]?.jsonObject?.get("id")?.jsonPrimitive?.contentOrNull
        }.distinct()
        val moduleDetails = moduleIds.map { id -> moduleInfo(pack, id) }
        val moduleTitles = moduleDetails.map { it.title }
        val sectionTitles = sections.mapNotNull { element ->
            (element as? kotlinx.serialization.json.JsonObject)
                ?.get("title")?.jsonPrimitive?.contentOrNull
        }
        val assets = runCatching { AssetStore(filesDir).list().size }.getOrDefault(0)
        return QuickCards(
            projectId = projectId,
            projectTitle = project["title"]?.jsonPrimitive?.contentOrNull ?: projectId,
            packId = packId,
            packVersion = packVersion,
            specTitle = spec["title"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            sections = sections.size,
            steps = nodes.size,
            modules = moduleIds.size,
            assets = assets,
            stepTitles = stepTitles,
            moduleTitles = moduleTitles,
            stepDetails = stepDetails,
            moduleDetails = moduleDetails,
            sectionTitles = sectionTitles
        )
    }

    private fun moduleInfo(pack: PackEntry, id: String): QuickModule {
        val file = File(File(pack.dir, "modules"), "$id.json")
        val obj = read(file) ?: return QuickModule(id, id, "", null)
        val constraint = (obj["constraints"] as? kotlinx.serialization.json.JsonArray)
            ?.mapNotNull { it.jsonPrimitive.contentOrNull }
            ?.firstOrNull()
        return QuickModule(
            id = id,
            title = obj["title"]?.jsonPrimitive?.contentOrNull ?: id,
            kind = obj["kind"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            constraint = constraint
        )
    }

    private fun read(file: File) =
        runCatching {
            if (!file.isFile) null
            else Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject
        }.getOrNull()
}
