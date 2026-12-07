package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridgeJna
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.nio.file.Files

/** 真实 FFI：草稿 → quick-assemble → 导出 md；DLL 不在场时跳过。 */
class ProductionFlowIntegrationTest {
    @Test
    fun draftBuildExportAndImportWithRealCore() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val service = ProductionService(CoreBridgeJna())
        val built = service.build("集成测试", "# 标题\n\n这是正文。")
        assertTrue(built.error?.message ?: "build failed", built.ok)
        val markdown = service.markdownOf(built)
        assertTrue("markdown 不能为空", markdown.isNotBlank())

        val out = Files.createTempDirectory("nf-produce-").toFile()
        val exported = service.export("集成测试", markdown, out, "md")
        assertTrue(exported.error?.message ?: "export failed", exported.ok)
        assertTrue("应生成 result.md", out.resolve("result.md").isFile)

        val source = Files.createTempFile("nf-import-", ".md").toFile()
        source.writeText("# 导入\n\n导入正文。", Charsets.UTF_8)
        val imported = service.importFile(source)
        assertTrue(imported.error?.message ?: "import failed", imported.ok)
    }
}
