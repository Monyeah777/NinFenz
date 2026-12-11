package dev.ninfenz.mobile.data

/**
 * C1 V2：本地意图路由（一句话 → 动作）。
 *
 * 纯规则、离线、可解释：只按关键词表命中，输出 kind + 命中的信号词 + 置信度；
 * 不确定就回落 [Kind.WRITE]（把这句话当作草稿开头），不猜用户没说的动作。
 * 不联网、不调用模型，结果确定（同一输入同一输出）。
 */
object IntentRouter {

    enum class Kind { WRITE, CONTINUE, IMPORT, SEARCH, TEMPLATES, EXPORT, READ, UNKNOWN }

    data class Route(
        val kind: Kind,
        val signal: String,
        val confidence: Int,
        val fallback: Boolean = false,
    )

    /** 顺序即优先级：越具体的动作越靠前；同一句命中多个时取第一个。 */
    private val RULES: List<Pair<Kind, List<String>>> = listOf(
        Kind.CONTINUE to listOf("继续上次", "接着写", "继续写", "上次", "continue", "resume"),
        Kind.TEMPLATES to listOf("模板", "套用", "template"),
        Kind.SEARCH to listOf("搜索", "搜", "查找", "找一下", "search", "find"),
        Kind.EXPORT to listOf("导出", "交付", "打包", "成稿", "export", "publish"),
        Kind.IMPORT to listOf("导入", "素材", "摘录", "剪藏", "import", "clip", "source"),
        Kind.READ to listOf("阅读", "看看", "读", "read"),
        Kind.WRITE to listOf("写", "起草", "开始", "草稿", "draft", "write", "compose"),
    )

    const val STRONG = 90
    const val WEAK = 55

    fun route(raw: String): Route {
        val text = raw.trim().lowercase()
        if (text.isEmpty()) return Route(Kind.UNKNOWN, "", 0)
        for ((kind, words) in RULES) {
            val hit = words.firstOrNull { text.contains(it) }
            if (hit != null) {
                // 命中词越长越可信；单字符「写」「读」只给弱置信度。
                val confidence = if (hit.length <= 1) WEAK else STRONG
                return Route(kind, hit, confidence)
            }
        }
        // 没有任何动作词：这句话本身更像要写的内容，回落起草（不猜别的动作）。
        return Route(Kind.WRITE, "", 30, fallback = true)
    }

    /** UI 提示用：动作名（中文），未知/回落都给「开始写」。 */
    fun actionLabel(route: Route): String = when (route.kind) {
        Kind.WRITE -> "开始写"
        Kind.CONTINUE -> "继续上次"
        Kind.IMPORT -> "从素材开始"
        Kind.SEARCH -> "搜索"
        Kind.TEMPLATES -> "模板"
        Kind.EXPORT -> "导出"
        Kind.READ -> "阅读"
        Kind.UNKNOWN -> "开始写"
    }
}
