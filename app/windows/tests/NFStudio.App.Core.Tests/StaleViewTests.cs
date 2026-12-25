using System.Text.Json;
using NFStudio.App.Core.Domain.Stale;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：StalePage typed view / parser / 文案 / view model 边界单测（不依赖 core/UI）。</summary>
internal static class StaleViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            ReportAndText(check);
            PreflightResult(check);
            ReportsList(check);
            RecomputeResult(check);
            IgnoreResult(check);
            Helpers(check);
            EdgeCases(check);
            ViewModelShape(check);
        }
        catch (Exception ex)
        {
            check(false, "StaleViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static JsonElement El(string json) => JsonDocument.Parse(json).RootElement.Clone();

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string ReportJson = """
        {
          "schema": "nf-data-stale/1",
          "id": "dst_2222222222222222",
          "state": "mixed",
          "report_digest": "dig-report",
          "summary": {"stale": 2, "fresh": 1, "unknown": 1, "stale_outputs": 3},
          "preflight": {"counted": true, "blocking": true, "can_deliver": false},
          "stale_items": [
            {"kind": "computed_number", "id": "num_1", "name": "east_sum",
             "path": "computed-numbers/num_1.json", "source": "computed-numbers/num_1.json",
             "reason": "dataset_digest_changed", "slot": "sales", "node_id": "num_1",
             "document_id": null, "target_ref": "target:x", "state": "stale",
             "recorded_digest": "rd", "current_digest": "cd", "value_digest": "vd",
             "recorded_computed_digest": "rcd", "current_computed_digest": "ccd",
             "recorded_dataset_digest": "rdd", "current_dataset_digest": "cdd",
             "recorded_output_digest": null, "recorded_value": "260", "recorded_display": "260.00",
             "current_error": {"code": "NF-STALE-010", "message": "boom", "fix": "fix-it"}},
            {"kind": "card", "id": "card_1", "state": "stale"},
            "junk", null, 3
          ],
          "unknown_items": [
            {"kind": "document", "id": "doc_1", "state": "unknown", "path": "docs/doc_1.json",
             "reason": "unknown_dependency", "node_id": null}
          ]
        }
        """;

    private static void ReportAndText(Action<bool, string> check)
    {
        var r = StaleParser.Check(Resp(ReportJson));
        check(r is not null, "stale report parses (schema nf-data-stale/1)");
        if (r is null) return;
        Eq(check, r.Schema, "nf-data-stale/1", "report schema");
        Eq(check, r.Id, "dst_2222222222222222", "report id");
        Eq(check, r.State, "mixed", "report state");
        Eq(check, r.ReportDigest, "dig-report", "report digest");
        Eq(check, r.Summary.Stale + "|" + r.Summary.Fresh + "|" + r.Summary.Unknown + "|" + r.Summary.StaleOutputs,
            "2|1|1|3", "summary numeric texts");
        Eq(check, r.Preflight.Blocking + "|" + r.Preflight.CanDeliver, "true|false", "report preflight texts");
        check(r.StaleItems.Count == 2, "stale_items skips non-object entries");
        check(r.UnknownItems.Count == 1, "unknown_items parses object entry");
        check(r.Items.Count == 3, "items = stale_items then unknown_items");
        if (r.Items.Count != 3) return;
        check(ReferenceEquals(r.Items[0], r.StaleItems[0]) && ReferenceEquals(r.Items[1], r.StaleItems[1])
            && ReferenceEquals(r.Items[2], r.UnknownItems[0]), "items keeps stale-then-unknown order");

        Eq(check, StaleText.Summary(r),
            "state=mixed · stale=2 fresh=1 unknown=1 · stale_outputs=3 · blocking=true can_deliver=false · report_digest=dig-report · id=dst_2222222222222222",
            "summary text");
        var it = r.Items[0];
        Eq(check, StaleText.ItemLine(it),
            "⚠ STALE · computed_number · num_1 · path=computed-numbers/num_1.json · reason=dataset_digest_changed",
            "item line");
        Eq(check, StaleText.ListItem(0, it), "0｜" + StaleText.ItemLine(it), "list item prefix uses index + fullwidth bar");
        Eq(check, StaleText.ListItem(12, it), "12｜" + StaleText.ItemLine(it), "list item large index");
        Eq(check, StaleText.Detail(it),
            "⚠ STALE · kind=computed_number · id=num_1 · name=east_sum · path=computed-numbers/num_1.json · source=computed-numbers/num_1.json · reason=dataset_digest_changed · slot=sales · node_id=num_1 · document_id= · target_ref=target:x",
            "detail text");
        Eq(check, StaleText.Digests(it),
            "recorded_digest=rd → current_digest=cd · value_digest=vd · computed=rcd → ccd · dataset=rdd → cdd · recorded_output_digest=",
            "digest text");
        Eq(check, StaleText.OldDraft(it),
            "旧稿（基于旧数据，不是新数）：id=num_1 · 旧值=260 · 旧显示=260.00 · 旧 value_digest=vd · 它记录的 dataset_digest=rdd · 当前活动 dataset_digest=cdd · 原因=dataset_digest_changed。该内容不是新数；交付前请重算受影响部分。",
            "old draft text");
        check(it.CurrentError is not null, "current_error object parsed");
        if (it.CurrentError is not null)
            Eq(check, StaleText.CurrentError(it.CurrentError), "当前数据集上重算会失败：NF-STALE-010 · boom · 修复：fix-it", "current error text");
        Eq(check, StaleText.ItemBlocker(it),
            "阻断 [data_stale] computed_number num_1 · path=computed-numbers/num_1.json · reason=dataset_digest_changed → 修复：nf stale recompute --confirm（只重算受影响项）；ignore 只记录 ack，不解除阻断",
            "item blocker line");
        Eq(check, StaleText.CheckStatus(r), "检查完成（只读）：state=mixed；旧稿可看但已标 stale，交付前预检会阻断未处理项。", "check status");

        var sparse = r.Items[1];
        Eq(check, StaleText.ItemLine(sparse), "⚠ STALE · card · card_1 · path= · reason=", "sparse item line");
        check(sparse.CurrentError is null, "missing current_error -> null");
        Eq(check, sparse.Name, "", "missing name empty");
        Eq(check, StaleText.Detail(sparse),
            "⚠ STALE · kind=card · id=card_1 · name= · path= · source= · reason= · slot= · node_id= · document_id= · target_ref=",
            "sparse detail keeps every label");

        var unk = r.Items[2];
        Eq(check, StaleText.ItemLine(unk), "？UNKNOWN · document · doc_1 · path=docs/doc_1.json · reason=unknown_dependency", "unknown item line");
        Eq(check, StaleText.ItemBlocker(unk),
            "阻断 [data_stale_unknown] document doc_1 · path=docs/doc_1.json · reason=unknown_dependency → 修复：nf stale recompute --confirm（只重算受影响项）；ignore 只记录 ack，不解除阻断",
            "unknown item blocker uses data_stale_unknown");
        Eq(check, StaleText.Icon("stale"), "⚠ STALE", "icon stale");
        Eq(check, StaleText.Icon("unknown"), "？UNKNOWN", "icon unknown");
        Eq(check, StaleText.Icon("fresh"), "✓ FRESH", "icon fresh");
        Eq(check, StaleText.Icon("anything"), "✓ FRESH", "icon fallback fresh");
        Eq(check, StaleText.AllFreshDetail(), "无受影响项。", "all fresh detail");
        Eq(check, StaleText.AllFreshDigest(r), "report_digest=dig-report", "all fresh digest");
        Eq(check, StaleText.AllFreshOldDraft(), "没有旧稿需要标注：当前产物与活动数据集摘要一致。", "all fresh old draft");
    }

    private const string PreflightJson = """
        {
          "schema": "nf-data-stale-preflight/1",
          "can_deliver": false,
          "state": "stale",
          "summary": {"stale": 1, "fresh": 0, "unknown": 2, "stale_outputs": 0},
          "report_digest": "pf-dig",
          "blockers": [
            {"code": "data_stale", "kind": "computed_number", "id": "num_1", "path": "p",
             "message": "msg", "fix": "fix"},
            "junk",
            {"code": "data_stale_unknown", "kind": "document", "id": "doc_1"}
          ],
          "report": {"schema": "nf-data-stale/1", "id": "dst_pf", "state": "stale",
            "report_digest": "rf-dig", "summary": {"stale": 1, "fresh": 0, "unknown": 2, "stale_outputs": 0},
            "preflight": {"blocking": true, "can_deliver": false},
            "stale_items": [{"kind": "computed_number", "id": "num_1", "state": "stale"}],
            "unknown_items": []}
        }
        """;

    private static void PreflightResult(Action<bool, string> check)
    {
        var pf = StaleParser.Preflight(Resp(PreflightJson));
        check(pf is not null, "preflight parses (schema nf-data-stale-preflight/1)");
        if (pf is null) return;
        Eq(check, pf.Schema, "nf-data-stale-preflight/1", "preflight schema");
        Eq(check, pf.State, "stale", "preflight state");
        Eq(check, pf.ReportDigest, "pf-dig", "preflight report digest");
        Eq(check, pf.CanDeliver, "false", "can_deliver text false");
        check(!pf.CanDeliverTruth, "can_deliver false truth");
        Eq(check, pf.Summary.Stale + "|" + pf.Summary.Unknown, "1|2", "preflight summary fields");
        check(pf.Blockers.Count == 2, "blockers skip non-object entries");
        check(pf.BlockerCount == 3, "blocker count uses raw array length");
        Eq(check, StaleText.PreflightLine(pf),
            "交付前预检：can_deliver=false · state=stale · stale=1 unknown=2 · blockers=3 · report_digest=pf-dig",
            "preflight text");
        Eq(check, StaleText.BlockerLine(pf.Blockers[0]),
            "阻断 [data_stale] computed_number num_1 · path=p · msg → 修复：fix", "blocker line");
        Eq(check, pf.Blockers[1].Code + "|" + pf.Blockers[1].Kind + "|" + pf.Blockers[1].Id,
            "data_stale_unknown|document|doc_1", "blocker sparse fields");
        check(pf.Report is not null && pf.Report.Id == "dst_pf" && pf.Report.State == "stale",
            "nested report parsed without schema gate");
        if (pf.Report is not null)
            Eq(check, StaleText.Summary(pf.Report),
                "state=stale · stale=1 fresh=0 unknown=2 · stale_outputs=0 · blocking=true can_deliver=false · report_digest=rf-dig · id=dst_pf",
                "nested report summary text");
        Eq(check, StaleText.PreflightStatus(false), "预检未通过：不得当新数交付；先重算受影响部分（ignore 只记录 ack，不解除阻断）。", "preflight blocked status");
        Eq(check, StaleText.PreflightStatus(true), "预检通过：无 stale、无 unknown，可按新稿交付。", "preflight pass status");

        var pass = StaleParser.Preflight(Resp("{\"schema\":\"nf-data-stale-preflight/1\",\"can_deliver\":true,\"state\":\"fresh\",\"summary\":{},\"blockers\":[],\"report_digest\":\"x\"}"));
        check(pass is not null, "preflight without report parses");
        if (pass is not null)
        {
            Eq(check, pass.CanDeliver, "true", "can_deliver text true");
            check(pass.CanDeliverTruth, "can_deliver JSON true is truthy");
            check(pass.Report is null, "missing report -> null report");
            check(pass.Blockers.Count == 0 && pass.BlockerCount == 0, "missing blockers -> empty");
            Eq(check, pass.Summary.Stale, "", "missing summary field empty");
        }

        var stringTrue = StaleParser.Preflight(Resp("{\"schema\":\"nf-data-stale-preflight/1\",\"can_deliver\":\"true\",\"summary\":\"not-object\",\"blockers\":\"none\",\"report\":\"not-object\"}"));
        check(stringTrue is not null, "preflight with string can_deliver parses");
        if (stringTrue is not null)
        {
            Eq(check, stringTrue.CanDeliver, "true", "string can_deliver keeps raw text");
            check(!stringTrue.CanDeliverTruth, "string true is NOT truthy for legacy local Truth");
            Eq(check, stringTrue.Summary.Stale, "", "non-object summary -> empty");
            check(stringTrue.BlockerCount == 0 && stringTrue.Blockers.Count == 0, "non-array blockers -> count 0");
            check(stringTrue.Report is null, "non-object report -> null");
        }

        check(StaleParser.Preflight(Resp("{\"schema\":\"nf-data-stale/1\"}")) is null, "preflight rejects other schema");
        check(StaleParser.Check(Resp("{\"schema\":\"nf-data-stale-preflight/1\"}")) is null, "check rejects other schema");
    }

    private const string ShowJson = """
        {
          "schema": "nf-data-stale-show/1",
          "reports": [
            {"id": "dst_a", "state": "stale", "path": "data-stale/reports/dst_a.json", "report_digest": "da"},
            "junk",
            {"id": "dst_b", "state": "fresh", "path": "data-stale/reports/dst_b.json", "report_digest": "db"}
          ],
          "count": 2
        }
        """;

    private static void ReportsList(Action<bool, string> check)
    {
        var list = StaleParser.Show(Resp(ShowJson));
        check(list is not null, "show list parses (reports array)");
        if (list is null) return;
        check(list.Count == 3, "show Count is raw array length (junk included)");
        check(list.Reports.Count == 2, "show rows skip non-object entries");
        Eq(check, StaleText.ReportRow(list.Reports[0]),
            "已保存报告 · dst_a · state=stale · path=data-stale/reports/dst_a.json · report_digest=da", "report row text");
        if (list.Reports.Count > 1)
            Eq(check, StaleText.ReportRow(list.Reports[1]),
                "已保存报告 · dst_b · state=fresh · path=data-stale/reports/dst_b.json · report_digest=db", "report row text b");
        Eq(check, StaleText.ReportsStatus(list.Count),
            "已保存报告 3 份（按 report_digest 不可变保存，可回看旧报告）。", "reports status uses raw count");

        var empty = StaleParser.Show(Resp("{\"schema\":\"nf-data-stale-show/1\",\"reports\":[]}"));
        check(empty is not null && empty.Count == 0 && empty.Reports.Count == 0, "empty reports array parses to count 0");
        check(StaleParser.Show(Resp("{\"schema\":\"nf-data-stale-show/1\",\"reports\":{}}")) is null, "non-array reports -> null");
        check(StaleParser.Show(Resp("{\"schema\":\"nf-data-stale-show/1\"}")) is null, "missing reports -> null");
    }

    private const string RecomputeOkJson = """
        {
          "schema": "nf-data-stale-operation/1", "action": "recompute", "ok": true,
          "report_before_digest": "before-dig", "report_after_digest": "after-dig",
          "changed": [{"kind": "computed_number", "id": "num_1"}, "junk"],
          "failed": [], "path": "data-stale/recomputes/stl_1.json",
          "report": {"schema": "nf-data-stale/1", "id": "dst_after", "state": "fresh",
            "report_digest": "after-dig", "summary": {"stale": 0, "fresh": 1, "unknown": 0, "stale_outputs": 0},
            "preflight": {"blocking": false, "can_deliver": true}, "stale_items": [], "unknown_items": []}
        }
        """;

    private const string RecomputeFailedJson = """
        {
          "schema": "nf-data-stale-operation/1", "action": "recompute", "ok": false,
          "changed": [], "report": null, "path": null,
          "failed": [{"code": "NF-STALE-010", "path": "nodes/n1", "message": "m", "fix": "f"}, "junk"]
        }
        """;

    private static void RecomputeResult(Action<bool, string> check)
    {
        var ok = StaleParser.Recompute(Resp(RecomputeOkJson));
        check(ok is not null, "recompute result parses");
        if (ok is not null)
        {
            check(ok.Ok, "recompute ok true");
            check(ok.Report is not null && ok.Report.Id == "dst_after", "recompute success report parsed");
            check(ok.Report is not null && ok.Report.State == "fresh", "recompute report state");
            Eq(check, ok.ReportBeforeDigest, "before-dig", "report_before_digest");
            Eq(check, ok.ReportAfterDigest, "after-dig", "report_after_digest");
            check(ok.ChangedCount == 2, "changed count raw array length");
            Eq(check, ok.Path, "data-stale/recomputes/stl_1.json", "recompute path");
            check(ok.Failed.Count == 0, "no failures");
            Eq(check, StaleText.RecomputeResult(ok),
                "重算完成（before=before-dig → after=after-dig） · changed=2 · path=data-stale/recomputes/stl_1.json", "recompute result text");
            Eq(check, StaleText.RecomputeDoneStatus(), "只重算了 stale 受影响项；fresh 节点字节不变；旧值/旧 trace/旧 report 保留。", "recompute done status");
        }

        var failed = StaleParser.Recompute(Resp(RecomputeFailedJson));
        check(failed is not null, "recompute failure result parses");
        if (failed is not null)
        {
            check(!failed.Ok, "recompute ok false");
            check(failed.Report is null, "failed recompute has no report");
            check(failed.Failed.Count == 1, "failed skips non-object entries");
            Eq(check, StaleText.FailureLine(failed.Failed[0]), "[NF-STALE-010] nodes/n1 · m → 修复：f", "failure line");
            Eq(check, StaleText.RecomputeFailedResult(), "重算失败（整次回滚，无半写）：仍保持 stale/blocked。", "recompute failed result text");
            Eq(check, StaleText.RecomputeFailedStatus(), "重算失败：旧值与旧报告保留，未变 fresh；按 code/path/fix 修复后重试。", "recompute failed status");
        }

        var stringOk = StaleParser.Recompute(Resp("{\"ok\":\"true\",\"report\":{\"id\":\"dst_s\"},\"changed\":\"none\"}"));
        check(stringOk is not null, "recompute string ok parses");
        if (stringOk is not null)
        {
            check(!stringOk.Ok, "string true ok is not boolean truth");
            check(stringOk.Report is not null && stringOk.Report.Id == "dst_s", "report still parsed with string ok");
            check(stringOk.ChangedCount == 0, "non-array changed -> count 0");
        }

        var bare = StaleParser.Recompute(Resp("{\"ok\":true}"));
        check(bare is not null && bare.Ok && bare.Report is null, "ok true without report -> Report null");
    }

    private const string IgnoreJson = """
        {
          "schema": "nf-data-stale-operation/1", "action": "ignore", "ok": true,
          "already": false, "by": "tester", "acks": [{"by": "tester"}, "junk"],
          "report": {"schema": "nf-data-stale/1", "id": "dst_1", "state": "stale",
            "report_digest": "dig", "summary": {"stale": 1},
            "preflight": {"blocking": true, "can_deliver": false},
            "stale_items": [], "unknown_items": []}
        }
        """;

    private static void IgnoreResult(Action<bool, string> check)
    {
        var op = StaleParser.Ignore(Resp(IgnoreJson));
        check(op is not null, "ignore parses when report is object");
        if (op is not null)
        {
            Eq(check, op.Report.Id, "dst_1", "ignore report id");
            Eq(check, op.Report.State, "stale", "ignore report state");
            Eq(check, op.Already, "false", "ignore already text");
            Eq(check, op.By, "tester", "ignore by");
            check(op.AcksCount == 2, "acks count raw array length");
            Eq(check, StaleText.IgnoreResult(op), "已记录 ignore ack（already=false，by=tester）· acks=2", "ignore result text");
            Eq(check, StaleText.IgnoreStatus(), "已记录暂不重算：内容仍 stale，can_deliver 仍为 false（ignore 不解除交付阻断）。", "ignore status");
            Eq(check, StaleText.Summary(op.Report),
                "state=stale · stale=1 fresh= unknown= · stale_outputs= · blocking=true can_deliver=false · report_digest=dig · id=dst_1",
                "ignore report summary text");
        }
        check(StaleParser.Ignore(Resp("{\"by\":\"x\"}")) is null, "ignore without report -> null");
        check(StaleParser.Ignore(Resp("{\"report\":null}")) is null, "ignore null report -> null");
        check(StaleParser.Ignore(Resp("{\"report\":[\"x\"]}")) is null, "ignore non-object report -> null");

        var other = StaleParser.Ignore(Resp("{\"report\":{\"id\":\"dst_2\"},\"already\":true,\"by\":\"bob\",\"acks\":\"none\"}"));
        check(other is not null, "ignore minimal report parses");
        if (other is not null)
        {
            Eq(check, other.Report.Id, "dst_2", "minimal ignore report id");
            Eq(check, other.Already, "true", "already true text");
            Eq(check, other.By, "bob", "minimal ignore by");
            check(other.AcksCount == 0, "non-array acks -> 0");
        }
    }

    private static void Helpers(Action<bool, string> check)
    {
        check(StaleJson.Truth(El("true")), "Truth accepts JSON true");
        check(!StaleJson.Truth(El("false")), "Truth rejects JSON false");
        check(!StaleJson.Truth(El("\"true\"")), "Truth rejects string true (legacy local Truth is strict)");
        check(!StaleJson.Truth(El("\"TRUE\"")), "Truth rejects string TRUE");
        check(!StaleJson.Truth(El("1")), "Truth rejects number 1");
        JsonElement? none = null;
        check(!StaleJson.Truth(none), "Truth null false");

        Eq(check, StaleJson.NodeText(null), "", "NodeText null empty");
        Eq(check, StaleJson.NodeText(El("null")), "", "NodeText JSON null empty");
        Eq(check, StaleJson.NodeText(El("42")), "42", "NodeText number raw");
        Eq(check, StaleJson.NodeText(El("true")), "true", "NodeText bool raw");
        Eq(check, StaleJson.NodeText(El("\"x\"")), "x", "NodeText string raw");
        Eq(check, StaleJson.NodeText(El("[1,2]")), "[1,2]", "NodeText array compact");
        Eq(check, StaleJson.NodeText(El("{\"a\":1}")), "{\"a\":1}", "NodeText object compact");

        var parent = El("{\"a\":null,\"b\":[1,2],\"c\":\"x\",\"o\":{\"k\":1},\"t\":true,\"n\":3}");
        Eq(check, StaleJson.Read(parent, "c"), "x", "Read string raw");
        Eq(check, StaleJson.Read(parent, "b"), "[1,2]", "Read non-string compact");
        Eq(check, StaleJson.Read(parent, "a"), "", "Read JSON null empty");
        Eq(check, StaleJson.Read(parent, "missing"), "", "Read missing empty");
        Eq(check, StaleJson.Read(parent, "t"), "true", "Read bool raw");
        Eq(check, StaleJson.Read(parent, "n"), "3", "Read number raw");
        check(StaleJson.Object(parent, "o") is not null && StaleJson.Object(parent, "c") is null, "Object only object nodes");
        check(StaleJson.Object(parent, "missing") is null, "Object missing null");
        check(StaleJson.IsArray(parent, "b") && !StaleJson.IsArray(parent, "c") && !StaleJson.IsArray(parent, "missing"), "IsArray semantics");
        check(StaleJson.ArrayCount(parent, "b") == 2 && StaleJson.ArrayCount(parent, "c") == 0 && StaleJson.ArrayCount(parent, "missing") == 0, "ArrayCount raw length");
        check(StaleJson.Truth(parent, "t") && !StaleJson.Truth(parent, "n") && !StaleJson.Truth(parent, "missing"), "Truth by property");

        var mixed = El("{\"items\":[{\"x\":1},\"j\",null,[1],{\"y\":2}],\"nums\":[1,2,3]}");
        check(StaleJson.ObjectItems(mixed, "items").Count == 2, "ObjectItems skips non-object entries");
        check(StaleJson.ObjectItems(mixed, "nums").Count == 0, "ObjectItems on scalar array empty");
        check(StaleJson.ObjectItems(mixed, "missing").Count == 0, "ObjectItems missing empty");
        check(StaleJson.ObjectItems(mixed, "items")[1].GetProperty("y").GetInt32() == 2, "ObjectItems keeps object values");
    }

    private static void EdgeCases(Action<bool, string> check)
    {
        foreach (var json in new[] { "[1,2]", "\"text\"", "null", "42" })
        {
            check(StaleParser.Check(Resp(json)) is null, "non-object check -> null: " + json);
            check(StaleParser.Preflight(Resp(json)) is null, "non-object preflight -> null: " + json);
            check(StaleParser.Show(Resp(json)) is null, "non-object show -> null: " + json);
            check(StaleParser.Recompute(Resp(json)) is null, "non-object recompute -> null: " + json);
            check(StaleParser.Ignore(Resp(json)) is null, "non-object ignore -> null: " + json);
        }
        var noResult = CoreResponse.Parse("{\"ok\":false,\"exit\":1}");
        check(StaleParser.Check(noResult) is null, "missing result -> check null");
        check(StaleParser.Preflight(noResult) is null, "missing result -> preflight null");
        check(StaleParser.Show(noResult) is null, "missing result -> show null");
        check(StaleParser.Recompute(noResult) is null, "missing result -> recompute null");
        check(StaleParser.Ignore(noResult) is null, "missing result -> ignore null");

        check(StaleParser.Check(Resp("{\"state\":\"fresh\"}")) is null, "check requires schema");

        var bare = StaleParser.Check(Resp("{\"schema\":\"nf-data-stale/1\"}"));
        check(bare is not null, "bare report with schema parses");
        if (bare is not null)
        {
            check(bare.Items.Count == 0, "missing item arrays -> no items");
            Eq(check, StaleText.Summary(bare),
                "state= · stale= fresh= unknown= · stale_outputs= · blocking= can_deliver= · report_digest= · id=",
                "bare summary keeps field labels");
        }

        var nonArray = StaleParser.Check(Resp("{\"schema\":\"nf-data-stale/1\",\"stale_items\":\"none\",\"unknown_items\":{},\"summary\":\"x\",\"preflight\":\"y\"}"));
        check(nonArray is not null, "non-array items parse to empty report");
        if (nonArray is not null)
        {
            check(nonArray.Items.Count == 0, "non-array item lists -> no items");
            Eq(check, nonArray.Summary.Stale, "", "non-object summary empty");
            Eq(check, nonArray.Preflight.CanDeliver, "", "non-object preflight empty");
        }
    }

    private static void ViewModelShape(Action<bool, string> check)
    {
        var vm = new StalePageViewModel(new DataStaleService(null!, "root-stale-x"));
        Eq(check, vm.Root, "root-stale-x", "view model Root forwards service");
        check(typeof(StaleCall<StaleReportView>).IsGenericType, "typed call wrapper exists");
        check(typeof(StaleCall<StalePreflightView>).IsGenericType, "typed call wrapper preflight exists");
        check(typeof(StaleCall<StaleReportsView>).IsGenericType, "typed call wrapper reports exists");
        check(typeof(StaleCall<StaleRecomputeView>).IsGenericType, "typed call wrapper recompute exists");
        check(typeof(StaleCall<StaleIgnoreView>).IsGenericType, "typed call wrapper ignore exists");
        var t = typeof(StalePageViewModel);
        check(t.GetMethod("Check") is not null && t.GetMethod("Preflight") is not null && t.GetMethod("Show") is not null,
            "view model exposes read-only calls");
        check(t.GetMethod("Recompute") is not null && t.GetMethod("Ignore") is not null, "view model exposes write calls");
        Eq(check, t.GetProperty("Root") is not null ? "root" : "", "root", "view model exposes Root");
        var rc = t.GetMethod("Recompute")!.GetParameters();
        check(rc.Length == 1 && rc[0].ParameterType == typeof(bool), "Recompute forwards confirm bool only");
        var ig = t.GetMethod("Ignore")!.GetParameters();
        check(ig.Length == 3 && ig[0].ParameterType == typeof(string) && ig[1].ParameterType == typeof(string) && ig[2].ParameterType == typeof(bool),
            "Ignore forwards by/note/confirm");
    }
}
