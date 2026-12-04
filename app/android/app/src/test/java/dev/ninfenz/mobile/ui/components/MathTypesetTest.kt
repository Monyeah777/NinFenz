package dev.ninfenz.mobile.ui.components

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A11 数学：TeX 子集解析 + 盒模型布局（假测量器，几何可断言）。 */
class MathTypesetTest {

    private class FakeMetrics : MathMetrics {
        override fun measure(text: String, size: Float, italic: Boolean): MathText =
            MathText(
                width = text.length * size * 0.5f,
                ascent = size * 0.8f,
                descent = size * 0.2f
            )
    }

    private val metrics = FakeMetrics()
    private fun size() = 20f

    private fun unwrap(node: MathNode?): MathNode? =
        if (node is MathNode.Row && node.children.size == 1) node.children[0] else node

    private fun layout(tex: String): MathBox {
        val node = MathParser.parse(tex)
        assertNotNull("应能解析：$tex", node)
        return MathLayout.layout(node!!, metrics, size())
    }

    private fun glyphs(box: MathBox): List<MathPrimitive.Glyph> =
        box.primitives.filterIsInstance<MathPrimitive.Glyph>()

    @Test
    fun parsesScriptAndFraction() {
        val node = MathParser.parse("x^2 + \\frac{a}{b}") as MathNode.Row
        assertTrue(node.children.any { it is MathNode.Script })
        assertTrue(node.children.any { it is MathNode.Fraction })
    }

    @Test
    fun parsesRootWithIndex() {
        val node = unwrap(MathParser.parse("\\sqrt[3]{x}")) as MathNode.Root
        assertEquals("3", (unwrap(node.index) as MathNode.Symbol).text)
    }

    @Test
    fun parsesDelimitedBody() {
        val node = unwrap(MathParser.parse("\\left( a + b \\right)")) as MathNode.Delim
        assertEquals("(", node.open)
        assertEquals(")", node.close)
    }

    @Test
    fun parsesBigOpLimits() {
        val node = MathParser.parse("\\sum_{i=1}^{n} i") as MathNode.Row
        val op = node.children.filterIsInstance<MathNode.BigOp>().first()
        assertNotNull(op.sub)
        assertNotNull(op.sup)
    }

    @Test
    fun textRunKeepsSpacesAndCjk() {
        val node = unwrap(MathParser.parse("\\text{a b 中文}")) as MathNode.TextRun
        assertEquals("a b 中文", node.text)
    }

    @Test
    fun unknownCommandFailsClosed() {
        assertNull(MathParser.parse("\\unknown{x}"))
    }

    @Test
    fun unbalancedBracesFailClosed() {
        assertNull(MathParser.parse("{a"))
        assertNull(MathParser.parse("a}"))
        assertNull(MathParser.parse("\\frac{a}"))
    }

    @Test
    fun overlongInputFailsClosed() {
        assertNull(MathParser.parse("x".repeat(2001)))
    }

    @Test
    fun fractionHasRuleAboveBaselineAndBothParts() {
        val box = layout("\\frac{a}{b}")
        val rule = box.primitives.filterIsInstance<MathPrimitive.Rule>().first()
        assertTrue("分数线在基线上方", rule.y < 0f)
        assertTrue("分数有上下两部分", glyphs(box).map { it.text }.containsAll(listOf("a", "b")))
        assertTrue("分数线不超出盒子宽度", rule.x + rule.width <= box.width + 0.01f)
    }

    @Test
    fun scriptRaisesSupAndKeepsBaseWidth() {
        val box = layout("x^2")
        val sup = glyphs(box).first { it.text == "2" }
        val base = glyphs(box).first { it.text == "x" }
        assertTrue("上标基线上移", sup.y < base.y)
        assertTrue("上标字号更小", sup.size < base.size)
    }

    @Test
    fun rowAddsOperatorSpacing() {
        val box = layout("a+b")
        // 20px 字号：a/+/b 各宽 10，两侧各 4.4 间距。
        assertEquals(38.8f, box.width, 0.05f)
    }

    @Test
    fun rootHasRadicalAndOverbar() {
        val box = layout("\\sqrt{x}")
        assertTrue("根号用折线绘制", box.primitives.filterIsInstance<MathPrimitive.Line>().isNotEmpty())
        val rule = box.primitives.filterIsInstance<MathPrimitive.Rule>().first()
        assertTrue("根号上划线在正文上方", rule.y < 0f)
    }

    @Test
    fun delimiterWrapsBody() {
        val body = layout("a")
        val wrapped = layout("\\left(a\\right)")
        assertTrue(wrapped.width > body.width)
        assertTrue(glyphs(wrapped).map { it.text }.containsAll(listOf("(", ")")))
    }

    @Test
    fun bigOpLimitsIncreaseAscent() {
        val withLimits = layout("\\sum_{i=1}^{n}")
        val plain = layout("\\sum")
        assertTrue(withLimits.ascent > plain.ascent)
    }
}
