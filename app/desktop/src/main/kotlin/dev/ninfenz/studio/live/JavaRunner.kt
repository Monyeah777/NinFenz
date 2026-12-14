package dev.ninfenz.studio.live

import java.io.File
import java.nio.file.Files
import java.util.concurrent.TimeUnit

/** 受控的 Java source-file 运行器：固定 demo 源、无 shell、临时目录、超时/输出上限。 */
class JavaRunner(private val timeoutSeconds: Long = 10, private val maxOutputBytes: Int = 64 * 1024) {
    fun run(source: String): RunResult {
        val java = locateJava()
        val dir = createRunDir()
        val file = File(dir, "Revenue.java")
        return try {
            file.writeText(source, Charsets.UTF_8)
            val process = ProcessBuilder(java, "-Dfile.encoding=UTF-8", "Revenue.java")
                .directory(dir)
                .redirectErrorStream(true)
                .start()
            val out = StringBuilder()
            var truncated = false
            val reader = Thread {
                process.inputStream.bufferedReader(Charsets.UTF_8).use { input ->
                    val buf = CharArray(4096)
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        if (out.length + n > maxOutputBytes) {
                            out.append(buf, 0, maxOf(0, maxOutputBytes - out.length))
                            truncated = true
                            break
                        }
                        out.append(buf, 0, n)
                    }
                }
            }
            reader.isDaemon = true
            reader.start()
            val finished = process.waitFor(timeoutSeconds, TimeUnit.SECONDS)
            if (!finished) process.destroyForcibly()
            reader.join(2000)
            val text = out.toString()
            RunResult(
                exit = if (finished && !truncated) process.exitValue() else 1,
                stdout = if (truncated) text.take(maxOutputBytes) else text,
                stderr = when {
                    !finished -> "timeout after ${timeoutSeconds}s"
                    truncated -> "output exceeded ${maxOutputBytes} bytes"
                    else -> ""
                },
                timedOut = !finished,
            )
        } catch (t: LiveError) {
            throw t
        } catch (t: Throwable) {
            throw LiveError("NF-ART-005", "Java 运行时不可用：${t.message}", "安装 JDK 21 或在打包运行时加入 jdk.compiler")
        } finally {
            dir.deleteRecursively()
        }
    }

    private fun createRunDir(): File {
        val parents = listOf(
            File(System.getProperty("java.io.tmpdir")),
            File(System.getProperty("user.dir"), ".nf-live-tmp"),
        )
        for (parent in parents) {
            try {
                parent.mkdirs()
                if (parent.isDirectory) return Files.createTempDirectory(parent.toPath(), "nf-live-java").toFile()
            } catch (_: Throwable) {
                // try next
            }
        }
        throw LiveError("NF-ART-005", "没有可写的 Java 临时目录", "检查 TEMP 或工作区权限")
    }

    companion object {
        fun locateJava(): String {
            val exe = if (System.getProperty("os.name").lowercase().contains("win")) "java.exe" else "java"
            val home = System.getProperty("java.home")
            if (!home.isNullOrBlank()) {
                val candidate = File(File(home, "bin"), exe)
                if (candidate.isFile) return candidate.absolutePath
            }
            // fallback: PATH；仍由 ProcessBuilder 失败时由调用方转成 NF-ART-005
            return exe
        }
    }
}
