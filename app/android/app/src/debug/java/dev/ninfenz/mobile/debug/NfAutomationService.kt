package dev.ninfenz.mobile.debug

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.os.IBinder
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.data.AuthorArtifactsLoader
import dev.ninfenz.mobile.data.LibraryStore
import dev.ninfenz.mobile.data.PackStore
import dev.ninfenz.mobile.data.ProjectPaths
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import java.security.MessageDigest
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * 仅 debug 构建：本机自动化桥（HTTP over 127.0.0.1 + `adb forward`）。
 *
 * 为什么需要：App 离线（release 无 INTERNET 权限），没有网络 API 可接；设备侧的「API」是
 * JNI 核心桥。debug 变体临时放开 INTERNET，把核心桥包成最小 HTTP 面，PC 侧即可脚本化驱动
 * 装配/校验/导出，不必点 UI。**release 清单仍 tools:node="remove" 掉 INTERNET，红线不变。**
 *
 * 启动：`adb shell am start-foreground-service -n dev.ninfenz.mobile/.debug.NfAutomationService`
 * 转发：`adb forward tcp:8765 tcp:8765`
 * 端点：
 *   GET  /health                       → {ok, backend, abi}
 *   GET  /projects                     → {projects:[...]}
 *   POST /op        {op, payload}      → 核心 op 信封
 *   POST /delivery  {project_id, slots, formats} →
 *        {ok, verdict, plan_digest, files:[{format,path,bytes,sha256}]}
 */
class NfAutomationService : Service() {

