package dev.ninfenz.studio

import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.application
import androidx.compose.ui.window.rememberWindowState
import dev.ninfenz.studio.live.Granularity
import dev.ninfenz.studio.live.AdeSession
import dev.ninfenz.studio.ui.NfStudioApp
import dev.ninfenz.studio.ui.StudioScreen
import java.io.File
import java.nio.file.Files

/**
 * NF Studio 入口（Compose Multiplatform Desktop，JVM toolchain 21）。
 *
 * Pro Local API 只在显式 `--local-api[=端口]` 时启动（v3 §12.3-6）；默认无服务。
 */
private fun runtimeTemp(): File {
    val candidates = listOf(
        File(File(System.getProperty("user.home"), ".nf-studio"), "tmp"),
        File(System.getProperty("user.dir"), ".nf-studio-tmp"),
    )
    for (dir in candidates) {
        try {
            dir.mkdirs()
            val probe = File.createTempFile("nf-probe", ".tmp", dir)
            probe.delete()
            return dir
        } catch (_: Throwable) {
            // try next
        }
    }
    return File(System.getProperty("user.dir"), ".nf-studio-tmp").apply { mkdirs() }
}

private fun configureRuntimeTemp() {
    val dir = runtimeTemp()
    if (dir.isDirectory) {
        System.setProperty("java.io.tmpdir", dir.absolutePath)
        System.setProperty("jna.tmpdir", dir.absolutePath)
        System.setProperty("org.sqlite.tmpdir", dir.absolutePath)
    }
}

fun main(args: Array<String>) {
    configureRuntimeTemp()
    if (args.contains("--iade-ade-selftest")) {
        val home = try {
            Files.createTempDirectory(File(System.getProperty("user.dir")).toPath(), "nf-live-selftest").toFile()
        } catch (_: Throwable) {
            File(System.getProperty("user.dir"), ".nf-live-selftest").apply { mkdirs() }
        }
        val service = AdeSession(home)
        try {
            service.reset()
            val started = service.graph()
            val task = service.plan(service.select(listOf("n_module-q3"), Granularity.MODULE), "selftest")
            val run = service.execute(task)
            val applied = service.apply(run.patch)
            service.rollback()
            println("IADE-ADE-SELFTEST ok nodes=${started.nodes.size} revision=${applied.revision} output=${run.output}")
        } catch (t: Throwable) {
            println("IADE-ADE-SELFTEST failed: ${t.javaClass.simpleName}: ${t.message}")
        } finally {
            service.close()
            home.deleteRecursively()
        }
        return
    }
    // JNA/SQLite 都需要可写临时目录；受限 %TEMP% 下退到工作区。
    val jnaTmp = runtimeTemp()
    if (jnaTmp.isDirectory) System.setProperty("jna.tmpdir", jnaTmp.absolutePath)
    val api = dev.ninfenz.studio.api.LocalApi.portFromArgs(args)?.let { port ->
        runCatching { dev.ninfenz.studio.api.LocalApi.start(dev.ninfenz.studio.core.Core.bridge, port) }
            .onFailure { println("Local API 启动失败：" + (it.message ?: it.javaClass.simpleName)) }
            .getOrNull()
    }
    api?.let { println("Local API: http://127.0.0.1:" + it.port + "/health（仅回环，debug）") }
    application {
        Window(
            onCloseRequest = ::exitApplication,
            title = "NF Studio",
            state = rememberWindowState(size = DpSize(1280.dp, 840.dp))
        ) {
            MaterialTheme {
                NfStudioApp(if (args.contains("--screen=iade")) StudioScreen.IADE else StudioScreen.PROJECTS)
            }
        }
    }
    api?.stop()
}
