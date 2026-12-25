using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.AssemblyView;

/// <summary>A-02：AssemblyViewService 的 CoreResponse -> typed view 的唯一边界。
/// 顶层 result 不是 JSON 对象返回 null，由页面沿用旧 Err；字段级读取与旧页的 S / as 对象 / is 数组 容错语义一致。
/// 不重算 schema/digest/diff/权限，不调用服务、不做文件 IO。</summary>
public static class AssemblyViewViewParser
{
    /// <summary>assembly-view-show：stages/nodes/missing 只收对象条目；文本字段走 S 语义。</summary>
    public static AssemblyViewView? Show(CoreResponse response)
    {
        var root = AssemblyViewText.Root(response);
        if (root is not { } r) return null;
        var stages = new List<AssemblyViewStageView>();
        foreach (var st in AssemblyViewText.ObjectItems(r, "stages"))
        {
            var nodes = new List<AssemblyViewNodeView>();
            foreach (var n in AssemblyViewText.ObjectItems(st, "nodes"))
            {
                nodes.Add(new AssemblyViewNodeView
                {
                    Id = AssemblyViewText.Text(n, "id"),
                    State = AssemblyViewText.Text(n, "state"),
                    Title = AssemblyViewText.Text(n, "title"),
                    Digest = AssemblyViewText.Text(n, "digest"),
                });
            }
            stages.Add(new AssemblyViewStageView
            {
                Kind = AssemblyViewText.Text(st, "kind"),
                Label = AssemblyViewText.Text(st, "label"),
                Nodes = nodes,
            });
        }
        var missing = new List<AssemblyViewMissingView>();
        foreach (var item in AssemblyViewText.ArrayItems(r, "missing"))
        {
            if (item.ValueKind == JsonValueKind.Null) continue;
            missing.Add(new AssemblyViewMissingView
            {
                Stage = AssemblyViewText.Text(item, "stage"),
                NodeId = AssemblyViewText.Text(item, "node_id"),
                Reason = AssemblyViewText.Text(item, "reason"),
            });
        }
        var summary = AssemblyViewText.Property(r, "summary");
        return new AssemblyViewView
        {
            Id = AssemblyViewText.Text(r, "id"),
            ViewDigest = AssemblyViewText.Text(r, "view_digest"),
            SummaryText = AssemblyViewText.Text(r, "summary"),
            SummaryAvailable = summary is { } sm ? AssemblyViewText.Text(sm, "available") : "",
            SummaryMissing = summary is { } sm2 ? AssemblyViewText.Text(sm2, "missing") : "",
            Stages = stages,
            Missing = missing,
        };
    }

    /// <summary>assembly-view-select：selection/detail/preview/diff 全部 typed；detail 文本保持旧 ToJsonString 紧凑形态。</summary>
    public static AssemblyViewSelectionView? Select(CoreResponse response)
    {
        var root = AssemblyViewText.Root(response);
        if (root is not { } r) return null;
        var detailValue = AssemblyViewText.Property(r, "detail");
        var detail = new AssemblyViewDetailView { Text = AssemblyViewText.Compact(detailValue) };
        if (AssemblyViewText.Object(r, "detail") is { } d)
        {
            var actions = new List<AssemblyViewActionView>();
            foreach (var a in AssemblyViewText.ObjectItems(d, "actions"))
            {
                actions.Add(new AssemblyViewActionView
                {
                    Action = AssemblyViewText.Text(a, "action"),
                    Available = AssemblyViewText.Text(a, "available"),
                    AvailableTruth = AssemblyViewText.Truth(a, "available"),
                    Why = AssemblyViewText.Text(a, "why"),
                    InputTemplate = AssemblyViewText.Compact(a, "input_template"),
                });
            }
            detail = new AssemblyViewDetailView { Text = AssemblyViewText.Compact(detailValue), Actions = actions };
        }
        var sel = AssemblyViewText.Object(r, "selection");
        var preview = AssemblyViewText.Property(r, "preview");
        var diff = AssemblyViewText.Object(r, "diff");
        return new AssemblyViewSelectionView
        {
            ViewDigest = AssemblyViewText.Text(r, "view_digest"),
            NodeId = AssemblyViewText.Text(r, "node_id"),
            NodeDigest = AssemblyViewText.Text(r, "node_digest"),
            DetailDigest = sel is { } s ? AssemblyViewText.Text(s, "detail_digest") : "",
            DiffDigest = sel is { } s2 ? AssemblyViewText.Text(s2, "diff_digest") : "",
            Detail = detail,
            PreviewContent = preview is { } p ? AssemblyViewText.Text(p, "content") : "",
            Diff = diff is { } df ? Diff(df) : null,
        };
    }

    /// <summary>diff object -> typed view（既有 diff 结构：available/kind/digest/summary/reason/lines）。</summary>
    public static AssemblyViewDiffView Diff(JsonElement diff)
    {
        var lines = new List<AssemblyViewDiffLineView>();
        foreach (var item in AssemblyViewText.ArrayItems(diff, "lines"))
        {
            if (item.ValueKind == JsonValueKind.Null) continue;
            lines.Add(new AssemblyViewDiffLineView
            {
                Op = AssemblyViewText.Text(item, "op"),
                Text = AssemblyViewText.Text(item, "text"),
            });
        }
        return new AssemblyViewDiffView
        {
            Available = AssemblyViewText.Text(diff, "available"),
            Kind = AssemblyViewText.Text(diff, "kind"),
            Digest = AssemblyViewText.Text(diff, "digest"),
            Summary = AssemblyViewText.Text(diff, "summary"),
            Reason = AssemblyViewText.Text(diff, "reason"),
            Lines = lines,
        };
    }

    /// <summary>assembly-view-submit-task：task_id/task_digest/link_path/already 的 S 文本。</summary>
    public static AssemblyViewSubmitTaskView? SubmitTask(CoreResponse response)
    {
        var root = AssemblyViewText.Root(response);
        if (root is not { } r) return null;
        return new AssemblyViewSubmitTaskView
        {
            TaskId = AssemblyViewText.Text(r, "task_id"),
            TaskDigest = AssemblyViewText.Text(r, "task_digest"),
            LinkPath = AssemblyViewText.Text(r, "link_path"),
            Already = AssemblyViewText.Text(r, "already"),
        };
    }

    /// <summary>assembly-view-execute：gate_action/gate_record(record_id)/already 的 S 文本。</summary>
    public static AssemblyViewExecuteView? Execute(CoreResponse response)
    {
        var root = AssemblyViewText.Root(response);
        if (root is not { } r) return null;
        return new AssemblyViewExecuteView
        {
            GateAction = AssemblyViewText.Text(r, "gate_action"),
            RecordId = AssemblyViewText.Text(r, "record_id"),
            Already = AssemblyViewText.Text(r, "already"),
        };
    }
}
