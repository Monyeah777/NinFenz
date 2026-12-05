package dev.ninfenz.mobile.data

/** Agent 运行指标（v2 §2.8）：只从本地任务库聚合，不估不造。 */
data class AgentMetrics(
    val tasks: Int,
    val done: Int,
    val failed: Int,
    val awaiting: Int,
    val paused: Int,
    val approvals: Int,
    val undoable: Int
) {
    val successRate: Int get() = if (tasks == 0) 0 else done * 100 / tasks

    companion object {
        fun from(tasks: List<AgentTask>, traces: List<kotlinx.serialization.json.JsonObject>): AgentMetrics {
            val approvals = traces.sumOf { trace ->
                (trace["events"] as? kotlinx.serialization.json.JsonArray).orEmpty()
                    .count { event ->
                        (event as? kotlinx.serialization.json.JsonObject)
                            ?.get("type")?.let { it as? kotlinx.serialization.json.JsonPrimitive }
                            ?.content == "approval"
                    }
            }
            return AgentMetrics(
                tasks = tasks.size,
                done = tasks.count { it.status == "done" },
                failed = tasks.count { it.status == "failed" },
                awaiting = tasks.count { it.status == "awaiting" },
                paused = tasks.count { it.status == "paused" },
                approvals = approvals,
                undoable = tasks.count { it.snapshot.isNotEmpty() }
            )
        }
    }
}
