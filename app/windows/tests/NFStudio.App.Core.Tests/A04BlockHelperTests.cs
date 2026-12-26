using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-04：RunAssemble / FillAdeNodes / OnPrint 拆出的 Core 纯函数单测
/// （WorkbenchAssembleFlow / AdeGraphProjector / PrintPaginator.TaskTitle；不依赖 WinUI/core）。</summary>
internal static class A04BlockHelperTests
{
    public static void Run(Action<bool, string> check)
    {
        CoreUxTextTestCatalog.InstallZh();
        try
        {
            AssembleFlowChecks(check);
            GraphProjectionChecks(check);
            PrintTitleChecks(check);
        }
        catch (Exception ex)
        {
            check(false, "A04BlockHelperTests crashed: " + ex.Message);
        }
    }

    private static void AssembleFlowChecks(Action<bool, string> check)
    {
        var blankLine = Environment.NewLine + Environment.NewLine;
        check(WorkbenchAssembleFlow.ComposeSourceText(new[] { "alpha", " ", null, "beta" }, "fallback") == "alpha" + blankLine + "beta",
            "A04 AssembleFlow: whitespace blocks skipped and remaining joined with a blank line");
        check(WorkbenchAssembleFlow.ComposeSourceText(Array.Empty<string?>(), "fallback text") == "fallback text",
            "A04 AssembleFlow: empty blocks fall back to the editor text");
        check(WorkbenchAssembleFlow.ComposeSourceText(new string?[] { " ", "\t" }, "  ") == "  ",
            "A04 AssembleFlow: whitespace-only blocks still fall back");
        check(WorkbenchAssembleFlow.ComposeSourceText(new string?[] { "only" }, "ignored") == "only",
            "A04 AssembleFlow: fallback ignored when block text exists");
        check(WorkbenchAssembleFlow.ComposeSourceText(Array.Empty<string?>(), null) == "",
            "A04 AssembleFlow: null fallback becomes empty text (caller shows no-text status)");

        check(WorkbenchAssembleFlow.ResolveTitle(true, "任意") == "三源合并报告",
            "A04 AssembleFlow: all-sources title is fixed");
        check(WorkbenchAssembleFlow.ResolveTitle(true, null) == "三源合并报告",
            "A04 AssembleFlow: all-sources ignores the placeholder doc title");
        check(WorkbenchAssembleFlow.ResolveTitle(false, null) == "Workbench 报告",
            "A04 AssembleFlow: null doc title falls back to Workbench 报告");
        check(WorkbenchAssembleFlow.ResolveTitle(false, "   ") == "Workbench 报告",
            "A04 AssembleFlow: blank doc title falls back to Workbench 报告");
        check(WorkbenchAssembleFlow.ResolveTitle(false, "未选择文档") == "Workbench 报告",
            "A04 AssembleFlow: placeholder doc title falls back to Workbench 报告");
        check(WorkbenchAssembleFlow.ResolveTitle(false, "我的文档") == "我的文档",
            "A04 AssembleFlow: real doc title is kept as the workbench title");

        check(WorkbenchAssembleFlow.DescribeAssembled(123, 0) == "装配 123 字符；未导出",
            "A04 AssembleFlow: assembled status without uncited claims");
        check(WorkbenchAssembleFlow.DescribeAssembled(0, 4) == "装配 0 字符；未导出 · 未定位 claim 4 条",
            "A04 AssembleFlow: assembled status appends the uncited claim count");

        var ok = new CoreResponse(true, 0, null, null);
        check(WorkbenchAssembleFlow.DescribePlan("nf-assembly-plan/2", 2, 1, 3, "abcdef1234567890", ok)
              == "plan nf-assembly-plan/2 · 2 步 · 1 模块 · 3 槽位 · L0 通过 · md abcdef123456",
            "A04 AssembleFlow: plan ok status keeps counts and 12-char meta digest");
        check(WorkbenchAssembleFlow.DescribePlan("nf-assembly-plan/2", 0, 0, 0, "abc", ok)
              == "plan nf-assembly-plan/2 · 0 步 · 0 模块 · 0 槽位 · L0 通过 · md abc",
            "A04 AssembleFlow: short meta digest is neither padded nor sliced too far");
        check(WorkbenchAssembleFlow.DescribePlan("?", 0, 0, 0, "", ok)
              == "plan ? · 0 步 · 0 模块 · 0 槽位 · L0 通过 · md ",
            "A04 AssembleFlow: empty digest keeps the old empty md suffix");
        var failed = new CoreResponse(false, 1, null, new CoreError("NF-L0-001", "bad", "", 1));
        check(WorkbenchAssembleFlow.DescribePlan("nf-assembly-plan/2", 2, 1, 3, "abcdef1234567890", failed)
              == "plan nf-assembly-plan/2 · L0 失败：NF-L0-001 bad",
            "A04 AssembleFlow: failed validation shows error code and message");
        var failedNoError = new CoreResponse(false, 1, null, null);
        check(WorkbenchAssembleFlow.DescribePlan("p", 0, 0, 0, "", failedNoError) == "plan p · L0 失败： ",
            "A04 AssembleFlow: failed validation without error still yields the old empty code/message slots");
        check(WorkbenchAssembleFlow.DescribePlan("nf-assembly-plan/2", 2, 1, 3, "abcdef1234567890", null)
              == "plan nf-assembly-plan/2 · 未返回 spec/plan",
            "A04 AssembleFlow: null validation reports the missing spec/plan branch");
        check(WorkbenchAssembleFlow.DescribeMissingPlan("?") == "plan ? · 未返回 spec/plan",
            "A04 AssembleFlow: missing-plan helper matches the page status");
    }

