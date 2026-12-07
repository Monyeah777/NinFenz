package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridgeJna
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.nio.file.Files
import java.nio.file.Path

class PackInstallerTest {
    @Test
    fun installsVerifiedPackAndRejectsDuplicate() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val repo = Path.of(System.getProperty("user.dir")).toAbsolutePath().normalize()
        val sample = repo.resolve("../fixtures/sample-pack").normalize().toFile()
        assumeTrue("sample-pack 不在场，跳过", sample.isDirectory)
        val root = Files.createTempDirectory("nf-pack-root-").toFile()
        val installer = PackInstaller(CoreBridgeJna())
        val first = installer.install(sample, root)
        assertTrue(first.error?.message ?: "install failed", first.ok)
        assertTrue(java.io.File(root, "demo-pack/nf-pack.json").isFile)
        val second = installer.install(sample, root)
        assertTrue("重复安装应拒绝", !second.ok)
    }
}
