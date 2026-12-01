package dev.ninfenz.mobile.model

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * D3 接线（App 侧）：把「op → 能力」的判定做成纯函数，授权判定本身仍交给核心 `cap-check`。
 *
 * 为什么不在这里复制一张 op→能力表：`protocol/capabilities.json` 是单一真源，App 复制一份
 * 迟早漂移；这里只解析核心 `capability-list` 的返回。
 */
object CapabilityPlan {

    /** 注册表里查这个 op 需要的能力；`null` = 只读 op（不在表里就不需要授权）。 */
    fun capabilityFor(registry: JsonObject?, op: String): String? {
        val ops = registry?.get("ops") as? kotlinx.serialization.json.JsonArray ?: return null
        for (el in ops) {
            val row = el as? JsonObject ?: continue
            val name = (row["op"] as? JsonPrimitive)?.takeIf { it.isString }?.content ?: continue
            if (name != op) continue
            return (row["capability"] as? JsonPrimitive)?.takeIf { it.isString }?.content
        }
        return null
    }

    /**
     * App 会话的默认授权：只给 App 真用到的能力。
     *
     * 刻意**不给** `trust`（信任根写操作）：App 界面上没有这个入口，给了就是给未来某个 bug
     * 留一条静默改信任根的路径。要用就去改授权文件，而不是"反正能用先给上"。
     */
    fun defaultGrant(): JsonObject = buildJsonObject {
        put("schema", "nf-capability-grant/1")
        put("session", "app-local")
        put("actor", buildJsonObject {
            put("kind", "human")
            put("id", "device-owner")
        })
        put("granted", kotlinx.serialization.json.buildJsonArray {
            listOf("run", "export", "import", "pack", "edit", "ccos").forEach {
                add(JsonPrimitive(it))
            }
        })
        put("denied", kotlinx.serialization.json.buildJsonArray { })
    }

    fun checkRequest(grant: JsonObject, capability: String): JsonObject = buildJsonObject {
        put("grant", grant)
        put("capability", capability)
    }
}
