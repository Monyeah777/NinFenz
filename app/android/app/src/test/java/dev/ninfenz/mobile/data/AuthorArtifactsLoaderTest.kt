package dev.ninfenz.mobile.data

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

class AuthorArtifactsLoaderTest {

    private fun samplePack(): PackEntry? {
        val candidates = listOf(
            File("../../fixtures/sample-pack"),
            File("../fixtures/sample-pack"),
            File("app/fixtures/sample-pack")
        )
        val dir = candidates.firstOrNull { File(it, "nf-pack.json").isFile } ?: return null
        return PackEntry("demo-pack", "1.0.0", "示例", "d", 8, "4cb1502595c81614d6f924fac7f6acbad1b794412bf5a270cf2d111a5789a95e", dir)
    }

    @Test
    fun loadsProtocolGraphAndSpecFromPack() {
        val pack = samplePack()
        assumeTrue("sample-pack 缺失，跳过", pack != null)
        val artifacts = AuthorArtifactsLoader.load(pack!!)
        assertEquals("demo-protocol", artifacts.protocol.id)
        assertTrue(artifacts.protocol.clauses.isNotEmpty())
        assertEquals("demo-pipeline", artifacts.graph.id)
        assertTrue(artifacts.graph.nodes.isNotEmpty())
        assertEquals("demo-spec", artifacts.spec.id)
        assertTrue(artifacts.spec.sections.isNotEmpty())
    }

    private fun creatorPack(): PackEntry? {
        val candidates = listOf(
            File("src/main/assets/creator-pack"),
            File("../../app/src/main/assets/creator-pack"),
            File("app/android/app/src/main/assets/creator-pack")
        )
        val dir = candidates.firstOrNull { File(it, "nf-pack.json").isFile } ?: return null
        return PackEntry("creator-pack", "1.0.0", "内容交付产线包", "", 8, "a".repeat(64), dir)
    }

    @Test
    fun boundSpecPathSelectsProjectSpec() {
        val pack = creatorPack() ?: run {
            assumeTrue("creator-pack 资产缺失，跳过", false)
            return
        }
        // 项目 refs.spec.path：pack 相对路径（历史写法带 pack/ 前缀）
        val qa = AuthorArtifactsLoader.load(pack, null, "pack/spec/qa.nfspec.json")
        assertEquals("spec-qa", qa.spec.id)
        // 无绑定时回落 main（main 是长文规格，用于旧项目兼容）
        assertEquals("spec-longform", AuthorArtifactsLoader.load(pack).spec.id)
        // 绑定文件缺失必须报错，不许静默回落 main
        val failed = runCatching {
            AuthorArtifactsLoader.load(pack, null, "pack/spec/missing.nfspec.json")
        }.isFailure
        assertTrue("绑定 spec 缺失应 fail-closed", failed)
    }

    @Test
    fun missingPackFilesFailClosed() {
        val dir = File(System.getProperty("java.io.tmpdir"), "nf-author-missing-" + System.nanoTime())
        dir.mkdirs()
        val pack = PackEntry("x", "1.0.0", "x", "x", 0, "a".repeat(64), dir)
        val failed = runCatching { AuthorArtifactsLoader.load(pack) }.isFailure
        assertTrue(failed)
    }
}
