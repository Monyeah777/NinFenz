package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** B1：配方 → 已安装 Pack 的解析（只按 id@version 精确匹配，不做版本回落）。 */
object RecipePackResolver {
    data class PackRef(val id: String, val version: String)

    fun packRef(recipe: JsonObject): PackRef? {
        val pack = (recipe["refs"] as? JsonObject)?.get("pack") as? JsonObject ?: return null
        val id = pack["id"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() } ?: return null
        val version = pack["version"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() } ?: return null
        return PackRef(id, version)
    }

    fun resolve(recipe: JsonObject, installed: List<PackEntry>): PackEntry? {
        val ref = packRef(recipe) ?: return null
        return installed.firstOrNull { it.id == ref.id && it.version == ref.version }
    }
}
