package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** C9 V2：本地优先合并的三值判定与同步基线。 */
class PortableMergeTest {

    @Test
    fun decideMatrix() {
        val a = "a".repeat(64)
        val b = "b".repeat(64)
        val c = "c".repeat(64)
        // 本地缺失 → 新导入
        assertEquals(PortableMergeAction.NEW, PortableMerge.decide(null, null, b))
        // 完全一致 → 无事
        assertEquals(PortableMergeAction.SAME, PortableMerge.decide(a, null, a))
        // 本地 == 基线 → 只有远端改 → 自动应用
        assertEquals(PortableMergeAction.APPLY_REMOTE, PortableMerge.decide(a, a, b))
        // 远端 == 基线 → 只有本地改 → 保留本地
        assertEquals(PortableMergeAction.KEEP_LOCAL, PortableMerge.decide(b, a, a))
        // 两边都改 → 冲突
        assertEquals(PortableMergeAction.CONFLICT, PortableMerge.decide(b, a, c))
        // 没有基线且两边不同 → 不猜，冲突
        assertEquals(PortableMergeAction.CONFLICT, PortableMerge.decide(a, null, b))
    }

    @Test
    fun baseIndexPersistsAndIsolatesProjects() {
        val root: File = Files.createTempDirectory("nf-portable-base").toFile()
        val index = PortableBaseIndex(root)
        assertNull(index.digestOf("p1"))

        index.set("p1", "a".repeat(64))
        index.set("p2", "b".repeat(64))
        assertEquals("a".repeat(64), PortableBaseIndex(root).digestOf("p1"))
        assertEquals("b".repeat(64), index.digestOf("p2"))

        index.remove("p1")
        assertNull(PortableBaseIndex(root).digestOf("p1"))
        index.clear()
        assertEquals(emptyMap<String, String>(), PortableBaseIndex(root).load())
    }
}
