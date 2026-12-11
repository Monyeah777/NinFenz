package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * 首启种子回归：assets/sample-pack → library/packs/<id>/<version>/。
 * 覆盖真机报告「点载入示例无任何效果」的两条数据面假设：
 *   1) seed 必须真的落盘成 PackStore 可扫描到的已安装 Pack（否则库页永远 0 Pack）；
 *   2) 二次 seed 幂等（AlreadyPresent，不覆盖用户内容、不产生重复版本目录）。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class SampleSeederTest {

    private lateinit var context: Context
    private lateinit var filesDir: File
    private lateinit var prefs: AppPrefs

    @Before
    fun setUp() {
        context = ApplicationProvider.getApplicationContext()
        filesDir = context.filesDir
        // 每个用例从干净库开始，避免 Robolectric 目录复用影响断言。
        File(filesDir, "library").deleteRecursively()
        prefs = AppPrefs(context)
        prefs.sampleSeeded = false
    }

    private fun seeder() = SampleSeeder(context, filesDir, prefs)

    /** 版本随 assets 清单走：写死版本号会让每次 pack 升版都误红（这里就是被 1.1.0 撞出来的）。 */
    private fun expectedVersion(): String =
        assetManifest()["version"]!!.jsonPrimitive.content

    private fun assetManifest() = Json.parseToJsonElement(
        context.assets.open("creator-pack/nf-pack.json").use { it.readBytes().toString(Charsets.UTF_8) }
    ).jsonObject

    @Test
    fun firstSeedInstallsSamplePack() = runBlocking {
        val result = seeder().seed()

        assertTrue("首次 seed 应成功，实际：" + result, result is SeedResult.Installed)
        result as SeedResult.Installed
        assertEquals("creator-pack", result.id)
        assertEquals(expectedVersion(), result.version)

        val installed = File(File(File(filesDir, "library/packs"), result.id), result.version)
        val installedManifest = File(installed, "nf-pack.json")
        assertTrue("安装目录缺少 nf-pack.json：" + installed, installedManifest.isFile)

        val assetObj = assetManifest()
        val installedObj = Json.parseToJsonElement(installedManifest.readText(Charsets.UTF_8)).jsonObject
        assertEquals(assetObj["id"]?.jsonPrimitive?.content, installedObj["id"]?.jsonPrimitive?.content)
        assertEquals(assetObj["version"]?.jsonPrimitive?.content, installedObj["version"]?.jsonPrimitive?.content)

        val expectedItems = assetObj["items"]?.jsonArray?.size ?: 0
        val installedItems = installedObj["items"]?.jsonArray?.size ?: 0
        assertEquals("安装后的 manifest items 应与 assets 一致", expectedItems, installedItems)
        assertTrue("示例 Pack 应至少含 1 个 item", expectedItems > 0)
        assertEquals("files 计数 = items + nf-pack.json", expectedItems + 1, result.files)
        assertEquals(expectedItems + 1, installed.walkTopDown().count { it.isFile })

        assertTrue("seed 成功后应写入 sampleSeeded", prefs.sampleSeeded)
        assertFalse("staging 目录应被 rename 消费掉", File(filesDir, "library/incoming/creator-pack-stage").exists())

        // 关键：库页统计 0 Pack 的根因在扫描面——seed 落盘必须能被 PackStore 看到。
        val snapshot = PackStore(filesDir).scan()
        assertEquals("seed 后应扫描到 1 个 Pack，errors=" + snapshot.errors, 1, snapshot.packs.size)
        val pack = snapshot.packs.single()
        assertEquals(result.id, pack.id)
        assertEquals(result.version, pack.version)
        assertEquals(expectedItems, pack.itemCount)
    }

    @Test
    fun secondSeedIsIdempotent() = runBlocking {
        val first = seeder().seed()
        assertTrue("首次 seed 应成功，实际：" + first, first is SeedResult.Installed)
        first as SeedResult.Installed

        val installed = File(File(File(filesDir, "library/packs"), first.id), first.version)
        val userFile = File(installed, "user-note.txt")
        userFile.writeText("keep-me", Charsets.UTF_8)

        val second = seeder().seed()
        assertTrue("二次 seed 应返回 AlreadyPresent，实际：" + second, second is SeedResult.AlreadyPresent)
        second as SeedResult.AlreadyPresent
        assertEquals(first.id, second.id)
        assertEquals(first.version, second.version)

        assertTrue("二次 seed 不得覆盖已安装内容", userFile.isFile)
        assertEquals("keep-me", userFile.readText(Charsets.UTF_8))
        val versions = File(File(filesDir, "library/packs"), first.id)
            .listFiles()?.filter { it.isDirectory }?.map { it.name }.orEmpty()
        assertEquals("不应产生重复版本目录：" + versions, listOf(first.version), versions)
        assertEquals(1, PackStore(filesDir).scan().packs.size)
    }

    @Test
    fun seedInstallsWhenAssetListingIsUnavailable() = runBlocking {
        // 真机形态：AssetManager.list() 对 assets 目录返回空。旧实现会把目录当文件 open() 而整体失败；
        // 新实现以 nf-pack.json 清单为唯一真源，不依赖目录枚举也必须装好。
        val result = SampleSeeder(context, filesDir, prefs) { null }.seed()
        assertTrue("list() 不可用时仍应按 manifest 清单装好，实际：" + result, result is SeedResult.Installed)
        result as SeedResult.Installed
        assertEquals("creator-pack", result.id)
        assertEquals(expectedVersion(), result.version)
        val installed = File(File(File(filesDir, "library/packs"), result.id), result.version)
        assertTrue("安装目录缺少 nf-pack.json：" + installed, File(installed, "nf-pack.json").isFile)
        assertEquals(result.files, installed.walkTopDown().count { it.isFile })
        assertEquals(1, PackStore(filesDir).scan().packs.size)
    }

    @Test
    fun seedRecoversFromLeftoverStagingDirectory() = runBlocking {
        // 模拟上一次安装被系统杀掉后遗留的 staging：seed 必须先清理再重建。
        val leftover = File(filesDir, "library/incoming/creator-pack-stage")
        assertTrue(leftover.mkdirs())
        File(leftover, "broken.tmp").writeText("half-installed", Charsets.UTF_8)

        val result = seeder().seed()
        assertTrue("残留 staging 不应阻断 seed，实际：" + result, result is SeedResult.Installed)
        val installed = File(File(File(filesDir, "library/packs"), "creator-pack"), expectedVersion())
        assertNotNull(File(installed, "nf-pack.json").takeIf { it.isFile })
        assertFalse("残留 staging 应被清理", leftover.exists())
    }
}
