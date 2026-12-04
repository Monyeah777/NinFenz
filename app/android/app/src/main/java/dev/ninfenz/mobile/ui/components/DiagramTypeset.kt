package dev.ninfenz.mobile.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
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
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.sp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.ui.design.NfType
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin

/** A11 Mermaid flowchart 子集：只支持 `flowchart/graph TD|TB|LR` + 节点/边/边标签。 */
data class FlowNode(val id: String, val label: String, val shape: Shape) {
    enum class Shape { Rect, Round, Diamond }
}

data class FlowEdge(val from: String, val to: String, val label: String? = null)

data class Flowchart(
    val direction: Direction,
    val nodes: List<FlowNode>,
    val edges: List<FlowEdge>
) {
    enum class Direction { TopDown, LeftRight }
}

/**
 * Mermaid 子集解析：支持
 * - 首行 `flowchart TD` / `graph LR`（TD/TB/LR）；
 * - 节点 `A[Label]`、`A(Label)`、`A{Label}`、`A`；
 * - 边 `A --> B`、`A --- B`、`A -.-> B`、`A -->|label| B`（两端可带节点定义）。
 * 其他指令（classDef/style/subgraph/click/linkStyle/sequence 等）一律返回 null（调用方降级），不假装支持。
 */
object MermaidFlowchart {
    private const val MAX_LINES = 200

    private val header = Regex("""^(flowchart|graph)\s+(TD|TB|LR|RL)\s*$""")
    private val node = Regex("""^([A-Za-z0-9_]+)(\[[^\]]*\]|\([^)]*\)|\{[^}]*\})?$""")
    private val edge = Regex(
        """^([A-Za-z0-9_]+)(\[[^\]]*\]|\([^)]*\)|\{[^}]*\})?\s*(-->|---|-\.->)\s*(\|[^|]*\|)?\s*([A-Za-z0-9_]+)(\[[^\]]*\]|\([^)]*\)|\{[^}]*\})?$"""
    )

    fun parse(src: String): Flowchart? {
        val lines = src.lines().map { it.trim() }.filter { it.isNotEmpty() && !it.startsWith("%%") }
        if (lines.isEmpty() || lines.size > MAX_LINES) return null
        val head = header.find(lines.first()) ?: return null
        val direction = when (head.groupValues[2]) {
            "LR", "RL" -> Flowchart.Direction.LeftRight
            else -> Flowchart.Direction.TopDown
        }
        val nodes = linkedMapOf<String, FlowNode>()
        val edges = mutableListOf<FlowEdge>()
        for (line in lines.drop(1)) {
            val edgeMatch = edge.find(line)
            if (edgeMatch != null) {
                val from = edgeMatch.groupValues[1]
                val fromDef = edgeMatch.groupValues[2]
                val label = edgeMatch.groupValues[4].removeSurrounding("|").trim().takeIf { it.isNotEmpty() }
                val to = edgeMatch.groupValues[5]
                val toDef = edgeMatch.groupValues[6]
                putNode(nodes, from, fromDef)
                putNode(nodes, to, toDef)
                edges += FlowEdge(from, to, label)
                continue
            }
            val nodeMatch = node.find(line) ?: return null
            putNode(nodes, nodeMatch.groupValues[1], nodeMatch.groupValues[2])
        }
        if (nodes.isEmpty()) return null
        return Flowchart(direction, nodes.values.toList(), edges)
    }

    private fun putNode(nodes: MutableMap<String, FlowNode>, id: String, definition: String) {
        if (id.isBlank()) return
        val shape = when {
            definition.startsWith("[") -> FlowNode.Shape.Rect
            definition.startsWith("(") -> FlowNode.Shape.Round
            definition.startsWith("{") -> FlowNode.Shape.Diamond
            else -> null
        }
        val label = definition
            .removePrefix("[").removeSuffix("]")
            .removePrefix("(").removeSuffix(")")
            .removePrefix("{").removeSuffix("}")
            .removeSurrounding("\"")
            .trim()
            .ifEmpty { id }
        val existing = nodes[id]
        if (existing == null) {
            nodes[id] = FlowNode(id, label, shape ?: FlowNode.Shape.Rect)
        } else if (shape != null) {
            nodes[id] = existing.copy(label = label, shape = shape)
        }
    }
}

