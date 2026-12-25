using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.AssemblyView;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：AssemblyViewPage typed view / parser / 文本语义 / ViewModel 单测（不依赖 core/UI）。</summary>
internal static class AssemblyViewViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            ShowViews(check);
            SelectionViews(check);
            DiffViews(check);
            OperationViews(check);
            TextAndTruthSemantics(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "AssemblyViewViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        if (node is JsonValue v && v.TryGetValue<string>(out var s)) return s ?? "";
        return node.ToJsonString();
    }

    private static bool LegacyTruth(JsonNode? node)
    {
        if (node is not JsonValue v) return false;
        if (v.TryGetValue<bool>(out var b)) return b;
        if (v.TryGetValue<string>(out var s)) return string.Equals(s, "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    private static bool Throws<T>(Action action) where T : Exception
    {
        try { action(); return false; }
        catch (T) { return true; }
    }

    private const string ShowJson = """
        {
          "schema":"nf-assembly-view/1",
          "id":"av_0123456789abcdef",
          "order_id":"po_wsb-0001",
          "title":"装配视图",
          "view_digest":"digest-0123456789abcdef-ABCD",
          "summary":{"nodes":5,"stages":5,"available":3,"missing":2,"missing_ids":["delivery:not_available"],"states":{"available":2,"modified":1,"stale":0,"not_available":2}},
          "stages":[
            {"kind":"input","label":"输入槽","nodes":[
              {"id":"input:SLT-01","state":"available","title":"简报","digest":"abcdef0123456789abcdef0123456789","path":"brief.txt"},
              {"id":"input:SLT-02","state":"modified","title":null,"digest":"short","path":7},
              "skip-node",
              null
            ]},
            {"kind":"recipe","label":"做法","nodes":[{"id":"recipe:rcp-demo@1.0.0","state":"available","title":"做法","digest":""}]},
            "skip-stage",
            {"kind":"run","label":"运行","nodes":[{"id":"run:r1","state":"available","title":"运行","digest":"1234567890123456"}]},
            {"kind":"artifact","label":"产物","nodes":[{"id":"artifact:result.md","state":"available","title":"产物","digest":"12345678901234567"}]},
            {"kind":"delivery","label":"交付","nodes":[{"id":"delivery:not_available","state":"not_available","title":"交付","digest":""}]},
            {"label":"无 kind","nodes":[]}
          ],
          "missing":[
            {"stage":"delivery","node_id":"delivery:not_available","reason":"no_delivery_acceptance_for_order"},
            null,
            {"stage":"artifact","node_id":"artifact:missing"}
          ],
          "reasons":["no_delivery_acceptance_for_order"]
        }
        """;

    private static void ShowViews(Action<bool, string> check)
    {
        var response = Resp(ShowJson);
        var view = AssemblyViewViewParser.Show(response);
        check(view is not null, "show parsed");
        if (view is null) return;
        var legacy = response.Result as JsonObject;
        var legacySummary = legacy?["summary"]?.ToJsonString() ?? "";
        check(legacySummary.Length > 0, "legacy summary available for comparison");
        Eq(check, view.SummaryText, legacySummary, "show summary text equals legacy compact JSON text");
        check(view.Id == "av_0123456789abcdef" && view.ViewDigest == "digest-0123456789abcdef-ABCD" &&
              view.SummaryAvailable == "3" && view.SummaryMissing == "2", "show top-level fields");
        check(view.Stages.Count == 6, "show stages keep only object entries");
        check(view.Missing.Count == 2, "show missing skips JSON null entries");

        var input = view.Stages[0];
        check(input.Kind == "input" && input.Label == "输入槽" && input.Nodes.Count == 2,
            "show first stage kind/label and object-only nodes");
        var n0 = input.Nodes[0];
        check(n0.Id == "input:SLT-01" && n0.State == "available" && n0.Title == "简报" &&
              n0.Digest == "abcdef0123456789abcdef0123456789", "show first node fields");
        var n1 = input.Nodes[1];
        check(n1.Id == "input:SLT-02" && n1.State == "modified" && n1.Title == "" && n1.Digest == "short",
            "show null title empty and short digest text");
        check(view.FirstNode == n0, "show FirstNode is first node of first stage");
        check(view.Stages[1].Kind == "recipe" && view.Stages[1].Nodes[0].Digest == "", "show empty digest stays empty");
        check(view.Stages[2].Kind == "run" && view.Stages[2].Nodes[0].Digest == "1234567890123456",
            "show digest length 16 untouched");
        check(view.Stages[3].Kind == "artifact" && view.Stages[3].Nodes[0].Digest == "12345678901234567",
            "show digest longer than 16 kept whole for page truncation");
        check(view.Stages[4].Kind == "delivery" && view.Stages[4].Nodes[0].State == "not_available" &&
              view.Stages[4].Nodes[0].Digest == "", "show not_available node");
        check(view.Stages[5].Kind == "" && view.Stages[5].Label == "无 kind" && view.Stages[5].Nodes.Count == 0,
            "show stage without kind yields empty kind");

        var m0 = view.Missing[0];
        check(m0.Stage == "delivery" && m0.NodeId == "delivery:not_available" &&
              m0.Reason == "no_delivery_acceptance_for_order", "show missing first entry");
        check(view.Missing[1].Stage == "artifact" && view.Missing[1].NodeId == "artifact:missing" &&
              view.Missing[1].Reason == "", "show missing entry without reason defaults empty");

        var sparse = AssemblyViewViewParser.Show(Resp("{\"id\":\"av\",\"view_digest\":\"vd\"}"));
        check(sparse is not null && sparse.Id == "av" && sparse.ViewDigest == "vd" &&
              sparse.Stages.Count == 0 && sparse.Missing.Count == 0 && sparse.FirstNode is null &&
              sparse.SummaryText == "" && sparse.SummaryAvailable == "" && sparse.SummaryMissing == "",
            "show missing arrays/summary default empty");
        var odd = AssemblyViewViewParser.Show(Resp("{\"stages\":\"no\",\"missing\":\"no\",\"summary\":\"raw\"}"));
        check(odd is not null && odd.Stages.Count == 0 && odd.Missing.Count == 0 &&
              odd.SummaryText == "raw" && odd.SummaryAvailable == "" && odd.SummaryMissing == "",
            "show non-array sections and scalar summary tolerate as empty");
        check(AssemblyViewViewParser.Show(Resp("[]")) is null, "show non-object root returns null");
        check(AssemblyViewViewParser.Show(Resp("\"text\"")) is null, "show string root returns null");
        check(AssemblyViewViewParser.Show(Resp("null")) is null, "show JSON null root returns null");
        check(AssemblyViewViewParser.Show(new CoreResponse(true, 0, null, null)) is null, "show null Result returns null");
    }

    private const string SelectionJson = """
        {
          "schema":"nf-assembly-view-selection/1",
          "view_id":"av_0123456789abcdef",
          "view_digest":"digest-0123456789abcdef-ABCD",
          "order_id":"po_wsb-0001",
          "order_digest":"order-digest-XYZ",
          "node_id":"artifact:result.md",
          "node_digest":"node-digest-ABC",
          "selection":{"node_id":"artifact:result.md","digest":"node-digest-ABC","node_digest":"node-digest-ABC","view_digest":"digest-0123456789abcdef-ABCD","view_id":"av_0123456789abcdef","detail_digest":"detail-digest-ABC","preview_digest":"node-digest-ABC","diff_digest":"diff-digest-DEF"},
          "detail":{
            "id":"artifact:result.md","kind":"artifact","title":"结果","state":"available","digest":"node-digest-ABC",
            "bytes":123,"media_type":"text/markdown","order_id":"po_wsb-0001","order_digest":"order-digest-XYZ","view_digest":"digest-0123456789abcdef-ABCD",
            "actions":[
              {"action":"view","available":true,"why":"read_only","input_template":{"op":"assembly-view-select","node_id":"artifact:result.md"}},
              {"action":"execute","available":true,"why":"gate_ok","input_template":{"op":"assembly-view-execute","confirm":true,"reason":"<non-empty reason>"}},
              {"action":"rollback","available":"TRUE","why":"no_v6_47_applied_action_for_node_no_snapshot","input_template":{"op":"action-undo","note":"requires existing V6-47 applied action targeting this node path"}},
              {"action":"rollback-2","available":"false","why":null,"input_template":"hello"},
              {"action":"odd","available":1,"why":{"a":1},"input_template":null},
              "skip-action",
              null
            ],
            "links":[{"rel":"task","to":"tk_1"}]
          },
          "preview":{"media_type":"text/markdown","content":"# result\nbody","truncated":false,"chars":12,"digest":"node-digest-ABC"},
          "diff":{"available":true,"kind":"deterministic_line_diff","same":false,"summary":"+1 -1","added":1,"removed":1,"digest":"diff-digest-DEF","lines":[{"op":" ","text":"same"},null,{"op":"-","text":"old"},{"op":"+","text":"new"}],"truncated":false}
        }
        """;

    private static void SelectionViews(Action<bool, string> check)
    {
        var response = Resp(SelectionJson);
        var selection = AssemblyViewViewParser.Select(response);
        check(selection is not null, "select parsed");
        if (selection is null) return;
        var legacy = response.Result as JsonObject;
        var legacyDetail = legacy?["detail"]?.ToJsonString() ?? "";
        check(legacyDetail.Length > 0, "legacy detail available for comparison");
        Eq(check, selection.Detail.Text, legacyDetail, "select detail text equals legacy compact JSON text");
        check(selection.ViewDigest == "digest-0123456789abcdef-ABCD" && selection.NodeId == "artifact:result.md" &&
              selection.NodeDigest == "node-digest-ABC" && selection.DetailDigest == "detail-digest-ABC" &&
              selection.DiffDigest == "diff-digest-DEF", "select top-level and selection digests");
        Eq(check, selection.PreviewContent, "# result\nbody", "select preview content");

        var actions = selection.Detail.Actions;
        check(actions.Count == 5, "select actions keep only object entries");
        var viewAction = actions[0];
        check(viewAction.Action == "view" && viewAction.Available == "true" && viewAction.AvailableTruth &&
              viewAction.Why == "read_only", "select view action fields");
        var legacyActions = legacy?["detail"]?["actions"] as JsonArray;
        check(legacyActions is not null && legacyActions.Count == 7, "legacy action array available for comparison");
        if (legacyActions is not null)
        {
            for (var i = 0; i < 5; i++)
            {
                var la = legacyActions[i] as JsonObject;
                var ta = actions[i];
                Eq(check, ta.Action, LegacyS(la?["action"]), "action text equals legacy S " + i);
                Eq(check, ta.Available, LegacyS(la?["available"]), "action available text equals legacy S " + i);
                Eq(check, ta.AvailableTruth.ToString(), LegacyTruth(la?["available"]).ToString(),
                    "action available truth equals legacy Truth " + i);
                Eq(check, ta.Why, LegacyS(la?["why"]), "action why equals legacy S " + i);
                Eq(check, ta.InputTemplate, la?["input_template"]?.ToJsonString() ?? "",
                    "action input_template equals legacy ToJsonString " + i);
            }
        }
        check(actions[2].Available == "TRUE" && actions[2].AvailableTruth, "action string TRUE truth is true");
        check(actions[3].Available == "false" && !actions[3].AvailableTruth && actions[3].Why == "" &&
              actions[3].InputTemplate == "\"hello\"", "action false string / null why / JSON string template");
        check(actions[4].Available == "1" && !actions[4].AvailableTruth && actions[4].Why == "{\"a\":1}" &&
              actions[4].InputTemplate == "", "action numeric available truth false / object why / null template empty");

        var diff = selection.Diff;
        check(diff is not null, "select diff parsed");
        if (diff is null) return;
        check(diff.Available == "true" && diff.Kind == "deterministic_line_diff" && diff.Digest == "diff-digest-DEF" &&
              diff.Summary == "+1 -1" && diff.Reason == "", "select diff header fields");
        check(diff.Lines.Count == 3, "select diff lines skip JSON null entries");
        check(diff.Lines[0].Op == " " && diff.Lines[0].Text == "same" &&
              diff.Lines[1].Op == "-" && diff.Lines[1].Text == "old" &&
              diff.Lines[2].Op == "+" && diff.Lines[2].Text == "new", "select diff line fields");

        var empty = AssemblyViewViewParser.Select(Resp("{\"selection\":null,\"detail\":null,\"preview\":null,\"diff\":null}"));
        check(empty is not null && empty.ViewDigest == "" && empty.NodeId == "" && empty.NodeDigest == "" &&
              empty.DetailDigest == "" && empty.DiffDigest == "" && empty.Detail.Text == "" &&
              empty.Detail.Actions.Count == 0 && empty.PreviewContent == "" && empty.Diff is null,
            "select absent/null nested fields default empty");
        var rawDetail = AssemblyViewViewParser.Select(Resp("{\"detail\":\"raw\"}"));
        check(rawDetail is not null && rawDetail.Detail.Text == "\"raw\"" && rawDetail.Detail.Actions.Count == 0,
            "select scalar detail text keeps compact JSON and has no actions");
        check(AssemblyViewViewParser.Select(Resp("[]")) is null, "select non-object root returns null");
        check(AssemblyViewViewParser.Select(Resp("null")) is null, "select JSON null root returns null");
    }

    private static void DiffViews(Action<bool, string> check)
    {
        var unavailable = AssemblyViewViewParser.Select(Resp("""
            {"view_digest":"vd","node_id":"n","node_digest":"nd",
             "selection":{"detail_digest":"dd","diff_digest":"df"},
             "detail":{"actions":[{"action":"rollback","available":false,"why":"no_v6_47_applied_action_for_node_no_snapshot","input_template":null}]},
             "preview":{"content":""},
             "diff":{"available":false,"kind":"none","digest":"nd","reason":"no_baseline_given_use_against_node_id"}}
            """));
        check(unavailable is not null && unavailable.Diff is not null, "unavailable diff parsed");
        if (unavailable?.Diff is { } diff)
        {
            check(diff.Available == "false" && diff.Kind == "none" && diff.Digest == "nd" &&
                  diff.Summary == "" && diff.Reason == "no_baseline_given_use_against_node_id" && diff.Lines.Count == 0,
                "unavailable diff fields and empty lines");
        }
        check(unavailable is not null && unavailable.Detail.Actions.Count == 1 &&
              !unavailable.Detail.Actions[0].AvailableTruth && unavailable.Detail.Actions[0].InputTemplate == "",
            "unavailable rollback action truth false and null template empty");

        var nullDiff = AssemblyViewViewParser.Select(Resp("{\"diff\":null}"));
        check(nullDiff is not null && nullDiff.Diff is null, "select JSON null diff yields null view");
        var scalarDiff = AssemblyViewViewParser.Select(Resp("{\"diff\":\"raw\"}"));
        check(scalarDiff is not null && scalarDiff.Diff is null, "select non-object diff yields null view");
        var noLines = AssemblyViewViewParser.Select(Resp("{\"diff\":{\"available\":true,\"lines\":\"no\"}}"));
        check(noLines is not null && noLines.Diff is not null && noLines.Diff.Lines.Count == 0,
            "diff non-array lines are empty");

        var directRoot = AssemblyViewText.Root(Resp("{\"diff\":{\"available\":true,\"kind\":\"k\",\"digest\":\"d\",\"summary\":\"s\",\"reason\":\"r\",\"lines\":[{\"op\":\"!\",\"text\":\"t\"}]}}"));
        var directEl = directRoot is { } dr ? AssemblyViewText.Object(dr, "diff") : null;
        check(directEl is not null, "direct diff element available");
        if (directEl is { } de)
        {
            var direct = AssemblyViewViewParser.Diff(de);
            check(direct.Available == "true" && direct.Kind == "k" && direct.Digest == "d" &&
                  direct.Summary == "s" && direct.Reason == "r" && direct.Lines.Count == 1 &&
                  direct.Lines[0].Op == "!" && direct.Lines[0].Text == "t", "direct diff parser fields");
        }
    }

    private const string SubmitTaskJson = """
        {
          "schema":"nf-assembly-view-operation/1","action":"submit-task","ok":true,"already":true,"changed":false,
          "view_id":"av_0123456789abcdef","view_digest":"view-digest-XYZ","order_id":"po","node_id":"input:SLT-01","node_digest":"nd",
          "task_id":"tk_01","task_digest":"td_01","task":{"id":"tk_01"},"link_id":"avl_01","link_digest":"ld_01",
          "link_path":"assembly-view/links/tk_01.json","link":{"id":"avl_01"}
        }
        """;

    private static void OperationViews(Action<bool, string> check)
    {
        var submit = AssemblyViewViewParser.SubmitTask(Resp(SubmitTaskJson));
        check(submit is not null, "submit-task parsed");
        if (submit is not null)
        {
            check(submit.TaskId == "tk_01" && submit.TaskDigest == "td_01" &&
                  submit.LinkPath == "assembly-view/links/tk_01.json" && submit.Already == "true",
                "submit-task fields with S text already");
        }
        var execute = AssemblyViewViewParser.Execute(Resp("""
            {"schema":"nf-assembly-view-operation/1","action":"execute","ok":true,"changed":true,
             "gate_action":"artifact-accept","gate_record":{"id":"hc_01","already":false},"record_id":"hc_01","already":false}
            """));
        check(execute is not null, "execute parsed");
        if (execute is not null)
        {
            check(execute.GateAction == "artifact-accept" && execute.RecordId == "hc_01" && execute.Already == "false",
                "execute fields with S text already");
        }
        var nullRecord = AssemblyViewViewParser.Execute(Resp("{\"record_id\":null,\"already\":\"TRUE\"}"));
        check(nullRecord is not null && nullRecord.RecordId == "" && nullRecord.Already == "TRUE",
            "execute null record empty and already is S text not truth");
        var sparseSubmit = AssemblyViewViewParser.SubmitTask(Resp("{}"));
        check(sparseSubmit is not null && sparseSubmit.TaskId == "" && sparseSubmit.TaskDigest == "" &&
              sparseSubmit.LinkPath == "" && sparseSubmit.Already == "", "submit-task missing fields default empty");
        check(AssemblyViewViewParser.SubmitTask(Resp("[]")) is null, "submit-task non-object root returns null");
        check(AssemblyViewViewParser.Execute(Resp("null")) is null, "execute JSON null root returns null");
        check(AssemblyViewViewParser.SubmitTask(new CoreResponse(true, 0, null, null)) is null, "submit-task null Result returns null");
        check(AssemblyViewViewParser.Execute(new CoreResponse(false, 1, null, null)) is null, "execute null Result returns null");
    }

    private static void TextAndTruthSemantics(Action<bool, string> check)
    {
        var response = Resp("""
            {"s":"hi","n":3,"b":true,"o":{"a":1},"a":[1,2],"z":null,"empty":""}
            """);
        var element = JsonSerializer.SerializeToElement(response.Result);
        var legacy = response.Result as JsonObject;
        check(legacy is not null, "legacy object available for text comparison");
        foreach (var name in new[] { "s", "n", "b", "o", "a", "z", "empty", "missing" })
            Eq(check, AssemblyViewText.Text(element, name), LegacyS(legacy?[name]), "Text equals legacy S for " + name);
        Eq(check, AssemblyViewText.Text((JsonElement?)null), "", "Text null element empty");
        check(AssemblyViewText.Property(element, "missing") is null, "Property missing returns null");
        Eq(check, AssemblyViewText.Text(new JsonElement()), "", "Text default JsonElement empty");

        foreach (var name in new[] { "s", "n", "b", "o", "a", "z", "empty", "missing" })
            Eq(check, AssemblyViewText.Compact(element, name), legacy?[name]?.ToJsonString() ?? "",
                "Compact equals legacy ToJsonString for " + name);
        Eq(check, AssemblyViewText.Compact((JsonElement?)null), "", "Compact null element empty");

        var truthNode = JsonNode.Parse("""
            {"t":true,"f":false,"st":"true","ST":"TRUE","sf":"false","n":1,"s":"1","z":null,"o":{},"a":[]}
            """);
        var truthEl = JsonSerializer.SerializeToElement(truthNode);
        var truthObj = truthNode as JsonObject;
        foreach (var name in new[] { "t", "f", "st", "ST", "sf", "n", "s", "z", "o", "a", "missing" })
            Eq(check, AssemblyViewText.Truth(truthEl, name).ToString(), LegacyTruth(truthObj?[name]).ToString(),
                "Truth equals legacy Truth for " + name);
        check(AssemblyViewText.Truth((JsonElement?)null) == false, "Truth null element false");
        check(AssemblyViewText.Object(truthEl, "o") is not null && AssemblyViewText.Object(truthEl, "a") is null,
            "Object only returns JSON objects");
        check(AssemblyViewText.ObjectItems(truthEl, "a").Count == 0, "ObjectItems non-object array elements skipped");
    }

    private const string ViewModelSelectionJson = """
        {"view_digest":"digest-0123456789abcdef-ABCD","node_id":"n1","node_digest":"nd1",
         "selection":{"detail_digest":"dd1","diff_digest":"df1"},
         "detail":{"actions":[{"action":"execute","available":true,"why":"gate_ok","input_template":{"op":"x"}}]},
         "preview":{"content":"p"},"diff":{"available":false,"kind":"none","digest":"nd1","reason":"no_baseline_given_use_against_node_id"}}
        """;

    private static void ViewModelState(Action<bool, string> check)
    {
        var view = AssemblyViewViewParser.Show(Resp(ShowJson));
        var selection = AssemblyViewViewParser.Select(Resp(ViewModelSelectionJson));
        check(view is not null && selection is not null, "view model fixtures parsed");
        if (view is null || selection is null) return;

        var vm = new AssemblyViewPageViewModel();
        check(vm.Order == "" && vm.ViewDigest == "" && vm.SelectedId == "" && vm.View is null &&
              vm.Selection is null && !vm.Loading, "view model initial empty");
        vm.SetOrder("po_wsb-0001");
        check(vm.Order == "po_wsb-0001", "view model SetOrder");
        vm.SetOrder(null);
        check(vm.Order == "", "view model SetOrder null empty");

        vm.BeginLoading();
        check(vm.Loading, "view model BeginLoading");
        vm.EndLoading();
        check(!vm.Loading, "view model EndLoading");

        vm.AcceptView(view);
        check(ReferenceEquals(vm.View, view) && vm.ViewDigest == view.ViewDigest &&
              vm.SelectedId == "" && vm.Selection is null, "view model AcceptView sets view and resets selection");
        check(!vm.IsCurrentSelection("n1"), "view model no current selection before accept");

        vm.AcceptSelection("n1", selection);
        check(vm.SelectedId == "n1" && ReferenceEquals(vm.Selection, selection), "view model AcceptSelection sets id/selection");
        check(vm.IsCurrentSelection("n1"), "view model current selection requires same id and digest");
        check(!vm.IsCurrentSelection("other"), "view model current selection rejects other id");
        var execute = vm.Action("execute");
        check(execute is not null && execute.Action == "execute", "view model Action finds execute");
        check(vm.Action("rollback") is null, "view model Action missing returns null");

        vm.DropSelection();
        check(vm.Selection is null && vm.SelectedId == "n1", "view model DropSelection keeps selected id");
        check(!vm.IsCurrentSelection("n1") && vm.Action("execute") is null, "view model dropped selection not current and no action");

        vm.AcceptSelection("n1", selection);
        vm.AcceptView(view);
        check(vm.Selection is null && vm.SelectedId == "", "view model AcceptView resets previous selection again");

        check(Throws<ArgumentNullException>(() => vm.AcceptView(null!)), "view model AcceptView rejects null");
        check(Throws<ArgumentNullException>(() => vm.AcceptSelection("n1", null!)), "view model AcceptSelection rejects null");

        vm.AcceptSelection("n1", selection);
        vm.ClearView();
        check(vm.View is null && vm.ViewDigest == "" && vm.Selection is null && vm.SelectedId == "",
            "view model ClearView resets view and selection");
    }
}
