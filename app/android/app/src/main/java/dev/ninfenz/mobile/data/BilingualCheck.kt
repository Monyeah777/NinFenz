package dev.ninfenz.mobile.data

/** A10：双语进度与术语缺失检查（纯函数，不翻译）。 */
object BilingualCheck {
    fun translated(targets: Map<String, String>, total: Int): Pair<Int, Int> {
        val done = targets.count { (_, value) -> value.isNotBlank() }
        return done to total
    }

    fun missingTerms(target: String, terms: List<String>): List<String> =
        terms.filter { it.isNotBlank() && !target.contains(it) }
}
