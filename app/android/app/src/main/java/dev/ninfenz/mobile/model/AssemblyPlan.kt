package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.core.ModelException
import kotlinx.serialization.json.JsonObject

data class PlanGate(
    val prompt: String,
    val blockOn: String
)

data class PlanStep(
    val id: String,
    val node: String,
    val stage: String,
    val module: String,
    val weight: Int,
    val inputs: List<String>,
    val outputs: List<String>,
    /** v2：module / operation / gate；v1 计划没有这个字段（null）。 */
    val executor: String? = null,
    /** v2：这一步输入的摘要（换模块/换参数都会变），执行器的 stale 判定就靠它。 */
    val inputsDigest: String? = null,
    val produces: List<String> = emptyList(),
    val gate: PlanGate? = null
)

data class PlanGranularity(
    val module: Boolean,
    val paragraph: Boolean,
    val slot: Boolean
)

data class PlanProvenance(
    val graphDigest: String,
    val parentDigest: String,
    val revision: Int,
    val author: String
)

data class AssemblyPlan(
    val pipelineId: String,
    val pipelineVersion: String,
    val pipelineDigest: String,
    val steps: List<PlanStep>,
    val slots: List<String>,
    val outputForm: String,
    val outputPath: String,
    val digest: String?,
    val schema: String = PlanModel.SCHEMA_V1,
    /** v2：装配深度开关（paragraph/slot 置 true 时执行器会 fail-closed：NF-ASM-013）。 */
    val granularity: PlanGranularity? = null,
    /** v2：产生本计划的召回/排序版本；App 用它提示「换 ranker 版本会改变候选顺序」。 */
    val rankerVersion: String? = null,
    val provenance: PlanProvenance? = null
) {
    val isV2: Boolean get() = schema == PlanModel.SCHEMA_V2
}

object PlanModel {
    const val SCHEMA_V1 = "nf-assembly-plan/1"
    const val SCHEMA_V2 = "nf-assembly-plan/2"

    private val EXECUTORS = setOf("module", "operation", "gate")
    private val HEX64 = Regex("^[0-9a-f]{64}$")
    private val RANKER = Regex("^ranker-v[0-9]+$")
    private val STEP_ID = Regex("^S[0-9]{2,4}$")

    fun parse(text: String): AssemblyPlan = parse(J.parseObject(text, "plan"))

    fun parse(o: JsonObject): AssemblyPlan {
        val schema = J.optString(o, "schema")
            ?: throw ModelException("NF-E-001", "/schema", "缺 schema", "按 app/schema 补齐版本字段")
        return when (schema) {
            SCHEMA_V1 -> parseV1(o)
            SCHEMA_V2 -> parseV2(o)
            else -> throw ModelException(
                "NF-E-001", "/schema", "期望 " + SCHEMA_V1 + " 或 " + SCHEMA_V2 + "，实际 " + schema,
                "升级 APP 或改用受支持的 plan 版本（未知版本 fail-closed）"
            )
        }
    }

    private fun parseV1(o: JsonObject): AssemblyPlan {
        val pipeline = J.child(o, "pipeline", "")
        val steps = J.array(o, "steps", "").mapIndexed { i, el ->
            val s = el as? JsonObject
                ?: throw ModelException("NF-E-002", "/steps/" + i, "step 应为对象", "按 schema 修正")
            val p = "/steps/" + i
            PlanStep(
                id = J.string(s, "id", p),
                node = J.string(s, "node", p),
                stage = J.string(s, "stage", p),
                module = J.string(s, "module", p),
                weight = J.int(s, "weight", p),
                inputs = J.optStringList(s, "inputs"),
                outputs = J.optStringList(s, "outputs")
            )
        }
        val output = J.child(o, "output", "")
        return AssemblyPlan(
            pipelineId = J.string(pipeline, "id", "/pipeline"),
            pipelineVersion = J.string(pipeline, "version", "/pipeline"),
            pipelineDigest = J.string(pipeline, "digest", "/pipeline"),
            steps = steps,
            slots = J.optStringList(o, "slots"),
            outputForm = J.string(output, "form", "/output"),
            outputPath = J.optString(output, "path") ?: "result.md",
            digest = J.optString(o, "digest"),
            schema = SCHEMA_V1
        )
    }

