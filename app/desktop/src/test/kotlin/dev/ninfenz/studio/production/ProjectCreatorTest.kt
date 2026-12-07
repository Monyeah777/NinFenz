package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridgeJna
import dev.ninfenz.studio.model.ProjectModel
import dev.ninfenz.studio.model.ProjectStatus
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.nio.file.Files
import java.nio.file.Path

/** 真实 FFI：从 sample-pack + graph + spec 初始化 nf-project/1 并写回。 */
class ProjectCreatorTest {
    @Test
    fun createsProjectFromSamplePack() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val repo = Path.of(System.getProperty("user.dir")).toAbsolutePath().normalize()
        val sample = repo.resolve("../fixtures/sample-pack").normalize().toFile()
        assumeTrue("sample-pack 不在场，跳过", sample.isDirectory)

        val root = Files.createTempDirectory("nf-project-create-").toFile()
        val pack = root.resolve("pack")
        sample.copyRecursively(pack, overwrite = true)
        val projectFile = root.resolve("p_demo.nfproject.json")
        val service = ProjectCreator(CoreBridgeJna())
        val response = service.create(
            projectFile = projectFile,
            projectId = "p-demo",
            title = "示例项目",
            packRoot = pack,
            graphFile = pack.resolve("pipeline/main.nfg.json"),
            specFile = pack.resolve("spec/main.nfspec.json")
        )
        assertTrue(response.error?.message ?: "create failed", response.ok)
        assertTrue("项目文件应存在", projectFile.isFile)
        val project = ProjectModel.parse(projectFile.readText(Charsets.UTF_8), projectFile.absolutePath)
        assertEquals(ProjectStatus.DRAFT, project.status)
        assertEquals("demo-pack", project.refs.basePackId)
        assertTrue(project.refs.graphDigest.isNotBlank())
        assertTrue(project.refs.specDigest.isNotBlank())
    }
}
