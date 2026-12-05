package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** D6 工具权限：路径围栏、敏感名、大小上限、分享。 */
class ToolPermissionTest {

    @Test
    fun readInsideRootAllowed() {
        val root = Files.createTempDirectory("nf-perm").toFile()
        val file = File(root, "draft.md").apply { writeText("hello") }
        assertTrue(ToolPermission.canRead(root, file).allowed)
    }

    @Test
    fun traversalOutsideRootDenied() {
        val root = Files.createTempDirectory("nf-perm-root").toFile()
        val outside = Files.createTempDirectory("nf-perm-outside").toFile()
        val file = File(outside, "x.md").apply { writeText("x") }
        val verdict = ToolPermission.canRead(root, file)
        assertFalse(verdict.allowed)
        assertTrue(verdict.reason!!.contains("沙箱"))
    }

    @Test
    fun sensitiveNamesDenied() {
        val root = Files.createTempDirectory("nf-perm-sensitive").toFile()
        listOf(".env", "credentials.json", "id_rsa", "api_token.txt").forEach { name ->
            val file = File(root, name).apply { writeText("x") }
            assertFalse(name, ToolPermission.canRead(root, file).allowed)
            assertFalse(name, ToolPermission.canWrite(root, file).allowed)
            assertFalse(name, ToolPermission.canShare(file).allowed)
        }
    }

    @Test
    fun oversizedReadDenied() {
        val root = Files.createTempDirectory("nf-perm-size").toFile()
        val file = File(root, "big.md").apply { writeText("x".repeat(64)) }
        assertFalse(ToolPermission.canRead(root, file, maxBytes = 10).allowed)
    }

    @Test
    fun normalShareAllowed() {
        val file = Files.createTempFile("nf-share", ".md").toFile().apply { writeText("ok") }
        assertTrue(ToolPermission.canShare(file).allowed)
    }
}