    private var server: ServerSocket? = null
    private var worker: Thread? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForegroundCompat()
        if (server == null) startServer()
        return START_STICKY
    }

    /** Android 8+：startForegroundService 必须在 5s 内 startForeground，否则 ANR。 */
    private fun startForegroundCompat() {
        val nm = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        if (nm.getNotificationChannel(CHANNEL_ID) == null) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "NF 自动化桥", NotificationManager.IMPORTANCE_LOW)
            )
        }
        val notification = Notification.Builder(this, CHANNEL_ID)
            .setContentTitle("NF 自动化桥")
            .setContentText("127.0.0.1:" + PORT + "（仅 debug 构建）")
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .build()
        startForeground(1, notification)
    }

    override fun onDestroy() {
        runCatching { server?.close() }
        server = null
        super.onDestroy()
    }

    private fun startServer() {
        val socket = ServerSocket(PORT, 16, InetAddress.getByName("127.0.0.1"))
        server = socket
        worker = Thread({
            while (!socket.isClosed) {
                val client = runCatching { socket.accept() }.getOrNull() ?: continue
                Thread { runCatching { handle(client) } }.start()
            }
        }, "nf-automation").apply { start() }
    }

    private fun handle(client: java.net.Socket) {
        client.use { sock ->
            val input = sock.getInputStream()
            // 头按字节读到 CRLFCRLF，body 按 Content-Length **字节**读（中文 UTF-8 下 bytes≠chars，
            // 用 Reader 读 char 会多读而阻塞——实测过）。
            val headBytes = java.io.ByteArrayOutputStream()
            var state = 0
            while (state < 4) {
                val b = input.read()
                if (b < 0) return
                headBytes.write(b)
                state = when {
                    state == 0 && b == 13 -> 1
                    state == 1 && b == 10 -> 2
                    state == 2 && b == 13 -> 3
                    state == 3 && b == 10 -> 4
                    b == 13 -> 1
                    else -> 0
                }
            }
            val head = headBytes.toString("UTF-8")
            val lines = head.split(13.toChar(), 10.toChar())
            val parts = lines.firstOrNull()?.split(" ") ?: return
            if (parts.size < 2) return
            val method = parts[0]
            val path = parts[1].substringBefore('?')
            val contentLength = lines.firstOrNull { it.lowercase().startsWith("content-length:") }
                ?.substringAfter(':')?.trim()?.toIntOrNull() ?: 0
            val bodyBytes = ByteArray(contentLength)
            var read = 0
            while (read < contentLength) {
                val n = input.read(bodyBytes, read, contentLength - read)
                if (n < 0) break
                read += n
            }
            val body = String(bodyBytes, 0, read, Charsets.UTF_8)

            val (code, payload) = route(method, path, body)
            val bytes = payload.toByteArray(Charsets.UTF_8)
            val crlf = 13.toChar().toString() + 10.toChar()
            val responseHead = "HTTP/1.1 $code " + (if (code == 200) "OK" else "Error") + crlf +
                "Content-Type: application/json; charset=utf-8" + crlf +
                "Content-Length: " + bytes.size + crlf +
                "Connection: close" + crlf + crlf
            sock.getOutputStream().apply {
                write(responseHead.toByteArray(Charsets.UTF_8))
                write(bytes)
                flush()
            }
        }
    }

    private fun route(method: String, path: String, body: String): Pair<Int, String> = try {
        when {
            method == "GET" && path == "/health" -> 200 to buildJsonObject {
                put("ok", true)
                val diag = Core.diagnostics()
                put("backend", diag.backend)
                put("abi", diag.abiVersion ?: "")
            }.toString()

            method == "GET" && path == "/projects" -> 200 to buildJsonObject {
                val snapshot = LibraryStore(filesDir).loadProjects()
                put("projects", buildJsonArray {
                    snapshot.projects.forEach { entry ->
                        add(buildJsonObject {
                            put("id", entry.project.id)
                            put("title", entry.project.title)
                            put("status", entry.project.status.wire)
                            put("spec_path", entry.project.refs.specPath ?: "")
                        })
                    }
                })
                put("errors", buildJsonArray { snapshot.errors.forEach { add(JsonPrimitiveStr(it)) } })
            }.toString()

            method == "POST" && path == "/op" -> {
                val req = Json.parseToJsonElement(body).jsonObject
                val op = req["op"]?.jsonPrimitive?.content ?: return 400 to errorJson("op 必填")
                val payload = req["payload"]?.jsonObject ?: buildJsonObject { }
                val response = runBlocking { Core.bridge.call(op, payload) }
                val result = response.resultObject()
                200 to buildJsonObject {
                    put("ok", response.ok)
                    put("exit", response.exit)
                    put("result", result ?: buildJsonObject { })
                    put("error", response.error?.let { e ->
                        buildJsonObject {
                            put("code", e.code)
                            put("message", e.message)
                            put("fix", e.fix)
                        }
                    } ?: kotlinx.serialization.json.JsonNull)
                }.toString()
            }

            method == "POST" && path == "/delivery" -> delivery(Json.parseToJsonElement(body).jsonObject)

            else -> 404 to errorJson("未知端点：$path", "可用：/health /projects /op /delivery")
        }
    } catch (t: Throwable) {
        500 to errorJson(t.message ?: t.javaClass.simpleName, "检查请求 JSON 与设备日志")
    }

    private fun delivery(req: JsonObject): Pair<Int, String> {
        val projectId = req["project_id"]?.jsonPrimitive?.content
            ?: return 400 to errorJson("project_id 必填", "先 GET /projects 取可用 id")
        val slots = req["slots"]?.jsonObject?.mapValues { it.value.jsonPrimitive.content }.orEmpty()
        val formats = req["formats"]?.jsonArray?.map { it.jsonPrimitive.content } ?: listOf("md")

        val library = LibraryStore(filesDir).loadProjects()
        val entry = library.projects.firstOrNull { it.project.id == projectId }
            ?: return 404 to errorJson("项目不存在：$projectId", "GET /projects 列出可用 id")
        val project = entry.project
        val pack = PackStore(filesDir).scan().packs.firstOrNull {
            it.id == project.refs.basePackId && it.version == project.refs.basePackVersion
        } ?: return 409 to errorJson("项目引用的 Pack 未安装", "先在 App 里安装对应 Pack")

        val override = ProjectPaths.specOverride(filesDir, projectId)
        val art = AuthorArtifactsLoader.load(pack, override, project.refs.specPath)

        val compiled = runBlocking {
            Core.bridge.call("graph-compile", buildJsonObject {
                put("graph", art.graphJson)
                put("spec", art.specJson)
            })
        }
        if (!compiled.ok) return 422 to errorJson("graph-compile 失败：${compiled.error?.message}", "检查项目的图/规格")
        val plan = compiled.resultObject()!!

        val assembled = runBlocking {
            Core.bridge.call("assemble", buildJsonObject {
                put("plan", plan)
                put("spec", art.specJson)
                put("inputs", buildJsonObject { slots.forEach { (k, v) -> put(k, v) } })
            })
        }
        if (!assembled.ok) return 422 to errorJson("assemble 失败：${assembled.error?.message}", "补齐必填槽位后重试")
        val markdown = assembled.resultObject()!!["markdown"]?.jsonPrimitive?.content.orEmpty()

        val validated = runBlocking {
            Core.bridge.call("validate", buildJsonObject {
                put("markdown", markdown)
                put("spec", art.specJson)
                put("plan", plan)
                put("level", "L1")
            })
        }
        val verdict = validated.resultObject()?.get("verdict")?.jsonPrimitive?.content ?: "unknown"
        if (!validated.ok) return 422 to errorJson("validate L1 未通过（$verdict）", "按报告 issues 修槽位/结构")

        val stamp = System.currentTimeMillis()
        val files = buildJsonArray {
            formats.forEach { format ->
                val dir = File(filesDir, "exports/automation/$stamp-$format").apply { mkdirs() }
                val exported = runBlocking {
                    Core.bridge.call("export", buildJsonObject {
                        put("markdown", markdown)
                        put("format", format)
                        put("out_dir", dir.absolutePath)
                        put("manifest", true)
                    })
                }
                if (!exported.ok) return 422 to errorJson(
                    "export($format) 失败：${exported.error?.message}", "换支持格式或检查 out_dir"
                )
                dir.listFiles()?.sortedBy { it.name }?.forEach { f ->
                    add(buildJsonObject {
                        put("format", format)
                        put("path", f.absolutePath)
                        put("bytes", f.length())
                        put("sha256", sha256(f))
                    })
                }
            }
        }
        return 200 to buildJsonObject {
            put("ok", true)
            put("verdict", verdict)
            put("spec_id", art.spec.id)
            put("plan_digest", plan["digest"]?.jsonPrimitive?.content ?: "")
            put("files", files)
        }.toString()
    }

    private fun errorJson(message: String, fix: String = "确认请求体与设备状态") = buildJsonObject {
        put("ok", false)
        put("error", buildJsonObject {
            put("message", message)
            put("fix", fix)
        })
    }.toString()

    private fun sha256(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(8192)
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                md.update(buf, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    companion object {
        private const val PORT = 8765
        private const val CHANNEL_ID = "nf-automation"
    }
}

private fun JsonPrimitiveStr(value: String) =
    kotlinx.serialization.json.JsonPrimitive(value)
