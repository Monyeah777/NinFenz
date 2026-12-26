using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Length;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：LengthPage typed view / parser / 文案 / ViewModel 边界单测（不依赖 core/UI）。</summary>
internal static class LengthViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            BudgetViews(check);
            ReportViews(check);
            OperationViews(check);
            TextCopy(check);
            ViewModelErrors(check);
            BoundValidation(check);
        }
        catch (Exception ex)
        {
            check(false, "LengthViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string BudgetJson = """
        {
          "schema":"nf-length-budget/1","id":"lb_abc","budget_digest":"bd",
          "units":{"primary":"chars"},
          "slots":[
            {"slot_id":"SLT-01","section_id":"SEC-01","unit":"chars","min":5,"max":20},
            "skip",
            {"slot_id":"SLT-02","unit":"words","max":5}
          ],
          "sections":[{"section_id":"SEC-01","min":null,"max":30,"unit":"chars"}],
          "totals":[{"min":10,"max":60,"unit":"chars"}]
        }
        """;

    private const string ReportJson = """
        {
          "schema":"nf-length-check/1","state":"violations","applicable":true,
          "check_digest":"cd","budget_digest":"bd",
          "summary":{"ok":5,"over":2,"under":0,"unknown":0,"total":7,"violations":2,"applicable":true},
          "items":[
            {"kind":"slot","id":"SLT-01","slot_id":"SLT-01","section_id":"SEC-01","path":"slots[0]","unit":"chars",
             "status":"over","used":25,"min":5,"max":20,"remaining":-5,"over_by":5,"under_by":0,"fix":"删 5 字"},
            {"kind":"slot","id":"SLT-02","slot_id":null,"section_id":"SEC-02","path":"slots[1]","unit":"words",
             "status":"unknown","used":null,"min":null,"max":null,"remaining":null,"over_by":null,"under_by":null,"fix":""},
            "skip"
          ],
          "issues":[{"code":"NF-LEN-002","kind":"slot","id":"SLT-01","message":"超 5 字","path":"slots[0]","fix":"删 5 字"},"skip"]
        }
        """;

    private static void BudgetViews(Action<bool, string> check)
    {
        var v = LengthParser.Budget(Resp(BudgetJson));
        check(v is not null, "budget parsed");
        if (v is null) return;
        check(v.Id == "lb_abc" && v.BudgetDigest == "bd" && !v.HasNoBudget, "budget header");
        check(v.Slots.Count == 2 && v.Sections.Count == 1 && v.Totals.Count == 1, "budget object items only");
        check(v.Slots[0].SlotId == "SLT-01" && v.Slots[0].SectionId == "SEC-01", "slot ids");
        check(v.Slots[0].Min == "5" && v.Slots[0].Max == "20" && v.Slots[0].Unit == "chars", "number/bool S text semantics");
        check(v.Slots[1].Min == "" && v.Slots[1].SectionId == "" && v.Slots[1].Max == "5", "missing props -> empty");
        check(v.Sections[0].Min == "" && v.Sections[0].Max == "30", "null min -> empty");
        check(v.Totals[0].Min == "10" && v.Totals[0].Unit == "chars", "total fields");
        Eq(check, LengthText.Budget(v),
            "budget_id=lb_abc · budget_digest=bd · units: chars=unicode_scalar_lf / words=whitespace_tokens / tokens=ascii_runs_cjk_v1" +
            " · 槽位 SLT-01（SEC-01） 5–20 chars · 槽位 SLT-02 -–5 words · 章节 SEC-01 –30 chars · 全篇 10–60 chars",
            "budget text");
        var empty = LengthParser.Budget(Resp("{\"schema\":\"nf-length-budget/1\",\"id\":\"lb_e\",\"budget_digest\":\"d\",\"slots\":[],\"sections\":[],\"totals\":[]}"));
        check(empty is not null && empty.HasNoBudget, "empty budget flagged");
        if (empty is not null)
            check(LengthText.Budget(empty).EndsWith(" · 无预算（n/a）：未声明任何长度约束；不是通过。"), "no-budget copy");
        var missing = LengthParser.Budget(Resp("{\"schema\":\"nf-length-budget/1\",\"id\":\"lb_m\",\"budget_digest\":\"d\"}"));
        check(missing is not null && !missing.HasNoBudget, "missing arrays do not claim no-budget");
        check(LengthParser.Budget(Resp("{\"schema\":\"nf-length-budget/2\"}")) is null, "budget schema check");
        check(LengthParser.Budget(Resp("[]")) is null && LengthParser.Budget(Resp("null")) is null, "budget non-object -> null");
    }

    private static void ReportViews(Action<bool, string> check)
    {
        var r = LengthParser.Report(Resp(ReportJson));
        check(r is not null, "report parsed");
        if (r is null) return;
        check(r.State == "violations" && r.Applicable == "true" && r.CheckDigest == "cd" && r.BudgetDigest == "bd", "report header");
        check(r.Summary.Ok == "5" && r.Summary.Over == "2" && r.Summary.Under == "0" && r.Summary.Unknown == "0" && r.Summary.Total == "7" && r.Summary.Violations == "2", "summary text fields");
        check(r.Items.Count == 2 && r.Issues.Count == 1, "object items only");
        var a = r.Items[0];
        check(a.Status == "over" && a.Kind == "slot" && a.Id == "SLT-01" && a.SlotId == "SLT-01" && a.SectionId == "SEC-01", "item ids");
        check(a.Used == "25" && a.Min == "5" && a.Max == "20" && a.Remaining == "-5" && a.OverBy == "5" && a.UnderBy == "0", "item numeric text");
        check(a.HasUsed && a.HasMin && a.HasMax && a.HasRemaining && a.HasSlotId && a.Fix == "删 5 字", "item presence + fix");
        var b = r.Items[1];
        check(b.SlotId == "" && !b.HasSlotId && !b.HasUsed && !b.HasMin && !b.HasMax && !b.HasRemaining, "null item fields -> absent");
        check(b.Used == "" && b.Max == "" && b.OverBy == "" && b.Fix == "" && b.Status == "unknown", "null item text -> empty");
        check(r.Issues[0].Code == "NF-LEN-002" && r.Issues[0].Message == "超 5 字" && r.Issues[0].Path == "slots[0]", "issue fields");
        Eq(check, LengthText.Summary(r), "state=violations · applicable=true · ok=5 over=2 under=0 unknown=0 total=7 · check_digest=cd · budget_digest=bd", "summary line");
        Eq(check, LengthText.ItemLine(0, a), "0｜▲ OVER（超限） · slot SLT-01 · used=25 chars · min=5 max=20 · remaining=-5 · over_by=5 under_by=0 · path=slots[0] · 修复：删 5 字", "item line");
        Eq(check, LengthText.ItemLine(1, b), "1｜？UNKNOWN（缺内容） · slot SLT-02 · used=缺内容 words · min=- max=- · remaining=- · over_by= under_by= · path=slots[1] · 修复：", "item line nulls");
        Eq(check, LengthText.Usage(r), "实时用量[violations]：" +
            "SLT-01（chars）已用 25 / 上限 20 · 剩余 -5（下限 5） · 超 5 字；" +
            "（words）已用 缺内容 / 上限 无上限 · 剩余 -（下限 无下限） · 缺内容 unknown（不等于 ok）",
            "usage text");
        Eq(check, LengthText.Detail(a), "▲ OVER（超限） · kind=slot · id=SLT-01 · slot_id=SLT-01 · section_id=SEC-01 · path=slots[0] · unit=chars · used=25 min=5 max=20 · remaining=-5 · over_by=5 under_by=0 · 修复：删 5 字", "detail");
        Eq(check, LengthText.Over(r), "[NF-LEN-002] slot SLT-01 · 超 5 字 · path=slots[0] · 修复：删 5 字", "over issue line");
        Eq(check, LengthText.Icon("over") + "|" + LengthText.Icon("under") + "|" + LengthText.Icon("unknown") + "|" + LengthText.Icon("ok") + "|" + LengthText.Icon("other"),
            "▲ OVER（超限）|▼ UNDER（不足）|？UNKNOWN（缺内容）|✓ OK|— N/A", "icons");
        Eq(check, LengthText.Label("chars") + "|" + LengthText.Label("words") + "|" + LengthText.Label("tokens"), "字|词|tokens", "unit labels");
        check(LengthParser.Report(Resp("{\"schema\":\"nf-length-check/2\"}")) is null, "report schema check");
        check(LengthParser.Report(Resp("[]")) is null, "report non-object -> null");
    }

    private static void OperationViews(Action<bool, string> check)
    {
        const string opJson = "{\"schema\":\"nf-length-operation/1\",\"action\":\"spec-budget-set\",\"ok\":true,\"id\":\"lbo_1\"," +
            "\"path\":\"templates/x/spec.json\",\"budget_id\":\"lb_abc\",\"budget_digest\":\"bd2\",\"before_digest\":\"b1\",\"after_digest\":\"a1\"," +
            "\"changed_slots\":[\"SLT-01\"],\"template_path\":\"templates/x/template.json\",\"already\":false}";
        var op = LengthParser.Operation(Resp(opJson));
        check(op is not null && op.Ok, "operation parsed ok");
        if (op is not null)
        {
            check(op.BudgetId == "lb_abc" && op.BudgetDigest == "bd2" && op.BeforeDigest == "b1" && op.AfterDigest == "a1", "operation digests");
            check(op.Path == "templates/x/spec.json" && op.TemplatePath == "templates/x/template.json", "operation paths");
            Eq(check, op.ChangedSlotsJson, "[\"SLT-01\"]", "changed_slots compact JSON");
            Eq(check, op.Already + "|" + op.Ok, "false|True", "operation bool text");
            Eq(check, LengthText.SavedTemplateBudget(op, "SLT-01", "chars"),
                "模板预算已写（需确认通过）：slot=SLT-01 unit=chars · budget_digest=bd2 · changed_slots=[\"SLT-01\"] · template_path=templates/x/template.json · before=b1 → after=a1 · already=false。槽位正文与其他字段未改。",
                "saved template budget text");
            Eq(check, LengthText.SavedPreset(op), "预算已保存到数据根（需确认通过）：lb_abc · budget_digest=bd2 · path=templates/x/spec.json · already=false", "saved preset text");
        }
        var noSlots = LengthParser.Operation(Resp("{\"ok\":true,\"budget_digest\":\"d\"}"));
        check(noSlots is not null && noSlots.ChangedSlotsJson == "[]" && noSlots.BudgetDigest == "d", "missing changed_slots -> []");
        var nullSlots = LengthParser.Operation(Resp("{\"ok\":true,\"changed_slots\":null}"));
        check(nullSlots is not null && nullSlots.ChangedSlotsJson == "[]", "null changed_slots -> []");
        check(LengthParser.Operation(Resp("{\"ok\":\"true\"}")) is not null && LengthParser.Operation(Resp("{\"ok\":\"true\"}"))!.Ok, "truth string true");
        check(LengthParser.Operation(Resp("{\"ok\":\"True\"}")) is not null && LengthParser.Operation(Resp("{\"ok\":\"True\"}"))!.Ok, "truth string case-insensitive");
        check(LengthParser.Operation(Resp("{\"ok\":1}")) is not null && !LengthParser.Operation(Resp("{\"ok\":1}"))!.Ok, "truth number is false");
        check(LengthParser.Operation(Resp("[]")) is null, "operation non-object -> null");
    }

    private static LengthCheckReportView Report(string state, string ok, string over, string under, string unknown, string violations) => new()
    {
        State = state,
        CheckDigest = "cd",
        Summary = new LengthSummaryView { Ok = ok, Over = over, Under = under, Unknown = unknown, Violations = violations },
    };

    private static void TextCopy(Action<bool, string> check)
    {
        Eq(check, LengthText.Usage(Report("na", "", "", "", "", "")), "无预算（n/a）：未声明长度约束，不显示绿色通过，也不误拦预检。", "na usage");
        Eq(check, LengthText.Usage(Report("ok", "7", "0", "0", "0", "0")), "实时用量[ok]：ok=7 over=0 under=0 unknown=0", "summary-only usage");
        Eq(check, LengthText.Over(Report("na", "", "", "", "", "")), "无预算（n/a）：没有可超限/不足的约束。", "na over");
        Eq(check, LengthText.Over(Report("ok", "7", "0", "0", "0", "0")), "无超限/不足/缺内容。", "empty over");
        var underItem = new LengthItemView { Status = "under", Kind = "slot", SlotId = "SLT-09", Unit = "words", Used = "1", Min = "3", Max = "5", Remaining = "2", UnderBy = "2", HasUsed = true, HasMin = true, HasMax = true, HasRemaining = true, HasSlotId = true };
        var underReport = new LengthCheckReportView { State = "violations", Summary = new LengthSummaryView { Ok = "0", Over = "0", Unknown = "0" }, Items = new List<LengthItemView> { underItem } };
        Eq(check, LengthText.Usage(underReport), "实时用量[violations]：SLT-09（words）已用 1 / 上限 5 · 剩余 2（下限 3） · 还差 2 词", "under usage");
        Eq(check, LengthText.StatusAfterCheck("violations"), "检查完成（只读）：有超限/不足（预检会阻断）——按每项修复调整内容或预算，不自动截断原文。", "status violations");
        Eq(check, LengthText.StatusAfterCheck("unknown"), "检查完成（只读）：有预算槽位缺内容（unknown 不等于 ok，预检会阻断）。", "status unknown");
        Eq(check, LengthText.StatusAfterCheck("na"), "检查完成（只读）：无预算 n/a（不冒充通过，不误拦）。", "status na");
        Eq(check, LengthText.StatusAfterCheck("ok"), "检查完成（只读）：全部长度预算满足。", "status ok");
        var okReport = Report("ok", "7", "0", "0", "0", "0");
        Eq(check, LengthText.Preflight(okReport), "长度预检：state=ok · 通过：全部长度预算满足（ok=7）。 · check_digest=cd", "preflight ok");
        Eq(check, LengthText.PreflightStatus(okReport), "长度预检完成（只读）：state=ok；与 nf order can-build --length 同一判定口径。", "preflight status");
        var viol = LengthParser.Report(Resp(ReportJson));
        if (viol is not null)
            Eq(check, LengthText.Preflight(viol), "长度预检：state=violations · 阻断（blocking=true）：有 2 项超限/不足；按 path/slot_id 定位修复后再预检。 · 首项：[NF-LEN-002] 超 5 字 · path=slots[0] · check_digest=cd", "preflight violations");
        Eq(check, LengthText.Preflight(Report("unknown", "0", "0", "0", "2", "0")), "长度预检：state=unknown · 阻断（blocking=true）：有 2 项缺内容 unknown（不等于 ok）；补内容后再预检。 · check_digest=cd", "preflight unknown");
        Eq(check, LengthText.Preflight(Report("na", "", "", "", "", "")), "长度预检：state=na · n/a：未声明长度预算，不误拦预检（无预算不冒充通过）。 · check_digest=cd", "preflight na");
    }

    private static void ViewModelErrors(Action<bool, string> check)
    {
        var dir = Path.Combine(AppContext.BaseDirectory, "length-vm-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try
        {
            var vm = new LengthPageViewModel(new LengthService(null!, dir));
            check(!vm.HasSpec, "vm no spec initially");
            var missing = vm.LoadSpec("spec.json");
            Eq(check, missing.Error, "spec 文件不存在：spec.json（把模板的 nf-md-spec/1 放到数据根内，或用 CLI nf length budget show --spec ... 查看）", "missing spec error");
            check(missing.Value is null && missing.Response is not null, "missing spec has no value");
            var outside = vm.LoadSpec("../outside.json");
            Eq(check, outside.Error, "spec 路径越界：必须是数据根内的相对路径（不允许 .. 或绝对路径）。", "path escape error");
            File.WriteAllText(Path.Combine(dir, "bad.json"), "{bad");
            var bad = vm.LoadSpec("bad.json");
            check(bad.Error.StartsWith("读取/解析 spec 失败：", StringComparison.Ordinal), "invalid JSON error prefix");
            File.WriteAllText(Path.Combine(dir, "array.json"), "[]");
            Eq(check, vm.LoadSpec("array.json").Error, "spec JSON 顶层必须是对象。", "top-level array error");
            File.WriteAllText(Path.Combine(dir, "wrong.json"), "{\"schema\":\"nf-md-spec/2\"}");
            Eq(check, vm.LoadSpec("wrong.json").Error, "该文件不是 nf-md-spec/1（schema=nf-md-spec/2）。", "wrong schema error");
            check(!vm.HasSpec, "failed loads do not set spec");
            var checkCall = vm.Check(new Dictionary<string, string>());
            check(checkCall.Value is null && checkCall.Error == "", "check without spec is no-op");
            Eq(check, vm.SetSpecBudget("SLT-01", "chars", false, "1", "2").Error, "先加载模板预算（只读），再编辑预算。", "set budget without spec");
            Eq(check, vm.SavePreset(true).Error, "先加载模板预算（只读），再保存预算。", "save preset without spec");
            check(vm.LoadSpec("spec.json").Error.StartsWith("spec 文件不存在：", StringComparison.Ordinal), "failed reload keeps old error copy");
        }
        finally
        {
            try { Directory.Delete(dir, true); } catch (IOException) { }
        }
    }

    private static void BoundValidation(Action<bool, string> check)
    {
        var patch = new JsonObject();
        Eq(check, LengthPageViewModel.ApplyBounds(patch, "", "   "), "至少填 min 或 max 之一（或勾选清除）。", "bounds required");
        Eq(check, LengthPageViewModel.ApplyBounds(patch, "-1", ""), "min 必须是 >=0 的整数。", "min negative");
        Eq(check, LengthPageViewModel.ApplyBounds(patch, "x", ""), "min 必须是 >=0 的整数。", "min non-int");
        Eq(check, LengthPageViewModel.ApplyBounds(patch, "", "0"), "max 必须是 >=1 的整数。", "max zero");
        Eq(check, LengthPageViewModel.ApplyBounds(patch, "", "y"), "max 必须是 >=1 的整数。", "max non-int");
        patch = new JsonObject();
        Eq(check, LengthPageViewModel.ApplyBounds(patch, " 3 ", " 5 "), "", "bounds valid");
        check(patch["min"]?.GetValue<int>() == 3 && patch["max"]?.GetValue<int>() == 5, "bounds parsed into patch");
        patch = new JsonObject();
        Eq(check, LengthPageViewModel.ApplyBounds(patch, "0", ""), "", "min zero allowed");
        check(patch["min"]?.GetValue<int>() == 0 && patch["max"] is null, "min only patch");
    }
}
