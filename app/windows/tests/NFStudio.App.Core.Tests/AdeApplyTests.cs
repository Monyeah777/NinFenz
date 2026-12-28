using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Core.Tests;

/// <summary>A-04：ADE 选节点写路径的纯函数单测——AdePathPolicy / AdeArtifactApplier / AdeApplyCoordinator / AdeApplyOutcome。
/// 不依赖 WinUI、不依赖原生 core（gateway 用 Fake）；artifact 写盘走临时目录。</summary>
internal static class AdeApplyTests
{
    public static void Run(Action<bool, string> check)
    {
        CoreUxTextTestCatalog.InstallZh();
        var root = Path.Combine(AppContext.BaseDirectory, "nf-a04-ade-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try
        {
            PathPolicyChecks(check, root);
            ArtifactApplierChecks(check, root);
            CoordinatorChecks(check, root);
            NodeDraftChecks(check, root);
            NodeBatchChecks(check, root);
        }
        catch (Exception ex)
        {
            check(false, "AdeApplyTests crashed: " + ex.Message);
        }
        finally
        {
            try { Directory.Delete(root, true); } catch { }
        }
    }

    private static void PathPolicyChecks(Action<bool, string> check, string root)
    {
        var home = Path.Combine(root, "policy-home");
        Directory.CreateDirectory(home);
        var inside = Path.Combine(home, "artifact.md");
        File.WriteAllText(inside, "inside");
        var outsideDir = Path.Combine(root, "outside");
        Directory.CreateDirectory(outsideDir);
        var outside = Path.Combine(outsideDir, "secret.md");
        File.WriteAllText(outside, "outside");
        var siblingDir = Path.Combine(root, "policy-home-evil");
        Directory.CreateDirectory(siblingDir);
        var sibling = Path.Combine(siblingDir, "evil.md");
        File.WriteAllText(sibling, "evil");

        check(AdePathPolicy.IsWritableRef(home, inside), "A04 AdePathPolicy: inside existing file is writable");
        check(AdePathPolicy.ResolveWritableRef(home, inside) == Path.GetFullPath(inside), "A04 AdePathPolicy: resolved path is normalized full path");
        check(!AdePathPolicy.IsWritableRef(home, Path.Combine(home, "missing.md")), "A04 AdePathPolicy: missing file is refused");
        check(!AdePathPolicy.IsWritableRef(home, outside), "A04 AdePathPolicy: outside data root is refused");
        check(!AdePathPolicy.IsWritableRef(home, sibling), "A04 AdePathPolicy: same-prefix sibling dir is refused");
        check(!AdePathPolicy.IsWritableRef(home, Path.Combine(home, "..", "outside", "secret.md")), "A04 AdePathPolicy: dot-dot escape is refused");
        check(!AdePathPolicy.IsWritableRef(home, "") && AdePathPolicy.ResolveWritableRef(home, "   ") is null, "A04 AdePathPolicy: empty reference is refused");
        check(!AdePathPolicy.IsWritableRef(home, home), "A04 AdePathPolicy: directory itself is not a writable ref");
    }

    private static void ArtifactApplierChecks(Action<bool, string> check, string root)
    {
        var home = Path.Combine(root, "apply-home");
        Directory.CreateDirectory(home);
        var artifact = Path.Combine(home, "artifact.txt");
        File.WriteAllText(artifact, "alpha\nbeta\n");

        var ok = AdeArtifactApplier.Apply(home, "artifact", artifact, "alpha\nBETA\n");
        check(ok.Ok, "A04 AdeArtifactApplier: inside file applies ok");
        check(ok.Path == Path.GetFullPath(artifact), "A04 AdeArtifactApplier: returns full path");
        check(ok.Before == "alpha\nbeta\n", "A04 AdeArtifactApplier: captures before text for rollback");
        check(ok.Diff.Contains("- beta") && ok.Diff.Contains("+ BETA"), "A04 AdeArtifactApplier: diff is computed from before/after");
        check(File.ReadAllText(artifact) == "alpha\nBETA\n", "A04 AdeArtifactApplier: file content updated");
        check(!Directory.GetFiles(home, "*.tmp").Any(), "A04 AdeArtifactApplier: atomic temp file cleaned up");

        var outsideDir = Path.Combine(root, "apply-outside");
        Directory.CreateDirectory(outsideDir);
        var outside = Path.Combine(outsideDir, "outside.txt");
        File.WriteAllText(outside, "keep");
        var denied = AdeArtifactApplier.Apply(home, "code", outside, "hacked");
        check(!denied.Ok && denied.Message == "code 路径不在 NFStudio 数据目录或文件不存在", "A04 AdeArtifactApplier: outside ref is refused with node type message");
        check(File.ReadAllText(outside) == "keep", "A04 AdeArtifactApplier: refused write leaves outside file untouched");
        check(denied.Path == "" && denied.Diff == "" && denied.Before == "", "A04 AdeArtifactApplier: refused result carries no rollback payload");

        var missing = AdeArtifactApplier.Apply(home, "dataset", Path.Combine(home, "missing.json"), "x");
        check(!missing.Ok && missing.Message.StartsWith("dataset 路径不在"), "A04 AdeArtifactApplier: missing file is refused");
    }

    private static void CoordinatorChecks(Action<bool, string> check, string root)
    {
        var home = Path.Combine(root, "coord-home");
        Directory.CreateDirectory(home);

        // claim: success
        var gw = new FakeGateway();
        gw.ClaimList.Add(new WorkbenchClaimView { Id = "c1", Text = "old claim" });
        var outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "claim", NodeRef = "c1", Text = "new claim", RollbackCount = 2 }, gw);
        check(outcome.Ok && outcome.Rollback is AdeRollbackEntry { Kind: "claim", Before: "old claim", ClaimId: "c1", BlockId: null }, "A04 coordinator claim: ok with rollback entry");
        check(gw.ClaimUpdateCalls == 1 && gw.ClaimId == "c1" && gw.ClaimText == "new claim", "A04 coordinator claim: gateway called with node ref and new text");
        check(outcome.Diff.Contains("- old claim") && outcome.Diff.Contains("+ new claim"), "A04 coordinator claim: diff old -> new");
        check(outcome.Message.Contains("claim patch 已应用：c1") && outcome.Message.Contains("（2）"), "A04 coordinator claim: message carries target and rollback depth");
        check(outcome.RefreshDocument && !outcome.SaveSession, "A04 coordinator claim: refresh document, no session save");

