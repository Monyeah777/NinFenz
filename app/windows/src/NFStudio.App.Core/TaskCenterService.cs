using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-58 统一任务中心 Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// task-center-submit / task-center-run / task-center-show / task-center-list /
/// task-center-logs / task-center-cancel / task-center-retry / task-center-verify。
/// 所有面（CLI/MCP/Studio）写同一 <root>/task-center/ 存储，同 id/同 task_digest 进同一列表。
/// 读（show/list/logs/verify）免 consent；写（submit/run/cancel/retry）是 fs_write + capability edit +
/// consent + confirm=true + 非空 reason，核心校验；submitted_via 固定 studio（重试提交同为 studio）。
/// 进度每步落盘；取消立即生效（runner 下一步前/提交前见 cancel 标记即停，不再写产物）；
/// 失败记录 error.code/message/fix；重试生成新 attempt（retry_of=父，旧失败记录保留）；产物给 root 相对 path+sha256。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态结构与测试断言，方案 §10 如实登记）。
/// </summary>
public sealed class TaskCenterService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public TaskCenterService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    /// <summary>写 op：提交 kind import|assemble|export|ccos|ai 的受控任务（submitted_via=studio，status=queued）。</summary>
    public CoreResponse Submit(string kind, string title, string input, string content, int paceMs, string idempotencyKey, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["kind"] = (kind ?? "").Trim(),
            ["submitted_via"] = "studio",
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = "studio",
        };
        if (!string.IsNullOrWhiteSpace(title)) req["title"] = title.Trim();
        if (!string.IsNullOrWhiteSpace(input)) req["input"] = input.Trim();
        else req["content"] = content ?? "";
        if (paceMs > 0) req["pace_ms"] = paceMs;
        if (!string.IsNullOrWhiteSpace(idempotencyKey)) req["idempotency_key"] = idempotencyKey.Trim();
        return _client.Call(CoreOps.op_task_center_submit, req);
    }

    /// <summary>写 op：同步执行任务剩余步骤；resume=true 接管崩溃遗留 run lock 并从未完成步骤继续。</summary>
    public CoreResponse Run(string id, bool resume, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["id"] = (id ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = "studio",
        };
        if (resume) req["resume"] = true;
        return _client.Call(CoreOps.op_task_center_run, req);
    }

    /// <summary>写 op：queued/running 立即取消（写取消标记+记录）；succeeded/failed 拒绝且不改结果。</summary>
    public CoreResponse Cancel(string id, bool confirm, string reason) =>
        _client.Call(CoreOps.op_task_center_cancel, new JsonObject
        {
            ["root"] = _home,
            ["id"] = (id ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = "studio",
        });

    /// <summary>写 op：仅 failed 任务→新 attempt（retry_of=父 id，旧失败记录+日志保留）；retry_key 幂等。</summary>
    public CoreResponse Retry(string id, string retryKey, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["id"] = (id ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = "studio",
            ["submitted_via"] = "studio",
        };
        if (!string.IsNullOrWhiteSpace(retryKey)) req["retry_key"] = retryKey.Trim();
        return _client.Call(CoreOps.op_task_center_retry, req);
    }

    /// <summary>只读：读取并复核单个任务记录（被改/坏 JSON/task_digest 不符→NF-TC-003，不显示）。</summary>
    public CoreResponse Show(string id) =>
        _client.Call(CoreOps.op_task_center_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：统一任务列表（CLI/MCP/Studio 同列）；可按 kind/status/submitted_via 过滤；坏记录进 invalid。</summary>
    public CoreResponse List(string kind, string status, string submittedVia)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(kind)) req["kind"] = kind.Trim();
        if (!string.IsNullOrWhiteSpace(status)) req["status"] = status.Trim();
        if (!string.IsNullOrWhiteSpace(submittedVia)) req["submitted_via"] = submittedVia.Trim();
        return _client.Call(CoreOps.op_task_center_list, req);
    }

    /// <summary>只读：任务日志切片（level 过滤后末尾 limit 条；truncated/log_digest）。</summary>
    public CoreResponse Logs(string id, int limit, string level)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        if (limit > 0) req["limit"] = limit;
        if (!string.IsNullOrWhiteSpace(level)) req["level"] = level.Trim();
        return _client.Call(CoreOps.op_task_center_logs, req);
    }

    /// <summary>只读：复核 task_digest/schema/产物 sha256/事件链（ok=false 仍返回报告+issues）。</summary>
    public CoreResponse Verify(string id) =>
        _client.Call(CoreOps.op_task_center_verify, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });
}
