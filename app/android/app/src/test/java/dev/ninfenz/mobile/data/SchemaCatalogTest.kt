package dev.ninfenz.mobile.data

import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Pro Schema Lab：构建期复制的 schema 资源可枚举/可读，路径穿越拒绝。 */
class SchemaCatalogTest {

    @Test
    fun listsBundledSchemas() {
        val names = SchemaCatalog.names()
        assertTrue("schema index 为空（检查 copyErrorCatalog）", names.size > 50)
        assertTrue(names.contains("nf-draft.schema.json"))
        assertTrue(names.contains("error_codes.json"))
    }

    @Test
    fun loadsDraftSchemaBody() {
        val entry = SchemaCatalog.load("nf-draft.schema.json")
        assertTrue(entry != null)
        assertTrue(entry!!.body.contains("nf-draft/1"))
        assertTrue(entry.body.contains("slot_ref"))
    }

    @Test
    fun rejectsTraversalAndUnknown() {
        assertNull(SchemaCatalog.load("../build.gradle.kts"))
        assertNull(SchemaCatalog.load("nope.schema.json"))
    }
}
