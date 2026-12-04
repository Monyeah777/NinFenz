package dev.ninfenz.mobile.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * A11 数学渲染（自研 TeX 子集）：tokenizer/parser → 盒模型布局 → Canvas 绘制。
 *
 * 设计取舍（见 v2 口径「Mermaid/KaTeX：渲染；不借其运行时」）：
 * - 不引 JS/WebView，布局是纯函数、可单测；Paparazzi 能截图，a11y 用 `contentDescription=源文本`；
 * - 只声明支持的子集；未知命令/不平衡括号/超长输入**明确降级**为等宽源码 + 一行提示，不假装支持。
 */
sealed interface MathNode {
    data class Row(val children: List<MathNode>) : MathNode

    enum class Kind { Ord, Op, Rel, Punct, Open, Close }

    data class Symbol(val text: String, val kind: Kind = Kind.Ord, val upright: Boolean = false) : MathNode

    data class Space(val widthEm: Float) : MathNode

    data class Fraction(val num: MathNode, val den: MathNode) : MathNode

    data class Root(val body: MathNode, val index: MathNode? = null) : MathNode

    data class Script(val base: MathNode, val sup: MathNode? = null, val sub: MathNode? = null) : MathNode

    data class BigOp(val text: String, val sub: MathNode? = null, val sup: MathNode? = null) : MathNode

    data class Delim(val open: String, val body: MathNode, val close: String) : MathNode

    data class TextRun(val text: String) : MathNode
}

/** 文本测量抽象：生产用 Compose TextMeasurer，测试用假实现（几何可断言）。 */
interface MathMetrics {
    fun measure(text: String, size: Float, italic: Boolean): MathText
}

data class MathText(val width: Float, val ascent: Float, val descent: Float) {
    val height: Float get() = ascent + descent
}

/** 绘制原语：坐标相对盒子的基线（y=0 是基线，向上为负）。 */
sealed interface MathPrimitive {
    data class Glyph(val text: String, val x: Float, val y: Float, val size: Float, val italic: Boolean) :
        MathPrimitive

    data class Rule(val x: Float, val y: Float, val width: Float, val height: Float) : MathPrimitive

    data class Line(
        val x1: Float,
        val y1: Float,
        val x2: Float,
        val y2: Float,
        val stroke: Float = 0f
    ) : MathPrimitive
}

data class MathBox(
    val width: Float,
    val ascent: Float,
    val descent: Float,
    val primitives: List<MathPrimitive>
) {
    val height: Float get() = ascent + descent

    fun shifted(dx: Float, dy: Float): MathBox = MathBox(
        width = width,
        ascent = ascent,
        descent = descent,
        primitives = primitives.map { primitive ->
            when (primitive) {
                is MathPrimitive.Glyph -> primitive.copy(x = primitive.x + dx, y = primitive.y + dy)
                is MathPrimitive.Rule -> primitive.copy(x = primitive.x + dx, y = primitive.y + dy)
                is MathPrimitive.Line -> primitive.copy(
                    x1 = primitive.x1 + dx,
                    y1 = primitive.y1 + dy,
                    x2 = primitive.x2 + dx,
                    y2 = primitive.y2 + dy
                )
            }
        }
    )
}

/**
 * TeX 子集解析器。支持：数字/字母、希腊字母、常见运算符/关系符、
 * `\frac`、`\sqrt`（可带指数）、`^`/`_`、`{}`、`\left…\right`、`\text{}`、
 * `\sum \prod \int \oint \lim`（上下限）、`\, \; \quad \qquad`。
 * 未知命令、不平衡括号、超长/超深输入返回 null（调用方降级）。
 */
object MathParser {
    private const val MAX_INPUT = 2000
    private const val MAX_DEPTH = 24