    private fun parseV2(o: JsonObject): AssemblyPlan {
        val pipeline = J.child(o, "pipeline", "")
        val steps = J.array(o, "steps", "").mapIndexed { i, el ->
            val s = el as? JsonObject
                ?: throw ModelException("NF-E-002", "/steps/" + i, "step 应为对象", "按 schema 修正")
            val p = "/steps/" + i
            val executor = J.string(s, "executor", p)
            if (executor !in EXECUTORS) {
                throw ModelException(
                    "NF-E-002", p + "/executor",
                    "executor 只能是 module/operation/gate，实际 " + executor,
                    "重新编译 plan（graph-compile 只产出已登记的 executor）"
                )
            }
            val digest = J.optString(s, "inputs_digest")
            if (digest != null && !HEX64.matches(digest)) {
                throw ModelException(
                    "NF-E-002", p + "/inputs_digest",
                    "inputs_digest 必须是 64 位小写十六进制",
                    "重新编译 plan"
                )
            }
            val gate = J.optChild(s, "gate")?.let { g ->
                PlanGate(
                    prompt = J.string(g, "prompt", p + "/gate"),
                    blockOn = J.string(g, "block_on", p + "/gate")
                )
            }
            if (executor == "gate" && gate == null) {
                throw ModelException(
                    "NF-E-002", p + "/gate",
                    "gate 步必须带 gate{prompt, block_on}",
                    "重新编译 plan"
                )
            }
            PlanStep(
                id = J.string(s, "id", p),
                node = J.string(s, "node", p),
                stage = J.string(s, "stage", p),
                module = J.optString(s, "module") ?: "",
                weight = J.int(s, "weight", p),
                inputs = J.optStringList(s, "inputs"),
                outputs = J.optStringList(s, "outputs"),
                executor = executor,
                inputsDigest = digest,
                produces = J.optStringList(s, "produces"),
                gate = gate
            )
        }
        val output = J.child(o, "output", "")
        val granularity = J.optChild(o, "granularity")?.let { g ->
            PlanGranularity(
                module = J.optBool(g, "module") ?: true,
                paragraph = J.optBool(g, "paragraph") ?: false,
                slot = J.optBool(g, "slot") ?: false
            )
        }
        val settings = J.optChild(o, "settings")
        val rankerVersion = settings?.let { J.optString(it, "ranker_version") }
        if (rankerVersion != null && !RANKER.matches(rankerVersion)) {
            throw ModelException(
                "NF-E-002", "/settings/ranker_version",
                "ranker_version 必须 ranker-v<数字>，实际 " + rankerVersion,
                "重新编译 plan"
            )
        }
        val provenance = J.child(o, "provenance", "").let { p ->
            PlanProvenance(
                graphDigest = J.string(p, "graph_digest", "/provenance"),
                parentDigest = J.optString(p, "parent_digest") ?: "",
                revision = J.int(p, "revision", "/provenance"),
                author = J.string(p, "author", "/provenance")
            )
        }
        return AssemblyPlan(
            pipelineId = J.string(pipeline, "id", "/pipeline"),
            pipelineVersion = J.string(pipeline, "version", "/pipeline"),
            pipelineDigest = J.string(pipeline, "digest", "/pipeline"),
            steps = steps,
            slots = J.optStringList(o, "slots"),
            outputForm = J.string(output, "form", "/output"),
            outputPath = J.optString(output, "path") ?: "result.md",
            digest = J.optString(o, "digest"),
            schema = SCHEMA_V2,
            granularity = granularity,
            rankerVersion = rankerVersion,
            provenance = provenance
        )
    }

    /** 本地检查：step id S## 连续、引用非空、权重 0..100；v2 另查 executor/摘要/gate。 */
    fun formIssues(plan: AssemblyPlan): List<FormIssue> {
        val issues = mutableListOf<FormIssue>()
        val ids = plan.steps.map { it.id }
        for (i in ids.indices) {
            val expect = "S" + (i + 1).toString().padStart(2, '0')
            if (ids[i] != expect) {
                issues.add(FormIssue("NF-ASM-003", "/steps/" + i, "step id 应从 S01 连续编号，实际 " + ids[i] + "（期望 " + expect + "）", "重新编译 plan"))
                break
            }
        }
        for (step in plan.steps) {
            if (step.weight !in 0..100) {
                issues.add(FormIssue("NF-ASM-003", "/steps/" + step.id, "step 权重越界：" + step.weight, "权重限 0..100"))
            }
            if (step.stage.isBlank()) {
                issues.add(FormIssue("NF-ASM-003", "/steps/" + step.id, "step 缺 stage 引用", "重新编译 plan"))
            }
            if (!plan.isV2 && step.module.isBlank()) {
                issues.add(FormIssue("NF-ASM-003", "/steps/" + step.id, "step 缺 module 引用", "重新编译 plan"))
            }
            if (plan.isV2) {
                if (step.executor!!.isEmpty()) {
                    issues.add(FormIssue("NF-E-002", "/steps/" + step.id + "/executor", "缺 executor", "重新编译 plan"))
                }
                if (step.executor == "gate" && step.gate == null) {
                    issues.add(FormIssue("NF-ASM-006", "/steps/" + step.id + "/gate", "gate 步缺 gate{prompt, block_on}", "重新编译 plan"))
                }
                if (plan.granularity?.let { it.paragraph || it.slot } == true) {
                    issues.add(FormIssue("NF-ASM-013", "/granularity", "本版只支持 module 级装配（paragraph/slot 未实现）", "把 granularity 的 paragraph/slot 置 false"))
                }
            }
        }
        if (plan.pipelineDigest.isBlank()) {
            issues.add(FormIssue("NF-ASM-001", "/pipeline/digest", "plan 缺 pipeline digest（不可追溯）", "重新编译 plan"))
        }
        if (!STEP_ID.matches(plan.steps.firstOrNull()?.id ?: "")) {
            issues.add(FormIssue("NF-ASM-003", "/steps", "首个 step id 不是 S## 形式", "重新编译 plan"))
        }
        return issues
    }
}
