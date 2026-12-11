package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class QuickCardsLoaderTest {

    private fun write(file: File, text: String) {
        file.parentFile.mkdirs()
        file.writeText(text, Charsets.UTF_8)
    }

    private fun setup(filesDir: File): PackEntry {
        val pack = File(filesDir, "library/packs/creator-pack/1.0.0")
        write(File(pack, "nf-pack.json"), "{\"id\":\"creator-pack\",\"version\":\"1.0.0\"}")
        write(
            File(pack, "spec/main.nfspec.json"),
            "{\"schema\":\"nf-md-spec/1\",\"id\":\"spec-main\",\"title\":\"长文规格\",\"version\":\"1.0.0\"," +
                "\"sections\":[{\"id\":\"SEC-01\",\"title\":\"开篇\",\"order\":1,\"required\":true,\"slots\":[]}," +
                "{\"id\":\"SEC-02\",\"title\":\"方法\",\"order\":2,\"required\":true,\"slots\":[]}],\"slots\":[]}"
        )
        write(File(pack, "modules/mod-slice.json"), "{\"id\":\"mod-slice\",\"title\":\"切片模块\",\"kind\":\"paragraph\",\"constraints\":[\"每段不超过 800 字\"]}")
        write(File(pack, "modules/mod-longform.json"), "{\"id\":\"mod-longform\",\"title\":\"写作模块\",\"kind\":\"section\"}")
        write(
            File(pack, "pipeline/main.nfg.json"),
            "{\"schema\":\"nf-pipeline-graph/2\",\"id\":\"g\",\"version\":\"1.0.0\",\"nodes\":[" +
                "{\"id\":\"N01\",\"kind\":\"stage\",\"title\":\"素材\"}," +
                "{\"id\":\"N02\",\"kind\":\"module\",\"title\":\"切片\",\"module_ref\":{\"id\":\"mod-slice\",\"version\":\"1.0.0\"}}," +
                "{\"id\":\"N03\",\"kind\":\"module\",\"title\":\"写作\",\"module_ref\":{\"id\":\"mod-longform\",\"version\":\"1.0.0\"}}]," +
                "\"edges\":[]}"
        )
        write(
            File(filesDir, "projects/p_01.nfproject.json"),
            "{\"schema\":\"nf-project/1\",\"id\":\"p_01\",\"title\":\"演示项目\",\"refs\":{" +
                "\"base_pack\":{\"id\":\"creator-pack\",\"version\":\"1.0.0\",\"tree\":\"" + "a".repeat(64) + "\"}," +
                "\"graph\":{\"id\":\"g\",\"digest\":\"" + "b".repeat(64) + "\"}," +
                "\"spec\":{\"id\":\"spec-main\",\"digest\":\"" + "c".repeat(64) + "\"}}," +
                "\"status\":\"draft\",\"review\":{\"state\":\"none\"},\"history\":[]}"
        )
        return PackEntry("creator-pack", "1.0.0", "示例", "d", 3, "a".repeat(64), pack)
    }

    @Test
    fun projectsCountsFromSameObjects() {
        val filesDir = Files.createTempDirectory("nf-quick-cards").toFile()
        val pack = setup(filesDir)
        val cards = QuickCardsLoader.load(filesDir, "p_01", listOf(pack))
        assertEquals("p_01", cards?.projectId)
        assertEquals("演示项目", cards?.projectTitle)
        assertEquals(2, cards?.sections)
        assertEquals(3, cards?.steps)
        assertEquals(2, cards?.modules)
        assertEquals("长文规格", cards?.specTitle)
        assertEquals(listOf("素材", "切片", "写作"), cards?.stepTitles)
        assertEquals(listOf("切片模块", "写作模块"), cards?.moduleTitles)
        assertEquals(listOf("stage", "module", "module"), cards?.stepDetails?.map { it.kind })
        assertEquals("paragraph", cards?.moduleDetails?.first()?.kind)
        assertEquals("每段不超过 800 字", cards?.moduleDetails?.first()?.constraint)
        assertEquals(listOf("开篇", "方法"), cards?.sectionTitles)
        assertEquals("creator-pack", cards?.packId)
        assertEquals(0, cards?.assets)
    }

    @Test
    fun missingPackOrProjectReturnsNull() {
        val filesDir = Files.createTempDirectory("nf-quick-cards-missing").toFile()
        val pack = setup(filesDir)
        assertNull(QuickCardsLoader.load(filesDir, "p_404", listOf(pack)))
        assertNull(QuickCardsLoader.load(filesDir, "p_01", emptyList()))
    }
}