    private val greek = mapOf(
        "alpha" to "α", "beta" to "β", "gamma" to "γ", "delta" to "δ", "epsilon" to "ε",
        "zeta" to "ζ", "eta" to "η", "theta" to "θ", "iota" to "ι", "kappa" to "κ",
        "lambda" to "λ", "mu" to "μ", "nu" to "ν", "xi" to "ξ", "pi" to "π",
        "rho" to "ρ", "sigma" to "σ", "tau" to "τ", "upsilon" to "υ", "phi" to "φ",
        "chi" to "χ", "psi" to "ψ", "omega" to "ω",
        "Gamma" to "Γ", "Delta" to "Δ", "Theta" to "Θ", "Lambda" to "Λ", "Xi" to "Ξ",
        "Pi" to "Π", "Sigma" to "Σ", "Phi" to "Φ", "Psi" to "Ψ", "Omega" to "Ω"
    )

    private val symbols = mapOf(
        "cdot" to "·", "times" to "×", "div" to "÷", "pm" to "±", "mp" to "∓",
        "le" to "≤", "leq" to "≤", "ge" to "≥", "geq" to "≥", "ne" to "≠", "neq" to "≠",
        "approx" to "≈", "equiv" to "≡", "infty" to "∞", "partial" to "∂", "nabla" to "∇",
        "to" to "→", "rightarrow" to "→", "leftarrow" to "←", "Rightarrow" to "⇒",
        "in" to "∈", "notin" to "∉", "subset" to "⊂", "supset" to "⊃",
        "cup" to "∪", "cap" to "∩", "forall" to "∀", "exists" to "∃", "emptyset" to "∅",
        "angle" to "∠", "degree" to "°", "prime" to "′", "ldots" to "…", "cdots" to "⋯"
    )

    private val functions = setOf("sin", "cos", "tan", "cot", "log", "ln", "exp", "max", "min", "sup", "inf", "det", "gcd")
    private val bigOps = mapOf("sum" to "∑", "prod" to "∏", "int" to "∫", "oint" to "∮", "lim" to "lim")

    fun parse(src: String): MathNode? {
        if (src.length > MAX_INPUT) return null
        val parser = Parser(src)
        val node = parser.parseRow(topLevel = true) ?: return null
        return if (parser.atEnd()) node else null
    }

    private class Parser(private val src: String) {
        private var pos = 0
        private var depth = 0

        fun atEnd(): Boolean = pos >= src.length

        private fun peek(): Char? = src.getOrNull(pos)

        private fun skipSpaces() {
            while (peek()?.isWhitespace() == true) pos++
        }

        fun parseRow(topLevel: Boolean): MathNode? {
            depth++
            if (depth > MAX_DEPTH) return null
            val children = mutableListOf<MathNode>()
            while (true) {
                skipSpaces()
                val ch = peek() ?: break
                if (ch == '}') break
                val atom = parseAtom() ?: return null
                children += parseScripts(atom) ?: return null
            }
            depth--
            if (topLevel && peek() != null) return null
            return MathNode.Row(children)
        }

        private fun parseAtom(): MathNode? {
            skipSpaces()
            val ch = peek() ?: return null
            return when {
                ch == '{' -> {
                    pos++
                    val inner = parseRow(topLevel = false) ?: return null
                    skipSpaces()
                    if (peek() != '}') return null
                    pos++
                    inner
                }

                ch == '\\' -> parseCommand()

                ch.isDigit() -> {
                    pos++
                    MathNode.Symbol(ch.toString(), MathNode.Kind.Ord, upright = true)
                }

                ch.isLetter() -> {
                    pos++
                    MathNode.Symbol(ch.toString(), MathNode.Kind.Ord, upright = false)
                }

                ch in "+-*/" -> {
                    pos++
                    MathNode.Symbol(ch.toString(), MathNode.Kind.Op, upright = true)
                }

                ch in "=<>" -> {
                    pos++
                    MathNode.Symbol(ch.toString(), MathNode.Kind.Rel, upright = true)
                }

                ch == ',' || ch == ';' -> {
                    pos++
                    MathNode.Symbol(ch.toString(), MathNode.Kind.Punct, upright = true)
                }

                ch == '(' || ch == '[' -> {
                    pos++
                    MathNode.Symbol(ch.toString(), MathNode.Kind.Open, upright = true)
                }

                ch == ')' || ch == ']' -> {
                    pos++
                    MathNode.Symbol(ch.toString(), MathNode.Kind.Close, upright = true)
                }

                ch == '|' -> {
                    pos++
                    MathNode.Symbol("|", MathNode.Kind.Ord, upright = true)
                }

                else -> null
            }
        }

