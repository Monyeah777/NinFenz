package dev.ninfenz.studio.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.ninfenz.studio.core.Core
import dev.ninfenz.studio.production.LicenseStore
import dev.ninfenz.studio.ui.KeyValue
import dev.ninfenz.studio.ui.Notice
import dev.ninfenz.studio.ui.Section
import kotlinx.coroutines.launch
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.awt.Desktop
import java.io.File

@Composable
fun SettingsScreen() {
    var diagnostic by remember { mutableStateOf(Core.bridge.loadDiagnostic()) }
    val scope = rememberCoroutineScope()
    val home = File(System.getProperty("user.home"), "NFStudio")
    val licenseStore = remember { LicenseStore(home) }
    var licenseCode by remember { mutableStateOf(licenseStore.load() ?: "") }
    var licenseMessage by remember { mutableStateOf<String?>(null) }
    var licenseBusy by remember { mutableStateOf(false) }
    val projects = File(home, "projects")
    val packs = File(home, "packs")

    fun open(file: File) {
        runCatching { Desktop.getDesktop().open(file) }
    }

    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Section("核心与版本") {
            KeyValue("Studio", dev.ninfenz.studio.BuildInfo.display)
            KeyValue("Core backend", Core.bridge.backendName)
            KeyValue("Core ABI", Core.bridge.abiVersion() ?: "不可用")
            diagnostic?.let { Notice(it) }
            Button(onClick = { diagnostic = Core.bridge.loadDiagnostic() }) { Text("刷新诊断") }
        }

        Section("本地数据") {
            KeyValue("Studio home", home.absolutePath)
            KeyValue("Projects", projects.absolutePath)
            KeyValue("Packs", packs.absolutePath)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { home.mkdirs(); open(home) }) { Text("打开数据目录") }
                OutlinedButton(onClick = { packs.mkdirs(); open(packs) }) { Text("打开 Pack 目录") }
            }
            Notice("项目/草稿/同步状态均在本机；无账号、无遥测。")
        }

        Section("同步与授权") {
            KeyValue("同步", "v1 显式包：导出/校验/导入/冲突策略；无后台服务")
            Text("离线授权码（license-verify，不联网）", style = MaterialTheme.typography.bodyMedium)
            OutlinedTextField(
                value = licenseCode,
                onValueChange = { licenseCode = it },
                label = { Text("授权码") },
                modifier = Modifier.fillMaxWidth(),
                minLines = 2,
            )
            Button(enabled = !licenseBusy && licenseCode.isNotBlank(), onClick = {
                scope.launch {
                    licenseBusy = true
                    licenseMessage = null
                    val response = Core.bridge.call("license-verify", buildJsonObject { put("code", licenseCode.trim()) })
                    val result = response.resultObject()
                    val valid = result?.get("valid")?.toString() == "true"
                    licenseMessage = when {
                        !response.ok -> response.error?.message ?: "验证失败"
                        valid -> {
                            licenseStore.save(licenseCode.trim())
                            "授权有效：" + (result?.get("edition")?.toString() ?: "?") + " · major " + (result?.get("major")?.toString() ?: "?")
                        }
                        else -> "授权无效：" + (result?.get("reason")?.toString() ?: "unknown")
                    }
                    licenseBusy = false
                }
            }) { Text(if (licenseBusy) "验证中…" else "验证授权") }
            licenseMessage?.let { Notice(it) }
            Text("已验证的授权码保存在本机 license.code；不上传。", style = MaterialTheme.typography.bodySmall)
            Text("桌面 MSI 未签名；macOS Dmg 未公证。发布签名是外部条件。", style = MaterialTheme.typography.bodySmall)
        }
    }
}
