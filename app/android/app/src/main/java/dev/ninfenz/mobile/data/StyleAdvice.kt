package dev.ninfenz.mobile.data

/** A7：风格约束提示（只建议，不改写）——人称漂移、正式度口语词。 */
data class StyleAdvice(val kind: String, val expected: String = "", val detected: String = "")

object StyleAdviceHints {
    private val skipTypes = setOf("code", "table", "math", "diagram", "image", "divider")
    private val first = Regex("我|我们|咱们")
    private val second = Regex("你|您|你们")
    private val third = Regex("他|她|它|他们|她们|它们")
    private val casual = Regex("啊|吧|呢|啦|嘛")
    private val formalTones = setOf("formal", "正式", "严谨", "公文")

    fun forBlock(type: String, text: String, profile: StyleProfile?): List<StyleAdvice> {
        if (profile == null || text.isBlank() || type in skipTypes) return emptyList()
        val advice = mutableListOf<StyleAdvice>()
        val expected = profile.person.trim().lowercase()
        if (expected in setOf("first", "second", "third")) {
            val detected = when {
                first.containsMatchIn(text) -> "first"
                second.containsMatchIn(text) -> "second"
                third.containsMatchIn(text) -> "third"
                else -> null
            }
            if (detected != null && detected != expected) {
                advice += StyleAdvice("person", expected, detected)
            }
        }
        if (profile.tone.trim().lowercase() in formalTones && casual.containsMatchIn(text)) {
            advice += StyleAdvice("tone", profile.tone)
        }
        return advice
    }
}
