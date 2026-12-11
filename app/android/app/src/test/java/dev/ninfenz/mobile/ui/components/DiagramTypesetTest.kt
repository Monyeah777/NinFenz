package dev.ninfenz.mobile.ui.components

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A11 Mermaid flowchart 子集：解析、分层布局、降级边界。 */
class DiagramTypesetTest {

    private class FakeMetrics : MathMetrics {
        override fun measure(text: String, size: Float, italic: Boolean): MathText =
            MathText(text.length * size * 0.5f, size * 0.8f, size * 0.2f)
    }

    private val metrics = FakeMetrics()

    private fun flow(src: String): Flowchart {
        val parsed = MermaidFlowchart.parse(src)
        assertNotNull("应能解析：$src", parsed)
        return parsed!!
    }

    @Test
    fun parsesNodesEdgesAndLabels() {
        val f = flow(
            """
            flowchart TD
            A[Start] --> B{OK?}
            B -->|yes| C[Do it]
            B -.-> D[Stop]
            """.trimIndent()
        )
        assertEquals(4, f.nodes.size)
        assertEquals(3, f.edges.size)
        assertEquals(FlowNode.Shape.Diamond, f.nodes.first { it.id == "B" }.shape)
        assertEquals("yes", f.edges.first { it.to == "C" }.label)
        assertEquals(Flowchart.Direction.TopDown, f.direction)
    }

    @Test
    fun parsesLeftRightDirection() {
        val f = flow("graph LR\nA --> B")
        assertEquals(Flowchart.Direction.LeftRight, f.direction)
    }

    @Test
    fun rejectsUnsupportedSyntax() {
        assertNull(MermaidFlowchart.parse("sequenceDiagram\nA->>B: hi"))
        assertNull(MermaidFlowchart.parse("flowchart TD\nsubgraph one\nA --> B"))
        assertNull(MermaidFlowchart.parse("flowchart TD\nA --> B\nclassDef red fill:#f00"))
        assertNull(MermaidFlowchart.parse("flowchart TD\nthis is not a node"))
    }

    @Test
    fun topDownRanksFlowDownwards() {
        val f = flow("flowchart TD\nA[One] --> B[Two]\nB --> C[Three]")
        val drawing = DiagramLayout.layout(f, metrics, 14f)
        val boxes = drawing.primitives.filterIsInstance<DiagramPrimitive.NodeBox>()
        val a = boxes.first { it.label == "One" }
        val b = boxes.first { it.label == "Two" }
        val c = boxes.first { it.label == "Three" }
        assertTrue("A 在 B 上方", a.y < b.y)
        assertTrue("B 在 C 上方", b.y < c.y)
        assertTrue(drawing.width > 0f && drawing.height > 0f)
    }

    @Test
    fun sameRankNodesShareRow() {
        val f = flow("flowchart TD\nA --> B\nA --> C")
        val drawing = DiagramLayout.layout(f, metrics, 14f)
        val boxes = drawing.primitives.filterIsInstance<DiagramPrimitive.NodeBox>()
        val b = boxes.first { it.label == "B" }
        val c = boxes.first { it.label == "C" }
        assertEquals(b.y, c.y, 0.01f)
        assertTrue("同层不重叠", b.x != c.x)
    }

    @Test
    fun leftRightPlacesTargetToTheRight() {
        val f = flow("flowchart LR\nA --> B")
        val drawing = DiagramLayout.layout(f, metrics, 14f)
        val boxes = drawing.primitives.filterIsInstance<DiagramPrimitive.NodeBox>()
        val a = boxes.first { it.label == "A" }
        val b = boxes.first { it.label == "B" }
        assertTrue(b.x > a.x)
    }

    @Test
    fun edgesBecomeLinesWithLabels() {
        val f = flow("flowchart TD\nA -->|go| B")
        val drawing = DiagramLayout.layout(f, metrics, 14f)
        val edges = drawing.primitives.filterIsInstance<DiagramPrimitive.EdgeLine>()
        assertEquals(1, edges.size)
        assertEquals("go", edges[0].label)
        assertTrue(edges[0].x1 != edges[0].x2 || edges[0].y1 != edges[0].y2)
    }

    @Test
    fun cycleDoesNotHang() {
        val f = flow("flowchart TD\nA --> B\nB --> A")
        val drawing = DiagramLayout.layout(f, metrics, 14f)
        assertTrue(drawing.primitives.isNotEmpty())
    }
}
