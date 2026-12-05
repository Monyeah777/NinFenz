package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * v2 §2.5 第二层：单次调用审批。
 *
 * - `ONCE`：只放行一次（执行器 consume 后失效）；
 * - `SESSION`：本会话 30 分钟有效（默认，过期即失效）；
 * - `ALWAYS`：跨会话保留，可随时「一键收回」；
 * - `DENY`：本会话显式拒绝（压过一切 allow）。
 */
enum class AgentApprovalKind { ONCE, SESSION, ALWAYS, DENY }

data class AgentApproval(
    val toolId: String,
    val kind: AgentApprovalKind,
    val grantedAt: Long,
    val expiresAt: Long?
)

class AgentApprovalLedger(
    private val now: () -> Long,
    private val sessionMs: Long = SESSION_MS
) {
    private val entries = mutableMapOf<String, AgentApproval>()

    fun grant(toolId: String, kind: AgentApprovalKind) {
        entries[toolId] = when (kind) {
            AgentApprovalKind.SESSION -> AgentApproval(toolId, kind, now(), now() + sessionMs)
            else -> AgentApproval(toolId, kind, now(), null)
        }
    }

    fun revoke(toolId: String) {
        entries.remove(toolId)
    }

    /** 撤销所有授权（设置页「撤销所有授权」）：内存 + 持久化 always 一起清。 */
    fun revokeAll() {
        entries.clear()
    }

    /** 当前有效审批（过期项被清掉）；DENY 也返回，由策略判定拒绝。 */
    fun active(): Map<String, AgentApprovalKind> {
        val t = now()
        val iterator = entries.entries.iterator()
        while (iterator.hasNext()) {
            val entry = iterator.next().value
            if (entry.expiresAt != null && entry.expiresAt <= t) iterator.remove()
        }
        return entries.mapValues { it.value.kind }
    }

    /** once 用后即焚；返回审批是否仍有效。 */
    fun consume(toolId: String): Boolean {
        val entry = entries[toolId] ?: return false
        if (entry.expiresAt != null && entry.expiresAt <= now()) {
            entries.remove(toolId)
            return false
        }
        if (entry.kind == AgentApprovalKind.ONCE) entries.remove(toolId)
        return true
    }

    companion object {
        const val SESSION_MS: Long = 30 * 60 * 1000L
    }
}

/**
 * always 审批的本地持久化：`files/agent-approvals.json`。
 * 只存 `always`（once/session/deny 属于会话态，不落盘）；损坏时按空处理（fail-closed 到无审批）。
 */
class AgentApprovalStore(private val filesDir: File) {
    private fun file(): File = File(filesDir, "agent-approvals.json")

    fun load(): List<String> {
        val f = file()
        if (!f.isFile) return emptyList()
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != "nf-agent-approvals/1") return emptyList()
            (root["always"] as? JsonArray).orEmpty().mapNotNull { it.jsonPrimitive.contentOrNull }
        }.getOrDefault(emptyList())
    }

    fun save(always: Collection<String>) {
        file().parentFile?.mkdirs()
        val json = buildJsonObject {
            put("schema", "nf-agent-approvals/1")
            put("always", buildJsonArray { always.sorted().forEach { add(kotlinx.serialization.json.JsonPrimitive(it)) } })
        }
        AtomicFiles.writeText(file(), json.toString())
    }

    /** 把持久化的 always 灌进台账（已是 ALWAYS 的不重复写）。 */
    fun restoreInto(ledger: AgentApprovalLedger) {
        load().forEach { ledger.grant(it, AgentApprovalKind.ALWAYS) }
    }

    fun persistFrom(ledger: AgentApprovalLedger) {
        save(ledger.active().filterValues { it == AgentApprovalKind.ALWAYS }.keys)
    }
}

/** 审批的宿主模型（UI 只认这几个动作；未知动作拒绝）。 */
object AgentApprovalActions {
    fun parse(text: String): AgentApprovalKind? = when (text) {
        "once" -> AgentApprovalKind.ONCE
        "session" -> AgentApprovalKind.SESSION
        "always" -> AgentApprovalKind.ALWAYS
        "deny" -> AgentApprovalKind.DENY
        else -> null
    }

    fun label(kind: AgentApprovalKind): String = when (kind) {
        AgentApprovalKind.ONCE -> "once"
        AgentApprovalKind.SESSION -> "session"
        AgentApprovalKind.ALWAYS -> "always"
        AgentApprovalKind.DENY -> "deny"
    }
}

/** 便于测试/策略传参：把台账快照转成策略要的 map（空台账 → 空 map）。 */
fun AgentApprovalLedger.snapshot(): Map<String, AgentApprovalKind> = active()

/** 审批对象（可选落 trace）：只记录工具与档位，不记录用户输入内容。 */
fun approvalEvent(stepId: String, tool: String, kind: AgentApprovalKind, at: Long): JsonObject =
    buildJsonObject {
        put("step_id", stepId)
        put("tool", tool)
        put("kind", AgentApprovalActions.label(kind))
        put("at", at)
    }