        private fun parseScripts(base: MathNode): MathNode? {
            var sup: MathNode? = null
            var sub: MathNode? = null
            while (true) {
                skipSpaces()
                when (peek()) {
                    '^' -> {
                        if (sup != null) return null
                        pos++
                        sup = parseScriptArg() ?: return null
                    }

                    '_' -> {
                        if (sub != null) return null
                        pos++
                        sub = parseScriptArg() ?: return null
                    }

                    else -> break
                }
            }
            if (sup == null && sub == null) return base
            return if (base is MathNode.BigOp) base.copy(sub = sub, sup = sup)
            else MathNode.Script(base, sup, sub)
        }

        private fun parseScriptArg(): MathNode? {
            skipSpaces()
            val ch = peek() ?: return null
            return if (ch == '{') {
                pos++
                val inner = parseRow(topLevel = false) ?: return null
                skipSpaces()
                if (peek() != '}') return null
                pos++
                inner
            } else {
                parseAtom()
            }
        }

        private fun parseArg(): MathNode? {
            skipSpaces()
            return if (peek() == '{') parseScriptArg() else parseAtom()
        }

        private fun parseCommand(): MathNode? {
            pos++ // backslash
            val ch = peek() ?: return null
            if (!ch.isLetter()) {
                val escaped = when (ch) {
                    '{' -> "{"
                    '}' -> "}"
                    '%' -> "%"
                    '|', '\\' -> "‖"
                    ',' -> return MathNode.Space(0.17f)
                    ';' -> return MathNode.Space(0.28f)
                    '!' -> return MathNode.Space(0f)
                    else -> return null
                }
                pos++
                return MathNode.Symbol(escaped, MathNode.Kind.Ord, upright = true)
            }
            val start = pos
            while (peek()?.isLetter() == true) pos++
            val name = src.substring(start, pos)
            return when {
                name == "frac" -> {
                    val num = parseArg() ?: return null
                    val den = parseArg() ?: return null
                    MathNode.Fraction(num, den)
                }

                name == "sqrt" -> {
                    var index: MathNode? = null
                    skipSpaces()
                    if (peek() == '[') {
                        pos++
                        index = parseRowUntil(']') ?: return null
                        skipSpaces()
                        if (peek() != ']') return null
                        pos++
                    }
                    val body = parseArg() ?: return null
                    MathNode.Root(body, index)
                }

                name == "text" -> parseTextRun()

                name == "left" -> parseDelimited()

                name in bigOps -> MathNode.BigOp(bigOps.getValue(name))

                name in greek -> MathNode.Symbol(greek.getValue(name), MathNode.Kind.Ord, upright = false)

                name in symbols -> MathNode.Symbol(symbols.getValue(name), MathNode.Kind.Ord, upright = true)

                name in functions -> MathNode.Row(listOf(MathNode.Symbol(name, MathNode.Kind.Ord, upright = true), MathNode.Space(0.17f)))

                name == "quad" -> MathNode.Space(1f)

                name == "qquad" -> MathNode.Space(2f)

                else -> null
            }
        }

