package dev.ninfenz.studio.api

import com.sun.net.httpserver.HttpExchange
import com.sun.net.httpserver.HttpServer
import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.net.InetAddress
import java.net.InetSocketAddress
import java.nio.charset.StandardCharsets
import java.util.concurrent.Executors
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * Pro Local API（v3 §12.3-6）：只绑 127.0.0.1 的本地调试面。
 *
 * 纪律：
 * - **默认不启动**：只有显式 `--local-api[=端口]` 才起；release 包无服务。
 * - **只回环**：`InetAddress.getLoopbackAddress()` 绑定，不接受外部网卡连接。
 * - **不新增写盘面**：每个请求都落到既有 core op；本层不做文件操作。
 * - 输出 JSON 与 CLI 信封同形（ok/exit/result/error），错误照实返回，不伪装成功。
 */
object LocalApi {
    const val SCHEMA = "nf-local-api/1"
    private val json = Json { prettyPrint = false; ignoreUnknownKeys = true }

    data class Handle(val server: HttpServer, val port: Int) {
        fun stop() = server.stop(0)
    }

    /** 从命令行参数取端口：`--local-api`（默认 7431）或 `--local-api=PORT`；未给返回 null。 */
    fun portFromArgs(args: Array<String>): Int? {
        val flag = args.firstOrNull { it == "--local-api" || it.startsWith("--local-api=") } ?: return null
        if (flag == "--local-api") return 7431
        val raw = flag.substringAfter("=", "")
        return raw.toIntOrNull()?.takeIf { it in 0..65535 } ?: 7431
    }

    fun start(bridge: CoreBridge, port: Int): Handle {
        val server = HttpServer.create(InetSocketAddress(InetAddress.getLoopbackAddress(), port), 0)
        server.executor = Executors.newSingleThreadExecutor { runnable ->
            Thread(runnable, "nf-local-api").apply { isDaemon = true }
        }
        server.createContext("/health") { exchange -> health(exchange, bridge) }
        server.createContext("/op/") { exchange -> op(exchange, bridge) }
        server.createContext("/ops") { exchange -> ops(exchange, bridge) }
        server.start()
        return Handle(server, server.address.port)
    }

    private fun health(exchange: HttpExchange, bridge: CoreBridge) {
        if (!exchange.requestMethod.equals("GET", ignoreCase = true)) {
            respond(exchange, 405, error("NF-E-003", "只支持 GET", "用 GET /health"))
            return
        }
        respond(
            exchange,
            200,
            buildJsonObject {
                put("schema", SCHEMA)
                put("ok", true)
                put("backend", bridge.backendName)
                put("abi", bridge.abiVersion() ?: "")
                put("loopback", true)
            }
        )
    }

    private fun ops(exchange: HttpExchange, bridge: CoreBridge) {
        if (!exchange.requestMethod.equals("GET", ignoreCase = true)) {
            respond(exchange, 405, error("NF-E-003", "只支持 GET", "用 GET /ops"))
            return
        }
        val response = runBlocking { bridge.call("capability-list", buildJsonObject {}) }
        respond(exchange, if (response.ok) 200 else statusFor(response), envelope(response))
    }

    private fun op(exchange: HttpExchange, bridge: CoreBridge) {
        if (!exchange.requestMethod.equals("POST", ignoreCase = true)) {
            respond(exchange, 405, error("NF-E-003", "只支持 POST", "用 POST /op/<name> + JSON body"))
            return
        }
        val name = exchange.requestURI.path.removePrefix("/op/").trim('/')
        if (name.isEmpty() || !name.matches(Regex("[a-z][a-z0-9-]{1,63}"))) {
            respond(exchange, 404, error("NF-E-003", "op 名不合法", "用 /op/<core op 名>"))
            return
        }
        val body = exchange.requestBody.readBytes().toString(StandardCharsets.UTF_8).trim()
        val payload = if (body.isEmpty()) {
            buildJsonObject {}
        } else {
            runCatching { json.parseToJsonElement(body) as? JsonObject }.getOrNull()
                ?: run {
                    respond(exchange, 400, error("NF-E-002", "body 必须是 JSON 对象", "传 nf-tools 里的 request 字段"))
                    return
                }
        }
        val response = runBlocking { bridge.call(name, payload) }
        respond(exchange, if (response.ok) 200 else statusFor(response), envelope(response))
    }

    private fun statusFor(response: CoreResponse): Int = if (response.exit >= 1) 400 else 500

    private fun envelope(response: CoreResponse): JsonObject = buildJsonObject {
        put("ok", response.ok)
        put("exit", response.exit)
        response.result?.let { put("result", it) }
        response.error?.let { err ->
            put(
                "error",
                buildJsonObject {
                    put("code", err.code)
                    put("message", err.message)
                    put("fix", err.fix)
                    err.path?.let { put("path", it) }
                }
            )
        }
    }

    private fun error(code: String, message: String, fix: String): JsonObject = buildJsonObject {
        put("ok", false)
        put("exit", 2)
        put(
            "error",
            buildJsonObject {
                put("code", code)
                put("message", message)
                put("fix", fix)
            }
        )
    }

    private fun respond(exchange: HttpExchange, status: Int, body: JsonObject) {
        val bytes = body.toString().toByteArray(StandardCharsets.UTF_8)
        exchange.responseHeaders.add("Content-Type", "application/json; charset=utf-8")
        exchange.responseHeaders.add("Cache-Control", "no-store")
        exchange.sendResponseHeaders(status, bytes.size.toLong())
        exchange.responseBody.use { it.write(bytes) }
    }
}
