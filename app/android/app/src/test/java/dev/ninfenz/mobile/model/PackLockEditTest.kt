package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.J
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** D2 接线：装配前立锁用的请求体与请求附加字段。 */
class PackLockEditTest {

    private fun manifest(id: String, version: String, tree: String): JsonObject =
        J.parseObject(
            """{"schema":"nf-pack/1","id":"$id","version":"$version","kind":"base","title":"$id",
                "items":[],"hashes":{"tree":"$tree","count":0},"requires":[],
                "compat":{"min_app_version":"0.1.0","schema_version":1}}""",
            "pack"
        )

    private val a = "a".repeat(64)
    private val b = "b".repeat(64)

    @Test
    fun resolveRequestCarriesRootAndAvailable() {
        val root = manifest("root-pack", "1.0.0", a)
        val dep = manifest("dep-lib", "1.2.0", b)
        val req = PackLockEdit.resolveRequest(root, listOf(root, dep))
        assertEquals("root-pack", req["root"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals(2, (req["available"] as kotlinx.serialization.json.JsonArray).size)
    }

    @Test
    fun withLockAddsBothFieldsOnlyWhenLockPresent() {
        val payload = J.parseObject("""{"plan":{},"spec":{},"inputs":{}}""", "assemble")
        val bare = PackLockEdit.withLock(payload, null, emptyList())
        assertNull("没锁就别塞字段（保持旧请求字节）", bare["lock"])
        assertNull(bare["available"])

        val lock = J.parseObject(
            """{"schema":"nf-pack-set-lock/1","root":"root-pack",
                "packs":[{"id":"root-pack","version":"1.0.0","tree":"$a"}],
                "set_digest":"$b"}""", "lock"
        )
        val withLock = PackLockEdit.withLock(payload, lock, listOf(manifest("root-pack", "1.0.0", a)))
        assertEquals("root-pack", withLock["lock"]!!.jsonObject["root"]!!.jsonPrimitive.content)
        assertEquals(1, (withLock["available"] as kotlinx.serialization.json.JsonArray).size)
        assertEquals("plan", withLock.keys.first())
    }

    @Test
    fun shortDigestIsEightCharsOrNull() {
        val lock = J.parseObject("""{"set_digest":"$b"}""", "lock")
        assertEquals(b.take(8), PackLockEdit.shortDigest(lock))
        assertNull(PackLockEdit.shortDigest(null))
        assertNull("非字符串摘要不算数", PackLockEdit.shortDigest(J.parseObject("""{"set_digest":1}""", "lock")))
    }

    @Test
    fun coversAllChecksIdAndVersion() {
        val lock = J.parseObject(
            """{"packs":[{"id":"root-pack","version":"1.0.0","tree":"$a"},
                        {"id":"dep-lib","version":"1.2.0","tree":"$b"}]}""", "lock"
        )
        val both = listOf(manifest("root-pack", "1.0.0", a), manifest("dep-lib", "1.2.0", b))
        assertTrue(PackLockEdit.coversAll(lock, both))
        assertFalse("缺依赖不算覆盖", PackLockEdit.coversAll(lock, listOf(manifest("root-pack", "1.0.0", a))))
        assertFalse("版本不同不算覆盖", PackLockEdit.coversAll(lock, listOf(
            manifest("root-pack", "1.0.0", a), manifest("dep-lib", "1.3.0", b)
        )))
        assertFalse(PackLockEdit.coversAll(null, both))
    }
}
