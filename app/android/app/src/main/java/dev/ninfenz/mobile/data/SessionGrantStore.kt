package dev.ninfenz.mobile.data

import java.io.File
import dev.ninfenz.mobile.core.J
import kotlinx.serialization.json.JsonObject

/**
 * 会话授权文件（`nf-capability-grant/1`），落在 `<filesDir>/session-grant.json`。
 *
 * 首次启动写入 App 的最小默认授权（见 `CapabilityPlan.defaultGrant`）；
 * 文件坏了就当**空授权**（一律拒绝）并把原因交给调用方显示——不"修复"成通配授权。
 * 注意与 `CapabilityGrantStore`（按项目保存的**分享授权**）不是一回事：那个是给项目用的声明。
 */
class SessionGrantStore(private val filesDir: File) {
    private fun file(): File = File(filesDir, "session-grant.json")

    fun load(): Pair<JsonObject?, String?> {
        val f = file()
        if (!f.isFile) return null to null
        return try {
            J.parseObject(f.readText(Charsets.UTF_8), "grant") to null
        } catch (t: Throwable) {
            null to (t.message ?: t.javaClass.simpleName)
        }
    }

    /** 读授权；缺失就写默认值再返回（写失败不影响返回内存里的默认授权）。 */
    fun ensure(): JsonObject {
        val (doc, _) = load()
        if (doc != null) return doc
        val fresh = dev.ninfenz.mobile.model.CapabilityPlan.defaultGrant()
        runCatching { AtomicFiles.writeText(file(), fresh.toString()) }
        return fresh
    }

    fun save(grant: JsonObject) {
        AtomicFiles.writeText(file(), grant.toString())
    }
}
