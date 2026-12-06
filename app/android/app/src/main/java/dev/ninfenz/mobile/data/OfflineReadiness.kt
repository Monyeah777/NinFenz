package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** 一条离线自检结果：id + 是否通过 + 可读说明（不通过也要能看懂缺什么）。 */
data class OfflineCheck(val id: String, val ok: Boolean, val detail: String)

/**
 * F9 离线就绪自检（v3 §3.3/§3.4）：不联网，只查本机是否具备「飞行模式可用」的条件。
 *
 * 检查：原生核心、已装 Pack、示例 Pack 校验、草稿可读、导出目录可写、AI 网络入口状态。
 * 只读 + 一个探测文件（写完即删）；不替代真机飞行模式验收（AUTHOR）。
 */
object OfflineReadiness {
    suspend fun check(
        filesDir: File,
        packs: List<PackEntry>,
        bridge: CoreBridge?
    ): List<OfflineCheck> {
        val rows = mutableListOf<OfflineCheck>()

        val abi = bridge?.abiVersion()
        rows += OfflineCheck("core", abi != null, abi?.let { "abi=$it" } ?: "原生核心不可用（NF-E-005）")

        rows += OfflineCheck(
            "pack_installed",
            packs.isNotEmpty(),
            if (packs.isEmpty()) "没有已安装 Pack" else "已安装 " + packs.size + " 个 Pack"
        )

        val creator = packs.firstOrNull { it.id == "creator-pack" }
        rows += OfflineCheck(
            "sample_pack",
            creator != null,
            creator?.let { it.id + "@" + it.version } ?: "缺少内置示例 Pack（creator-pack）"
        )

        if (creator != null && bridge != null) {
            val verify = runCatching {
                bridge.call("pack-verify", buildJsonObject { put("root", creator.dir.absolutePath) })
            }.getOrNull()
            val verdict = verify?.resultObject()?.get("verdict")?.jsonPrimitive?.contentOrNull
            rows += OfflineCheck(
                "pack_verify",
                verify?.ok == true && verdict in setOf("pass", "warn"),
                verdict ?: verify?.error?.code ?: "校验未返回"
            )
        } else {
            rows += OfflineCheck("pack_verify", false, "跳过：缺示例 Pack 或核心")
        }

        var drafts = 0
        var broken = 0
        (File(filesDir, "drafts").listFiles() ?: emptyArray()).filter { it.isDirectory }.forEach { dir ->
            val file = File(dir, "draft.json")
            if (!file.isFile) return@forEach
            val obj = runCatching { Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject }.getOrNull()
            if (obj?.get("schema")?.jsonPrimitive?.contentOrNull == "nf-draft/1") drafts++ else broken++
        }
        rows += OfflineCheck(
            "drafts",
            broken == 0,
            "可读草稿 " + drafts + " 份" + if (broken > 0) "，损坏 " + broken + " 份" else ""
        )

        val exports = File(filesDir, "exports")
        val writable = runCatching {
            exports.mkdirs()
            val probe = File(exports, ".offline-probe")
            probe.writeText("ok", Charsets.UTF_8)
            probe.delete()
            true
        }.getOrDefault(false)
        rows += OfflineCheck("exports_writable", writable, if (writable) exports.absolutePath else "导出目录不可写")

        val aiOnline = runCatching { dev.ninfenz.mobile.BuildConfig.NF_AI_ENABLED }.getOrDefault(false)
        rows += OfflineCheck(
            "ai_network",
            true,
            if (aiOnline) "online 变体：AI 需显式配置模型" else "release 无 AI 网络入口"
        )
        return rows
    }
}
