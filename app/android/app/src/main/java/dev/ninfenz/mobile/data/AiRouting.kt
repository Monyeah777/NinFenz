package dev.ninfenz.mobile.data

import android.content.SharedPreferences
import dev.ninfenz.mobile.R
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * B8 一个用户自带的模型条目：端点 + 模型名 + 可选密钥。
 *
 * 只服务 online 变体；密钥只落本机 `nf_ai` prefs，不进项目数据、不上报。
 */
data class AiModel(
    val id: String,
    val label: String,
    val endpoint: String,
    val model: String,
    val apiKey: String = "",
    val temperature: Int = 7,
    /** B8 Pareto 画像：可空；三者都空时不参与 Pareto（保持池顺序回退）。 */
    val quality: Double? = null,
    val costPer1k: Double? = null,
    val latencyMs: Int? = null,
) {
    val hasProfile: Boolean get() = quality != null
    val isConfigured: Boolean get() = endpoint.isNotBlank() && model.isNotBlank()

    /** 显示名：用户没起名就用模型名，不拼中文、不猜。 */
    val displayName: String get() = label.ifBlank { model }

    fun toConfig(): AiConfig =
        AiConfig(endpoint = endpoint, model = model, apiKey = apiKey, temperature = temperature)
}

/** B8 任务类型：路由表按任务选**主**模型；失败后按模型池顺序回退。 */
enum class AiTask(val key: String, val labelRes: Int) {
    CHAT("chat", R.string.ai_task_chat),
    PROBE("probe", R.string.ai_task_probe),
    SUGGEST("suggest", R.string.ai_task_suggest),
    TRANSLATE("translate", R.string.ai_task_translate);

    companion object {
        fun fromKey(key: String): AiTask? = values().firstOrNull { it.key == key }
    }
}

/** B8 预算：每日 token 上限 + 单次上限（字符/4 估算，与 `ContextBudget` 同口径）。 */
data class AiBudget(val dailyTokens: Int = DEFAULT_DAILY, val perCallTokens: Int = DEFAULT_PER_CALL) {
    companion object {
        const val DEFAULT_DAILY = 20_000
        const val DEFAULT_PER_CALL = 4_000
        val DEFAULT = AiBudget()
    }
}

/**
 * B8 设置：模型池 / 任务路由 / 预算，全部落 `nf_ai` prefs（与旧单模型配置同库）。
 *
 * 旧配置迁移是**只读**的：`models()` 在池为空时把旧的单模型 `AiConfig` 合成一条 `m1`，
 * 不写回池；用户下一次保存才落盘。这样升级用户不会丢配置，也不会被静默改写 prefs。
 */
class AiStore(private val prefs: SharedPreferences) {
    companion object {
        const val PREFS_NAME = "nf_ai"
        const val MAX_MODELS = 5
        private const val MAX_BUDGET_TOKENS = 10_000_000
        private const val KEY_MODELS = "models_json"
        private const val KEY_ROUTES = "routes_json"
        private const val KEY_DAILY = "budget_daily"
        private const val KEY_PER_CALL = "budget_per_call"

        /** token 估算：字符/4 向上取整；空文本 0。与 `ContextBudget.estimateTokens` 同口径。 */
        fun estimateTokens(text: String): Int =
            (text.length + 3) / 4

        fun nextId(existing: List<AiModel>): String {
            var n = existing.size + 1
            while (existing.any { it.id == "m$n" }) n++
            return "m$n"
        }
    }

    fun models(): List<AiModel> {
        val raw = prefs.getString(KEY_MODELS, null)
        // 池一旦落过盘（哪怕是空数组）就以池为准：删空模型后不能让旧配置复活。
        if (raw != null) return decodeModels(raw)
        // 旧单模型配置 → 合成一条只读记录（id 固定 m1，避免每次读取抖动）。
        val legacy = AiConfigStore(prefs).load()
        return if (legacy.isConfigured) {
            listOf(
                AiModel(
                    id = "m1",
                    label = "",
                    endpoint = legacy.endpoint,
                    model = legacy.model,
                    apiKey = legacy.apiKey,
                    temperature = legacy.temperature
                )
            )
        } else {
            emptyList()
        }
    }

    fun saveModels(models: List<AiModel>) {
        val capped = models.filter { it.id.isNotBlank() }.distinctBy { it.id }.take(MAX_MODELS)
        prefs.edit().putString(KEY_MODELS, encodeModels(capped)).apply()
    }

    /** 路由读侧：没显式配置时按池顺序取第一个已配置模型；显式配置指向已删模型时同样回退。 */
    fun routes(models: List<AiModel> = models()): Map<AiTask, String?> {
        val configured = models.filter { it.isConfigured }
        val explicit = decodeRoutes(prefs.getString(KEY_ROUTES, null))
        return AiTask.values().associateWith { task ->
            val picked = explicit[task.key]
            if (picked != null && configured.any { it.id == picked }) picked else configured.firstOrNull()?.id
        }
    }

    fun saveRoutes(routes: Map<AiTask, String?>) {
        val obj = buildJsonObject {
            routes.forEach { (task, id) -> if (id != null) put(task.key, id) }
        }
        prefs.edit().putString(KEY_ROUTES, obj.toString()).apply()
    }

    fun budget(): AiBudget {
        val daily = prefs.getInt(KEY_DAILY, AiBudget.DEFAULT_DAILY)
        val perCall = prefs.getInt(KEY_PER_CALL, AiBudget.DEFAULT_PER_CALL)
        return AiBudget(
            dailyTokens = daily.coerceIn(0, MAX_BUDGET_TOKENS),
            perCallTokens = perCall.coerceIn(0, MAX_BUDGET_TOKENS)
        )
    }

