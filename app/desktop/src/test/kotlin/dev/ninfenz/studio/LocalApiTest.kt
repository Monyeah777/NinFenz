package dev.ninfenz.studio.api

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

private class FakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    override fun loadDiagnostic(): String? = null
    val calls = mutableListOf<String>()
    var lastPayload: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        calls += op
        lastPayload = payload
        return when (op) {
            "capability-list" -> CoreResponse.ok(
                buildJsonObject {
                    put("capabilities", kotlinx.serialization.json.JsonArray(emptyList()))
                    put("ops", kotlinx.serialization.json.JsonArray(emptyList()))
                }
            )
            "canonical" -> CoreResponse.ok(buildJsonObject { put("digest", "a".repeat(64)) })
            else -> CoreResponse.failure("NF-E-003", "unknown op " + op, "fix")
        }
    }
}

class LocalApiTest {

    private fun request(method: String, url: String, body: String? = null): Pair<Int, String> {
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.requestMethod = method
        conn.connectTimeout = 5000
        conn.readTimeout = 5000
        if (body != null) {
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
        }
        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else conn.errorStream
        val text = stream?.use { it.readBytes().toString(Charsets.UTF_8) } ?: ""
        return code to text
    }

    @Test
    fun portFromArgs() {
        assertEquals(null, LocalApi.portFromArgs(arrayOf()))
        assertEquals(7431, LocalApi.portFromArgs(arrayOf("--local-api")))
        assertEquals(9000, LocalApi.portFromArgs(arrayOf("--local-api=9000")))
        assertEquals(7431, LocalApi.portFromArgs(arrayOf("--local-api=bad")))
    }

    @Test
    fun healthOpsAndOpCall() {
        val bridge = FakeBridge()
        val handle = LocalApi.start(bridge, 0)
        try {
            val base = "http://127.0.0.1:" + handle.port
            val (healthCode, healthBody) = request("GET", "$base/health")
            assertEquals(200, healthCode)
            val health = Json.parseToJsonElement(healthBody).jsonObject
            assertEquals(LocalApi.SCHEMA, health["schema"]?.jsonPrimitive?.content)
            assertEquals(true, health["loopback"]?.jsonPrimitive?.content?.toBoolean())
            assertEquals("fake", health["backend"]?.jsonPrimitive?.content)

            val (opsCode, opsBody) = request("GET", "$base/ops")
            assertEquals(200, opsCode)
            assertTrue(Json.parseToJsonElement(opsBody).jsonObject["ok"]?.jsonPrimitive?.content?.toBoolean() == true)

            val (opCode, opBody) = request("POST", "$base/op/canonical", """{"value":{"a":1}}""")
            assertEquals(200, opCode)
            val env = Json.parseToJsonElement(opBody).jsonObject
            assertEquals("a".repeat(64), env["result"]?.jsonObject?.get("digest")?.jsonPrimitive?.content)
            assertEquals("canonical", bridge.calls.last())

            // 非法方法/非法 op 名照实报错，不落到 core。
            val (methodCode, _) = request("GET", "$base/op/canonical")
            assertEquals(405, methodCode)
            val (badCode, badBody) = request("POST", "$base/op/BAD", "{}")
            assertEquals(404, badCode)
            assertTrue(badBody.contains("NF-E-003"))
            val (jsonCode, _) = request("POST", "$base/op/canonical", "not json")
            assertEquals(400, jsonCode)
        } finally {
            handle.stop()
        }
    }
}
