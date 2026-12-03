package dev.ninfenz.mobile.model

/**
 * C8 命令面板目录：22 个动作（其中 2 个审计/Pro 门禁内），
 * 非审计构建下也有 20 个高频动作可键盘完成。
 */
object CommandCatalog {
    data class Spec(val id: String, val auditOnly: Boolean = false)

    val ALL: List<Spec> = listOf(
        Spec("import"),
        Spec("inbox"),
        Spec("new_project"),
        Spec("quick"),
        Spec("search"),
        Spec("library"),
        Spec("recipes"),
        Spec("export_center"),
        Spec("portable"),
        Spec("templates"),
        Spec("extensions"),
        Spec("assembly"),
        Spec("pack_center"),
        Spec("settings"),
        Spec("error_codes"),
        Spec("project_import"),
        Spec("pro"),
        Spec("about"),
        Spec("design_system"),
        Spec("patch"),
        Spec("nf_doc_merge"),
        Spec("pack_update", auditOnly = true),
        Spec("ccos", auditOnly = true),
        Spec("decision_log", auditOnly = true)
    )
}