sealed interface DiagramPrimitive {
    data class NodeBox(
        val x: Float,
        val y: Float,
        val width: Float,
        val height: Float,
        val label: String,
        val shape: FlowNode.Shape
    ) : DiagramPrimitive

    data class EdgeLine(
        val x1: Float,
        val y1: Float,
        val x2: Float,
        val y2: Float,
        val label: String?
    ) : DiagramPrimitive
}

data class DiagramDrawing(
    val width: Float,
    val height: Float,
    val primitives: List<DiagramPrimitive>
)

/** 分层布局：最长路径定 rank，同 rank 按出现顺序；TD/LR 两种方向。 */
object DiagramLayout {
    const val NODE_GAP = 48f
    const val RANK_GAP = 72f
    const val PADDING = 12f

    fun layout(flow: Flowchart, metrics: MathMetrics, size: Float): DiagramDrawing {
        val ranks = ranks(flow)
        val ids = flow.nodes.map { it.id }
        val byRank = ranked(flow, ranks)
        val maxRank = byRank.keys.maxOrNull() ?: 0
        val measured = flow.nodes.associateWith { node ->
            val m = metrics.measure(node.label, size, false)
            m
        }
        val vertical = flow.direction == Flowchart.Direction.TopDown
        val widthOfNode: (FlowNode) -> Float = { node ->
            val m = measured.getValue(node)
            if (node.shape == FlowNode.Shape.Diamond) {
                max(140f, m.width * 2.2f)
            } else {
                max(80f, m.width + PADDING * 2)
            }
        }
        val heightOfNode: (FlowNode) -> Float = { node ->
            val m = measured.getValue(node)
            if (node.shape == FlowNode.Shape.Diamond) {
                max(84f, m.height * 1.9f)
            } else {
                max(44f, m.height + PADDING * 2)
            }
        }

        // 每 rank 的尺寸与位置。
        val rankSizes = (0..maxRank).map { rank ->
            val nodes = byRank[rank].orEmpty()
            val widths = nodes.map { node -> widthOfNode(node) }
            val heights = nodes.map { node -> heightOfNode(node) }
            widthOf(widths, nodes) to (heights.maxOrNull() ?: 0f)
        }
        val totalWidth = rankSizes.maxOfOrNull { it.first } ?: 0f
        val totalHeight = rankSizes.sumOf { it.second.toDouble() }.toFloat() + RANK_GAP * maxRank

        val positions = mutableMapOf<String, FloatArray>()
        if (vertical) {
            var y = 0f
            (0..maxRank).forEach { rank ->
                val nodes = byRank[rank].orEmpty()
                val widths = nodes.map { widthOfNode(it) }
                val heights = nodes.map { heightOfNode(it) }
                val rowWidth = widths.sum() + NODE_GAP * (nodes.size - 1).coerceAtLeast(0)
                var x = (totalWidth - rowWidth) / 2f
                val h = heights.maxOrNull() ?: 0f
                nodes.forEachIndexed { index, node ->
                    positions[node.id] = floatArrayOf(x, y, widths[index], heights[index])
                    x += widths[index] + NODE_GAP
                }
                y += h + RANK_GAP
            }
        } else {
            var x = 0f
            (0..maxRank).forEach { rank ->
                val nodes = byRank[rank].orEmpty()
                val heights = nodes.map { heightOfNode(it) }
                val widths = nodes.map { widthOfNode(it) }
                val colHeight = heights.sum() + NODE_GAP * (nodes.size - 1).coerceAtLeast(0)
                var y = (totalHeight - colHeight) / 2f
                val w = widths.maxOrNull() ?: 0f
                nodes.forEachIndexed { index, node ->
                    positions[node.id] = floatArrayOf(x, y, widths[index], heights[index])
                    y += heights[index] + NODE_GAP
                }
                x += w + RANK_GAP
            }
        }

        val primitives = mutableListOf<DiagramPrimitive>()
        flow.nodes.forEach { node ->
            val p = positions.getValue(node.id)
            primitives += DiagramPrimitive.NodeBox(p[0], p[1], p[2], p[3], node.label, node.shape)
        }
        flow.edges.forEach { edge ->
            val from = positions[edge.from] ?: return@forEach
            val to = positions[edge.to] ?: return@forEach
            val (x1, y1, x2, y2) = if (vertical) {
                edgePoints(
                    from[0] + from[2] / 2f, from[1] + from[3],
                    to[0] + to[2] / 2f, to[1]
                )
            } else {
                edgePoints(
                    from[0] + from[2], from[1] + from[3] / 2f,
                    to[0], to[1] + to[3] / 2f
                )
            }
            primitives += DiagramPrimitive.EdgeLine(x1, y1, x2, y2, edge.label)
        }
        val width = if (vertical) totalWidth else positions.values.maxOfOrNull { it[0] + it[2] } ?: totalWidth
        val height = if (vertical) totalHeight else positions.values.maxOfOrNull { it[1] + it[3] } ?: totalHeight
        return DiagramDrawing(max(width, 1f), max(height, 1f), primitives)
    }

