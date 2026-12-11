package dev.ninfenz.mobile.ui

import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.model.CapabilityPlan
import kotlinx.serialization.json.JsonObject

/**
 * D3 接线：把能力判定挂在**唯一**的桥调用口上（`safeCall`），而不是逐个调用点加 if。
 *
 * 三条纪律：
 * - 只读 op（注册表里没有）直接放行——不给读操作加无谓的仪式；
 * - 写 op 先问核心 `cap-check`；拒绝就**不调用**目标 op，把 `NF-AUTH-001` 原样交给 UI；
 * - 注册表拿不到 = 无法判定 → **降级放行并标记**（`degraded`），不再让整个 App 不可用。
 *
 * 为什么改：2026-12-02 真机实测，打包的 .so 比源码旧、没有 `capability-list`，于是闸拿不到注册表 →
 * 连只读的 `graph-compile` 都被 fail-closed 拦掉，App 变成一个只会报 NF-E-005 的壳。
 * 判据不成立时「拦掉一切」比「降级并明示」更糟：前者让用户什么都做不了，后者至少能干活且看得见提示。
 */
object CapabilityGate {

    /** 注册表缓存（进程内一次；注册表版本变了要重启 App，这是有意的：判定面不该随时漂）。 */
    private var registry: JsonObject? = null
    private var grantStore: dev.ninfenz.mobile.data.SessionGrantStore? = null

    fun install(store: dev.ninfenz.mobile.data.SessionGrantStore) {
        grantStore = store
        registry = null
    }

    /** 测试用：直接注入注册表与授权。 */
    fun installForTest(registryDoc: JsonObject?, grant: JsonObject?) {
        registry = registryDoc
        grantOverride = grant
    }

    private var grantOverride: JsonObject? = null

    /** 注册表不可用时的降级标记：UI 据此显示一次提示，而不是静默。 */
    var degraded: Boolean = false
        private set

    fun resetForTest() {
        registry = null
        grantOverride = null
        grantStore = null
        degraded = false
    }

    /**
     * 返回 `null` = 放行；返回响应 = 拒绝（调用方直接把它当结果）。
     */
    suspend fun check(
        op: String,
        call: suspend (String, JsonObject) -> CoreResponse
    ): CoreResponse? {
        val reg = ensureRegistry(call) ?: run {
            // 降级：放行并标记。宁可少一道闸，也不让整个 App 打不开。
            degraded = true
            return null
        }
        val capability = CapabilityPlan.capabilityFor(reg, op) ?: return null
        val grant = grantOverride ?: grantStore?.ensure() ?: return CoreResponse.failure(
            "NF-AUTH-001",
            ctx()?.getString(R.string.auth_grant_not_loaded, op)
                ?: "session grant not loaded ($op)",
            ctx()?.getString(R.string.auth_grant_not_loaded_fix) ?: "reopen the app",
            1
        )
        val resp = call("cap-check", CapabilityPlan.checkRequest(grant, capability))
        if (resp.ok) return null
        val err = resp.error
        return CoreResponse.failure(
            err?.code ?: "NF-AUTH-001",
            err?.message ?: (ctx()?.getString(R.string.auth_denied, capability) ?: "capability not granted: $capability"),
            err?.fix ?: (ctx()?.getString(R.string.auth_denied_fix) ?: "add the capability to the session grant"),
            err?.exit ?: 1
        )
    }

    private fun ctx(): android.content.Context? = coreCallContext()

    private suspend fun ensureRegistry(call: suspend (String, JsonObject) -> CoreResponse): JsonObject? {
        registry?.let { return it }
        val resp = call("capability-list", JsonObject(emptyMap()))
        if (!resp.ok) return null
        val obj = resp.resultObject() ?: return null
        registry = obj
        return obj
    }
}
