package dev.ninfenz.mobile.data

/** A7 写作提示：禁词命中 + 术语别名命中（应统一为首选词）；只对正文类块生效。 */
data class StyleHint(
    val term: String,
    val canonical: String? = null
)

object StyleHints {
    private val skipTypes = setOf("code", "table", "math", "diagram", "image", "divider")

    fun forBlock(type: String, text: String, profile: StyleProfile?): List<StyleHint> {
        if (profile == null || text.isBlank() || type in skipTypes) return emptyList()
        val hints = mutableListOf<StyleHint>()
        profile.banned.filter { it.isNotBlank() }.forEach { term ->
            if (text.contains(term, ignoreCase = true)) hints += StyleHint(term, null)
        }
        profile.glossary.forEach { (term, aliases) ->
            aliases.filter { it.isNotBlank() && it != term }.forEach { alias ->
                if (text.contains(alias, ignoreCase = false)) hints += StyleHint(alias, term)
            }
        }
        return hints.distinctBy { it.term to it.canonical }
    }
}
