package dev.ninfenz.mobile.model

/**
 * C8 V1：自然语言命令（一句话 → 一个命令 id）。
 *
 * 只做离线关键词规则，不做模型猜测：命中返回命令 id，没命中返回 null（面板继续按标题过滤）。
 * 规则顺序 = 优先级；同一句命中多个时取更具体的动作。
 */
object CommandNl {
    private val RULES: List<Pair<String, List<String>>> = listOf(
        "nf_doc_merge" to listOf("合并草稿", "合并两稿", "合并文档", "merge"),
        "pack_update" to listOf("更新包", "pack 更新", "pack update"),
        "project_import" to listOf("导入项目", "项目包"),
        "export_center" to listOf("导出", "交付", "打包成稿", "export"),
        "templates" to listOf("模板", "template"),
        "quick" to listOf("快速写", "快速起稿", "马上写", "quick"),
        "import" to listOf("导入素材", "导入内容", "素材", "import"),
        "search" to listOf("搜索", "查找", "找一下", "search", "find"),
        "new_project" to listOf("新建项目", "建项目", "new project"),
        "recipes" to listOf("配方", "recipe"),
        "portable" to listOf("迁移", "备份", "portable"),
        "inbox" to listOf("收件箱", "收件", "inbox"),
        "library" to listOf("草稿库", "素材库", "库", "library"),
        "assembly" to listOf("装配", "成品预览", "assemble"),
        "settings" to listOf("设置", "偏好", "settings"),
        "about" to listOf("关于", "版本", "about"),
    )

    /** 返回命令 id；未命中 null（不猜）。大小写不敏感。 */
    fun resolve(raw: String): String? {
        val text = raw.trim().lowercase()
        if (text.isEmpty()) return null
        for ((id, words) in RULES) {
            if (words.any { text.contains(it) }) return id
        }
        return null
    }
}
