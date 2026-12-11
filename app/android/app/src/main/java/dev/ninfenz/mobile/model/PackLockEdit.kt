package dev.ninfenz.mobile.model

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * D2 接线：装配前先拿版本锁。
 *
 * 为什么放在「装配前」而不是「打开项目时」：锁要对着**本次装配**用的 Pack 集合，
 * 项目放久了再装配时 Pack 可能被替换过——过期的锁比没有锁更糟（看起来像钉死了）。
 */
object PackLockEdit {

    /** `pack-resolve` 请求：根 Pack 清单 + 现场全部 Pack 清单。 */
    fun resolveRequest(root: JsonObject, available: List<JsonObject>): JsonObject = buildJsonObject {
        put("root", root)
        put("available", buildJsonArray { available.forEach { add(it) } })
    }

    /** 把锁与现场清单塞进 `assemble` 请求；没有锁就不塞（不带 lock 的旧行为）。 */
    fun withLock(payload: JsonObject, lock: JsonObject?, available: List<JsonObject>): JsonObject {
        if (lock == null) return payload
        return buildJsonObject {
            payload.forEach { (k, v) -> put(k, v) }
            put("lock", lock)
            put("available", buildJsonArray { available.forEach { add(it) } })
        }
    }

    /** 从锁里取 set_digest（给界面显示"本次装配钉在哪个集合"）。 */
    fun shortDigest(lock: JsonObject?): String? {
        val d = (lock?.get("set_digest") as? JsonPrimitive)?.takeIf { it.isString }?.content ?: return null
        return d.take(8)
    }

    /** 现场 Pack 清单里是否覆盖锁里每一条（只做前置提示，真正判定仍在核心）。 */
    fun coversAll(lock: JsonObject?, available: List<JsonObject>): Boolean {
        val packs = lock?.get("packs") as? JsonArray ?: return false
        val have = available.mapNotNull { m ->
            val id = (m["id"] as? JsonPrimitive)?.content ?: return@mapNotNull null
            val ver = (m["version"] as? JsonPrimitive)?.content ?: return@mapNotNull null
            id to ver
        }.toSet()
        return packs.all { p ->
            val id = (p as JsonObject)["id"]?.let { (it as? JsonPrimitive)?.content } ?: return@all false
            val ver = p["version"]?.let { (it as? JsonPrimitive)?.content } ?: return@all false
            (id to ver) in have
        }
    }
}