    fun saveBudget(budget: AiBudget) {
        prefs.edit()
            .putInt(KEY_DAILY, budget.dailyTokens.coerceIn(0, MAX_BUDGET_TOKENS))
            .putInt(KEY_PER_CALL, budget.perCallTokens.coerceIn(0, MAX_BUDGET_TOKENS))
            .apply()
    }

    /** 清除模型池/路由/预算与旧单模型字段；**不动预算台账**（账不能靠改配置清零）。 */
    fun resetConfig() {
        prefs.edit()
            .remove(KEY_MODELS)
            .remove(KEY_ROUTES)
            .remove(KEY_DAILY)
            .remove(KEY_PER_CALL)
            .remove("endpoint")
            .remove("model")
            .remove("api_key")
            .remove("temperature")
            .apply()
    }

    private fun decodeModels(raw: String): List<AiModel> = runCatching {
        val array = Json.parseToJsonElement(raw).jsonArray
        val seen = mutableSetOf<String>()
        array.mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            val id = obj.field("id") ?: return@mapNotNull null
            val endpoint = obj.field("endpoint").orEmpty()
            val model = obj.field("model").orEmpty()
            if (id.isBlank() || !seen.add(id)) return@mapNotNull null
            AiModel(
                id = id,
                label = obj.field("label").orEmpty(),
                endpoint = endpoint,
                model = model,
                apiKey = obj.field("api_key").orEmpty(),
                temperature = obj.field("temperature")?.toIntOrNull()?.coerceIn(0, 20) ?: 7,
                quality = obj.field("quality")?.toDoubleOrNull(),
                costPer1k = obj.field("cost_per_1k")?.toDoubleOrNull(),
                latencyMs = obj.field("latency_ms")?.toIntOrNull(),
            )
        }.take(MAX_MODELS)
    }.getOrElse { emptyList() }

    private fun JsonObject.field(key: String): String? =
        (this[key] as? JsonPrimitive)?.contentOrNull

    private fun encodeModels(models: List<AiModel>): String = buildJsonArray {
        models.forEach { m ->
            add(buildJsonObject {
                put("id", m.id)
                put("label", m.label)
                put("endpoint", m.endpoint)
                put("model", m.model)
                put("api_key", m.apiKey)
                put("temperature", m.temperature.coerceIn(0, 20))
                m.quality?.let { put("quality", it) }
                m.costPer1k?.let { put("cost_per_1k", it) }
                m.latencyMs?.let { put("latency_ms", it) }
            })
        }
    }.toString()

    private fun decodeRoutes(raw: String?): Map<String, String> {
        if (raw.isNullOrBlank()) return emptyMap()
        return runCatching {
            Json.parseToJsonElement(raw).jsonObject.entries.mapNotNull { (key, value) ->
                val id = (value as? JsonPrimitive)?.contentOrNull?.takeIf { it.isNotBlank() }
                if (id == null) null else key to id
            }.toMap()
        }.getOrElse { emptyMap() }
    }

}

/**
 * B8 预算台账：按**本机日期**记当日已用 token 与调用次数；跨日自动归零。
 *
 * 不读系统时钟的地方只有测试注入的 `now`；生产用 `System.currentTimeMillis()`。
 * 记账在路由器**调用成功后**发生；暂停判定在发请求前。
 */
class AiBudgetLedger(
    private val prefs: SharedPreferences,
    private val now: () -> Long = { System.currentTimeMillis() }
) {
    companion object {
        private const val KEY_DAY = "budget_day"
        private const val KEY_USED = "budget_used"
        private const val KEY_CALLS = "budget_calls"
    }

    private val dayFormat = SimpleDateFormat("yyyy-MM-dd", Locale.US)

    private fun today(): String = dayFormat.format(Date(now()))

    private fun rolloverIfNeeded() {
        val today = today()
        if (prefs.getString(KEY_DAY, null) != today) {
            prefs.edit()
                .putString(KEY_DAY, today)
                .putInt(KEY_USED, 0)
                .putInt(KEY_CALLS, 0)
                .apply()
        }
    }

    fun used(): Int {
        rolloverIfNeeded()
        return prefs.getInt(KEY_USED, 0).coerceAtLeast(0)
    }

    fun calls(): Int {
        rolloverIfNeeded()
        return prefs.getInt(KEY_CALLS, 0).coerceAtLeast(0)
    }

    fun remaining(budget: AiBudget): Int = (budget.dailyTokens - used()).coerceAtLeast(0)

    /** 记一次成功调用；token 为估算值，负数按 0 处理。 */
    fun add(tokens: Int) {
        rolloverIfNeeded()
        val nextUsed = (prefs.getInt(KEY_USED, 0).toLong() + tokens.coerceAtLeast(0)).coerceAtMost(Int.MAX_VALUE.toLong()).toInt()
        prefs.edit()
            .putInt(KEY_USED, nextUsed)
            .putInt(KEY_CALLS, prefs.getInt(KEY_CALLS, 0) + 1)
            .apply()
    }

    /** 清空当日台账（只给测试/诊断用；UI 不暴露，避免绕过预算）。 */
    fun clearToday() {
        prefs.edit().remove(KEY_DAY).remove(KEY_USED).remove(KEY_CALLS).apply()
    }
}
