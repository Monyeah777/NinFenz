namespace NFStudio.App.Core.Domain.Variables;

/// <summary>A-02：VariablesPage 的旧展示/状态文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 所有行格式、空值空格、全角标点与旧页面一致。</summary>
public static class VariablesPageText
{
    public static string UsedByText(VariableUsedByView e)
    {
        if (!e.IsObject) return "";
        var parts = new List<string>();
        if (e.Slot.Length > 0) parts.Add("slot=" + e.Slot);
        if (e.Path.Length > 0) parts.Add("path=" + e.Path);
        if (e.Artifact.Length > 0) parts.Add("artifact=" + e.Artifact);
        if (e.Anchor.Length > 0) parts.Add("anchor=" + e.Anchor);
        return parts.Count == 0 ? "（无定位符）" : string.Join(" · ", parts);
    }

    public static VariableManifestDisplay Manifest(VariableManifestView m)
    {
        var lines = new List<string>
        {
            "运行时变量清单 " + m.Id + " · schema=" + m.Schema + " · 变量 " + m.VariableCount + " 个",
        };
        var items = new List<string>();
        foreach (var v in m.Variables)
        {
            var extra = "";
            if (v.Timezone.Length > 0) extra += " · timezone=" + v.Timezone;
            if (v.Seed is not null) extra += " · seed=" + v.Seed;
            if (v.Draw is not null) extra += " · draw=" + v.Draw;
            if (v.Env.Length > 0) extra += " · env=" + v.Env;
            var one = v.Name + " = " + v.Value + " [" + v.Kind + " · frozen=" + v.Frozen +
                " · source=" + v.Source + extra + "]";
            lines.Add(one);
            items.Add(one);
            if (v.HasUsedBy)
            {
                if (v.UsedBy.Count == 0)
                    lines.Add("    （未声明 used_by：若产物中实际出现该值，审计会报 NF-VAR-020 未记录用法）");
                foreach (var e in v.UsedBy)
                {
                    var u = "    ↳ 用于 " + UsedByText(e);
                    lines.Add(u);
                    items.Add(u);
                }
            }
        }
        return new VariableManifestDisplay(string.Join("\n", lines), items);
    }

    public static string Digest(VariableManifestView m) =>
        "变量摘要 variables_digest=" + m.VariablesDigest + " · id=" + m.Id +
        " · captured_at=" + m.CapturedAt + " · revision=" + m.Revision +
        " · schema=" + m.Schema + "（captured_at/revision 不进摘要；与 CLI/MCP 同摘要）";

    public static string ResolveStatus(VariableManifestView m) =>
        "已解析变量清单：" + m.Id + "（未冻结：frozen=false；要挂 run 需先冻结 freeze）";

    public static string ShowStatus() => "已显示可变项清单：校验通过";

    public static string ListStatus() => "已列出运行时变量快照与运行清单";

    public static string Listing(VariableListView l)
    {
        var lines = new List<string>
        {
            "运行时变量清单库（root=" + l.Root + "）：快照 " + l.Count + " 份 · active=" + l.ActiveId +
                "（valid=" + l.ActiveValid + "） · runs " + l.RunsCount + " 个",
        };
        foreach (var s in l.Snapshots)
        {
            lines.Add("[SNAPSHOT] " + s.Id + " · valid=" + s.Valid + " issues=" + s.IssuesCount +
                " · rev=" + s.Revision + " · frozen_all=" + s.FrozenAll +
                " · digest=" + s.VariablesDigest + " · " + s.Path);
        }
        foreach (var r in l.Runs)
        {
            lines.Add("[RUN] " + r.RunId + " · " + r.RunDir + " · has_runtime_variables=" + r.HasRuntimeVariables +
                " · valid=" + r.Valid + " · rv=" + r.VariablesId + " · digest=" + r.VariablesDigest);
        }
        foreach (var x in l.Invalid)
            lines.Add("[INVALID] " + x.Path + " · " + x.Code + " · " + x.Message);
        return string.Join("\n", lines);
    }

    public static string UsageStatus() => "已查看变量使用位置（哪里用了「今天」/ 哪个槽位 / 产物）";

    public static string Usage(VariableUsageView u)
    {
        var lines = new List<string>
        {
            "变量使用位置（" + u.Id + " · artifact_checked=" + u.ArtifactChecked + "）· " + u.Summary,
        };
        foreach (var l in u.Locations)
        {
            var state = !l.HasResolved ? "[UNVERIFIED] 未核验" : (l.ResolvedIsTrue ? "[RESOLVED] 已定位" : "[UNRESOLVED] 未找到");
            var where = "";
            AddWhere(ref where, "slot", l.Slot);
            AddWhere(ref where, "path", l.Path);
            AddWhere(ref where, "artifact", l.Artifact);
            AddWhere(ref where, "anchor", l.Anchor);
            var tail = "";
            if (l.Reason.Length > 0) tail += " · reason=" + l.Reason;
            if (l.ArtifactPath.Length > 0) tail += " · " + l.ArtifactPath;
            lines.Add(l.Variable + " = " + l.Value + " → " + where + "  " + state + tail);
        }
        if (lines.Count == 1) lines.Add("（没有任何 used_by 位置；可读性缺口，不伪造位置）");
        return string.Join("\n", lines);
    }

    private static void AddWhere(ref string where, string key, string value)
    {
        if (value.Length == 0) return;
        where += (where.Length > 0 ? " · " : "") + key + "=" + value;
    }

    public static string AuditStatus(VariableAuditView a) => "已审计变量实际用法：verdict=" + a.Verdict;

    public static string Audit(VariableAuditView a)
    {
        var s = a.Summary;
        var lines = new List<string>
        {
            "变量使用审计：" + a.Id + " · verdict=" + a.Verdict + " · run_dir=" + a.RunDir +
                " · 扫描产物 " + s.Artifacts + " 个 · 值出现 " + s.Occurrences +
                " 次 · 已声明 " + s.Reported + " · 未声明 " + s.Unreported +
                " · artifact 缺失 " + s.Unresolved + " · 声明未出现 " + s.DeclaredMissing,
        };
        foreach (var m in a.Matches)
        {
            lines.Add((m.Declared ? "[已声明] " : "[未声明] ") + m.Variable + " 在 " + m.Artifact +
                " 出现 " + m.Occurrences + " 次");
        }
        foreach (var i in a.Issues)
            lines.Add("[" + i.Code + "] " + i.Message + " · 修复：" + i.Fix);
        if (a.Verdict == "not_checked")
            lines.Add("未检查：没有给 run 目录（用 运行目录 输入框）→ 无法扫描产物；不是通过");
        return string.Join("\n", lines);
    }

    public static string Receipt(VariableReceiptView r) =>
        "已完成 " + r.Action + "：" + r.Id + " · changed=" + r.Changed + " · already=" + r.Already +
        " · revision=" + r.Revision + " · digest=" + r.VariablesDigest +
        (r.Changed == "false" ? "（值未变化：不伪造新值/新摘要；refresh 可用新 at 或 random draw+1）" : "");
}