        private fun parseTextRun(): MathNode? {
            skipSpaces()
            if (peek() != '{') return null
            pos++
            val start = pos
            var level = 1
            while (pos < src.length) {
                when (src[pos]) {
                    '{' -> level++
                    '}' -> {
                        level--
                        if (level == 0) {
                            val text = src.substring(start, pos)
                            pos++
                            return MathNode.TextRun(text)
                        }
                    }
                }
                pos++
            }
            return null
        }

        private fun parseDelimited(): MathNode? {
            val open = parseDelimiter() ?: return null
            val body = parseRowUntilRight() ?: return null
            val close = body.second
            return MathNode.Delim(open, body.first, close)
        }

        private fun parseRowUntilRight(): Pair<MathNode, String>? {
            depth++
            if (depth > MAX_DEPTH) return null
            val children = mutableListOf<MathNode>()
            while (true) {
                skipSpaces()
                if (peek() == null) return null
                if (src.startsWith("\\right", pos)) {
                    pos += "\\right".length
                    val close = parseDelimiter() ?: return null
                    depth--
                    return MathNode.Row(children) to close
                }
                val atom = parseAtom() ?: return null
                children += parseScripts(atom) ?: return null
            }
        }

        private fun parseRowUntil(stop: Char): MathNode? {
            depth++
            if (depth > MAX_DEPTH) return null
            val children = mutableListOf<MathNode>()
            while (true) {
                skipSpaces()
                val ch = peek() ?: return null
                if (ch == stop) break
                val atom = parseAtom() ?: return null
                children += parseScripts(atom) ?: return null
            }
            depth--
            return MathNode.Row(children)
        }

        private fun parseDelimiter(): String? {
            skipSpaces()
            val ch = peek() ?: return null
            if (ch == '.') {
                pos++
                return ""
            }
            if (ch == '\\') {
                pos++
                if (peek() == '{') {
                    pos++
                    return "{"
                }
                if (peek() == '}') {
                    pos++
                    return "}"
                }
                if (peek() == '|') {
                    pos++
                    return "‖"
                }
                val start = pos
                while (peek()?.isLetter() == true) pos++
                return when (src.substring(start, pos)) {
                    "langle" -> "⟨"
                    "rangle" -> "⟩"
                    "lvert" -> "|"
                    "rvert" -> "|"
                    else -> null
                }
            }
            if (ch in "()[]|") {
                pos++
                return ch.toString()
            }
            return null
        }
    }
}

/** 盒模型布局：纯函数，坐标相对基线；父节点通过 [MathBox.shifted] 摆放子盒。 */
object MathLayout {
    fun layout(node: MathNode, metrics: MathMetrics, size: Float): MathBox = when (node) {
        is MathNode.Row -> row(node, metrics, size)
        is MathNode.Symbol -> glyph(node.text, metrics, size, italic = !node.upright)
        is MathNode.TextRun -> glyph(node.text, metrics, size, italic = false)
        is MathNode.Space -> MathBox(node.widthEm * size, 0f, 0f, emptyList())
        is MathNode.Fraction -> fraction(node, metrics, size)
        is MathNode.Root -> root(node, metrics, size)
        is MathNode.Script -> script(node, metrics, size)
        is MathNode.BigOp -> bigOp(node, metrics, size)
        is MathNode.Delim -> delim(node, metrics, size)
    }

    private fun glyph(text: String, metrics: MathMetrics, size: Float, italic: Boolean): MathBox {
        val m = metrics.measure(text, size, italic)
        return MathBox(
            width = m.width,
            ascent = m.ascent,
            descent = m.descent,
            primitives = listOf(MathPrimitive.Glyph(text, 0f, 0f, size, italic))
        )
    }

    private fun row(node: MathNode.Row, metrics: MathMetrics, size: Float): MathBox {
        val primitives = mutableListOf<MathPrimitive>()
        var x = 0f
        var ascent = 0f
        var descent = 0f
        var previous: MathNode? = null
        for (child in node.children) {
            x += gap(previous, child, size)
            val box = layout(child, metrics, size)
            primitives += box.shifted(x, 0f).primitives
            x += box.width
            ascent = maxOf(ascent, box.ascent)
            descent = maxOf(descent, box.descent)
            previous = child
        }
        return MathBox(x, ascent, descent, primitives)
    }

