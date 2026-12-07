package dev.ninfenz.studio.production

/** 桌面生产模板：只提供可编辑起点，不伪装成核心 Spec/Pack。 */
data class ProductionTemplate(
    val id: String,
    val title: String,
    val summary: String,
    val starter: String,
)

object TemplateLibrary {
    val builtin: List<ProductionTemplate> = listOf(
        ProductionTemplate(
            id = "longform",
            title = "长文 / 书稿",
            summary = "章节 + 小节 + 要点，适合书稿/深度文章",
            starter = """
                # 书名或标题

                ## 第一章：问题

                在这里写开场、背景与读者痛点。

                ## 第二章：方法

                - 要点一
                - 要点二
                - 要点三

                ## 第三章：行动

                给出可执行步骤与检查清单。
            """.trimIndent()
        ),
        ProductionTemplate(
            id = "report",
            title = "报告",
            summary = "结论先行 + 证据 + 建议",
            starter = """
                # 报告标题

                ## 结论

                用三句话给出结论。

                ## 证据

                1. 数据/事实一
                2. 数据/事实二

                ## 建议

                - 下一步一
                - 下一步二
            """.trimIndent()
        ),
        ProductionTemplate(
            id = "course",
            title = "课程 / 教程",
            summary = "目标 + 步骤 + 练习",
            starter = """
                # 课程标题

                ## 你将学会

                - 目标一
                - 目标二

                ## 步骤

                ### 1. 准备

                ### 2. 操作

                ### 3. 验证

                ## 练习

                写一个可检查的练习。
            """.trimIndent()
        )
    )

    fun byId(id: String): ProductionTemplate? = builtin.firstOrNull { it.id == id }
}
