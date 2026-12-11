package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertTrue
import org.junit.Test

/** A7 性能证据（JVM）：10k 块套用风格的本地预算。 */
class StyleApplierPerfTest {

    @Test
    fun tenThousandBlocksApplyUnderBudget() {
        val blocks = (0 until 10_000).map { i ->
            JsonObject(
                mapOf(
                    "id" to JsonPrimitive("b_%05d".format(i)),
                    "type" to JsonPrimitive("paragraph"),
                    "text" to JsonPrimitive("嗯，男主走进来，这是第 $i 段。")
                )
            )
        }
        val style = StyleProfile(
            id = "s1",
            name = "风格",
            banned = listOf("嗯"),
            glossary = listOf("主角" to listOf("男主"))
        )
        val start = System.nanoTime()
        val result = StyleApplier.apply(blocks, style)
        val elapsedMs = (System.nanoTime() - start) / 1_000_000
        assertTrue("10k 块套用 ${elapsedMs}ms", elapsedMs < 1_500)
        assertTrue(result.total >= 10_000)
    }
}
