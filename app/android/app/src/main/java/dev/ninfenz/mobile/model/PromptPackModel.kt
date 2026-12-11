package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.core.ModelException
import kotlinx.serialization.json.JsonObject

/** 提示词包里的验收项（与 nf-prompt-pack/1 的 acceptance 对齐）。 */
data class CompiledPromptAcceptance(val id: String, val description: String, val severity: String)

/** 一个槽位对应一条提示词任务。skipped=true 表示 visible_if 不满足，不进 bundle。 */
data class CompiledPromptTask(
    val id: String,
    val sectionId: String,
    val slotId: String,
    val title: String,
    val kind: String,
    val prompt: String,
    val maxChars: Int,
    val maxTokens: Int? = null,
    val acceptance: List<CompiledPromptAcceptance> = emptyList(),
    val skipped: Boolean = false
)

/** prompt-compile 的产物（nf-prompt-pack/1）：确定性、无时间戳。 */
data class CompiledPromptPack(
    val specDigest: String,
    val style: String? = null,
    val lang: String? = null,
    val tasks: List<CompiledPromptTask>,
    val bundleMarkdown: String
) {
    fun activeTasks(): List<CompiledPromptTask> = tasks.filter { !it.skipped }

    /** bundle 按独占行 --- 分段的段数（应与 activeTasks 数一致；用于导入前自检）。 */
    fun bundleChunks(): List<String> =
        bundleMarkdown.split(Regex("(?m)^\\s*---\\s*$")).map { it.trim() }.filter { it.isNotEmpty() }
}

/** nf-prompt-pack/1 解析（fail-closed：缺字段/类型错抛 ModelException）。 */
object PromptPackModel {
    const val SCHEMA = "nf-prompt-pack/1"

    fun parse(text: String): CompiledPromptPack = parse(J.parseObject(text, SCHEMA))

    fun parse(o: JsonObject): CompiledPromptPack {
        J.schema(o, SCHEMA)
        val tasks = J.array(o, "tasks", "").mapIndexed { i, el ->
            val t = el as? JsonObject
                ?: throw ModelException("NF-E-002", "/tasks/" + i, "任务应为对象", "按 nf-prompt-pack schema 修正")
            val p = "/tasks/" + i
            CompiledPromptTask(
                id = J.string(t, "id", p),
                sectionId = J.string(t, "section_id", p),
                slotId = J.string(t, "slot_id", p),
                title = J.string(t, "title", p),
                kind = J.string(t, "kind", p),
                prompt = J.string(t, "prompt", p),
                maxChars = J.int(t, "max_chars", p),
                maxTokens = J.optInt(t, "max_tokens"),
                acceptance = J.optArray(t, "acceptance").mapIndexed { j, a ->
                    val ao = a as? JsonObject
                        ?: throw ModelException("NF-E-002", p + "/acceptance/" + j, "验收项应为对象", "按 schema 修正")
                    CompiledPromptAcceptance(
                        id = J.string(ao, "id", p + "/acceptance/" + j),
                        description = J.string(ao, "description", p + "/acceptance/" + j),
                        severity = J.string(ao, "severity", p + "/acceptance/" + j)
                    )
                },
                skipped = J.optBool(t, "skipped") ?: false
            )
        }
        if (tasks.isEmpty()) {
            throw ModelException("NF-E-002", "/tasks", "提示词包没有任务", "重新运行 prompt-compile 生成任务")
        }
        return CompiledPromptPack(
            specDigest = J.string(o, "spec_digest", ""),
            style = J.optString(o, "style"),
            lang = J.optString(o, "lang"),
            tasks = tasks,
            bundleMarkdown = J.string(o, "bundle_markdown", "")
        )
    }
}
