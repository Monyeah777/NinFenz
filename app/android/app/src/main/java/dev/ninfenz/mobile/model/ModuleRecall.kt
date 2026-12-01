package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.core.ModelException
import kotlinx.serialization.json.JsonObject

/**
 * `nf-module-recall/1`（core op `module-recall` 的结果）。
 *
 * 只解析 UI 真要用的部分：候选（含一行理由）、被拒原因、缺哪些信号。
 * 缺信号必须显示出来——没历史就说没历史，不能装作「都没用过」。
 */
data class ModuleCandidate(
    val id: String,
    val version: String,
    val title: String,
    val kind: String,
    val score: Int,
    val reason: String,
    val hitTerms: List<String>,
    val signals: List<String>
)

data class RejectedModule(
    val id: String,
    val reason: String
)

data class ModuleRecall(
    val pipeline: String,
    val rankerVersion: String,
    val limit: Int,
    val considered: Int,
    val eligible: Int,
    val candidates: List<ModuleCandidate>,
    val rejected: List<RejectedModule>,
    val signalsAvailable: List<String>,
    val signalsMissing: List<String>
)

object ModuleRecallModel {
    const val SCHEMA = "nf-module-recall/1"

    fun parse(text: String): ModuleRecall = parse(J.parseObject(text, SCHEMA))

    fun parse(o: JsonObject): ModuleRecall {
        J.schema(o, SCHEMA)
        val ranker = J.child(o, "ranker", "")
        val candidates = J.array(o, "candidates", "").mapIndexed { i, el ->
            val c = el as? JsonObject
                ?: throw ModelException("NF-E-002", "/candidates/" + i, "候选应为对象", "按 schema 修正")
            val p = "/candidates/" + i
            ModuleCandidate(
                id = J.string(c, "id", p),
                version = J.optString(c, "version") ?: "",
                title = J.optString(c, "title") ?: "",
                kind = J.optString(c, "kind") ?: "",
                score = J.int(c, "score", p),
                reason = J.optString(c, "reason") ?: "",
                hitTerms = J.optStringList(c, "hit_terms"),
                signals = J.optStringList(c, "signals")
            )
        }
        val rejected = J.optArray(o, "rejected").mapIndexed { i, el ->
            val r = el as? JsonObject
                ?: throw ModelException("NF-E-002", "/rejected/" + i, "拒绝项应为对象", "按 schema 修正")
            RejectedModule(
                id = J.optString(r, "id") ?: "",
                reason = J.optString(r, "reason") ?: ""
            )
        }
        return ModuleRecall(
            pipeline = J.string(o, "pipeline", ""),
            rankerVersion = J.optString(ranker, "version") ?: "",
            limit = J.optInt(o, "limit") ?: 0,
            considered = J.optInt(o, "considered") ?: 0,
            eligible = J.optInt(o, "eligible") ?: 0,
            candidates = candidates,
            rejected = rejected,
            signalsAvailable = J.optStringList(o, "signals_available"),
            signalsMissing = J.optStringList(o, "signals_missing")
        )
    }
}