    private fun widthOf(widths: List<Float>, nodes: List<FlowNode>): Float =
        widths.sum() + NODE_GAP * (nodes.size - 1).coerceAtLeast(0)

    private fun ranks(flow: Flowchart): Map<String, Int> {
        val rank = flow.nodes.associate { it.id to 0 }.toMutableMap()
        val edges = flow.edges
        repeat(flow.nodes.size) {
            var changed = false
            edges.forEach { edge ->
                val candidate = (rank[edge.from] ?: 0) + 1
                if (candidate > (rank[edge.to] ?: 0) && candidate <= flow.nodes.size) {
                    rank[edge.to] = candidate
                    changed = true
                }
            }
            if (!changed) return@repeat
        }
        return rank
    }

    private fun ranked(flow: Flowchart, ranks: Map<String, Int>): Map<Int, List<FlowNode>> =
        flow.nodes.groupBy { ranks[it.id] ?: 0 }.toSortedMap()

    private fun edgePoints(sx: Float, sy: Float, tx: Float, ty: Float): FloatArray {
        val dx = tx - sx
        val dy = ty - sy
        val length = max(abs(dx), abs(dy)).takeIf { it > 0f } ?: 1f
        val trim = 6f
        val x1 = sx + dx / length * trim
        val y1 = sy + dy / length * trim
        val x2 = tx - dx / length * trim
        val y2 = ty - dy / length * trim
        return floatArrayOf(x1, y1, x2, y2)
    }
}

/** Compose 文本测量（复用 MathMetrics 接口，图内文字用 Serif）。 */
private class DiagramMetrics(
    private val measurer: TextMeasurer,
    private val density: Density
) : MathMetrics {
    override fun measure(text: String, size: Float, italic: Boolean): MathText {
        val layout = measurer.measure(
            AnnotatedString(text),
            style = TextStyle(fontSize = (size / density.density).sp, fontFamily = FontFamily.Serif),
            maxLines = 1,
            softWrap = false
        )
        return MathText(
            layout.size.width.toFloat(),
            layout.firstBaseline,
            (layout.size.height - layout.firstBaseline).toFloat()
        )
    }
}

/**
 * 流程图块：parse 成功绘制节点/边，失败降级为等宽源码 + 提示；`contentDescription` 是源码。
 */
