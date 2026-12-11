package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** Pack 内的一份 md-spec：同一 Pack 可含多份 spec，各自对应一种交付形态。 */
data class PackSpec(val relPath: String, val id: String, val title: String, val version: String)

/** Pack 内的一份 md-spec：同一 Pack 可含多份 spec，各自对应一种交付形态。 */
object PackSpecCatalog {
    const val MAIN = "spec/main.nfspec.json"

    private val SAFE = Regex("^spec/[A-Za-z0-9._-]+\\.nfspec\\.json$")

    fun isSafeRel(rel: String): Boolean = SAFE.matches(rel)

    fun specs(packDir: File): List<PackSpec> {
        val dir = File(packDir, "spec")
        if (!dir.isDirectory) return emptyList()
        val found = dir.listFiles()
            ?.filter { it.isFile && it.name.endsWith(".nfspec.json") }
            ?.mapNotNull { f -> runCatching { parse(f) }.getOrNull() }
            .orEmpty()
        return found.sortedBy { if (it.relPath == MAIN) 0 else 1 }
    }

    private fun parse(file: File): PackSpec {
        val o = Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject
        val id = o["id"]?.jsonPrimitive?.content ?: error("spec 缺 id：" + file.name)
        val title = o["title"]?.jsonPrimitive?.content ?: id
        val version = o["version"]?.jsonPrimitive?.content ?: "0.0.0"
        return PackSpec("spec/" + file.name, id, title, version)
    }
}