    private fun gap(previous: MathNode?, current: MathNode?, size: Float): Float {
        var value = 0f
        if (current is MathNode.Symbol && (current.kind == MathNode.Kind.Op || current.kind == MathNode.Kind.Rel)) {
            value = size * 0.22f
        }
        if (previous is MathNode.Symbol &&
            (previous.kind == MathNode.Kind.Op || previous.kind == MathNode.Kind.Rel)
        ) {
            value = maxOf(value, size * 0.22f)
        }
        if (previous is MathNode.Symbol && previous.kind == MathNode.Kind.Punct) {
            value = maxOf(value, size * 0.17f)
        }
        if (previous is MathNode.Symbol && previous.kind == MathNode.Kind.Open) value = 0f
        if (current is MathNode.Symbol && current.kind == MathNode.Kind.Close) value = 0f
        return value
    }

    private fun fraction(node: MathNode.Fraction, metrics: MathMetrics, size: Float): MathBox {
        val scriptSize = size * 0.9f
        val numBox = layout(node.num, metrics, scriptSize)
        val denBox = layout(node.den, metrics, scriptSize)
        val barY = -size * 0.25f
        val gap = size * 0.14f
        val thickness = maxOf(1f, size * 0.05f)
        val numBaseline = barY - gap - numBox.descent
        val denBaseline = barY + gap + denBox.ascent
        val barWidth = maxOf(numBox.width, denBox.width) + size * 0.12f
        val width = maxOf(numBox.width, denBox.width) + size * 0.16f
        val ascent = maxOf(-numBaseline + numBox.ascent, -barY + thickness)
        val descent = maxOf(denBaseline + denBox.descent, size * 0.05f)
        val primitives = buildList {
            addAll(numBox.shifted((width - numBox.width) / 2f, numBaseline).primitives)
            addAll(denBox.shifted((width - denBox.width) / 2f, denBaseline).primitives)
            add(MathPrimitive.Rule((width - barWidth) / 2f, barY - thickness / 2f, barWidth, thickness))
        }
        return MathBox(width, ascent, descent, primitives)
    }

    private fun root(node: MathNode.Root, metrics: MathMetrics, size: Float): MathBox {
        val bodyBox = layout(node.body, metrics, size)
        val thickness = maxOf(1f, size * 0.05f)
        val stroke = maxOf(1f, size * 0.045f)
        val radicalWidth = size * 0.62f
        val topY = -(bodyBox.ascent + size * 0.10f)
        val width = radicalWidth + bodyBox.width + size * 0.06f
        // 根号用折线画（Serif 的 √ 字形在不同字体下高度不可控），上划线覆盖正文。
        val primitives = buildList {
            add(MathPrimitive.Line(0f, -bodyBox.ascent * 0.30f, radicalWidth * 0.30f, 0f, stroke))
            add(MathPrimitive.Line(radicalWidth * 0.30f, 0f, radicalWidth * 0.72f, topY, stroke))
            add(MathPrimitive.Rule(radicalWidth * 0.70f, topY, width - radicalWidth * 0.70f, thickness))
            addAll(bodyBox.shifted(radicalWidth, 0f).primitives)
            node.index?.let { index ->
                val indexBox = layout(index, metrics, size * 0.55f)
                val indexBaseline = topY - indexBox.descent - size * 0.04f
                addAll(indexBox.shifted(0f, indexBaseline).primitives)
            }
        }
        val ascent = maxOf(-topY + thickness, bodyBox.ascent, size * 0.5f)
        val descent = maxOf(bodyBox.descent, size * 0.05f)
        return MathBox(width, ascent, descent, primitives)
    }