@Composable
fun MermaidDiagram(tex: String, modifier: Modifier = Modifier) {
    val flow = remember(tex) { MermaidFlowchart.parse(tex) }
    if (flow == null) {
        Column(modifier = modifier.fillMaxWidth().testTag("diagram_unsupported")) {
            Text(tex, fontFamily = FontFamily.Monospace, style = NfType.body)
            Text(
                stringResource(R.string.diagram_unsupported),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        return
    }
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val color = MaterialTheme.colorScheme.onSurface
    val metrics = remember(measurer, density) { DiagramMetrics(measurer, density) }
    val sizePx = with(density) { 14.sp.toPx() }
    val drawing = remember(flow, metrics, sizePx) { DiagramLayout.layout(flow, metrics, sizePx) }
    val heightDp = with(density) { drawing.height.toDp() }
    Canvas(
        modifier = modifier
            .fillMaxWidth()
            .height(heightDp)
            .semantics { contentDescription = tex }
            .testTag("diagram_canvas")
    ) {
        val offsetX = (size.width - drawing.width) / 2f
        val offsetY = 0f
        drawing.primitives.forEach { primitive ->
            when (primitive) {
                is DiagramPrimitive.NodeBox -> {
                    val left = offsetX + primitive.x
                    val top = offsetY + primitive.y
                    when (primitive.shape) {
                        FlowNode.Shape.Diamond -> {
                            val path = Path().apply {
                                moveTo(left + primitive.width / 2, top)
                                lineTo(left + primitive.width, top + primitive.height / 2)
                                lineTo(left + primitive.width / 2, top + primitive.height)
                                lineTo(left, top + primitive.height / 2)
                                close()
                            }
                            drawPath(path, color, style = Stroke(width = 2f))
                        }

                        FlowNode.Shape.Round -> drawRoundRect(
                            color = color,
                            topLeft = Offset(left, top),
                            size = Size(primitive.width, primitive.height),
                            cornerRadius = androidx.compose.ui.geometry.CornerRadius(primitive.height / 2f),
                            style = Stroke(width = 2f)
                        )

                        FlowNode.Shape.Rect -> drawRoundRect(
                            color = color,
                            topLeft = Offset(left, top),
                            size = Size(primitive.width, primitive.height),
                            cornerRadius = androidx.compose.ui.geometry.CornerRadius(6f),
                            style = Stroke(width = 2f)
                        )
                    }
                    drawCenteredLabel(measurer, density, color, primitive.label, left, top, primitive.width, primitive.height, sizePx)
                }

                is DiagramPrimitive.EdgeLine -> {
                    val start = Offset(offsetX + primitive.x1, offsetY + primitive.y1)
                    val end = Offset(offsetX + primitive.x2, offsetY + primitive.y2)
                    drawLine(color, start, end, strokeWidth = 2f)
                    drawArrowHead(color, start, end)
                    primitive.label?.let { label ->
                        val layout = measurer.measure(
                            AnnotatedString(label),
                            style = TextStyle(fontSize = (sizePx * 0.85f / density.density).sp, fontFamily = FontFamily.Serif),
                            maxLines = 1,
                            softWrap = false
                        )
                        val midX = (start.x + end.x) / 2f
                        val midY = (start.y + end.y) / 2f
                        // 边标签放在连线中点右侧，避免压住节点/箭头。
                        drawText(
                            layout,
                            topLeft = Offset(
                                midX + 6f,
                                midY - layout.size.height / 2f
                            )
                        )
                    }
                }
            }
        }
    }
}

private fun androidx.compose.ui.graphics.drawscope.DrawScope.drawCenteredLabel(
    measurer: TextMeasurer,
    density: Density,
    color: Color,
    label: String,
    left: Float,
    top: Float,
    width: Float,
    height: Float,
    sizePx: Float
) {
    val layout = measurer.measure(
        AnnotatedString(label),
        style = TextStyle(
            color = color,
            fontSize = (sizePx / density.density).sp,
            fontFamily = FontFamily.Serif
        ),
        maxLines = 1,
        softWrap = false
    )
    drawText(
        layout,
        topLeft = Offset(
            left + (width - layout.size.width) / 2f,
            top + (height - layout.size.height) / 2f
        )
    )
}

private fun androidx.compose.ui.graphics.drawscope.DrawScope.drawArrowHead(
    color: Color,
    start: Offset,
    end: Offset
) {
    val dx = end.x - start.x
    val dy = end.y - start.y
    val length = max(abs(dx), abs(dy)).takeIf { it > 0f } ?: 1f
    val ux = dx / length
    val uy = dy / length
    val size = 10f
    val angle = Math.toRadians(26.0)
    val cosA = cos(angle).toFloat()
    val sinA = sin(angle).toFloat()
    val leftX = end.x - (ux * cosA - uy * sinA) * size
    val leftY = end.y - (ux * sinA + uy * cosA) * size
    val rightX = end.x - (ux * cosA + uy * sinA) * size
    val rightY = end.y - (-ux * sinA + uy * cosA) * size
    drawLine(color, end, Offset(leftX, leftY), strokeWidth = 2f)
    drawLine(color, end, Offset(rightX, rightY), strokeWidth = 2f)
}
