package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DraftExportTest {
    private fun store(): AssetStore = AssetStore(Files.createTempDirectory("nf-exp-img").toFile())

    @Test
    fun appendsReferencedImageDataUri() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(9, 8, 7))
        val block = buildJsonObject {
            put("id", "b_01"); put("type", "image"); put("text", "alt")
            put("source_refs", JsonArray(listOf(buildJsonObject {
                put("asset_id", asset.id); put("digest", asset.digest)
            })))
        }
        val out = DraftExport.withReferenceImages("# 正文", listOf(block), store)
        assertTrue(out.startsWith("# 正文\n\n![图.png](data:image/png;base64,"))
    }

    @Test
    fun placementsInsertExactlyAfterSlot() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(7, 7, 7))
        val blocks = listOf(
            buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "正文甲") },
            buildJsonObject {
                put("id", "b_02"); put("type", "image"); put("text", "alt")
                put("source_refs", JsonArray(listOf(buildJsonObject {
                    put("asset_id", asset.id); put("digest", asset.digest)
                })))
            },
            buildJsonObject { put("id", "b_03"); put("type", "paragraph"); put("text", "正文乙") }
        )
        val markdown = "# T\n\n正文甲\n\n正文乙"
        val end = markdown.indexOf("正文甲") + "正文甲".length
        val result = DraftExport.expandWithPlacement(
            markdown = markdown,
            blocks = blocks,
            store = store,
            slotByBlock = mapOf(1 to "SLT-02"),
            placements = listOf(DraftExport.Placement("SLT-02", start = 0, end = end))
        )
        assertEquals(1, result.inline)
        assertEquals(0, result.appendedAtEnd)
        val imageAt = result.markdown.indexOf("data:image/png;base64,")
        val yiAt = result.markdown.indexOf("正文乙")
        assertTrue("图应在两句之间：${result.markdown}", imageAt > end && imageAt < yiAt)
    }

    @Test
    fun sameSlotImagesKeepBlockOrder() {
        val store = store()
        val (a1, _) = store.putBytes("图甲.png", "image/png", byteArrayOf(1, 1, 1))
        val (a2, _) = store.putBytes("图乙.png", "image/png", byteArrayOf(2, 2, 2))
        fun img(id: String, asset: dev.ninfenz.mobile.data.Asset) = buildJsonObject {
            put("id", id); put("type", "image"); put("text", "alt")
            put("source_refs", JsonArray(listOf(buildJsonObject {
                put("asset_id", asset.id); put("digest", asset.digest)
            })))
        }
        val blocks = listOf(
            buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "正文甲") },
            img("b_02", a1),
            img("b_03", a2)
        )
        val markdown = "# T\n\n正文甲"
        val end = markdown.length
        val result = DraftExport.expandWithPlacement(
            markdown = markdown,
            blocks = blocks,
            store = store,
            slotByBlock = mapOf(1 to "SLT-02", 2 to "SLT-02"),
            placements = listOf(DraftExport.Placement("SLT-02", start = 0, end = end))
        )
        assertEquals(2, result.inline)
        assertEquals(0, result.appendedAtEnd)
        val first = result.markdown.indexOf("图甲.png")
        val second = result.markdown.indexOf("图乙.png")
        assertTrue("两张图都应出现", first >= 0 && second >= 0)
        assertTrue("同槽多图应按块顺序（甲在乙前）：${result.markdown}", first < second)
    }

    @Test
    fun sameSlotThreeImagesKeepBlockOrder() {
        val store = store()
        val assets = listOf("甲", "乙", "丙").map { name ->
            store.putBytes("$name.png", "image/png", byteArrayOf(name.hashCode().toByte())).first
        }
        fun img(id: String, asset: dev.ninfenz.mobile.data.Asset) = buildJsonObject {
            put("id", id); put("type", "image"); put("text", "alt")
            put("source_refs", JsonArray(listOf(buildJsonObject {
                put("asset_id", asset.id); put("digest", asset.digest)
            })))
        }
        val blocks = listOf(
            buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "正文甲") },
            img("b_02", assets[0]),
            img("b_03", assets[1]),
            img("b_04", assets[2])
        )
        val markdown = "# T\n\n正文甲"
        val result = DraftExport.expandWithPlacement(
            markdown = markdown,
            blocks = blocks,
            store = store,
            slotByBlock = mapOf(1 to "SLT-02", 2 to "SLT-02", 3 to "SLT-02"),
            placements = listOf(DraftExport.Placement("SLT-02", start = 0, end = markdown.length))
        )
        assertEquals(3, result.inline)
        val positions = listOf("甲", "乙", "丙").map { result.markdown.indexOf("$it.png") }
        assertTrue("三张图都应出现：${result.markdown}", positions.all { it >= 0 })
        assertTrue("应按块顺序：$positions", positions == positions.sorted())
    }

    @Test
    fun placementsParseSkipsMalformedEntries() {
        val json = buildJsonObject {
            put("placements", JsonArray(listOf(
                buildJsonObject { put("slot", "SLT-01"); put("start", 0); put("end", 5) },
                buildJsonObject { put("slot", "SLT-02"); put("start", 9); put("end", 3) },
                buildJsonObject { put("start", 0); put("end", 5) }
            )))
        }
        val parsed = DraftExport.parsePlacements(json)
        assertEquals(1, parsed.size)
        assertEquals("SLT-01", parsed[0].slot)
    }

    @Test
    fun noImagesLeavesMarkdownUntouched() {
        val store = store()
        val para = buildJsonObject { put("id", "b_02"); put("type", "paragraph"); put("text", "正文") }
        assertEquals("# 正文", DraftExport.withReferenceImages("# 正文", listOf(para), store))
    }

    @Test
    fun imageWithoutResolvableAssetIsIgnored() {
        val store = store()
        val block = buildJsonObject {
            put("id", "b_03"); put("type", "image"); put("text", "alt")
            put("source_refs", JsonArray(listOf(buildJsonObject {
                put("asset_id", "a_missing"); put("digest", "0".repeat(64))
            })))
        }
        assertEquals("# 正文", DraftExport.withReferenceImages("# 正文", listOf(block), store))
    }

    @Test
    fun expandWithStatsReportsSkippedUnresolvableImages() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(5))
        val ok = imageBlock("b_20", asset)
        val missing = buildJsonObject {
            put("id", "b_21"); put("type", "image"); put("text", "alt")
            put("source_refs", JsonArray(listOf(buildJsonObject {
                put("asset_id", "a_missing"); put("digest", "0".repeat(64))
            })))
        }
        val result = DraftExport.expandWithStats("# 正文", listOf(ok, missing), store)
        assertEquals(1, result.appended)
        assertEquals("只有解析失败的引用图算 skipped", 1, result.skipped)
        assertEquals("缺图要带回可读名字（素材不存在时用 asset_id 兜底）", listOf("a_missing"), result.skippedNames)
        assertTrue(result.markdown.contains("data:image/png;base64,"))
    }

    @Test
    fun expandWithStatsZeroSkippedWhenAllResolve() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(6))
        val result = DraftExport.expandWithStats("# 正文", listOf(imageBlock("b_22", asset)), store)
        assertEquals(1, result.appended)
        assertEquals(0, result.skipped)
        assertTrue("全部解析成功时不该有缺图名字", result.skippedNames.isEmpty())
    }

    @Test
    fun oversizeImageIsReportedByName() {
        val store = store()
        val big = ByteArray(AssetImageResolver.MAX_EMBED_BYTES + 1)
        val (asset, _) = store.putBytes("大图.png", "image/png", big)
        val result = DraftExport.expandWithStats("# 正文", listOf(imageBlock("b_23", asset)), store)
        assertEquals(0, result.appended)
        assertEquals(1, result.skipped)
        assertEquals(listOf("大图.png"), result.skippedNames)
    }

    private fun imageBlock(id: String, asset: Asset) = buildJsonObject {
        put("id", id); put("type", "image"); put("text", "alt")
        put("source_refs", JsonArray(listOf(buildJsonObject {
            put("asset_id", asset.id); put("digest", asset.digest)
        })))
    }

    @Test
    fun doesNotAppendImageAlreadyInMarkdown() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(1))
        val blocks = listOf(imageBlock("b_10", asset))
        val once = DraftExport.withReferenceImages("# 正文", blocks, store)
        val twice = DraftExport.withReferenceImages(once, blocks, store)
        assertEquals(once, twice)
    }

    @Test
    fun duplicateImageBlocksAppendOnce() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(2))
        val block = imageBlock("b_11", asset)
        val out = DraftExport.withReferenceImages("# 正文", listOf(block, block), store)
        assertEquals(1, Regex("data:image/png;base64,").findAll(out).count())
    }

    @Test
    fun twoImagesKeepBlockOrder() {
        val store = store()
        val (a, _) = store.putBytes("图A.png", "image/png", byteArrayOf(3))
        val (b, _) = store.putBytes("图B.png", "image/png", byteArrayOf(4))
        val out = DraftExport.withReferenceImages(
            "# 正文",
            listOf(imageBlock("b_12", a), imageBlock("b_13", b)),
            store
        )
        assertTrue(out.contains("图A.png") && out.contains("图B.png"))
        assertTrue(out.indexOf("图A.png") < out.indexOf("图B.png"))
    }
    @Test
    fun placesImageRightAfterAnchorParagraph() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(7))
        val blocks = listOf(
            paragraph("b_30", "第一段正文"),
            imageBlock("b_31", asset),
            paragraph("b_32", "第二段正文")
        )
        val markdown = "# 标题\n\n第一段正文\n\n第二段正文"
        val result = DraftExport.expandWithPlacement(markdown, blocks, store)
        assertEquals(1, result.inline)
        assertEquals(0, result.appendedAtEnd)
        val imageAt = result.markdown.indexOf("data:image/png;base64,")
        val firstAt = result.markdown.indexOf("第一段正文")
        val secondAt = result.markdown.indexOf("第二段正文")
        assertTrue("图片应在第一段之后", imageAt > firstAt)
        assertTrue("图片应在第二段之前", imageAt < secondAt)
    }

    @Test
    fun fallsBackToEndWhenAnchorIsMissing() {
        val store = store()
        val (asset, _) = store.putBytes("图.png", "image/png", byteArrayOf(8))
        val blocks = listOf(
            paragraph("b_33", "装配稿里没有这句话"),
            imageBlock("b_34", asset)
        )
        val result = DraftExport.expandWithPlacement("# 标题\n\n正文", blocks, store)
        assertEquals(0, result.inline)
        assertEquals(1, result.appendedAtEnd)
        assertTrue(
            result.markdown.startsWith(
                "# 标题\n\n正文\n\n![图.png](data:image/png;base64,"
            )
        )
    }

    @Test
    fun noImagesLeavesCountsAtZero() {
        val store = store()
        val result = DraftExport.expandWithPlacement(
            "# 标题\n\n正文",
            listOf(paragraph("b_35", "正文")),
            store
        )
        assertEquals("# 标题\n\n正文", result.markdown)
        assertEquals(0, result.inline)
        assertEquals(0, result.appendedAtEnd)
        assertEquals(0, result.skipped)
    }

    private fun paragraph(id: String, text: String) = buildJsonObject {
        put("id", id); put("type", "paragraph"); put("text", text)
    }

}
