package dev.ninfenz.mobile.data

import android.content.Context
import androidx.core.content.edit
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

enum class ThemeMode { SYSTEM, LIGHT, DARK }

enum class LanguageMode(val tag: String?) { SYSTEM(null), ZH("zh"), EN("en"), PSEUDO("en-XA") }

/** C2 渐进披露：Quick 默认；Studio 增写作工具；Expert 保留协议/图/规格。 */
enum class AppMode { QUICK, STUDIO, EXPERT }

/** 本地设置（v0.02 先用 SharedPreferences；DataStore 迁移列入后续波次）。 */
class AppPrefs(context: Context) {
    private val sp = context.getSharedPreferences("nf_prefs", Context.MODE_PRIVATE)

    var onboardingDone: Boolean
        get() = sp.getBoolean("onboarding_done", false)
        set(value) = sp.edit { putBoolean("onboarding_done", value) }

    var sampleSeeded: Boolean
        get() = sp.getBoolean("sample_seeded", false)
        set(value) = sp.edit { putBoolean("sample_seeded", value) }

    /** Free 档提示词包试用次数（Pro 不受限；与 FeaturePolicy 的 prompt.compile 规则配套）。 */
    var promptCompileUses: Int
        get() = sp.getInt("prompt_compile_uses", 0)
        set(value) = sp.edit { putInt("prompt_compile_uses", value) }

    var themeMode: ThemeMode
        get() = runCatching { ThemeMode.valueOf(sp.getString("theme_mode", "SYSTEM") ?: "SYSTEM") }
            .getOrDefault(ThemeMode.SYSTEM)
        set(value) = sp.edit { putString("theme_mode", value.name) }

    var languageMode: LanguageMode
        get() = runCatching { LanguageMode.valueOf(sp.getString("language_mode", "SYSTEM") ?: "SYSTEM") }
            .getOrDefault(LanguageMode.SYSTEM)
        set(value) = sp.edit { putString("language_mode", value.name) }

    var dynamicColor: Boolean
        get() = sp.getBoolean("dynamic_color", false)
        set(value) = sp.edit { putBoolean("dynamic_color", value) }

    /** C2 当前模式；未知值回退 Quick（默认不吓人）。 */
    var appMode: AppMode
        get() = runCatching { AppMode.valueOf(sp.getString("app_mode", "QUICK") ?: "QUICK") }
            .getOrDefault(AppMode.QUICK)
        set(value) = sp.edit { putString("app_mode", value.name) }

    /** Quick 最近一次生成的草稿：返回 Quick 时恢复同一份（编辑后不丢上下文）。 */
    var quickLastDraftId: String?
        get() = sp.getString("quick_last_draft", null)?.takeIf { it.isNotBlank() }
        set(value) = sp.edit { if (value.isNullOrBlank()) remove("quick_last_draft") else putString("quick_last_draft", value) }

    /** v3 §2.5 Manual：关闭 AI/Agent 建议；写作/装配/导出全部可用。 */
    var manualMode: Boolean
        get() = sp.getBoolean("manual_mode", false)
        set(value) = sp.edit { putBoolean("manual_mode", value) }

    /** 备份用快照（仅本地偏好，不含内容）。 */
    fun snapshot(): String = buildJsonObject {
        put("onboarding_done", onboardingDone)
        put("sample_seeded", sampleSeeded)
        put("theme_mode", themeMode.name)
        put("language_mode", languageMode.name)
        put("dynamic_color", dynamicColor)
        put("manual_mode", manualMode)
    }.toString()

    fun restore(json: String): Boolean = try {
        val o = Json.parseToJsonElement(json).jsonObject
        o["onboarding_done"]?.jsonPrimitive?.content?.toBooleanStrictOrNull()?.let { onboardingDone = it }
        o["sample_seeded"]?.jsonPrimitive?.content?.toBooleanStrictOrNull()?.let { sampleSeeded = it }
        o["theme_mode"]?.jsonPrimitive?.content?.let { ThemeMode.entries.firstOrNull { m -> m.name == it } }?.let { themeMode = it }
        o["language_mode"]?.jsonPrimitive?.content?.let { LanguageMode.entries.firstOrNull { m -> m.name == it } }?.let { languageMode = it }
        o["dynamic_color"]?.jsonPrimitive?.content?.toBooleanStrictOrNull()?.let { dynamicColor = it }
        o["manual_mode"]?.jsonPrimitive?.content?.toBooleanStrictOrNull()?.let { manualMode = it }
        true
    } catch (t: Throwable) {
        false
    }
}
