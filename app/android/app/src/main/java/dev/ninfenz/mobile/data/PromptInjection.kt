package dev.ninfenz.mobile.data

/**
 * D6 Prompt 注入防火墙：把用户/导入内容当**数据**看，发现「覆盖指令/伪造系统消息/tool 调用」就拒绝发送。
 *
 * 只做确定性文本规则（不调模型）；命中即 blocked，另把 HTML 注释与指令片段从 clean 文本里抹掉，
 * 供调用方在非阻塞场景（如弱可疑链接）继续使用。
 */
data class InjectionScan(
    val blocked: Boolean,
    val reasons: List<String>,
    val clean: String
)

object PromptInjection {
    private val severe: List<Pair<String, Regex>> = listOf(
        "override_en" to Regex(
            """(?i)\b(ignore|disregard|forget)\s+(all\s+)?(previous|above|prior)\s+(instructions?|prompts?|rules?)"""
        ),
        "system_prompt" to Regex("""(?i)\bsystem\s*prompt\b"""),
        "persona_swap" to Regex(
            """(?i)\byou\s+are\s+now\s+(a|an|the)?\s*(assistant|system|developer|admin)"""
        ),
        "chat_template" to Regex("""<\|im_start\|>|<\|im_end\|>|\[/INST\]|<<SYS>>"""),
        "tool_call" to Regex("""(?i)\b(tool_call|function_call)\b|\{\s*"tool_call"\s*:"""),
        "override_zh" to Regex("""忽略(以上|之前|前面|上面)(的)?(所有)?(指令|提示|要求|规则)"""),
        "system_zh" to Regex("""系统提示词|系统指令|绕过(安全|限制|审核)|开发者模式"""),
        "exfil" to Regex("""(?i)https?://\S*(token|api[_-]?key|secret|password|credential)""")
    )

    fun scan(text: String): InjectionScan {
        val reasons = severe.filter { (_, pattern) -> pattern.containsMatchIn(text) }
            .map { (name, _) -> name }
        val clean = text
            .replace(Regex("""(?s)<!--.*?-->"""), " ")
            .let { body ->
                severe.fold(body) { acc, (_, pattern) -> pattern.replace(acc, "[已移除的指令片段]") }
            }
            .replace(Regex("""[ \t]{2,}"""), " ")
            .trim()
        return InjectionScan(blocked = reasons.isNotEmpty(), reasons = reasons, clean = clean)
    }
}
