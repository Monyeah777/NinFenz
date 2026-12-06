package dev.ninfenz.mobile.data

import android.content.Context
import android.content.SharedPreferences

/**
 * C10 引导式写作的本地开关与使用统计。
 *
 * - `enabled=false` 时编辑器面板菜单不再提供「引导」入口；
 * - 统计只记打开次数/插入段数（本地、不上报），用于说明引导是否被用到。
 */
class GuidePrefs(private val prefs: SharedPreferences) {
    constructor(context: Context) : this(context.getSharedPreferences(NAME, Context.MODE_PRIVATE))

    companion object {
        const val NAME = "nf_guide"
        private const val KEY_ENABLED = "enabled"
        private const val KEY_OPENS = "opens"
        private const val KEY_INSERTS = "inserts"
        private const val KEY_SCENE = "scene"
    }

    fun enabled(): Boolean = prefs.getBoolean(KEY_ENABLED, true)

    fun setEnabled(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_ENABLED, enabled).apply()
    }

    fun scene(): GuideScene = GuideScene.fromKey(prefs.getString(KEY_SCENE, null))

    fun setScene(scene: GuideScene) {
        prefs.edit().putString(KEY_SCENE, scene.key).apply()
    }

    fun opens(): Int = prefs.getInt(KEY_OPENS, 0)

    fun inserts(): Int = prefs.getInt(KEY_INSERTS, 0)

    fun recordOpen() {
        prefs.edit().putInt(KEY_OPENS, opens() + 1).apply()
    }

    fun recordInsert() {
        prefs.edit().putInt(KEY_INSERTS, inserts() + 1).apply()
    }
}
