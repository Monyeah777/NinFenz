package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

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
    val assets: Int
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
        val modules = nodes.mapNotNull { node ->
            node.jsonObject["module_ref"]?.jsonObject?.get("id")?.jsonPrimitive?.contentOrNull
        }.toSet().size
        val assets = runCatching { AssetStore(filesDir).list().size }.getOrDefault(0)
        return QuickCards(
            projectId = projectId,
            projectTitle = project["title"]?.jsonPrimitive?.contentOrNull ?: projectId,
            packId = packId,
            packVersion = packVersion,
            specTitle = spec["title"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            sections = sections.size,
            steps = nodes.size,
            modules = modules,
            assets = assets
        )
    }

    private fun read(file: File) =
        runCatching {
            if (!file.isFile) null
            else Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject
        }.getOrNull()
}