    private static WorkbenchGraphNodeView Node(string id, string type, string label = "") =>
        new(id, type, label, "ref-" + id, "digest-" + id);

    private static WorkbenchGraphEdgeView Edge(string from, string to, string kind) => new(from, to, kind);

    private static WorkbenchGraphView View(IEnumerable<WorkbenchGraphNodeView> nodes,
        IEnumerable<WorkbenchGraphEdgeView> edges, bool hasNodes = true) => new()
    {
        HasNodesArray = hasNodes,
        Nodes = nodes.ToList(),
        Edges = edges.ToList(),
        Digest = "dg-1",
    };

    private static void GraphProjectionChecks(Action<bool, string> check)
    {
        var hidden = AdeGraphProjector.Project(View(new[] { Node("d1", "document") },
            new[] { Edge("d1", "b1", "contains") }, hasNodes: false));
        check(hidden.Nodes.Count == 0 && hidden.Children.Count == 0,
            "A04 AdeGraphProjection: HasNodesArray=false returns an empty projection even with nodes present");

        var graph = View(
            new[]
            {
                Node("d1", "document", "Doc"),
                Node("b2", "block", "Beta"),
                Node("b1", "block", "Alpha"),
                Node("a1", "annotation", "Note"),
                Node("m1", "module", "Mod"),
                Node("c1", "claim", "Claim"),
                Node("", "block", "NoId"),
            },
            new[]
            {
                Edge("d1", "b1", "contains"),
                Edge("d1", "b2", "contains"),
                Edge("d1", "b1", "contains"),
                Edge("b1", "b2", "linked"),
                Edge("a1", "b1", "annotates"),
                Edge("c1", "m1", "derived_from"),
                Edge("", "b1", "contains"),
                Edge("b2", "", "annotates"),
            });
        var projection = AdeGraphProjector.Project(graph);
        check(projection.Nodes.Select(n => n.NodeId).SequenceEqual(new[] { "d1", "b1", "b2", "a1", "m1", "c1" }),
            "A04 AdeGraphProjection: root/depth/type/label ordinal order kept and empty node id skipped");
        var byId = projection.Nodes.ToDictionary(n => n.NodeId);
        AdeGraphNode documentNode = byId["d1"];
        check(byId.Count == 6 && documentNode.Type == "document" && documentNode.Label == "Doc"
              && documentNode.Ref == "ref-d1" && documentNode.Digest == "digest-d1",
            "A04 AdeGraphProjection: id/type/label/ref/digest are carried through");
        check(byId["d1"].Depth == 0 && byId["b1"].Depth == 1 && byId["b2"].Depth == 1,
            "A04 AdeGraphProjection: document root is depth 0 and contains children are depth 1");
        check(byId["a1"].Depth == 2,
            "A04 AdeGraphProjection: annotates parent chain adds one depth level per hop");
        check(byId["m1"].Depth == 0 && byId["c1"].Depth == 1,
            "A04 AdeGraphProjection: derived_from a module root yields depths 0 and 1");
        check(!byId.ContainsKey(""), "A04 AdeGraphProjection: empty node id is skipped");
        check(projection.Children.TryGetValue("d1", out var kids) && kids.SequenceEqual(new[] { "b1", "b2" }),
            "A04 AdeGraphProjection: contains children are deduped and kept in edge insertion order");
        check(!projection.Children.ContainsKey("") && projection.Children.Count == 1,
            "A04 AdeGraphProjection: empty edge endpoints and non-contains edges never create children");

        var lastWins = AdeGraphProjector.Project(View(
            new[] { Node("d1", "document"), Node("m1", "module"), Node("b3", "block", "Shared") },
            new[] { Edge("d1", "b3", "contains"), Edge("m1", "b3", "contains") }));
        check(lastWins.Nodes.Select(n => n.NodeId).SequenceEqual(new[] { "d1", "m1", "b3" }),
            "A04 AdeGraphProjection: last contains parent decides the root while both parents keep the child edge");
        check(lastWins.Children.TryGetValue("d1", out var d1Kids) && d1Kids.Contains("b3")
              && lastWins.Children.TryGetValue("m1", out var m1Kids) && m1Kids.Contains("b3"),
            "A04 AdeGraphProjection: child appears under every contains source it was linked from");
        check(lastWins.Nodes.First(n => n.NodeId == "b3").Depth == 1,
            "A04 AdeGraphProjection: reparented child stays at depth 1");

        var cycle = AdeGraphProjector.Project(View(
            new[] { Node("x", "claim"), Node("y", "claim") },
            new[] { Edge("x", "y", "annotates"), Edge("y", "x", "annotates") }));
        check(cycle.Nodes.Count == 2, "A04 AdeGraphProjection: annotates cycle still projects both nodes");
        var cycleDepths = cycle.Nodes.ToDictionary(n => n.NodeId, n => n.Depth);
        check(cycleDepths["x"] == 2 && cycleDepths["y"] == 2,
            "A04 AdeGraphProjection: visited guard breaks the parent cycle with the same per-node depths as the old recursion");

        var unknown = AdeGraphProjector.Project(View(new[] { Node("z1", "mystery", "Z") },
            Array.Empty<WorkbenchGraphEdgeView>()));
        check(unknown.Nodes.Count == 1 && unknown.Nodes[0].NodeId == "z1" && unknown.Nodes[0].Depth == 0,
            "A04 AdeGraphProjection: unknown non-root type without edges is its own root at depth 0");
        check(unknown.Children.Count == 0, "A04 AdeGraphProjection: unknown type without edges has no children");

        var typeOrder = AdeGraphProjector.Project(View(
            new[] { Node("d1", "document"), Node("n1", "btype", "Same"), Node("n2", "atype", "Same") },
            new[] { Edge("d1", "n1", "contains"), Edge("d1", "n2", "contains") }));
        check(typeOrder.Nodes.Select(n => n.NodeId).SequenceEqual(new[] { "d1", "n2", "n1" }),
            "A04 AdeGraphProjection: equal depth sorts by type ordinal before the label");

        var labelOrder = AdeGraphProjector.Project(View(
            new[] { Node("d1", "document"), Node("b1", "block", "Beta"), Node("b2", "block", "Alpha") },
            new[] { Edge("d1", "b1", "contains"), Edge("d1", "b2", "contains") }));
        check(labelOrder.Nodes.Select(n => n.NodeId).SequenceEqual(new[] { "d1", "b2", "b1" }),
            "A04 AdeGraphProjection: equal root/depth/type sorts by label ordinal");

        var noNodes = AdeGraphProjector.Project(View(Array.Empty<WorkbenchGraphNodeView>(),
            Array.Empty<WorkbenchGraphEdgeView>()));
        check(noNodes.Nodes.Count == 0 && noNodes.Children.Count == 0,
            "A04 AdeGraphProjection: HasNodesArray=true with no nodes returns an empty projection");
    }

    private static void PrintTitleChecks(Action<bool, string> check)
    {
        check(PrintPaginator.TaskTitle(null) == "NF Studio", "A04 Print: null doc title uses the NF Studio fallback");
        check(PrintPaginator.TaskTitle("") == "NF Studio", "A04 Print: empty doc title uses the NF Studio fallback");
        check(PrintPaginator.TaskTitle("   ") == "NF Studio", "A04 Print: whitespace doc title uses the NF Studio fallback");
        check(PrintPaginator.TaskTitle("我的报告") == "我的报告", "A04 Print: real doc title becomes the print task title");
        check(PrintPaginator.TaskTitle("  padded  ") == "  padded  ", "A04 Print: non-blank doc title is kept verbatim");
        check(PrintPaginator.Paginate("").Count == 0 && PrintPaginator.Paginate("line").Count == 1,
            "A04 Print: paginator empty/single-line behavior is unchanged");
        var many = PrintPaginator.Paginate(new string('a', 4000), maxChars: 400, maxLines: 10);
        check(many.Count >= 10, "A04 Print: long text still paginates into multiple pages");
    }
}