        // claim: missing target / failed update
        gw = new FakeGateway();
        outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "claim", NodeRef = "c1", Text = "new" }, gw);
        check(!outcome.Ok && outcome.Message == "找不到 claim" && outcome.Rollback is null, "A04 coordinator claim: missing target rejected with old copy");
        check(gw.ClaimUpdateCalls == 0 && outcome.Diff == "" && !outcome.RefreshDocument, "A04 coordinator claim: rejected outcome performs no write");
        gw = new FakeGateway();
        gw.ClaimList.Add(new WorkbenchClaimView { Id = "c1", Text = "old" });
        gw.ClaimResult = new AdeApplyResponse(false, "NF-X", "boom");
        outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "claim", NodeRef = "c1", Text = "new" }, gw);
        check(!outcome.Ok && outcome.Message == "claim apply 失败：NF-X boom" && outcome.Rollback is null, "A04 coordinator claim: failure carries core error code/message");

        // annotation: document guard / success / defaults / failure
        gw = new FakeGateway();
        outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "annotation", NodeRef = "a1", Text = "x" }, gw);
        check(!outcome.Ok && outcome.Message == "先选文档" && gw.AnnotationsCalls == 0, "A04 coordinator annotation: requires selected document");
        gw = new FakeGateway();
        gw.AnnotationList.Add(new WorkbenchAnnotationView("a1", "old note", "pending", "quote"));
        outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "annotation", NodeRef = "a1", Text = "new note", DocumentId = "doc1", RollbackCount = 4 }, gw);
        check(outcome.Ok && gw.AnnotationsCalls == 1 && gw.AnnotationsDocument == "doc1", "A04 coordinator annotation: lists annotations for the selected document");
        check(gw.AnnotationUpdateCalls == 1 && gw.AnnotationId == "a1" && gw.AnnotationText == "new note" && gw.AnnotationKind == "quote", "A04 coordinator annotation: update uses target kind");
        check(outcome.Rollback is { Kind: "annotation", Before: "old note", BlockId: "quote", ClaimId: "a1" }, "A04 coordinator annotation: rollback keeps kind + target id");
        check(outcome.Message.Contains("annotation patch 已应用：a1") && outcome.Message.Contains("（4）") && outcome.RefreshDocument, "A04 coordinator annotation: message + document refresh");
        gw = new FakeGateway();
        outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "annotation", NodeRef = "a9", Text = "fresh text", DocumentId = "doc1", RollbackCount = 1 }, gw);
        check(outcome.Ok && gw.AnnotationKind == "evidence" && outcome.Rollback is { Before: "", ClaimId: "a9" }, "A04 coordinator annotation: absent target defaults to evidence + empty before");
        gw = new FakeGateway();
        gw.AnnotationResult = new AdeApplyResponse(false, "NF-Y", "bad");
        outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "annotation", NodeRef = "a1", Text = "x", DocumentId = "doc1" }, gw);
        check(!outcome.Ok && outcome.Message == "annotation apply 失败：NF-Y bad" && outcome.Rollback is null, "A04 coordinator annotation: failure message from gateway");

        // block: guards
        var blocks = new[] { new WorkbenchBlockView("b1", "old block", "paragraph") };
        var blockRequest = new AdeApplyRequest
        {
            NodeType = "block", NodeRef = "b1", Text = "new block", NodeId = "n1", NodeDigest = "dig",
            TaskId = "at_1", GraphDigest = "graph", DataHome = home, PatchId = "pt_a04", RollbackCount = 1, Blocks = blocks,
        };
        gw = new FakeGateway();
        outcome = AdeApplyCoordinator.TryApply(WithDocument(blockRequest, null), gw);
        check(!outcome.Ok && outcome.Message == "先选文档" && gw.BlockUpdateCalls == 0, "A04 coordinator block: requires selected document");
        outcome = AdeApplyCoordinator.TryApply(WithBlocks(WithDocument(blockRequest, "doc1"), Array.Empty<WorkbenchBlockView>()), gw);
        check(!outcome.Ok && outcome.Message == "找不到块正文", "A04 coordinator block: missing block text rejected");
        outcome = AdeApplyCoordinator.TryApply(WithTask(WithDocument(blockRequest, "doc1"), null), gw);
        check(!outcome.Ok && outcome.Message == "ADE 任务缺少 id" && gw.BlockUpdateCalls == 0, "A04 coordinator block: task id required before trace/write");

        // block: success with trace/digest/patch path
        var blockHome = Path.Combine(root, "block-home");
        Directory.CreateDirectory(blockHome);
        gw = new FakeGateway();
        var blockOk = WithDocument(WithHome(blockRequest, blockHome, "pt_a04"), "doc1");
        outcome = AdeApplyCoordinator.TryApply(blockOk, gw);
        var patchPath = Path.Combine(blockHome, "ade", "patches", "pt_a04.json");
        check(outcome.Ok && outcome.Rollback is { Kind: "block", Before: "old block", BlockId: "b1", ClaimId: null, ArtifactPath: null }, "A04 coordinator block: ok with rollback entry");
        check(gw.BlockUpdateCalls == 1 && gw.BlockDocument == "doc1" && gw.BlockId == "b1" && gw.BlockText == "new block", "A04 coordinator block: UpdateBlock called once with doc/ref/text");
        check(outcome.Diff.Contains("- old block") && outcome.Diff.Contains("+ new block"), "A04 coordinator block: diff old -> new");
        check(File.Exists(patchPath), "A04 coordinator block: patch trace written under dataHome/ade/patches");
        var trace = File.Exists(patchPath) ? File.ReadAllText(patchPath) : "";
        check(trace.Contains("nf-artifact-patch/1") && trace.Contains("pt_a04") && trace.Contains("at_1"), "A04 coordinator block: trace carries schema, patch id and task id");
        check(outcome.Message.Contains("patch 已应用：b1") && outcome.Message.Contains("（1）") && outcome.Message.Contains(patchPath), "A04 coordinator block: message carries ref, depth and patch path");
        check(outcome.RefreshDocument && !outcome.SaveSession, "A04 coordinator block: refresh document after write");

        // block: failed update keeps old flow (trace written first, no rollback/refresh)
        var failHome = Path.Combine(root, "block-fail-home");
        Directory.CreateDirectory(failHome);
        gw = new FakeGateway();
        gw.BlockResult = new AdeApplyResponse(false, "NF-Z", "denied");
        outcome = AdeApplyCoordinator.TryApply(WithDocument(WithHome(blockRequest, failHome, "pt_fail"), "doc1"), gw);
        check(!outcome.Ok && outcome.Message == "apply 失败：NF-Z denied" && outcome.Rollback is null && !outcome.RefreshDocument, "A04 coordinator block: failed update returns error and no rollback");
        check(File.Exists(Path.Combine(failHome, "ade", "patches", "pt_fail.json")), "A04 coordinator block: patch trace still written before failed update");

        // block: generated patch id (Ticks hex padded to 16) must not throw
        var genHome = Path.Combine(root, "block-generated-home");
        Directory.CreateDirectory(genHome);
        gw = new FakeGateway();
        outcome = AdeApplyCoordinator.TryApply(WithDocument(WithHome(blockRequest, genHome, null), "doc1"), gw);
        var generatedDir = Path.Combine(genHome, "ade", "patches");
        var generated = Directory.Exists(generatedDir) ? Directory.GetFiles(generatedDir, "pt_*.json") : Array.Empty<string>();
        check(outcome.Ok && generated.Length == 1 && Path.GetFileNameWithoutExtension(generated[0]).Length == 19, "A04 coordinator block: generated pt_ id is 16 hex chars and does not throw");

        // artifact branch via coordinator (dataset/code share it)
        var artifactHome = Path.Combine(root, "coord-artifact-home");
        Directory.CreateDirectory(artifactHome);
        var artFile = Path.Combine(artifactHome, "deck.md");
        File.WriteAllText(artFile, "old art");
        gw = new FakeGateway();
        outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "dataset", NodeRef = artFile, Text = "new art", DataHome = artifactHome, RollbackCount = 3 }, gw);
        check(outcome.Ok && outcome.Rollback is { Kind: "artifact", Before: "old art" } && outcome.Rollback.ArtifactPath == Path.GetFullPath(artFile), "A04 coordinator dataset: artifact rollback carries path/before");
        check(File.ReadAllText(artFile) == "new art" && outcome.Diff.Contains("- old art") && outcome.Diff.Contains("+ new art"), "A04 coordinator dataset: file written and diff returned");
        check(outcome.Message.StartsWith("dataset patch 已应用：") && outcome.Message.Contains("（3）"), "A04 coordinator dataset: message uses node type and depth");
        check(outcome.SaveSession && !outcome.RefreshDocument && gw.BlockUpdateCalls == 0 && gw.ClaimUpdateCalls == 0, "A04 coordinator dataset: saves session without touching IADE gateway");

        var missingFile = Path.Combine(artifactHome, "missing.json");
        outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "code", NodeRef = missingFile, Text = "x", DataHome = artifactHome, RollbackCount = 1 }, gw);
        check(!outcome.Ok && outcome.Message == "code 路径不在 NFStudio 数据目录或文件不存在" && outcome.Rollback is null, "A04 coordinator code: missing/outside ref rejected with typed message");

        // unsupported node type
        outcome = AdeApplyCoordinator.TryApply(new AdeApplyRequest { NodeType = "mystery", NodeRef = "x", Text = "y" }, new FakeGateway());
        check(!outcome.Ok && outcome.Message == AdeApplyCoordinator.UnsupportedMessage && outcome.Rollback is null && outcome.Diff == "", "A04 coordinator: unsupported node type rejected");

        var rejected = AdeApplyOutcome.Reject("nope");
        check(!rejected.Ok && rejected.Message == "nope" && rejected.Rollback is null && rejected.Diff == "" && !rejected.RefreshDocument && !rejected.SaveSession, "A04 AdeApplyOutcome: Reject carries message only");
    }

    private static AdeApplyRequest WithDocument(AdeApplyRequest request, string? documentId) => new()
    {
        NodeId = request.NodeId, NodeType = request.NodeType, NodeRef = request.NodeRef, NodeDigest = request.NodeDigest,
        Text = request.Text, DocumentId = documentId, Blocks = request.Blocks, TaskId = request.TaskId,
        GraphDigest = request.GraphDigest, DataHome = request.DataHome, RollbackCount = request.RollbackCount, PatchId = request.PatchId,
    };

    private static AdeApplyRequest WithBlocks(AdeApplyRequest request, IReadOnlyList<WorkbenchBlockView> blocks) => new()
    {
        NodeId = request.NodeId, NodeType = request.NodeType, NodeRef = request.NodeRef, NodeDigest = request.NodeDigest,
        Text = request.Text, DocumentId = request.DocumentId, Blocks = blocks, TaskId = request.TaskId,
        GraphDigest = request.GraphDigest, DataHome = request.DataHome, RollbackCount = request.RollbackCount, PatchId = request.PatchId,
    };

    private static AdeApplyRequest WithTask(AdeApplyRequest request, string? taskId) => new()
    {
        NodeId = request.NodeId, NodeType = request.NodeType, NodeRef = request.NodeRef, NodeDigest = request.NodeDigest,
        Text = request.Text, DocumentId = request.DocumentId, Blocks = request.Blocks, TaskId = taskId,
        GraphDigest = request.GraphDigest, DataHome = request.DataHome, RollbackCount = request.RollbackCount, PatchId = request.PatchId,
    };

    private static AdeApplyRequest WithHome(AdeApplyRequest request, string dataHome, string? patchId) => new()
    {
        NodeId = request.NodeId, NodeType = request.NodeType, NodeRef = request.NodeRef, NodeDigest = request.NodeDigest,
        Text = request.Text, DocumentId = request.DocumentId, Blocks = request.Blocks, TaskId = request.TaskId,
        GraphDigest = request.GraphDigest, DataHome = dataHome, RollbackCount = request.RollbackCount, PatchId = patchId,
    };

    private static void NodeDraftChecks(Action<bool, string> check, string root)
    {
        var node = new AdeGraphNode("a", "block", "Same", "b1", "revision", 0);
        var draft = new AdeNodeDraft(node, "document", "graph", "before", "draft");
        check(draft.Matches(node, "document", "graph"), "same target and revision");
        check(!draft.Matches(node with { NodeId = "b" }, "document", "graph")
            && !draft.Matches(node with { Ref = "b2" }, "document", "graph")
            && !draft.Matches(node with { Digest = "other" }, "document", "graph")
            && !draft.Matches(node, "other", "graph") && !draft.Matches(node, "document", "other"),
            "same label cannot redirect a draft");
        check(AdeNodeDraft.EditedText("a\nb", "a\rb") == "a\nb", "TextBox CR is not a content change");
        var gw = new FakeGateway();
        var changed = new AdeApplyRequest { NodeType = "block", DocumentId = "document", NodeRef = "b1", ExpectedText = draft.Before,
            Blocks = new[] { new WorkbenchBlockView("b1", "external edit", "paragraph") }, TaskId = "task", DataHome = root };
        check(!AdeApplyCoordinator.TryApply(changed, gw).Ok && gw.BlockUpdateCalls == 0, "stale block refused before write");
        var missing = new AdeApplyRequest { NodeType = "annotation", DocumentId = "document", NodeRef = "missing", ExpectedText = "" };
        check(!AdeApplyCoordinator.TryApply(missing, gw).Ok && gw.AnnotationUpdateCalls == 0, "vanished annotation refused");
        var file = Path.Combine(root, "changed.txt");
        File.WriteAllText(file, "another window");
        check(!AdeArtifactApplier.Apply(root, "code", file, "mine", "before").Ok &&
            File.ReadAllText(file) == "another window", "changed attachment not overwritten");
        var binary = Path.Combine(root, "binary.dat");
        File.WriteAllBytes(binary, new byte[] { 0, 3 });
        check(AdeNodeDraft.ReadText(root, binary) == null, "binary preview blocked");
        var big = Path.Combine(root, "large.txt");
        File.WriteAllText(big, new string('a', 262145));
        check(AdeNodeDraft.ReadText(root, big) == null, "large preview blocked");
        var store = new NodeCanvasPositionStore(root);
        var manual = new Dictionary<string, NodeCanvasPoint> { ["a"] = new(-2, 45000) };
        check(store.Save("A", manual) && store.Save("B", manual) && store.Save("A", new Dictionary<string, NodeCanvasPoint>()),
            "scoped layout reset succeeds");
        check(store.Load("A").Count == 0 && store.Load("B")["a"] == new NodeCanvasPoint(0, 20000), "B survives reset A");
        var invalid = new NodeCanvasPositionStore(Path.Combine(root, "future"));
        File.WriteAllText(invalid.Path, "{}broken");
        check(!invalid.Save("A", manual) && File.ReadAllText(invalid.Path) == "{}broken", "failed save preserves unreadable layout");
    }

    private static void NodeBatchChecks(Action<bool, string> check, string root)
    {
        var steps = new[] { "first", "missing", "third", "child" }.Select(id =>
            new AdeNodeDraft(new AdeGraphNode(id, "artifact", "same", Path.Combine(root, id + ".txt"), "rev", 0),
                "doc", "graph", "before", "new-" + id)).ToList();
        var edges = new[] { new WorkbenchGraphEdgeView("child", "missing", "derived_from") };
        foreach (var step in steps.Where(s => s.Node.NodeId != "missing")) File.WriteAllText(step.Node.Ref, step.Before);
        var attempted = new List<string>();
        AdeApplyOutcome Apply(AdeNodeDraft draft)
        {
            attempted.Add(draft.Node.NodeId);
            return AdeApplyCoordinator.TryApply(new AdeApplyRequest { DataHome = root, NodeType = draft.Node.Type,
                NodeRef = draft.Node.Ref, Text = draft.Text, ExpectedText = draft.Before }, new FakeGateway());
        }
        var results = AdeStepRunner.Run(steps, edges, Apply);
        var retry = results.Where(r => !r.Outcome.Ok).Select(r => r.Draft).ToArray();
        check(attempted.SequenceEqual(new[] { "first", "missing", "third" }) && results.Count(r => r.Outcome.Rollback != null) == 2,
            "partial batch continues independent steps and blocks dependent child");
        check(retry.SequenceEqual(new[] { steps[1], steps[3] }) && retry[0].Text == "new-missing", "only failed drafts retained");
        File.WriteAllText(steps[1].Node.Ref, steps[1].Before);
        attempted.Clear();
        check(AdeStepRunner.Run(retry, edges, Apply).All(r => r.Outcome.Ok) &&
            attempted.SequenceEqual(new[] { "missing", "child" }), "retry never repeats successful writes");
        var error = AdeStepRunner.Run(steps, edges, _ => throw new IOException("read failed"));
        check(error.Count == steps.Count && error.All(r => !r.Outcome.Ok), "IO exception keeps every pending item");
    }

    private sealed class FakeGateway : IAdeApplyGateway
    {
        public List<WorkbenchClaimView> ClaimList { get; } = new();
        public List<WorkbenchAnnotationView> AnnotationList { get; } = new();
        public AdeApplyResponse ClaimResult { get; set; } = new(true);
        public AdeApplyResponse AnnotationResult { get; set; } = new(true);
        public AdeApplyResponse BlockResult { get; set; } = new(true);
        public int AnnotationsCalls { get; private set; }
        public string? AnnotationsDocument { get; private set; }
        public int ClaimUpdateCalls { get; private set; }
        public string? ClaimId { get; private set; }
        public string? ClaimText { get; private set; }
        public int AnnotationUpdateCalls { get; private set; }
        public string? AnnotationId { get; private set; }
        public string? AnnotationText { get; private set; }
        public string? AnnotationKind { get; private set; }
        public int BlockUpdateCalls { get; private set; }
        public string? BlockDocument { get; private set; }
        public string? BlockId { get; private set; }
        public string? BlockText { get; private set; }

        public IReadOnlyList<WorkbenchClaimView> Claims() => ClaimList;

        public IReadOnlyList<WorkbenchAnnotationView> Annotations(string documentId)
        {
            AnnotationsCalls++;
            AnnotationsDocument = documentId;
            return AnnotationList;
        }

        public AdeApplyResponse ClaimUpdate(string id, string text)
        {
            ClaimUpdateCalls++;
            ClaimId = id;
            ClaimText = text;
            return ClaimResult;
        }

        public AdeApplyResponse UpdateAnnotation(string id, string text, string kind)
        {
            AnnotationUpdateCalls++;
            AnnotationId = id;
            AnnotationText = text;
            AnnotationKind = kind;
            return AnnotationResult;
        }

        public AdeApplyResponse UpdateBlock(string documentId, string blockId, string text)
        {
            BlockUpdateCalls++;
            BlockDocument = documentId;
            BlockId = blockId;
            BlockText = text;
            return BlockResult;
        }
    }
}
