package dev.ninfenz.mobile.ui.components

import dev.ninfenz.mobile.util.orNullLogged
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfContentColors

import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.data.MarkdownElement
import dev.ninfenz.mobile.data.MarkdownOutline
import dev.ninfenz.mobile.data.PdfMarkdown
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** 轻量 Markdown 渲染：标题/段落/列表/引用/代码/表格/规则/内嵌图片，供交付预览使用。 */
@Composable
fun MarkdownPreview(
    markdown: String,
    modifier: Modifier = Modifier,
    limitBlocks: Int? = null
) {
    val all = remember(markdown) { PdfMarkdown.blocks(markdown) }
    val blocks = if (limitBlocks != null) all.take(limitBlocks) else all
    Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
        var i = 0
        while (i < blocks.size) {
            val block = blocks[i]
            if (block.math || block.diagram) {
                val math = block.math
                val source = mutableListOf<String>()
                while (i < blocks.size && blocks[i].math == math && blocks[i].diagram == block.diagram) {
                    source.add(blocks[i].text)
                    i++
                }
                if (math) {
                    MathFormula(
                        source.joinToString("\n"),
                        modifier = Modifier.fillMaxWidth().padding(vertical = NfSpacing.xs)
                    )
                } else {
                    MermaidDiagram(
                        source.joinToString("\n"),
                        modifier = Modifier.fillMaxWidth().padding(vertical = NfSpacing.xs)
                    )
                }
            } else if (block.table) {
                val rows = mutableListOf<PdfMarkdown.Block>()
                while (i < blocks.size && blocks[i].table) {
                    rows.add(blocks[i])
                    i++
                }
                MarkdownTable(rows)
            } else {
                MarkdownBlock(block)
                i++
            }
        }
        if (limitBlocks != null && all.size > blocks.size) {
            Text(
                pluralStringResource(dev.ninfenz.mobile.R.plurals.preview_more, all.size - blocks.size, all.size - blocks.size),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

/** C4 阅读：逐元素懒加载（目录跳转需要 LazyListState）；表格按组渲染。 */
@Composable
fun MarkdownPreviewLazy(
    markdown: String,
    listState: LazyListState,
    modifier: Modifier = Modifier,
    selection: Set<Int> = emptySet(),
    onToggleSelection: ((Int) -> Unit)? = null,
) {
    val elements = remember(markdown) { MarkdownOutline.elements(markdown) }
    LazyColumn(
        state = listState,
        modifier = modifier,
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        itemsIndexed(elements) { index, element ->
            val selected = index in selection
            val rowModifier = if (onToggleSelection != null) {
                Modifier
                    .fillMaxWidth()
                    .then(
                        if (selected) Modifier.background(MaterialTheme.colorScheme.primary.copy(alpha = 0.12f))
                        else Modifier
                    )
                    .clickable { onToggleSelection(index) }
                    .testTag("md_select_" + index)
            } else {
                Modifier
            }
            androidx.compose.foundation.layout.Box(modifier = rowModifier) {
                when (element) {
                    is MarkdownElement.Single -> MarkdownBlock(element.block)
                    is MarkdownElement.Table -> MarkdownTable(element.rows)
                    is MarkdownElement.Fenced -> {
                        val modifier = Modifier.fillMaxWidth().padding(vertical = NfSpacing.xs)
                        when (element.kind) {
                            MarkdownElement.Fenced.Kind.MATH -> MathFormula(element.text, modifier)
                            MarkdownElement.Fenced.Kind.DIAGRAM -> MermaidDiagram(element.text, modifier)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun MarkdownBlock(block: PdfMarkdown.Block) {
    when {
        block.rule -> HorizontalDivider()
        Regex("""^\[\^[^\]]+\]:""").containsMatchIn(block.text.trim()) -> Text(
            block.text,
            style = NfType.meta,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.fillMaxWidth().testTag("markdown_footnote")
        )
        block.image != null -> MarkdownImage(block)
        block.level > 0 -> Text(
            text = annotated(block),
            style = when (block.level) {
                1 -> NfType.screenTitle
                2 -> NfType.screenTitle
                3 -> NfType.itemTitle
                else -> NfType.itemTitle
            },
            fontWeight = FontWeight.SemiBold,
            modifier = Modifier.padding(top = if (block.level == 1) NfSpacing.s else 0.dp)
        )
        block.math -> MathFormula(
            block.text,
            modifier = Modifier.fillMaxWidth().padding(vertical = NfSpacing.xs)
        )
        block.diagram -> MermaidDiagram(
            block.text,
            modifier = Modifier.fillMaxWidth().padding(vertical = NfSpacing.xs)
        )
        block.code -> Box(
            modifier = Modifier
                .fillMaxWidth()
                .background(MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(8.dp))
                .padding(NfSpacing.s)
        ) {
            Text(block.text, fontFamily = FontFamily.Monospace, style = NfType.meta)
        }
        block.quote -> Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
        ) {
            Box(
                modifier = Modifier
                    .width(3.dp)
                    .heightIn(min = 20.dp)
                    .background(MaterialTheme.colorScheme.primary, RoundedCornerShape(2.dp))
            )
            Text(
                text = annotated(block),
                style = NfType.secondary,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        block.bullet -> Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
        ) {
            Text("•", style = NfType.body)
            Text(annotated(block), style = NfType.body)
        }
        else -> Text(annotated(block), style = NfType.body)
    }
}

@Composable
private fun MarkdownImage(block: PdfMarkdown.Block) {
    val image = block.image ?: return
    val bitmap = remember(image) {
        runCatching { BitmapFactory.decodeByteArray(image, 0, image.size) }.orNullLogged("MarkdownPreview")
    }
    val alt = block.text.ifBlank { stringResource(dev.ninfenz.mobile.R.string.preview_image) }
    if (bitmap != null) {
        Image(
            bitmap = bitmap.asImageBitmap(),
            contentDescription = alt,
            modifier = Modifier.fillMaxWidth().heightIn(max = 260.dp),
            contentScale = ContentScale.Fit
        )
    } else {
        // D5：解不出的图不能变成空白——给可读的兜底（TalkBack 也读得到 alt）。
        Text(
            stringResource(dev.ninfenz.mobile.R.string.preview_image_broken, alt),
            style = NfType.meta,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier
                .fillMaxWidth()
                .background(MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(8.dp))
                .padding(NfSpacing.s)
                .testTag("image_broken")
        )
    }
}

@Composable
private fun MarkdownTable(rows: List<PdfMarkdown.Block>) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .background(MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(8.dp))
            .padding(NfSpacing.xs)
    ) {
        rows.forEachIndexed { index, row ->
            val header = row.tableHeader
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(
                        if (header) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.surfaceVariant
                    )
                    .padding(vertical = 4.dp, horizontal = 8.dp)
                    .semantics(mergeDescendants = true) {},
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                row.cells.forEach { cell ->
                    Text(
                        cell,
                        modifier = Modifier.weight(1f),
                        style = NfType.meta,
                        fontWeight = if (header) FontWeight.SemiBold else FontWeight.Normal
                    )
                }
            }
            if (index < rows.lastIndex) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        }
    }
}

private fun annotated(block: PdfMarkdown.Block): AnnotatedString {
    if (block.spans.isEmpty()) return AnnotatedString(block.text)
    return buildAnnotatedString {
        block.spans.forEach { span ->
            withStyle(
                SpanStyle(
                    fontWeight = if (span.bold) FontWeight.SemiBold else null,
                    fontStyle = if (span.italic) FontStyle.Italic else null,
                    fontFamily = if (span.code) FontFamily.Monospace else null,
                    background = if (span.code) androidx.compose.ui.graphics.Color(NfContentColors.CODE_BG) else androidx.compose.ui.graphics.Color.Unspecified
                )
            ) { append(span.text) }
        }
    }
}
