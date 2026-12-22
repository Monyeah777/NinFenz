using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-55 证据缺口提示 Studio 控制面（静态面）：全部经同一 Rust 核心 op：
/// evidence-gap-audit / evidence-gap-show / evidence-gap-list / evidence-gap-link。
/// 不在 C# 侧另算 report_digest / link_digest / receipt_digest：audit/link 由 core 产出；
/// 只读 3 个 op 零写；写 op（evidence-gap-link，capability edit + consent + confirm=true + 非空 reason）由核心校验；
/// 缺口列表显示 line/span/state/reason/fix，并给出可跳转定位（record_path/target_path/link_cmd/recheck_cmd）；
/// needs_evidence 只能补真实 verified claim（claim-ledgers + claim-evidence 实链），链无效/伪造 → 核心拒绝零写；
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态面，方案 §10 如实登记）。
/// </summary>
public sealed class EvidenceGapService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public EvidenceGapService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读零写：按候选 id 审计 output.text → nf-evidence-gap-report/1（assertions/gaps/summary/digest）。</summary>
    public CoreResponse AuditCandidate(string candidateId) => _client.CallOp(CoreOps.op_evidence_gap_audit, new JsonObject { ["root"] = _home, ["candidate_id"] = (candidateId ?? "").Trim() });

    /// <summary>只读零写：按已存 slot-task-submission id 审计 output.text。</summary>
    public CoreResponse AuditSubmission(string submissionId) => _client.CallOp(CoreOps.op_evidence_gap_audit, new JsonObject { ["root"] = _home, ["submission_id"] = (submissionId ?? "").Trim() });

    /// <summary>只读零写：审计内联文本（不落盘、不当事实）。</summary>
    public CoreResponse AuditText(string text) => _client.CallOp(CoreOps.op_evidence_gap_audit, new JsonObject { ["root"] = _home, ["text"] = text ?? "" });

    /// <summary>只读：按报告 id 取回已存报告并复核 schema/report_digest/id。</summary>
    public CoreResponse Show(string reportId) => _client.CallOp(CoreOps.op_evidence_gap_show, new JsonObject { ["root"] = _home, ["report_id"] = (reportId ?? "").Trim() });

    /// <summary>只读：列已存报告与链接（可按 candidate_id 过滤；坏/被改进 invalid 不静默跳过）。</summary>
    public CoreResponse List(string candidateId)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(candidateId)) req["candidate_id"] = candidateId.Trim();
        return _client.CallOp(CoreOps.op_evidence_gap_list, req);
    }

    /// <summary>写 op（capability edit + consent + confirm=true + 非空 reason）：把 gap 显式绑定真实 verified claim 后重检。</summary>
    public CoreResponse LinkCandidate(string candidateId, string gapId, string claimId, string ledgerId, bool confirm, string reason, string by = "studio")
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["candidate_id"] = (candidateId ?? "").Trim(),
            ["gap_id"] = (gapId ?? "").Trim(),
            ["claim_id"] = (claimId ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = string.IsNullOrWhiteSpace(by) ? "studio" : by.Trim(),
        };
        if (!string.IsNullOrWhiteSpace(ledgerId)) req["ledger_id"] = ledgerId.Trim();
        return _client.CallOp(CoreOps.op_evidence_gap_link, req);
    }
}
