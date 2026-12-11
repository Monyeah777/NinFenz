package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * Custom 模式的逐工具权限（v2 §1.3 / §2.5 第一层能力覆盖）。
 *
 * 覆盖只能由**用户设置**产生并落盘；模型/计划不能写。`delete_draft` 等默认拒绝的工具
 * 只有在这里显式改成 allow/ask 才会进入执行面（不可逆仍会被强制 ASK）。
 */
class AgentToolOverrides(private val filesDir: File) {

    private fun file(): File = File(filesDir, "agent-tool-overrides.json")

    fun load(): Map<String, AgentDecision> {
        val f = file()
        if (!f.isFile) return emptyMap()
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != "nf-agent-tool-overrides/1") return emptyMap()
            (root["overrides"] as? JsonObject).orEmpty().mapNotNull { (tool, value) ->
                val decision = (value as? JsonPrimitive)?.contentOrNull?.let { text ->
                    when (text) {
                        "allow" -> AgentDecision.ALLOW
                        "ask" -> AgentDecision.ASK
                        "deny" -> AgentDecision.DENY
                        else -> null
                    }
                } ?: return@mapNotNull null
                tool to decision
            }.toMap()
        }.getOrDefault(emptyMap())
    }

    fun save(overrides: Map<String, AgentDecision>) {
        val json = buildJsonObject {
            put("schema", "nf-agent-tool-overrides/1")
            put("overrides", buildJsonObject {
                overrides.toSortedMap().forEach { (tool, decision) ->
                    put(tool, JsonPrimitive(decision.name.lowercase()))
                }
            })
        }
        AtomicFiles.writeText(file(), json.toString())
    }

    fun set(toolId: String, decision: AgentDecision): Map<String, AgentDecision> {
        val next = load() + (toolId to decision)
        save(next)
        return next
    }

    fun clear(toolId: String): Map<String, AgentDecision> {
        val next = load() - toolId
        save(next)
        return next
    }

    fun cycle(toolId: String): AgentDecision {
        val current = load()[toolId]
        val next = when (current) {
            null -> AgentDecision.ALLOW
            AgentDecision.ALLOW -> AgentDecision.ASK
            AgentDecision.ASK -> AgentDecision.DENY
            AgentDecision.DENY -> AgentDecision.ALLOW
        }
        set(toolId, next)
        return next
    }
}
