package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.model.CompiledPromptPack
import dev.ninfenz.mobile.model.PromptPackModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** prompt-compile 调用的结果（失败必带 code/message/fix，不吞错）。 */
sealed interface PromptCompileOutcome {
    data class Ok(val pack: CompiledPromptPack, val raw: JsonObject) : PromptCompileOutcome
    data class Failure(val code: String, val message: String, val fix: String) : PromptCompileOutcome
}

/**
 * 提示词编译器：把 md-spec + 已给素材交给核心编译成 nf-prompt-pack/1。
 * 纯离线（无网络权限），只在未注入桥时才取全局 Core.bridge。
 */
class PromptCompiler(private val injectedBridge: CoreBridge? = null) {

    private fun bridge(): CoreBridge? = injectedBridge ?: runCatching { Core.bridge }.getOrNull()

    suspend fun compile(
        spec: JsonObject,
        inputs: Map<String, String> = emptyMap(),
        style: String? = null,
        lang: String? = null
    ): PromptCompileOutcome = withContext(Dispatchers.IO) {
        val core = bridge() ?: return@withContext PromptCompileOutcome.Failure(
            "NF-E-005",
            "原生核心不可用，无法编译提示词包",
            "重装原生库并运行诊断；提示词编译需要 nf-app-core/1"
        )
        val payload = buildJsonObject {
            put("spec", spec)
            put("inputs", buildJsonObject { inputs.forEach { (k, v) -> put(k, v) } })
            if (style != null) put("style", style)
            if (lang != null) put("lang", lang)
        }
        val response = core.call("prompt-compile", payload)
        val raw = response.resultObject()
        if (!response.ok || raw == null) {
            return@withContext PromptCompileOutcome.Failure(
                response.error?.code ?: "NF-E-002",
                response.error?.message ?: "prompt-compile 无结果",
                response.error?.fix ?: "检查 spec 与核心版本后重试"
            )
        }
        val pack = runCatching { PromptPackModel.parse(raw) }.getOrElse { t ->
            return@withContext PromptCompileOutcome.Failure(
                "NF-E-002",
                "提示词包解析失败：" + (t.message ?: t.javaClass.simpleName),
                "确认核心版本支持 nf-prompt-pack/1 后重试"
            )
        }
        PromptCompileOutcome.Ok(pack, raw)
    }
}

/**
 * 把 bundle 的分段按未跳过任务顺序映射回槽位：{SLT-01: 第一段, SLT-02: 第二段, ...}。
 * 段数与任务数不一致时返回 null（宁可让 UI 提示重试，也不静默错配）。
 */
fun chunksToSlots(pack: CompiledPromptPack): Map<String, String>? {
    val active = pack.activeTasks()
    val chunks = pack.bundleChunks()
    if (active.isEmpty() || chunks.size != active.size) return null
    return active.mapIndexed { index, task -> task.slotId to chunks[index] }.toMap()
}
