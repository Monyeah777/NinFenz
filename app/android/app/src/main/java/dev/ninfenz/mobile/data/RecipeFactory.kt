package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** Pack 内 main graph/spec 原文：配方组装与试编译共用（只读，不复制进配方）。 */
data class PackArtifacts(val graph: JsonObject, val spec: JsonObject)

object PackArtifactsLoader {
    fun load(packDir: File): PackArtifacts {
        val graphFile = File(packDir, "pipeline/main.nfg.json")
        val specFile = File(packDir, "spec/main.nfspec.json")
        require(graphFile.isFile) { "Pack 缺少 pipeline/main.nfg.json" }
        require(specFile.isFile) { "Pack 缺少 spec/main.nfspec.json" }
        return PackArtifacts(
            graph = Json.parseToJsonElement(graphFile.readText(Charsets.UTF_8)).jsonObject,
            spec = Json.parseToJsonElement(specFile.readText(Charsets.UTF_8)).jsonObject
        )
    }
}

/** A8 配方组装：把已安装 Pack 的 main graph/spec 引用 + core canonical 摘要写成 nf-recipe/1。 */
class RecipeFactory(private val bridge: CoreBridge = Core.bridge) {
    suspend fun fromPack(
        pack: PackEntry,
        title: String,
        form: String,
        presets: List<String>,
        styleId: String? = null,
        id: String? = null,
        version: String = "1.0.0"
    ): JsonObject = withContext(Dispatchers.IO) {
        require(pack.tree.isNotBlank()) { "Pack 缺 tree 摘要，无法引用" }
        require(pack.id.isNotBlank() && pack.version.isNotBlank()) { "Pack 缺 id/version，无法引用" }
        val artifacts = PackArtifactsLoader.load(pack.dir)
        val graphId = artifacts.graph.textOrNull("id") ?: error("graph 缺 id")
        val specId = artifacts.spec.textOrNull("id") ?: error("spec 缺 id")
        RecipeStore.build(
            id = id ?: RecipeStore.defaultId(title),
            title = title,
            form = form,
            packId = pack.id,
            packVersion = pack.version,
            packTree = pack.tree,
            graphId = graphId,
            graphVersion = artifacts.graph.textOrNull("version").orEmpty(),
            graphDigest = digest(artifacts.graph),
            specId = specId,
            specVersion = artifacts.spec.textOrNull("version").orEmpty(),
            specDigest = digest(artifacts.spec),
            presets = presets,
            styleId = styleId,
            version = version
        )
    }

    /**
     * A8 V1：从已有项目另存为配方。
     *
     * 引用项目记录的 Pack/graph/spec；引用前**校验**项目摘要仍与已装 Pack 一致——
     * Pack 更新过（摘要不符）就明确拒绝，不生成指向漂移内容的配方。
     */
    suspend fun fromProject(
        project: dev.ninfenz.mobile.model.Project,
        installedPacks: List<PackEntry>,
        title: String,
        form: String,
        presets: List<String>,
        styleId: String? = null,
        id: String? = null,
        version: String = "1.0.0",
    ): JsonObject = withContext(Dispatchers.IO) {
        val refs = project.refs
        val pack = installedPacks.firstOrNull {
            it.id == refs.basePackId && it.version == refs.basePackVersion
        } ?: throw IllegalStateException("项目引用的 Pack 未安装：" + refs.basePackId + "@" + refs.basePackVersion)
        val artifacts = PackArtifactsLoader.load(pack.dir)
        val graphDigest = digest(artifacts.graph)
        val specDigest = digest(artifacts.spec)
        require(graphDigest == refs.graphDigest) { "项目引用的管线已变化（Pack 更新过），先更新项目再另存配方" }
        require(specDigest == refs.specDigest) { "项目引用的规范已变化（Pack 更新过），先更新项目再另存配方" }
        RecipeStore.build(
            id = id ?: RecipeStore.defaultId(title),
            title = title,
            form = form,
            packId = pack.id,
            packVersion = pack.version,
            packTree = pack.tree,
            graphId = artifacts.graph.textOrNull("id") ?: error("graph 缺 id"),
            graphVersion = artifacts.graph.textOrNull("version").orEmpty(),
            graphDigest = graphDigest,
            specId = artifacts.spec.textOrNull("id") ?: error("spec 缺 id"),
            specVersion = artifacts.spec.textOrNull("version").orEmpty(),
            specDigest = specDigest,
            presets = presets,
            styleId = styleId,
            version = version
        )
    }

    /** 引用摘要与项目 refs 同源：core canonical（sort_keys + UTF-8）。 */
    suspend fun digest(value: JsonObject): String {
        val response: CoreResponse = bridge.call("canonical", buildJsonObject { put("value", value) })
        val error = response.error
        if (!response.ok || error != null) {
            throw IllegalStateException("${error?.code ?: "NF-E-002"}: ${error?.message ?: "核心调用失败"}")
        }
        return response.resultObject()?.get("digest")?.jsonPrimitive?.content
            ?: error("canonical 未返回 digest")
    }
}
