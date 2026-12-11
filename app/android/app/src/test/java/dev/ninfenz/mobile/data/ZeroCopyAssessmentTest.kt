package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * D3 V2 零拷贝评估（JVM 侧）：量化「一次 ABI 往返要拷多少字节、花多少毫秒」，
 * 作为「要不要上零拷贝通道」的依据；不做实现，只给测量。
 *
 * 只在 JVM 上测 JSON 序列化/反序列化 + 字节量；真机/FFI 段仍是 AUTHOR（不冒充）。
 */
class ZeroCopyAssessmentTest {

    private fun draftOf(blocks: Int): JsonObject {
        val list = (1..blocks).map { i ->
            buildJsonObject {
                put("id", "b_%05d".format(i))
                put("type", if (i % 20 == 0) "heading" else "paragraph")
                put("text", "第 $i 段：夜里的灯灭了，她回头看了一眼，风从楼道尽头涌上来。")
                if (i % 20 == 0) put("level", 2)
            }
        }
        return buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", "d_zerocopy")
            put("title", "零拷贝评估")
            put("lang", "zh")
            put("blocks", JsonArray(list))
            put("digest", "0".repeat(64))
        }
    }

    @Test
    fun tenThousandBlocksRoundTripCostIsMeasured() {
        val draft = draftOf(10_000)
        // 预热一次，避免 JIT 首轮计入
        val warm = Json.encodeToString(JsonObject.serializer(), draft)
        Json.parseToJsonElement(warm)

        val start = System.nanoTime()
        val encoded = Json.encodeToString(JsonObject.serializer(), draft)
        val bytes = encoded.toByteArray(Charsets.UTF_8)
        val parsed = Json.parseToJsonElement(encoded) as JsonObject
        val elapsedMs = (System.nanoTime() - start) / 1_000_000.0

        val blocks = (parsed["blocks"] as JsonArray).size
        println(
            "D3_ZEROCOPY blocks=$blocks bytes=${bytes.size} " +
                "roundtrip_ms=%.2f".format(elapsedMs)
        )
        assertTrue("往返后块数不变", blocks == 10_000)
        assertTrue("10k 块单次 JSON 往返应远低于 1s（实测 %.2fms）".format(elapsedMs), elapsedMs < 1_000)
    }
}
