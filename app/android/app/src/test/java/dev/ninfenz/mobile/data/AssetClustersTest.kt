package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A1 V2：素材自动聚类（本地向量单链接；单例不成组；确定性）。 */
class AssetClustersTest {

    private fun asset(id: String, name: String, tags: List<String> = emptyList()) =
        Asset(id = id, kind = "text", name = name, digest = id.padEnd(64, 'a'), size = 1, tags = tags)

    @Test
    fun similarAssetsGroupAndUnrelatedStayOut() {
        val assets = listOf(
            asset("a1", "夜里的灯", listOf("场景")),
            asset("a2", "夜里的灯光", listOf("场景")),
            asset("a3", "雨落在屋檐上", listOf("天气")),
        )
        val groups = AssetClusters.cluster(assets)
        assertEquals(1, groups.size)
        assertTrue(groups[0].assetIds.containsAll(listOf("a1", "a2")))
        assertTrue("不相关素材不进组", "a3" !in groups[0].assetIds)
    }

    @Test
    fun singletonsDoNotFormClusters() {
        assertTrue(AssetClusters.cluster(listOf(asset("a1", "独一无二"))).isEmpty())
        assertTrue(AssetClusters.cluster(emptyList()).isEmpty())
    }

    @Test
    fun resultIsDeterministic() {
        val assets = listOf(
            asset("a1", "夜里的灯"), asset("a2", "夜里的灯光"), asset("a3", "夜里的灯火"),
            asset("a4", "雨落在屋檐上"),
        )
        val first = AssetClusters.cluster(assets)
        val second = AssetClusters.cluster(assets)
        assertEquals(first, second)
        assertTrue(first.isNotEmpty())
    }
}
