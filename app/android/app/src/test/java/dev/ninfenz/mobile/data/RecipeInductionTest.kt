package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A8 V2：从样例归纳体裁/输出预设（启发式，理由可查）。 */
class RecipeInductionTest {

    @Test
    fun reportHeadingsInduceReportForm() {
        val sample = """
            # 摘要
            正文。

            # 背景
            背景正文。

            # 发现
            发现正文。

            # 建议
            建议正文。
        """.trimIndent()
        val inferred = RecipeInduction.infer(sample)
        assertEquals("report", inferred.form)
        assertTrue("多标题应加 html 预设", inferred.presets.contains("html"))
        assertTrue(inferred.reasons.any { it.contains("报告结构词") })
    }

    @Test
    fun dialogueAndHeadingsInduceNovel() {
        val sample = """
            # 第一章
            「你来了。」他说。
            > 她点头。
            # 第二章
            正文。
        """.trimIndent()
        val inferred = RecipeInduction.infer(sample)
        assertEquals("novel", inferred.form)
        assertTrue(inferred.reasons.any { it.contains("对白") })
    }

    @Test
    fun bulletsInduceTutorialAndPlainTextFallsBack() {
        val tutorial = "- 第一步\n- 第二步\n- 第三步\n"
        assertEquals("tutorial", RecipeInduction.infer(tutorial).form)
        val plain = "一段没有任何结构的正文。"
        val inferred = RecipeInduction.infer(plain)
        assertEquals("other", inferred.form)
        assertEquals(listOf("longform"), inferred.presets)
        assertTrue(inferred.reasons.isNotEmpty())
    }
}