    private fun script(node: MathNode.Script, metrics: MathMetrics, size: Float): MathBox {
        val baseBox = layout(node.base, metrics, size)
        val scriptSize = size * 0.7f
        val supBox = node.sup?.let { layout(it, metrics, scriptSize) }
        val subBox = node.sub?.let { layout(it, metrics, scriptSize) }
        val supShift = -(size * 0.42f)
        val subShift = size * 0.22f
        val scriptX = baseBox.width + size * 0.03f
        val scriptWidth = maxOf(supBox?.width ?: 0f, subBox?.width ?: 0f)
        var ascent = baseBox.ascent
        var descent = baseBox.descent
        supBox?.let { ascent = maxOf(ascent, -supShift + it.ascent) }
        subBox?.let { descent = maxOf(descent, subShift + it.descent) }
        val primitives = buildList {
            addAll(baseBox.primitives)
            supBox?.let { addAll(it.shifted(scriptX, supShift).primitives) }
            subBox?.let { addAll(it.shifted(scriptX, subShift).primitives) }
        }
        return MathBox(baseBox.width + scriptWidth, ascent, descent, primitives)
    }

    private fun bigOp(node: MathNode.BigOp, metrics: MathMetrics, size: Float): MathBox {
        val opSize = size * when (node.text) {
            "∫", "∮" -> 1.9f
            "∑", "∏" -> 1.5f
            else -> 1.35f
        }
        val op = metrics.measure(node.text, opSize, false)
        val limitSize = size * 0.7f
        val supBox = node.sup?.let { layout(it, metrics, limitSize) }
        val subBox = node.sub?.let { layout(it, metrics, limitSize) }
        val gap = size * 0.14f
        var width = op.width
        var ascent = op.ascent
        var descent = op.descent
        val primitives = mutableListOf<MathPrimitive>()
        if (supBox != null) {
            val sup = supBox
            width = maxOf(width, sup.width)
            val top = -(op.ascent + gap + sup.height)
            primitives += sup.shifted((maxOf(width, sup.width) - sup.width) / 2f, top + sup.ascent).primitives
            ascent = maxOf(ascent, -top)
        }
        subBox?.let { sub ->
            width = maxOf(width, sub.width)
            val bottom = op.descent + gap
            primitives += sub.shifted(0f, bottom + sub.ascent).primitives
            descent = maxOf(descent, bottom + sub.height)
        }
        val opX = (width - op.width) / 2f
        val glyph = MathPrimitive.Glyph(node.text, opX, 0f, opSize, false)
        return MathBox(width, ascent, descent, listOf(glyph) + primitives)
    }

    private fun delim(node: MathNode.Delim, metrics: MathMetrics, size: Float): MathBox {
        val bodyBox = layout(node.body, metrics, size)
        val scale = ((bodyBox.height / size) / 0.9f).coerceIn(1f, 2.4f)
        val openText = node.open
        val closeText = node.close
        val open = if (openText.isEmpty()) MathText(0f, 0f, 0f) else metrics.measure(openText, size * scale, false)
        val close = if (closeText.isEmpty()) MathText(0f, 0f, 0f) else metrics.measure(closeText, size * scale, false)
        val gap = size * 0.03f
        val width = open.width + gap + bodyBox.width + gap + close.width
        val bodyCenter = (bodyBox.descent - bodyBox.ascent) / 2f
        val openBaseline = bodyCenter - (open.descent - open.ascent) / 2f
        val closeBaseline = bodyCenter - (close.descent - close.ascent) / 2f
        val primitives = buildList {
            if (openText.isNotEmpty()) {
                add(MathPrimitive.Glyph(openText, 0f, openBaseline, size * scale, false))
            }
            addAll(bodyBox.shifted(open.width + gap, 0f).primitives)
            if (closeText.isNotEmpty()) {
                add(
                    MathPrimitive.Glyph(
                        closeText,
                        open.width + gap + bodyBox.width + gap,
                        closeBaseline,
                        size * scale,
                        false
                    )
                )
            }
        }
        val ascent = maxOf(bodyBox.ascent, -(openBaseline - open.ascent), -(closeBaseline - close.ascent))
        val descent = maxOf(bodyBox.descent, openBaseline + open.descent, closeBaseline + close.descent)
        return MathBox(width, ascent, descent, primitives)
    }
}

