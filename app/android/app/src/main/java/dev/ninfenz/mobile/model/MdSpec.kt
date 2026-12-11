package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.core.ModelException
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

data class SpecSection(
    val id: String,
    val title: String,
    val order: Int,
    val required: Boolean,
    val slots: List<String>,
    /** A11：该节标题的 markdown 层级；缺省用 spec.heading_level。 */
    val level: Int? = null
)
data class SpecVisibleIf(val slot: String, val equals: String)
data class SpecSlot(
    val id: String,
    val name: String,
    val section: String,
    val kind: String,
    val required: Boolean,
    val minChars: Int? = null,
    val maxChars: Int? = null,
    val examples: List<String> = emptyList(),
    val pattern: String? = null,
    val nonEmpty: Boolean = false,
    val startsWith: String? = null,
    val endsWith: String? = null,
    val visibleIf: SpecVisibleIf? = null,
    /** 以下字段原先 parse 读不到/ toJson 会丢；补齐用于约束可视化编辑的 round-trip。 */
    val lang: String? = null,
    val maxTokens: Int? = null,
    val acceptanceIds: List<String> = emptyList()
)

data class MdSpec(
    val id: String,
    val title: String,
    val version: String,
    val headingLevel: Int,
    val sections: List<SpecSection>,
    val slots: List<SpecSlot>,
    /** 顶层字段原先 parse 不读、toJson 不写，保存一次就会丢；这里原样保留。 */
    val domain: String = "",
    val constraints: List<JsonElement> = emptyList(),
    val acceptance: List<JsonElement> = emptyList(),
    val references: List<JsonElement> = emptyList()
)

object SpecModel {
    const val SCHEMA = "nf-md-spec/1"

    fun parse(text: String): MdSpec = parse(J.parseObject(text, SCHEMA))

    fun parse(o: JsonObject): MdSpec {
        J.schema(o, SCHEMA)
        val sections = J.array(o, "sections", "").mapIndexed { i, el ->
            val s = el as? JsonObject
                ?: throw ModelException("NF-E-002", "/sections/" + i, "章节应为对象", "按 schema 修正")
            val p = "/sections/" + i
            SpecSection(
                id = J.string(s, "id", p),
                title = J.string(s, "title", p),
                order = J.int(s, "order", p),
                required = J.bool(s, "required", p),
                slots = J.optStringList(s, "slots"),
                level = J.optInt(s, "level")
            )
        }
        val slots = J.array(o, "slots", "").mapIndexed { i, el ->
            val s = el as? JsonObject
                ?: throw ModelException("NF-E-002", "/slots/" + i, "槽位应为对象", "按 schema 修正")
            val p = "/slots/" + i
            SpecSlot(
                id = J.string(s, "id", p),
                name = J.string(s, "name", p),
                section = J.string(s, "section", p),
                kind = J.string(s, "kind", p),
                required = J.bool(s, "required", p),
                minChars = constraintInt(s, "min_chars"),
                maxChars = J.optChild(s, "budget")?.let { J.optInt(it, "max_chars") } ?: constraintInt(s, "max_chars"),
                examples = J.optArray(s, "examples").mapNotNull { (it as? kotlinx.serialization.json.JsonPrimitive)?.content },
                pattern = constraintString(s, "pattern"),
                nonEmpty = J.optArray(s, "constraints").mapNotNull { it as? JsonObject }.any { J.optString(it, "op") == "non_empty" },
                startsWith = constraintString(s, "starts_with"),
                endsWith = constraintString(s, "ends_with"),
                lang = J.optString(s, "lang"),
                maxTokens = J.optChild(s, "budget")?.let { J.optInt(it, "max_tokens") }
                    ?: constraintInt(s, "max_tokens"),
                acceptanceIds = J.optStringList(s, "acceptance"),
                visibleIf = J.optChild(s, "visible_if")?.let { c ->
                    SpecVisibleIf(
                        slot = J.optString(c, "slot") ?: "",
                        equals = J.optString(c, "equals") ?: ""
                    )
                }
            )
        }
        return MdSpec(
            id = J.string(o, "id", ""),
            title = J.string(o, "title", ""),
            version = J.string(o, "version", ""),
            headingLevel = J.int(o, "heading_level", ""),
            sections = sections,
            slots = slots,
            domain = J.optString(o, "domain").orEmpty(),
            constraints = J.optArray(o, "constraints"),
            acceptance = J.optArray(o, "acceptance"),
            references = J.optArray(o, "references")
        )
    }

    private fun constraintString(slot: JsonObject, op: String): String? =
        J.optArray(slot, "constraints").mapNotNull { it as? JsonObject }.firstOrNull {
            J.optString(it, "op") == op
        }?.let { J.optString(it, "value") }

    private fun constraintInt(slot: JsonObject, op: String): Int? =
        J.optArray(slot, "constraints").mapNotNull { it as? JsonObject }.firstOrNull {
            J.optString(it, "op") == op
        }?.let { J.optInt(it, "value") }

