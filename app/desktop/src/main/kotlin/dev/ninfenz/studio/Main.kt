package dev.ninfenz.studio

import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.application
import androidx.compose.ui.window.rememberWindowState
import dev.ninfenz.studio.ui.NfStudioApp

/**
 * NF Studio 入口（Compose Multiplatform Desktop，JVM toolchain 21）。
 *
 * Pro Local API 只在显式 `--local-api[=端口]` 时启动（v3 §12.3-6）；默认无服务。
 */
fun main(args: Array<String>) {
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
                NfStudioApp()
            }
        }
    }
    api?.stop()
}