/** Compose 文本测量实现：Serif + 变量斜体，字号用 px→sp 换算。 */
private class ComposeMathMetrics(
    private val measurer: TextMeasurer,
    private val density: Density
) : MathMetrics {
    override fun measure(text: String, size: Float, italic: Boolean): MathText {
        val style = TextStyle(
            fontSize = (size / density.density).sp,
            fontFamily = FontFamily.Serif,
            fontStyle = if (italic) FontStyle.Italic else FontStyle.Normal
        )
        val layout = measurer.measure(
            AnnotatedString(text),
            style = style,
            maxLines = 1,
            softWrap = false
        )
        return MathText(
            width = layout.size.width.toFloat(),
            ascent = layout.firstBaseline,
            descent = (layout.size.height - layout.firstBaseline).toFloat()
        )
    }
}

/**
 * 公式块：解析成功则 Canvas 绘制，失败降级为等宽源码 + 提示。
 * `contentDescription` 始终是原始公式文本，TalkBack 能读到源码。
 */
@Composable
fun MathFormula(tex: String, modifier: Modifier = Modifier) {
    val parsed = remember(tex) { MathParser.parse(tex) }
    if (parsed == null) {
        Column(modifier = modifier.fillMaxWidth().testTag("math_unsupported")) {
            Text(tex, fontFamily = FontFamily.Monospace, style = NfType.body)
            Text(
                stringResource(R.string.math_unsupported),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        return
    }
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val color = MaterialTheme.colorScheme.onSurface
    val metrics = remember(measurer, density) { ComposeMathMetrics(measurer, density) }
    val sizePx = with(density) { 16.sp.toPx() }
    val box = remember(parsed, metrics, sizePx) { MathLayout.layout(parsed, metrics, sizePx) }
    val heightDp = with(density) { box.height.toDp() }
    Canvas(
        modifier = modifier
            .fillMaxWidth()
            .height(heightDp)
            .padding(vertical = NfSpacing.xs)
            .semantics { contentDescription = tex }
            .testTag("math_formula")
    ) {
        val originX = (size.width - box.width) / 2f
        val baseline = (size.height - box.height) / 2f + box.ascent
        box.primitives.forEach { primitive ->
            when (primitive) {
                is MathPrimitive.Glyph -> {
                    val style = TextStyle(
                        color = color,
                        fontSize = (primitive.size / density.density).sp,
                        fontFamily = FontFamily.Serif,
                        fontStyle = if (primitive.italic) FontStyle.Italic else FontStyle.Normal
                    )
                    val layout = measurer.measure(
                        AnnotatedString(primitive.text),
                        style = style,
                        maxLines = 1,
                        softWrap = false
                    )
                    drawText(
                        textLayoutResult = layout,
                        topLeft = Offset(
                            originX + primitive.x,
                            baseline + primitive.y - layout.firstBaseline
                        )
                    )
                }

                is MathPrimitive.Rule -> drawRect(
                    color = color,
                    topLeft = Offset(originX + primitive.x, baseline + primitive.y),
                    size = Size(primitive.width, primitive.height)
                )

                is MathPrimitive.Line -> drawLine(
                    color = color,
                    start = Offset(originX + primitive.x1, baseline + primitive.y1),
                    end = Offset(originX + primitive.x2, baseline + primitive.y2),
                    strokeWidth = if (primitive.stroke > 0f) primitive.stroke else 1f
                )
            }
        }
    }
}
