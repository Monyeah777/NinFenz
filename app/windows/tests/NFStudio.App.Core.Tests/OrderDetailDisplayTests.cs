using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02/A-03 详情页展示映射与辅助面板解析测试（typed view → 旧页面文案/列表，不依赖 core/UI）。</summary>
internal static class OrderDetailDisplayTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            DetailDisplay(check);
            DryRun(check);
            CanBuild(check);
            Explain(check);
            ParamForm(check);
            Repro(check);
            Lock(check);
            PageFlow(check);
            UxStatesTests.Run(check);
        }
        catch (Exception ex)
        {
            check(false, "OrderDetailDisplayTests crashed: " + ex.Message);
        }
    }

    private static JsonObject Json(string text) => JsonNode.Parse(text) as JsonObject ?? throw new InvalidOperationException("bad test json");

    private static void DetailDisplay(Action<bool, string> check)
    {
        var view = OrderTestData.View("released", o =>
        {
            o["release_digest"] = new string('d', 64);
            o["inputs"] = new JsonArray { new JsonObject { ["slot"] = "s1", ["uri"] = "file:///a.md", ["digest"] = new string('a', 64), ["kind"] = "file" } };
            o["recipe"] = new JsonObject { ["id"] = "rc_1", ["version"] = "1.0.0", ["digest"] = new string('b', 64) };
            o["targets"] = new JsonArray { new JsonObject { ["form"] = "longform", ["format"] = "docx", ["profile"] = "default", ["required"] = true } };
            o["gates"] = new JsonArray { new JsonObject { ["id"] = "preflight", ["mode"] = "block" } };
            o["runs"] = new JsonArray { new JsonObject { ["run_id"] = "0123456789abcdef", ["revision"] = 1, ["run_dir"] = "runs/po_test-0001/run-1" } };
            o["last_error"] = new JsonObject { ["code"] = "NF-X-001", ["message"] = "坏了", ["fix"] = "修", ["at"] = "2026-12-24T01:00:00Z" };
        });
        var detail = OrderDetailView.From(view, "/data/orders/po_test-0001.json", new string('e', 64), "abc");
        check(detail.StatusLine == "状态：已释放（released）· revision 1", "detail status line");
        check(detail.MetaLine == "id: po_test-0001 · 更新 2026-12-24T00:00:00Z · 创建 2026-12-24T00:00:00Z", "detail meta line");
        check(detail.NextActionLine == "下一步：inspect_runs · latest_run: abc", "detail next action line");
        check(detail.DigestLine == "release_digest: " + new string('d', 12) + "… · canonical_digest: " + new string('e', 12) + "…", "detail digest line");
        check(detail.LastErrorLine == "last_error: NF-X-001 · 坏了 · fix: 修 · at 2026-12-24T01:00:00Z", "detail last error line");
        check(detail.AddressLine == "对象地址: nf://order/po_test-0001", "detail address line");
        check(detail.RecipeLine == "id=rc_1 · version=1.0.0 · digest=" + new string('b', 12) + "…", "detail recipe line");
        var inputs = detail.InputItems();
        check(inputs.Count == 1 && inputs[0] == "s1 · file · file:///a.md · digest=" + new string('a', 12) + "…", "detail input item");
        check(detail.TargetItems()[0] == "longform → docx · default · required", "detail target item");
        check(detail.GateItems()[0] == "preflight · block", "detail gate item");
        check(detail.RunItems()[0] == "runs/po_test-0001/run-1 · run_id 0123456789abcdef · revision 1", "detail run item");
        check(detail.HistoryItems()[0] == "2026-12-24T00:00:00Z · user · created · r1", "detail history item");
        var empty = OrderDetailView.From(OrderTestData.View("draft"), "x");
        check(empty.RecipeLine == "未绑定（null）——draft 需 recipe 锁才能 release", "detail empty recipe line");
        check(empty.LastErrorLine == "last_error: 无", "detail empty last error line");
        check(empty.InputItems().SequenceEqual(new[] { "（还没有输入）" }), "detail empty input placeholder");
        check(empty.TargetItems().SequenceEqual(new[] { "（还没有目标）" }), "detail empty target placeholder");
        check(empty.GateItems().SequenceEqual(new[] { "（没有 gate）" }), "detail empty gate placeholder");
        check(empty.RunItems().SequenceEqual(new[] { "（还没有 run）" }), "detail empty run placeholder");
        check(empty.HistoryItems().Count == 1, "detail history items");
    }

    private static void DryRun(Action<bool, string> check)
    {
        var dry = Json("""
        {
          "verdict": "blocked",
          "blocking": [ {"code":"NF-DRY-001","path":"$.slots[0]","message":"缺","fix":"补"} ],
          "warnings": [],
          "order_ref": {"order_id":"po_test-0001","revision":2},
          "dry_run_digest": "abc",
          "plan_digest": "def",
          "summary": {"steps_total":1,"would_run":0,"would_gate":1,"slots_total":1,"slots_bound":0,"slots_missing":1},
          "slots": [ {"slot":"s1","status":"missing","reason":"没有绑定","source":null,"candidates":["a"],"producers":["p1"]} ],
          "steps": [ {"id":"st1","decision":"would_gate","executor":"e","gate":{"prompt":"确认","block_on":"x"},"would_artifact_digest":"0123456789abcdef"} ]
        }
        """);
        var view = OrderPanelParser.ReadDryRun(dry);
        check(view is not null && view.Verdict == "blocked", "dryrun verdict");
        check(view is not null && view.StatusText == "verdict=blocked · blocked：1 条硬阻断", "dryrun status text");
        check(view is not null && view.DigestText == "dry_run_digest: abc · plan_digest: def · order_ref: po_test-0001 r2", "dryrun digest text");
        check(view is not null && view.SummaryText == "summary: steps 1（would_run 0 / would_gate 1） · slots 1（bound 0 / missing 1）", "dryrun summary text");
        check(view is not null && view.SlotItems[0] == "s1 · [missing] · 来源 — · 候选 1 · 生产 p1 · 阻断 NF-DRY-001", "dryrun slot item");
        check(view is not null && view.SlotDetails[0].Contains("reason: 没有绑定", StringComparison.Ordinal) && view.SlotDetails[0].Contains("来源: 无", StringComparison.Ordinal), "dryrun slot detail");
        check(view is not null && view.StepItems[0] == "st1 · would_gate · e · gate: 确认 block_on=x · would_digest=0123456789abcdef", "dryrun step item");
        check(view is not null && view.IssueItems.SequenceEqual(new[] { "阻断 NF-DRY-001 $.slots[0] · 缺 → 补" }), "dryrun issue item");
        check(OrderPanelParser.ReadDryRun(null) is null, "dryrun non-object missing");
        var ready = Json("""{"verdict":"ready","blocking":[],"warnings":[],"order_ref":{"order_id":"po_x","revision":1},"dry_run_digest":"d","plan_digest":"p"}""");
        var readyView = OrderPanelParser.ReadDryRun(ready);
        check(readyView is not null && readyView.StatusText == "verdict=ready · 可开跑（这是预报，不是已成功）", "dryrun ready status");
        check(readyView is not null && readyView.SlotItems.SequenceEqual(new[] { "（plan.slots 为空）" }), "dryrun empty slot placeholder");
        check(readyView is not null && readyView.IssueItems.SequenceEqual(new[] { "（没有阻断，也没有警告）" }), "dryrun no issues placeholder");
    }

    private static void CanBuild(Action<bool, string> check)
    {
        var cb = Json("""
        {
          "verdict":"can_build",
          "order_ref":{"order_id":"po_test-0001","revision":1},
          "can_build_digest":"cb","plan_digest":"pd","inventory_digest":"inv",
          "summary":{"requirements_total":1,"met":1,"unmet":0,"unknown":0,"blockers":0},
          "search":{"nodes":3,"limit":100,"hit_limit":false,"exhausted":true},
          "requirements":[{"id":"r1","status":"met","path":"$.plan.slots[0]","evidence":{"producer":"p1","detail":"d"}}],
          "blockers":[]
        }
        """);
        var view = OrderPanelParser.ReadCanBuild(cb);
        check(view is not null && view.VerdictText == "verdict=can_build · 可满足：给了 witness（存在性，不是已成功）", "canbuild verdict text");
        check(view is not null && view.DigestText == "can_build_digest: cb · plan_digest: pd · inventory_digest: inv · order po_test-0001 r1", "canbuild digest text");
        check(view is not null && view.SummaryText == "summary: requirements 1（met 1 / unmet 0 / unknown 0） · blockers 0 · node 3/100 hit_limit=false exhausted=true", "canbuild summary text");
        check(view is not null && view.RequirementItems[0] == "r1 · [met] · $.plan.slots[0] · producer p1", "canbuild requirement item");
        check(view is not null && view.BlockerItems.SequenceEqual(new[] { "（没有阻断）" }) && view.BlockerDetails.Count == 0, "canbuild no blockers");
        var cannot = Json("""
        {"verdict":"cannot_build","order_ref":{},"summary":{"requirements_total":1,"met":0,"unmet":1,"unknown":0,"blockers":1},"search":{},"requirements":[],"blockers":[{"id":"b1","kind":"missing","path":"$.plan.slots[0]","message":"缺输入","reason":"未绑定","reason_code":"R1","fix_options":[{"action":"bind","target":"s1","why":"补上"}],"fix_note":"先补","requirements":["r1","r2"]}]}
        """);
        var cview = OrderPanelParser.ReadCanBuild(cannot);
        check(cview is not null && cview.VerdictText == "verdict=cannot_build · 不可满足：按下面 blockers 的修法补齐", "cannot_build verdict text");
        check(cview is not null && cview.BlockerItems[0] == "b1 · [missing] $.plan.slots[0] · 缺输入 · 修法 1 条", "canbuild blocker item");
        check(cview is not null && cview.BlockerPaths[0] == "$.plan.slots[0]", "canbuild blocker path");
        check(cview is not null && cview.BlockerDetails[0].Contains("修法：bind → s1 · 补上", StringComparison.Ordinal) && cview.BlockerDetails[0].EndsWith("条件：r1,r2", StringComparison.Ordinal), "canbuild blocker detail");
        check(OrderPanelParser.ReadCanBuild(null) is null, "canbuild non-object missing");
    }

    private static void Explain(Action<bool, string> check)
    {
        var list = Json("""
        {"total":2,"explained":1,"unexplained":["f2"],"provenance_digest":"0123456789abcdef","fragments":[{"fragment_id":"f1","slot":"s1","generated_by":"tpl","start":0,"end":5,"text_digest":"abc"}]}
        """);
        var lview = OrderPanelParser.ReadExplainList(list);
        check(lview is not null && lview.StatusText == "fragments 2 · explained 1/2 · unexplained 1 · provenance_digest 0123456789abcdef", "explain list status");
        check(lview is not null && lview.FragmentIds.SequenceEqual(new[] { "f1" }) && lview.FragmentItems[0] == "f1 · 槽 s1 · 生成者 tpl · [0,5) · text_digest abc", "explain fragment item");
        var card = Json("""
        {"fragment_id":"f1","slots":[{"slot":"s1"}],"module":{"id":"m1","version":"1.0.0","digest":"0123456789abcdef"},"assets":[{"key":"k1"}],"variables":[{"name":"v1"}],"transforms":[{"step":"s","executor":"e"}],"gate":{"step":"g","prompt":"确认","block_on":"x"},"anchor":{"quote":"q"},"provenance_digest":"p1","links":[{"kind":"doc","doc":"d1","ref":"r1","id":"i1"}]}
        """);
        var cview = OrderPanelParser.ReadExplainCard(card);
        check(cview is not null && cview.CardText == "来源卡 f1 · 槽 s1 · 模块 m1@1.0.0 digest=0123456789abcdef · 资产 k1 · 变量 v1 · 变换 s/e · 门 g 确认 block_on=x\nquote: q\nprovenance_digest: p1", "explain card text");
        check(cview is not null && cview.LinkItems.SequenceEqual(new[] { "doc → d1:r1 · i1" }) && cview.LinkKinds[0] == "doc" && cview.LinkDocs[0] == "d1" && cview.LinkRefs[0] == "r1" && cview.LinkIds[0] == "i1", "explain link items");
        check(OrderPanelParser.ReadExplainList(null) is null && OrderPanelParser.ReadExplainCard(null) is null, "explain non-object missing");
    }

    private static void ParamForm(Action<bool, string> check)
    {
        var root = Json("""
        {"has_schema":true,"state":"draft","table":{"schema_digest":"sd","rows":[
          {"name":"a","title":"A","type":"string","required":true,"description":"说明"},
          {"name":"b","title":"","type":"boolean","required":false},
          {"name":"c","type":"enum","enum":["x","y"],"required":false}
        ]},"check":{"effective":{"a":"hi","b":true,"c":"y"}}}
        """);
        var form = OrderPanelParser.ReadParamForm("po_test-0001", root);
        check(form.OrderId == "po_test-0001" && form.HasSchema && form.CanSave, "param form flags");
        check(form.StatusText == "参数表: 3 行 · schema_digest=sd", "param form status");
        check(form.Fields.Count == 3, "param form field count");
        check(form.Fields[0].Name == "a" && form.Fields[0].Label == "A (a) · string · 必填 · 说明" && form.Fields[0].Kind == OrderParamFieldKind.Text && form.Fields[0].Text == "hi", "param form text field");
        check(form.Fields[1].Name == "b" && form.Fields[1].Label == "b (b) · boolean · 可选" && form.Fields[1].Kind == OrderParamFieldKind.Boolean && form.Fields[1].Checked, "param form bool field");
        check(form.Fields[2].Kind == OrderParamFieldKind.Enum && form.Fields[2].Options.SequenceEqual(new[] { "x", "y" }) && form.Fields[2].SelectedOption == "y", "param form enum field");
        var readOnly = OrderPanelParser.ReadParamForm("po_test-0001", Json("""{"has_schema":true,"state":"released","table":{"rows":[]},"check":{}}"""));
        check(readOnly.HasSchema && !readOnly.CanSave && readOnly.Fields.Count == 0, "param form read-only state");
        var none = OrderPanelParser.ReadParamForm("po_test-0001", Json("""{"has_schema":false}"""));
        check(!none.HasSchema && !none.CanSave && none.StatusText == "该 recipe 未声明 parameter_schema（无参数字段）", "param form no schema");
        check(OrderPanelParser.ReadParamForm("po_test-0001", null).StatusText == "该 recipe 未声明 parameter_schema（无参数字段）", "param form null result");
    }

    private static void Repro(Action<bool, string> check)
    {
        var verify = OrderPanelParser.ReadRepro(Json("""
        {"ok":true,"bundle_id":"b1","repro_digest":"rd","state":"complete","bag_valid":true,"crate_valid":true,"bundle_valid":true,"outputs":[{"path":"o1","state":"matched","compare_rule":"exact"}],"missing":[],"divergences":[]}
        """), OrderReproMode.Verify);
        check(verify.StatusText == "校验通过（pass） · bag_valid=true · crate_valid=true · bundle_valid=true", "repro verify status");
        check(verify.DigestText == "bundle_id=b1 · repro_digest=rd · state=complete", "repro digest text");
        check(verify.OutputItems.SequenceEqual(new[] { "o1 [matched] rule=exact" }), "repro verify output item");
        check(verify.MissingItems.SequenceEqual(new[] { "（无缺件）" }) && verify.DivergenceItems.SequenceEqual(new[] { "（无分歧）" }), "repro empty placeholders");
        var export = OrderPanelParser.ReadRepro(Json("""
        {"ok":false,"bundle_id":"b1","repro_digest":"rd","state":"incomplete","bundle_dir":"/tmp/b","outputs":[{"path":"o1"}],"missing":[{"kind":"k","slot":"s","reason":"r","expected_digest":"e","where":"w","fix":"f"}],"divergences":[{"code":"C","path":"$","message":"m","fix":"f"}]}
        """), OrderReproMode.Export);
        check(export.StatusText == "复现包不完整（incomplete；已 fail-closed，不产近似结果） · outputs=1 · /tmp/b", "repro export status");
        check(export.BundleDir == "/tmp/b" && export.OutputItems.Count == 0, "repro export bundle dir and empty outputs");
        check(export.MissingItems[0] == "缺件 k · slot=s · r · expected=e · where=w · fix: f", "repro missing item");
        check(export.DivergenceItems[0] == "C · $ · m · fix: f", "repro divergence item");
        var rebuild = OrderPanelParser.ReadRepro(Json("""
        {"ok":false,"bundle_id":"b1","repro_digest":"rd","state":"incomplete","summary":{"matched":0,"differs":1,"missing":0,"extra":0},"run_dir":"runs/x","outputs":[{"path":"o1","state":"differs","rule":"exact","expected_sha256":"e","actual_sha256":"a"}],"missing":[],"divergences":[]}
        """), OrderReproMode.Rebuild);
        check(rebuild.StatusText == "重建未通过（fail-closed，不产近似结果） · matched=0 differs=1 missing=0 extra=0 · run_dir=runs/x", "repro rebuild status");
        check(rebuild.OutputItems.SequenceEqual(new[] { "o1 [differs] rule=exact expected=e actual=a" }), "repro rebuild output item");
        var empty = OrderPanelParser.ReadRepro(null, OrderReproMode.Verify);
        check(empty.StatusText == "校验未通过（fail） · bag_valid=? · crate_valid=? · bundle_valid=?", "repro null result status");
    }

    private static void Lock(Action<bool, string> check)
    {
        var show = OrderPanelParser.ReadLockShow(Json("""
        {"lock_digest":"ld","source":"run","lock_path":"/p","lock":{"packages":[{"kind":"k","id":"i","version":"1","digest":"dg"}],"capabilities":{"registry_digest":"rg","used":["x"]}},"upgrades":{"available_upgrades":[{"incompatible":true,"semver_relation":"major","change":"digest_drift","kind":"k","id":"i","locked_version":"1","current_version":"2"}]}}
        """));
        check(show.DigestText == "lock_digest=ld · source=run · /p", "lock show digest");
        check(show.StatusText == "运行锁已读取（只读）：旧锁不被升级修改；旧单按旧锁重建；换锁必须显式确认+原因。", "lock show status");
        check(show.PackageItems.SequenceEqual(new[] { "k:i@1 · digest=dg", "capabilities · registry_digest=rg · used=1" }), "lock packages");
        check(show.UpgradeItems.SequenceEqual(new[] { "[不相容 · major · 同版本异内容] k:i 1 → 2 · 仅提示（不改旧锁；新单才用新版本）" }), "lock show upgrades");
        var verify = OrderPanelParser.ReadLockVerify(Json("""
        {"ok":false,"lock_digest":"ld","computed_digest":"cd","registry_match":true,"digest_match":"x","normalized":true,"catalog_checked":true,"content_checked":false,"missing":[{"kind":"k","id":"i","version":"1","expected_digest":"e","reason":"缺","fix":"补"}],"issues":[{"code":"C","path":"$","message":"m","fix":"f"}]}
        """));
        check(verify.StatusText.StartsWith("校验未通过（fail-closed：缺件/同版本异内容/篡改均不改锁、不回退最新） · digest_match=x normalized=true catalog=true content=false", StringComparison.Ordinal), "lock verify status");
        check(verify.DigestText == "lock_digest=ld · computed=cd · registry_match=true", "lock verify digest");
        check(verify.IssueItems.SequenceEqual(new[] { "缺件 k:i@1 · expected=e · 缺 · fix: 补", "问题 C · $ · m · fix: f" }), "lock verify issue items");
        var change = OrderPanelParser.ReadLockChange(Json("""
        {"old_lock_digest":"old","new_lock_digest":"new","change_revision":3,"by":"ui","reason":"r","diff":{"changed":[{"incompatible":false,"semver_relation":"minor","kind":"k","id":"i","before":{"version":"1","digest":"d1"},"after":{"version":"2","digest":"d2"}}]}}
        """));
        check(change.DigestText == "old_lock_digest=old · new_lock_digest=new", "lock change digest");
        check(change.StatusText.Contains("lock revision 3", StringComparison.Ordinal) && change.StatusText.Contains("请重新 preflight（dry-run / can-build）", StringComparison.Ordinal), "lock change status");
        check(change.UpgradeItems.SequenceEqual(new[] { "[兼容 · minor] k:i 1 → 2 · d1 → d2" }), "lock change items");
        var upgrades = OrderPanelParser.ReadLockUpgrades(Json("""{"lock_digest":"ld","available_upgrades":[]}"""));
        check(upgrades.DigestText == "lock_digest=ld · advisory=true · changes_lock=false" && upgrades.UpgradeItems.SequenceEqual(new[] { "（没有可用升级）" }), "lock upgrades empty");
    }

    private static void PageFlow(Action<bool, string> check)
    {
        var path = "/data/orders/po_test-0001.json";
        var view = OrderDetailView.From(OrderTestData.View("released"), path, "cd", "lr");
        var vm = new OrderDetailViewModel(new FakeOrdersService { DetailResult = OrderDetailResult.Success(view) });
        vm.Load(path);
        check(vm.OrderIdText == "po_test-0001" && vm.TitleText == view.Title && vm.StatusLineText == view.StatusLine, "detail vm header props");
        check(vm.MetaText == view.MetaLine && vm.NextActionText == view.NextActionLine && vm.LastErrorText == view.LastErrorLine, "detail vm meta props");
        check(vm.DigestText == view.DigestLine && vm.AddressText == view.AddressLine && vm.RecipeText == view.RecipeLine, "detail vm digest/address/recipe props");
        check(vm.InputItems.SequenceEqual(view.InputItems()) && vm.TargetItems.SequenceEqual(view.TargetItems()), "detail vm input/target items");
        check(vm.GateItems.SequenceEqual(view.GateItems()) && vm.RunItems.SequenceEqual(view.RunItems()) && vm.HistoryItems.SequenceEqual(view.HistoryItems()), "detail vm gate/run/history items");
        var failed = new OrderDetailViewModel(new FakeOrdersService());
        failed.Load(path);
        check(failed.OrderIdText == "" && failed.TitleText == "" && failed.DigestText == "" && failed.InputItems.Count == 0 && failed.HistoryItems.Count == 0, "detail vm empty props on error");

        check(OrderPageText.CoreNotReady(null) == "核心尚未就绪：请稍后重试" && OrderPageText.CoreNotReady("核心挂了") == "核心尚未就绪：核心挂了", "not-ready text");
        check(OrderPageText.LockNotReady(null) == "核心/订单尚未就绪：请先载入订单" && OrderPageText.LockNotReady("x") == "核心/订单尚未就绪：x", "lock not-ready text");
        check(OrderPageText.NoOrderPath == "没有生产单路径" && OrderPageText.UnknownReadFailure == "读取失败：未知错误", "read failure text");
        check(OrderPageText.OrderNotLoaded == "订单尚未载入" && OrderPageText.NoAddressToCopy == "没有地址可复制", "reflow/copy empty text");
        check(OrderPageText.CopyAddressText("对象地址: nf://order/po_test-0001") == "nf://order/po_test-0001" && OrderPageText.CopyAddressText(null) == "", "copy address text");
        check(OrderPageText.Copied("nf://x") == "已复制: nf://x" && OrderPageText.CopyFailed("no") == "复制失败: no", "copy result text");

        var panels = new OrderDetailPanelsViewModel(null);
        check(panels.RunDryRun("x", ""), "dryrun first call binds");
        check(!panels.RunDryRun("x", ""), "dryrun repeat call is content-gated");
        check(panels.DryRun.StatusText == "干跑不可用：核心尚未就绪", "dryrun not-ready status");
        check(panels.RunCanBuild("x", "", ""), "canbuild first call binds");
        check(!panels.RunCanBuild("x", "", ""), "canbuild repeat call is content-gated");
        check(panels.CanBuild.VerdictText == "预检不可用：核心尚未就绪", "canbuild not-ready status");
        check(panels.LoadExplain("x"), "explain first call binds");
        check(!panels.LoadExplain("x"), "explain repeat call is content-gated");
        check(panels.Explain.StatusText == "解释不可用：核心尚未就绪", "explain not-ready status");
        var noBlocker = panels.JumpToBlocker(-1, true);
        check(!noBlocker.SelectSlot && noBlocker.SlotIndex == -1 && noBlocker.DetailText == "" && noBlocker.JumpText == "", "jump without blocker is empty");

        var lockVm = new OrderLockViewModel(null);
        lockVm.Show("po_test-0001", "核心未就绪");
        check(lockVm.StatusText == "核心/订单尚未就绪：核心未就绪" && lockVm.DigestText == "", "lock show core error");
        lockVm.Show("", null);
        check(lockVm.StatusText == "核心/订单尚未就绪：请先载入订单", "lock show without order id");
        lockVm.ShowUpgrades("");
        check(lockVm.StatusText == "核心/订单尚未就绪：请先载入订单", "lock upgrades without order id");
        lockVm.Verify("");
        check(lockVm.StatusText == "核心/订单尚未就绪：请先载入订单", "lock verify without order id");
        lockVm.ChangeLatest("", "r", true);
        check(lockVm.StatusText == "核心/订单尚未就绪：请先载入订单", "lock change without order id");

        var reproVm = new OrderReproViewModel(null);
        check(!reproVm.Export("po_test-0001", "out", "核心未就绪") && reproVm.StatusText == "核心尚未就绪：核心未就绪", "repro export core error");
        reproVm.Verify("dir", null);
        check(reproVm.StatusText == "核心尚未就绪：请稍后重试", "repro verify not-ready");
        reproVm.Rebuild("dir", "out", true, "boom");
        check(reproVm.StatusText == "核心尚未就绪：boom", "repro rebuild core error");
    }
}
