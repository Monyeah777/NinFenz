package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** 一条配方预检结果：引用是否可解析 + 可执行修复建议。 */
data class RecipeCheck(val id: String, val ok: Boolean, val detail: String, val fix: String? = null)

/**
 * F7 配方预检（v3 §6.4）：编译前先把「引用能不能解析」说清楚，而不是到 recipe-compile 才报一句失败。
 *
 * 检查：schema/id/输出预设、Pack id@version+tree、graph/spec 摘要与 Pack 文件一致、module 是否有条目。
 * 只读；摘要走 core canonical（与编译同源），缺核心如实失败。
 */
object RecipePreflight {
    private val RECIPE_ID = Regex("^rcp-[a-z0-9][a-z0-9-]{1,62}$")

    suspend fun check(recipe: JsonObject, packs: List<PackEntry>, bridge: CoreBridge?): List<RecipeCheck> {
        val rows = mutableListOf<RecipeCheck>()
        val schemaOk = recipe["schema"]?.jsonPrimitive?.contentOrNull == "nf-recipe/1"
        val id = recipe["id"]?.jsonPrimitive?.contentOrNull.orEmpty()
        rows += if (!schemaOk) {
            RecipeCheck("schema", false, "schema 不是 nf-recipe/1", "改用 nf-recipe/1")
        } else if (!RECIPE_ID.matches(id)) {
            RecipeCheck("schema", false, "配方 id 不合法：" + id, "id 用 rcp- 小写字母/数字/连字符")
        } else {
            RecipeCheck("schema", true, id)
        }

        val presets = (recipe["output_presets"] as? kotlinx.serialization.json.JsonArray)
            ?.mapNotNull { it.jsonPrimitive.contentOrNull }
            ?.filter { it.isNotBlank() }
            .orEmpty()
        rows += RecipeCheck(
            "output_presets",
            presets.isNotEmpty(),
            if (presets.isEmpty()) "没有输出预设" else presets.joinToString("/"),
            if (presets.isEmpty()) "至少选一个输出格式" else null
        )

        val refs = recipe["refs"]?.jsonObject
        val packRef = refs?.get("pack")?.jsonObject
        val packId = packRef?.get("id")?.jsonPrimitive?.contentOrNull
        val packVersion = packRef?.get("version")?.jsonPrimitive?.contentOrNull
        val packTree = packRef?.get("tree")?.jsonPrimitive?.contentOrNull
        val pack = packs.firstOrNull { it.id == packId && it.version == packVersion }
        if (pack == null) {
            rows += RecipeCheck(
                "pack",
                false,
                "Pack 未安装：" + (packId ?: "?") + "@" + (packVersion ?: "?"),
                "先安装该 Pack"
            )
            return rows
        }
        val treeOk = packTree.isNullOrBlank() || packTree == pack.tree
        rows += RecipeCheck(
            "pack",
            treeOk,
            if (treeOk) pack.id + "@" + pack.version else "Pack tree 与配方不一致",
            if (treeOk) null else "重新保存配方或更新 Pack"
        )

        rows += digestRow("graph", refs?.get("graph") as? JsonObject, File(pack.dir, "pipeline/main.nfg.json"), bridge)
        rows += digestRow("spec", refs?.get("spec") as? JsonObject, File(pack.dir, "spec/main.nfspec.json"), bridge)

        val modules = (refs?.get("modules") as? kotlinx.serialization.json.JsonArray).orEmpty()
        val missing = modules.mapNotNull { element ->
            val moduleId = (element as? JsonObject)?.get("id")?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            if (File(File(pack.dir, "modules"), moduleId + ".json").isFile) null else moduleId
        }
        rows += RecipeCheck(
            "modules",
            missing.isEmpty(),
            if (modules.isEmpty()) "未引用模块" else "引用 " + modules.size + " 个模块",
            if (missing.isEmpty()) null else "Pack 缺模块：" + missing.joinToString(", ")
        )
        return rows
    }

    private suspend fun digestRow(
        id: String,
        ref: JsonObject?,
        file: File,
        bridge: CoreBridge?
    ): RecipeCheck {
        val expected = ref?.get("digest")?.jsonPrimitive?.contentOrNull
        if (!file.isFile) {
            return RecipeCheck(id, false, "Pack 内缺文件：" + file.name, "检查 Pack 完整性")
        }
        if (bridge == null) {
            return RecipeCheck(id, false, "核心不可用，无法核对摘要", "重装原生库")
        }
        val doc = runCatching { Json.parseToJsonElement(file.readText(Charsets.UTF_8)) as? JsonObject }
            .getOrNull() ?: return RecipeCheck(id, false, "Pack 文件不是 JSON 对象：" + file.name, "重新安装 Pack")
        val canonical = bridge.call("canonical", buildJsonObject { put("value", doc) })
        val actual = canonical.resultObject()?.get("digest")?.jsonPrimitive?.contentOrNull
        if (!canonical.ok || actual == null) {
            return RecipeCheck(id, false, "摘要计算失败", canonical.error?.code)
        }
        if (expected.isNullOrBlank()) return RecipeCheck(id, true, actual)
        val ok = expected == actual
        return RecipeCheck(
            id,
            ok,
            if (ok) actual.take(12) else "摘要不一致：期望 " + expected.take(12) + "，实际 " + actual.take(12),
            if (ok) null else "重新保存配方引用"
        )
    }
}