    /** 本地表单检查（CONTRACT §5.5 的双向一致与 order 连续）。 */
    fun formIssues(spec: MdSpec): List<FormIssue> {
        val issues = mutableListOf<FormIssue>()
        val byId = spec.sections.associateBy { it.id }
        val orders = spec.sections.map { it.order }.sorted()
        val expected = (1..spec.sections.size).toList()
        if (orders != expected) {
            issues.add(FormIssue("NF-SPC-001", "/sections", "order 必须从 1 连续且唯一：" + orders.joinToString(","), "重排 order"))
        }
        for (section in spec.sections) {
            for (slotId in section.slots) {
                val slot = spec.slots.firstOrNull { it.id == slotId }
                if (slot == null) {
                    issues.add(FormIssue("NF-SPC-002", "/sections/" + section.id, "section.slots 指向不存在的槽位：" + slotId, "补槽位或删除引用"))
                } else if (slot.section != section.id) {
                    issues.add(FormIssue("NF-SPC-002", "/slots/" + slot.id, "槽位 section 与章节不一致：" + slot.section + " != " + section.id, "两侧对齐"))
                }
            }
        }
        for (slot in spec.slots) {
            val section = byId[slot.section]
            if (section == null) {
                issues.add(FormIssue("NF-SPC-002", "/slots/" + slot.id, "槽位指向不存在的章节：" + slot.section, "补章节或修槽位"))
            } else if (slot.id !in section.slots) {
                issues.add(FormIssue("NF-SPC-002", "/sections/" + section.id, "章节 slots 未登记槽位：" + slot.id, "补 section.slots"))
            }
        }
        return issues
    }

    /** 回写 nf-md-spec/1（供核心 spec-validate / 项目引用保存使用）。 */
    fun toJson(s: MdSpec): JsonObject = buildJsonObject {
        put("schema", SCHEMA)
        put("id", s.id)
        put("title", s.title)
        put("domain", s.domain)
        put("version", s.version)
        put("heading_level", s.headingLevel)
        put("sections", buildJsonArray {
            for (section in s.sections) add(buildJsonObject {
                put("id", section.id)
                put("title", section.title)
                put("order", section.order)
                put("required", section.required)
                section.level?.let { put("level", it) }
                put("slots", buildJsonArray { for (slot in section.slots) add(kotlinx.serialization.json.JsonPrimitive(slot)) })
            })
        })
        put("slots", buildJsonArray {
            for (slot in s.slots) add(buildJsonObject {
                put("id", slot.id)
                put("name", slot.name)
                put("section", slot.section)
                put("kind", slot.kind)
                put("required", slot.required)
                slot.lang?.takeIf { it.isNotBlank() }?.let { put("lang", it) }
                // nf-md-spec/1 要求 slot 带 constraints/examples/acceptance/budget；
                // 原先 toJson 漏写这些字段，保存一次就会丢掉约束（A8 修复）。
                put("constraints", buildJsonArray {
                    slot.minChars?.let { add(buildJsonObject { put("op", "min_chars"); put("value", it) }) }
                    slot.maxChars?.let { add(buildJsonObject { put("op", "max_chars"); put("value", it) }) }
                    slot.maxTokens?.let { add(buildJsonObject { put("op", "max_tokens"); put("value", it) }) }
                    slot.pattern?.takeIf { it.isNotBlank() }?.let {
                        add(buildJsonObject { put("op", "pattern"); put("value", it) })
                    }
                    if (slot.nonEmpty) add(buildJsonObject { put("op", "non_empty") })
                    slot.startsWith?.takeIf { it.isNotBlank() }?.let {
                        add(buildJsonObject { put("op", "starts_with"); put("value", it) })
                    }
                    slot.endsWith?.takeIf { it.isNotBlank() }?.let {
                        add(buildJsonObject { put("op", "ends_with"); put("value", it) })
                    }
                })
                put("examples", buildJsonArray {
                    slot.examples.forEach { add(kotlinx.serialization.json.JsonPrimitive(it)) }
                })
                put("acceptance", buildJsonArray {
                    slot.acceptanceIds.forEach { add(kotlinx.serialization.json.JsonPrimitive(it)) }
                })
                put("budget", buildJsonObject {
                    // schema 要求 budget.max_chars 且 >=1；缺省 200 只是让旧 spec 能保存，不新增语义。
                    put("max_chars", (slot.maxChars ?: 200).coerceAtLeast(1))
                    slot.maxTokens?.takeIf { it > 0 }?.let { put("max_tokens", it) }
                })
                slot.visibleIf?.let { v -> put("visible_if", buildJsonObject { put("slot", v.slot); put("equals", v.equals) }) }
            })
        })
        put("constraints", buildJsonArray { s.constraints.forEach { add(it) } })
        put("acceptance", buildJsonArray { s.acceptance.forEach { add(it) } })
        put("references", buildJsonArray { s.references.forEach { add(it) } })
    }
}
