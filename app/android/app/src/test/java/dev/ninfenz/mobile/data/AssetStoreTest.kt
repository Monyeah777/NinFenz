package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AssetStoreTest {
    private fun store(): Pair<AssetStore, File> {
        val dir = Files.createTempDirectory("nf-assets").toFile()
        return AssetStore(dir) to dir
    }

    @Test
    fun putTextComputesDigestAndStoresBlob() {
        val (assets, dir) = store()
        val (asset, reused) = assets.putText("会议记录", "结论：先做 A1。", listOf("会议", "素材"))
        assertFalse(reused)
        assertTrue(asset.id.matches(Regex("^a_[a-z0-9][a-z0-9-]{1,62}$")))
        assertEquals(64, asset.digest.length)
        assertTrue(asset.tags.contains("会议"))
        assertTrue(File(dir, "assets/blobs/${asset.digest}").isFile)
        assertEquals("结论：先做 A1。", assets.text(asset.id))
    }

    @Test
    fun sameContentIsReused() {
        val (assets, _) = store()
        val (first, _) = assets.putText("甲", "同一段素材")
        val (second, reused) = assets.putText("乙", "同一段素材")
        assertTrue(reused)
        assertEquals(first.id, second.id)
        assertEquals(1, assets.list().size)
    }

    @Test
    fun searchMatchesNameTagAndKind() {
        val (assets, _) = store()
        assets.putText("会议记录", "甲", listOf("会议"))
        assets.putText("教程大纲", "乙", listOf("课程"))
        assertEquals(1, assets.search("会议").size)
        assertEquals(1, assets.search("课程").size)
        assertEquals(2, assets.search("text").size) // kind
        assertEquals(2, assets.search("").size)
        assertEquals(0, assets.search("不存在").size)
    }

    @Test
    fun putBytesStoresImageAndDedupes() {
        val (assets, _) = store()
        val bytes = byteArrayOf(1, 2, 3, 4)
        val (asset, reused) = assets.putBytes("图.png", "image/png", bytes, listOf("截图"))
        assertFalse(reused)
        assertEquals("image", asset.kind)
        assertEquals(4, asset.size)
        assertArrayEquals(bytes, assets.bytes(asset.id))
        val (again, reusedAgain) = assets.putBytes("图2.png", "image/png", bytes)
        assertTrue(reusedAgain)
        assertEquals(asset.id, again.id)
        assertNull(assets.bytes("a_missing"))
    }

    @Test
    fun updateTagsReplacesAndNormalizes() {
        val (assets, _) = store()
        val (asset, _) = assets.putText("标签", "内容", listOf("旧"))
        assertTrue(assets.updateTags(asset.id, listOf(" 会议 ", "会议", "")))
        assertEquals(listOf("会议"), assets.get(asset.id)!!.tags)
        assertFalse(assets.updateTags("a_missing", listOf("x")))
    }

    @Test
    fun isReferencedSeesDraftSourceRefs() {
        val (assets, dir) = store()
        val (asset, _) = assets.putText("引用", "内容", emptyList())
        assertFalse(assets.isReferenced(asset.id))
        val draftDir = java.io.File(dir, "drafts/d_ref").apply { mkdirs() }
        java.io.File(draftDir, "draft.json").writeText(
            "{\"blocks\":[{\"id\":\"b_01\",\"source_refs\":[{\"asset_id\":\"${asset.id}\",\"digest\":\"${asset.digest}\"}]}]}"
        )
        assertTrue(assets.isReferenced(asset.id))
    }

    @Test
    fun deleteRemovesAssetAndOrphanBlob() {
        val (assets, dir) = store()
        val (asset, _) = assets.putText("临时", "用完即删", emptyList())
        assertTrue(assets.delete(asset.id))
        assertNull(assets.get(asset.id))
        assertFalse(File(dir, "assets/blobs/${asset.digest}").isFile)
        assertFalse(assets.delete("a_missing"))
    }

    @Test
    fun thousandAssetsSearchUnderOneSecond() {
        val dir = Files.createTempDirectory("nf-assets-1000").toFile()
        val index = (1..1000).map { i ->
            Asset(
                id = "a_%012d".format(i),
                kind = "text",
                name = "素材 $i",
                digest = "%064x".format(i),
                size = i,
                tags = listOf(if (i % 2 == 0) "偶数" else "奇数")
            ).toJson()
        }
        File(dir, "assets").mkdirs()
        File(dir, "assets/index.json").writeText(JsonArray(index).toString())
        val assets = AssetStore(dir)
        val start = System.nanoTime()
        val hits = assets.search("素材 999")
        val elapsedMs = (System.nanoTime() - start) / 1_000_000
        assertNotNull(hits)
        assertEquals(1, hits.size)
        assertTrue("1000 条检索应 <1000ms，实际 ${elapsedMs}ms", elapsedMs < 1000)
    }
}
