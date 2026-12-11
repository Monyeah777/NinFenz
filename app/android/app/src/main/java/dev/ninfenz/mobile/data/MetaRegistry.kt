package dev.ninfenz.mobile.data

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 一个已安装的元对象（spec + 编译结果；Android 只消费，不重新编译）。 */
data class MetaObject(
    val kind: String,
    val id: String,
    val version: String,
    val digest: String,
    val spec: JsonObject,
    val compiled: JsonObject
)

/**
 * Android 侧离线元能力 registry：只读/导入 nf-meta-pack/1，不做编译。
 *
 * 落点：files/meta/registry.json。pack item 的 digest 是 spec 的 canonical sha256，
 * 导入时逐项复核；不匹配就整包拒绝，避免半可信对象进入消费面。
 */
class MetaRegistry(private val filesDir: File) {
    companion object {
        const val LOCAL_SCHEMA = "nf-meta-local/1"
        const val PACK_SCHEMA = "nf-meta-pack/1"
    }

    fun file(): File = File(File(filesDir, "meta"), "registry.json")

    data class Snapshot(val objects: List<MetaObject>, val active: Map<String, String>)

    fun load(): Snapshot {
        val f = file()
        if (!f.isFile) return Snapshot(emptyList(), emptyMap())
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.content != LOCAL_SCHEMA) return Snapshot(emptyList(), emptyMap())
            val objects = (root["objects"] as? JsonArray).orEmpty().mapNotNull { it.asMetaObject() }
            val active = (root["active"] as? JsonObject).orEmpty()
                .mapValues { (_, value) -> value.jsonPrimitive.content }
            Snapshot(objects, active)
        }.getOrElse { Snapshot(emptyList(), emptyMap()) }
    }

    fun objects(kind: String? = null): List<MetaObject> =
        load().objects.filter { kind == null || it.kind == kind }

    fun activeObject(kind: String, id: String): MetaObject? {
        val snapshot = load()
        val version = snapshot.active["$kind/$id"]
        return snapshot.objects.firstOrNull {
            it.kind == kind && it.id == id && (version == null || it.version == version)
        } ?: snapshot.objects.filter { it.kind == kind && it.id == id }
            .maxWithOrNull(compareBy { versionKey(it.version) })
    }

    /** 导入一个 nf-meta-pack/1；逐项验 digest，任一失败整包不落盘。 */
    fun importPack(pack: JsonObject): Int {
        if (pack["schema"]?.jsonPrimitive?.content != PACK_SCHEMA) {
            throw IllegalArgumentException("不是 nf-meta-pack/1")
        }
        val items = (pack["items"] as? JsonArray)?.map { it.jsonObject } ?: emptyList()
        if (items.isEmpty()) throw IllegalArgumentException("meta pack 没有 items")
        val parsed = items.map { item ->
            val kind = item.text("kind") ?: throw IllegalArgumentException("缺少 kind")
            val id = item.text("id") ?: throw IllegalArgumentException("缺少 id")
            val version = item.text("version") ?: throw IllegalArgumentException("缺少 version")
            val digest = item.text("digest") ?: throw IllegalArgumentException("缺少 digest")
            val spec = item["spec"] as? JsonObject ?: throw IllegalArgumentException("缺少 spec")
            val compiled = item["compiled"] as? JsonObject ?: throw IllegalArgumentException("缺少 compiled")
            if (canonicalDigest(spec) != digest) {
                throw IllegalArgumentException("pack item $kind/$id@$version 的 digest 与 spec 不匹配")
            }
            MetaObject(kind, id, version, digest, spec, compiled)
        }
        val current = load()
        val byKey = current.objects.associateBy { "${it.kind}/${it.id}@${it.version}" }.toMutableMap()
        val active = current.active.toMutableMap()
        for (obj in parsed) {
            byKey["${obj.kind}/${obj.id}@${obj.version}"] = obj
            val key = "${obj.kind}/${obj.id}"
            val old = active[key]
            if (old == null || versionKey(obj.version) >= versionKey(old)) active[key] = obj.version
        }
        save(Snapshot(byKey.values.toList(), active))
        return parsed.size
    }

    /** 回滚到上一个版本；没有更早版本时保持原版本。 */
    fun rollback(kind: String, id: String): MetaObject? {
        val snapshot = load()
        val versions = snapshot.objects.filter { it.kind == kind && it.id == id }
            .sortedBy { versionKey(it.version) }
        if (versions.isEmpty()) return null
        val current = activeObject(kind, id)?.version
        val older = versions.filter { versionKey(it.version) < versionKey(current ?: "") }
        val target = older.lastOrNull() ?: versions.first()
        val active = snapshot.active.toMutableMap()
        active["$kind/$id"] = target.version
        save(Snapshot(snapshot.objects, active))
        return target
    }

    fun remove(kind: String, id: String, version: String? = null): Int {
        val snapshot = load()
        val target = version ?: activeObject(kind, id)?.version ?: return 0
        val remaining = snapshot.objects.filterNot { it.kind == kind && it.id == id && it.version == target }
        val active = snapshot.active.toMutableMap()
        if (active["$kind/$id"] == target) {
            val next = remaining.filter { it.kind == kind && it.id == id }
                .maxWithOrNull(compareBy { versionKey(it.version) })
            if (next == null) active.remove("$kind/$id") else active["$kind/$id"] = next.version
        }
        save(Snapshot(remaining, active))
        return snapshot.objects.size - remaining.size
    }

    private fun save(snapshot: Snapshot) {
        val root = buildJsonObject {
            put("schema", LOCAL_SCHEMA)
            put("objects", JsonArray(snapshot.objects.map { it.toJson() }))
            put("active", JsonObject(snapshot.active.mapValues { JsonPrimitive(it.value) }))
        }
        AtomicFiles.writeText(file(), root.toString())
    }

    private fun MetaObject.toJson(): JsonObject = buildJsonObject {
        put("kind", kind)
        put("id", id)
        put("version", version)
        put("digest", digest)
        put("spec", spec)
        put("compiled", compiled)
    }

    private fun JsonElement?.asMetaObject(): MetaObject? {
        val obj = this as? JsonObject ?: return null
        return MetaObject(
            kind = obj.text("kind") ?: return null,
            id = obj.text("id") ?: return null,
            version = obj.text("version") ?: return null,
            digest = obj.text("digest") ?: return null,
            spec = obj["spec"] as? JsonObject ?: return null,
            compiled = obj["compiled"] as? JsonObject ?: return null
        )
    }

    private fun JsonObject.text(key: String): String? =
        (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content

    private fun versionKey(version: String): String =
        version.split(".").joinToString(".") { (it.toIntOrNull() ?: 0).toString().padStart(10, '0') }
}

/** nf-canonical/1：UTF-8、键排序、无空白、禁浮点的 sha256。 */
fun canonicalDigest(value: JsonElement): String {
    val bytes = canonicalJson(value).toByteArray(Charsets.UTF_8)
    return MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
}

fun canonicalJson(value: JsonElement): String = when (value) {
    is JsonObject -> value.entries.sortedBy { it.key }.joinToString(",", "{", "}") { (key, child) ->
        JsonPrimitive(key).toString() + ":" + canonicalJson(child)
    }
    is JsonArray -> value.joinToString(",", "[", "]") { canonicalJson(it) }
    is JsonNull -> "null"
    is JsonPrimitive -> when {
        value.isString -> value.toString()
        value.booleanOrNull != null -> value.content
        value.longOrNull != null -> value.content
        else -> value.content
    }
}
