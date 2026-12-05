package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * Pro Schema Lab 的数据面（v3 §12.3-3）：读取构建期复制进 Java resources 的 schema JSON 副本。
 *
 * 单一真源仍是 `app/schema/`；Android 只读副本。枚举靠构建期生成的 `schema/index.json`
 * （Android 不能可靠列举资源目录）。读不到就返回空/ null，不伪造 schema。
 */
object SchemaCatalog {
    private const val DIR = "schema/"

    data class Entry(val name: String, val body: String)

    fun names(): List<String> = runCatching {
        val text = read("index.json") ?: return emptyList()
        val root = Json.parseToJsonElement(text).jsonObject
        if (root["schema"]?.jsonPrimitive?.contentOrNull != "nf-schema-index/1") return emptyList()
        root["names"]?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull }.orEmpty()
    }.getOrDefault(emptyList())

    fun load(name: String): Entry? {
        if (!name.matches(Regex("[A-Za-z0-9._-]+\\.json"))) return null
        val body = read(name) ?: return null
        return Entry(name, body)
    }

    private fun read(name: String): String? = runCatching {
        javaClass.classLoader?.getResourceAsStream(DIR + name)?.use {
            it.readBytes().toString(Charsets.UTF_8)
        }
    }.getOrNull()
}
