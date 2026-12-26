using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Environment;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：EnvironmentPage typed view / parser / 文案 / ViewModel 边界单测（不依赖 core/UI）。</summary>
internal static class EnvironmentViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            FingerprintViews(check);
            FingerprintFontLimits(check);
            DiffViews(check);
            ListingViews(check);
            RebuildViews(check);
            SaveViews(check);
            ViewModelState(check);
            NullShapes(check);
        }
        catch (Exception ex)
        {
            check(false, "EnvironmentViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string FingerprintJson = """
        {
          "schema":"nf-environment-fingerprint/1","id":"env_abc","environment_digest":"dig123",
          "captured_at":"2026-12-25T00:00:00Z",
          "os":{"family":"windows","version":"10.0"},"arch":"x86_64","runtime":{"core":"0.9.1"},
          "locale":"de-DE","locale_source":"override:flag","timezone":"UTC","timezone_source":"override:flag",
          "overrides":{"locale":"de-DE","timezone":"UTC","source":"flag"},
          "fonts_info":{"available":true,"returned":2,"total":3,"limit":2,"truncated":true,"source":"custom-fonts","reason":"x"},
          "fonts":[{"name":"Arial.ttf","source":"custom-fonts"},{"name":"b.ttf","source":"custom-fonts"},"skip"],
          "extra":{"keep":"me"}
        }
        """;

    private static void FingerprintViews(Action<bool, string> check)
    {
        var fp = EnvironmentViewParser.Fingerprint(Resp(FingerprintJson));
        check(fp is not null, "fingerprint parsed");
        if (fp is null) return;
        check(fp.Id == "env_abc" && fp.EnvironmentDigest == "dig123" && fp.CapturedAt == "2026-12-25T00:00:00Z", "fingerprint header");
        check(fp.OsFamily == "windows" && fp.OsVersion == "10.0" && fp.Arch == "x86_64" && fp.RuntimeCore == "0.9.1", "os/arch/core");
        check(fp.Locale == "de-DE" && fp.LocaleSource == "override:flag" && fp.Timezone == "UTC" && fp.TimezoneSource == "override:flag", "locale/timezone");
        check(fp.OverrideLocale == "de-DE" && fp.OverrideTimezone == "UTC" && fp.OverrideSource == "flag", "overrides");
        check(fp.FontsAvailable == "true" && fp.FontsReturned == "2" && fp.FontsTotal == "3" && fp.FontsLimit == "2" && fp.FontsTruncated == "true" && fp.FontsSource == "custom-fonts" && fp.FontsReason == "x", "fonts_info S semantics");
        check(fp.Fonts.Count == 2 && fp.Fonts[0].Name == "Arial.ttf" && fp.Fonts[0].Source == "custom-fonts" && fp.Fonts[1].Name == "b.ttf", "fonts object items only");
        Eq(check, EnvironmentPageText.Fingerprint(fp),
            "os=windows 10.0 · arch=x86_64 · core=0.9.1 · locale=de-DE（source=override:flag） · timezone=UTC（source=override:flag）" +
            " · overrides: locale=de-DE timezone=UTC source=flag · fonts: available=true returned=2/3 limit=2 truncated=true source=custom-fonts · reason=x",
            "fingerprint text");
        Eq(check, EnvironmentPageText.Digest(fp),
            "环境指纹 env_abc · environment_digest=dig123 · captured_at=2026-12-25T00:00:00Z · schema=nf-environment-fingerprint/1",
            "digest text");
        var lines = EnvironmentPageText.FontLines(fp);
        check(lines.Count == 2, "font lines count");
        Eq(check, lines[0], "Arial.ttf · source=custom-fonts", "font line 0");
        Eq(check, lines[1], "b.ttf · source=custom-fonts", "font line 1");
        Eq(check, EnvironmentPageText.CaptureStatus(fp),
            "已采集环境指纹：env_abc（若填了覆盖，已记入 overrides 并进 digest）", "capture status");

        var missing = EnvironmentViewParser.Fingerprint(Resp("{}"));
        check(missing is not null, "empty fingerprint parsed");
        if (missing is not null)
        {
            check(missing.OsFamily == "" && missing.FontsReturned == "" && missing.Fonts.Count == 0, "missing nested -> empty");
            Eq(check, EnvironmentPageText.Fingerprint(missing),
                "os=  · arch= · core= · locale=（source=） · timezone=（source=） · overrides: locale= timezone= source= · fonts: available= returned=/ limit= truncated= source=",
                "empty fingerprint text");
            var emptyLines = EnvironmentPageText.FontLines(missing);
            check(emptyLines.Count == 1, "empty font lines count");
            Eq(check, emptyLines[0], "（空：字体目录不可读或未发现字体；见 fonts_info.available/reason）", "empty font line");
        }

        var blankReason = EnvironmentViewParser.Fingerprint(Resp("{\"fonts_info\":{\"reason\":\"   \",\"available\":false}}"));
        check(blankReason is not null && blankReason.FontsReason == "   ", "whitespace reason kept in view");
        if (blankReason is not null)
            check(!EnvironmentPageText.Fingerprint(blankReason).Contains("reason=", StringComparison.Ordinal), "whitespace reason omitted in text");
        var nonString = EnvironmentViewParser.Fingerprint(Resp("{\"fonts_info\":{\"reason\":5,\"available\":\"false\"}}"));
        check(nonString is not null && nonString.FontsAvailable == "false" && nonString.FontsReason == "5", "string bool/number S semantics");
        if (nonString is not null)
            check(EnvironmentPageText.Fingerprint(nonString).EndsWith(" · reason=5", StringComparison.Ordinal), "non-string reason rendered compactly");
    }

    private static void FingerprintFontLimits(Action<bool, string> check)
    {
        var sb = new System.Text.StringBuilder();
        sb.Append("{\"id\":\"env_many\",\"fonts\":[");
        for (var i = 0; i < 62; i++)
        {
            if (i > 0) sb.Append(',');
            sb.Append("{\"name\":\"f").Append(i).Append(".ttf\",\"source\":\"s\"}");
        }
        sb.Append("]}");
        var many = EnvironmentViewParser.Fingerprint(Resp(sb.ToString()));
        check(many is not null, "62-font fingerprint parsed");
        if (many is null) return;
        check(many.Fonts.Count == 62, "all object fonts counted");
        var lines = EnvironmentPageText.FontLines(many);
        check(lines.Count == 61, "60 shown + overflow line");
        Eq(check, lines[0], "f0.ttf · source=s", "font 0 line");
        Eq(check, lines[59], "f59.ttf · source=s", "font 59 line");
        Eq(check, lines[60], "…（仅显示前 60 / 共 62 项；完整清单见 JSON）", "font overflow line");

        var sixty = EnvironmentViewParser.Fingerprint(Resp("{\"fonts\":[" + string.Join(",", Enumerable.Range(0, 60).Select(i => "{\"name\":\"f" + i + ".ttf\"}")) + "]}"));
        check(sixty is not null, "60-font fingerprint parsed");
        if (sixty is not null) check(EnvironmentPageText.FontLines(sixty).Count == 60, "exactly 60 fonts -> no overflow line");
        check(sixty is not null && EnvironmentPageText.FontLines(sixty)[0] == "f0.ttf · source=", "missing source -> empty");
    }

    private const string DiffJson = """
        {
          "id":"ed_1","equal":false,"diff_digest":"dd","old_id":"env_a","new_id":"env_b",
          "fields":[
            {"field":"locale","old":"de-DE","new":"en-US","state":"diff"},
            {"field":"arch","old":"x64","new":"x64","state":"equal"},
            {"field":"overrides.locale","old":null,"new":"de-DE","state":"diff"},
            {"field":"flags","old":["a",1],"new":{"k":true},"state":"diff"},
            "skip"
          ],
          "fonts":{"added":["c.ttc","d.otf"],"removed":["Zed.otf"],"changed":[],"old_count":3,"new_count":4},
          "summary":{"total":19,"equal":16,"diff":3,"state":"diff",
                     "changed_fields":["locale","timezone"],"effective_changed_fields":["locale"]}
        }
        """;

    private static void DiffViews(Action<bool, string> check)
    {
        var d = EnvironmentViewParser.Diff(Resp(DiffJson));
        check(d is not null, "diff parsed");
        if (d is null) return;
        check(d.Id == "ed_1" && d.Equal == "false" && !d.IsEqual && d.DiffDigest == "dd" && d.OldId == "env_a" && d.NewId == "env_b", "diff header");
        check(d.Fields.Count == 4, "diff object fields only");
        Eq(check, EnvironmentPageText.Diff(d),
            "环境差异 ed_1 · equal=false · diff_digest=dd · old=env_a → new=env_b\n" +
            "[DIFF] locale: de-DE → en-US\n" +
            "[EQUAL] arch: x64 → x64\n" +
            "[DIFF] overrides.locale:  → de-DE\n" +
            "[DIFF] flags: [\"a\",1] → {\"k\":true}\n" +
            "[ADDED] 字体（2）：c.ttc, d.otf\n" +
            "[REMOVED] 字体（1）：Zed.otf\n" +
            "summary: total=19 equal=16 diff=3 state=diff changed_fields=[\"locale\",\"timezone\"] effective_changed_fields=[\"locale\"]",
            "diff text");
        Eq(check, EnvironmentPageText.DiffStatus(d), "已对比：环境有差异（见 [DIFF] 与字体变更）", "diff status different");

        var eq = EnvironmentViewParser.Diff(Resp("{\"equal\":true,\"fonts\":{\"added\":[],\"changed\":[],\"removed\":[]}}"));
        check(eq is not null && eq.IsEqual && eq.Equal == "true", "equal true");
        if (eq is not null)
        {
            Eq(check, EnvironmentPageText.DiffStatus(eq), "已对比：环境相同（equal=true）", "diff status equal");
            Eq(check, EnvironmentPageText.Diff(eq), "环境差异  · equal=true · diff_digest= · old= → new=", "empty diff text has no extra lines");
        }
        var strTrue = EnvironmentViewParser.Diff(Resp("{\"equal\":\"True\"}"));
        check(strTrue is not null && strTrue.IsEqual, "string True is equal");
        var numOne = EnvironmentViewParser.Diff(Resp("{\"equal\":1}"));
        check(numOne is not null && !numOne.IsEqual, "number 1 is not truthy");
        var strFalse = EnvironmentViewParser.Diff(Resp("{\"equal\":\"false\"}"));
        check(strFalse is not null && !strFalse.IsEqual, "string false is not truthy");

        var fontTexts = EnvironmentViewParser.Diff(Resp("{\"fonts\":{\"changed\":[1,null,\"x\"],\"added\":\"nope\"}}"));
        check(fontTexts is not null && fontTexts.FontsAdded.Count == 0 && fontTexts.FontsChanged.Count == 3, "font diff non-array skipped; all array items counted");
        if (fontTexts is not null)
            Eq(check, EnvironmentPageText.Diff(fontTexts), "环境差异  · equal= · diff_digest= · old= → new=\n[CHANGED] 字体（3）：1, , x", "font diff text items");
    }

    private const string ListJson = """
        {
          "root":"C:/root","count":2,"runs_count":1,
          "snapshots":[
            {"id":"env_1","valid":true,"issues_count":0,"os":"windows","arch":"x64","core":"1.0",
             "locale":"zh-CN","timezone":"Asia/Shanghai","fonts_count":12,
             "environment_digest":"d1","path":"environment-snapshots/env_1.json"},
            "skip"
          ],
          "runs":[
            {"run_id":"r1","run_dir":"runs/po_demo/r1","has_environment":true,"valid":true,
             "environment_id":"env_1","environment_digest":"d1"},
            "skip"
          ],
          "invalid":[{"path":"environment-snapshots/bad.json","code":"NF-ENV-004","message":"坏文件"},"skip"]
        }
        """;

    private static void ListingViews(Action<bool, string> check)
    {
        var l = EnvironmentViewParser.Listing(Resp(ListJson));
        check(l is not null, "list parsed");
        if (l is null) return;
        check(l.Root == "C:/root" && l.Count == "2" && l.RunsCount == "1", "list header fields");
        check(l.Snapshots.Count == 1 && l.Runs.Count == 1 && l.Invalid.Count == 1, "list object items only");
        check(l.Snapshots[0].Valid == "true" && l.Snapshots[0].IssuesCount == "0" && l.Snapshots[0].FontsCount == "12", "snapshot S semantics");
        Eq(check, EnvironmentPageText.Listing(l),
            "环境指纹清单（root=C:/root）：快照 2 份 · runs 1 个\n" +
            "[SNAPSHOT] env_1 · valid=true issues=0 · os=windows arch=x64 core=1.0 · locale=zh-CN timezone=Asia/Shanghai · fonts=12 · digest=d1 · environment-snapshots/env_1.json\n" +
            "[RUN] r1 · runs/po_demo/r1 · has_environment=true · valid=true · env=env_1 · digest=d1\n" +
            "[INVALID] environment-snapshots/bad.json · NF-ENV-004 · 坏文件",
            "list text");
        var empty = EnvironmentViewParser.Listing(Resp("{}"));
        check(empty is not null && empty.Snapshots.Count == 0, "empty list parsed");
        if (empty is not null)
            Eq(check, EnvironmentPageText.Listing(empty), "环境指纹清单（root=）：快照  份 · runs  个", "empty list header");
    }

    private const string BaseFpJson = """
        {"schema":"nf-environment-fingerprint/1","id":"env_base","environment_digest":"db","captured_at":"T1",
         "os":{"family":"windows","version":"10"},"arch":"x64","runtime":{"core":"1.0"},
         "locale":"en-US","locale_source":"ambient","timezone":"UTC","timezone_source":"ambient",
         "overrides":{"locale":null,"timezone":null,"source":"ambient"},
         "fonts_info":{"available":true,"returned":1,"total":1,"limit":10,"truncated":false,"source":"system"},
         "fonts":[{"name":"a.ttf","source":"system"}]}
        """;

    private const string NewFpJson = """
        {"schema":"nf-environment-fingerprint/1","id":"env_new","environment_digest":"dn","captured_at":"T2",
         "os":{"family":"windows","version":"10"},"arch":"x64","runtime":{"core":"1.0"},
         "locale":"de-DE","locale_source":"override:flag","timezone":"Asia/Shanghai","timezone_source":"override:flag",
         "overrides":{"locale":"de-DE","timezone":"Asia/Shanghai","source":"flag"},
         "fonts_info":{"available":true,"returned":1,"total":1,"limit":10,"truncated":false,"source":"system"},
         "fonts":[{"name":"a.ttf","source":"system"}]}
        """;

    private static string RebuildJson(string env) => "{\"id\":\"rb_1\",\"classification\":\"environment_only\",\"verdict\":\"identical\",\"report_digest\":\"rd\",\"environment\":" + env + ",\"blockers\":[{\"code\":\"NF-RB-030\",\"path\":\"environment\",\"message\":\"有差异\",\"fix\":\"重跑\"},\"skip\"]}";

    private static string EnvWithDiff() => "{\"comparison\":\"different\",\"effective_changed_fields\":[\"locale\",\"timezone\"],\"reason\":\"环境不同\"," +
        "\"baseline\":" + BaseFpJson + ",\"rebuild\":" + NewFpJson + "," +
        "\"diff\":{\"equal\":false,\"diff_digest\":\"dd2\",\"fields\":[" +
        "{\"field\":\"locale\",\"old\":\"en-US\",\"new\":\"de-DE\",\"state\":\"diff\"}," +
        "{\"field\":\"arch\",\"old\":\"x64\",\"new\":\"x64\",\"state\":\"equal\"}," +
        "{\"field\":\"tz\",\"old\":\"UTC\",\"new\":\"Asia/Shanghai\",\"state\":\"diff\"},\"skip\"]," +
        "\"summary\":{\"total\":3,\"equal\":1,\"diff\":2,\"state\":\"diff\"}}}";

    private static void RebuildViews(Action<bool, string> check)
    {
        var rep = EnvironmentViewParser.Rebuild(Resp(RebuildJson(EnvWithDiff())));
        check(rep is not null, "rebuild parsed");
        if (rep is null) return;
        check(rep.Id == "rb_1" && rep.Classification == "environment_only" && rep.Verdict == "identical" && rep.ReportDigest == "rd", "rebuild header");
        check(rep.Environment is not null, "rebuild environment parsed");
        if (rep.Environment is null) return;
        check(rep.Environment.Comparison == "different" && rep.Environment.EffectiveChangedFields == "[\"locale\",\"timezone\"]" && rep.Environment.Reason == "环境不同", "rebuild env S semantics");
        check(rep.Environment.Baseline is not null && rep.Environment.Baseline.Id == "env_base" && rep.Environment.Baseline.OverrideLocale == "" && rep.Environment.Rebuild is not null && rep.Environment.Rebuild.Id == "env_new" && rep.Environment.Rebuild.OverrideLocale == "de-DE", "rebuild baseline/rebuild fingerprints");
        check(rep.Environment.Diff is not null && rep.Environment.Diff.Fields.Count == 3 && rep.Environment.Diff.DiffDigest == "dd2", "rebuild diff object + fields");
        Eq(check, EnvironmentPageText.Baseline(rep),
            "baseline: env_base · digest=db · locale=en-US timezone=UTC · os=windows 10 arch=x64 core=1.0 · fonts=1/1 · overrides(locale=, timezone=, source=ambient)\n" +
            "rebuild: env_new · digest=dn · locale=de-DE timezone=Asia/Shanghai · os=windows 10 arch=x64 core=1.0 · fonts=1/1 · overrides(locale=de-DE, timezone=Asia/Shanghai, source=flag)",
            "baseline text");
        Eq(check, EnvironmentPageText.RebuildDiff(rep),
            "[DIFF] locale: en-US → de-DE\n[DIFF] tz: UTC → Asia/Shanghai\ndiff_digest=dd2 · summary={\"total\":3,\"equal\":1,\"diff\":2,\"state\":\"diff\"}",
            "rebuild diff text");
        check(rep.Blockers.Count == 1, "rebuild blockers object items only");
        Eq(check, EnvironmentPageText.Blockers(rep), "[NF-RB-030] path=environment · 有差异 · fix: 重跑", "blockers text");
        Eq(check, EnvironmentPageText.RebuildStatus(rep), "已覆盖重跑：environment_only · report=rb_1 · report_digest=rd", "rebuild status");

        var emptyFields = EnvironmentViewParser.Rebuild(Resp(RebuildJson("{\"diff\":{\"diff_digest\":\"dd\",\"summary\":\"s\",\"fields\":[]},\"baseline\":{},\"rebuild\":{}}")));
        check(emptyFields is not null && emptyFields.Environment?.Diff is not null, "empty fields array still yields diff view");
        if (emptyFields is not null && emptyFields.Environment?.Diff is not null)
            Eq(check, EnvironmentPageText.RebuildDiff(emptyFields), "diff_digest=dd · summary=s", "empty fields only digest line");

        var noFields = EnvironmentViewParser.Rebuild(Resp(RebuildJson("{\"diff\":{\"diff_digest\":\"dd\",\"fields\":\"nope\"}}")));
        check(noFields is not null && noFields.Environment?.Diff is null, "non-array fields -> no diff view");
        if (noFields is not null)
        {
            Eq(check, EnvironmentPageText.RebuildDiff(noFields), "（无环境差异字段 / 基线无环境可比较）", "no fields fallback");
            Eq(check, EnvironmentPageText.Blockers(noFields), "[NF-RB-030] path=environment · 有差异 · fix: 重跑", "blockers independent of env");
        }

        var noEnv = EnvironmentViewParser.Rebuild(Resp("{\"id\":\"rb_old\",\"classification\":\"unclassified\",\"verdict\":\"different\",\"report_digest\":\"rdo\"}"));
        check(noEnv is not null && noEnv.Environment is null && noEnv.Blockers.Count == 0, "legacy report without environment");
        if (noEnv is not null)
        {
            Eq(check, EnvironmentPageText.Baseline(noEnv),
                "baseline: （null：基线 run 未记录 environment）\nrebuild: （null：基线 run 未记录 environment）", "legacy baseline text");
            Eq(check, EnvironmentPageText.RebuildDiff(noEnv), "（无环境差异字段 / 基线无环境可比较）", "legacy diff fallback");
            Eq(check, EnvironmentPageText.Blockers(noEnv), "", "legacy blockers empty");
            Eq(check, EnvironmentPageText.RebuildStatus(noEnv), "已覆盖重跑：unclassified · report=rb_old · report_digest=rdo", "legacy status");
        }
    }

    private static void SaveViews(Action<bool, string> check)
    {
        var s = EnvironmentViewParser.Save(Resp("{\"saved\":true,\"already\":false,\"path\":\"environment-snapshots/env_x.json\",\"env_id\":\"env_x\",\"environment_digest\":\"d9\",\"confirm\":true}"));
        check(s is not null && s.Path == "environment-snapshots/env_x.json" && s.Already == "false" && s.EnvironmentDigest == "d9", "save parsed");
        if (s is not null)
            Eq(check, EnvironmentPageText.Saved(s), "已保存：environment-snapshots/env_x.json（already=false，environment_digest=d9）", "saved status");
        Eq(check, EnvironmentPageText.ShowStatus(), "已显示环境快照（摘要/id 复算自洽）", "show status");
        Eq(check, EnvironmentPageText.ListStatus(), "已列出环境快照与运行环境", "list status");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var a = EnvironmentViewParser.Fingerprint(Resp(FingerprintJson));
        var b = EnvironmentViewParser.Fingerprint(Resp(NewFpJson));
        var cResp = Resp(NewFpJson);
        var c = EnvironmentViewParser.Fingerprint(cResp);
        check(a is not null && b is not null && c is not null, "vm fixtures parsed");
        if (a is null || b is null || c is null) return;

        var vm = new EnvironmentPageViewModel();
        check(vm.Current is null && vm.Previous is null && vm.CurrentRaw is null && vm.PreviousRaw is null, "vm initial empty");
        vm.ClearCurrent();
        check(vm.Current is null && vm.CurrentRaw is null, "vm clear on empty is safe");

        vm.AcceptCapture(a);
        check(ReferenceEquals(vm.Current, a) && vm.Previous is null && vm.PreviousRaw is null, "first capture sets current only");
        check(vm.CurrentRaw is not null, "first capture keeps raw object");
        if (vm.CurrentRaw is not null)
        {
            check(vm.CurrentRaw["id"]?.GetValue<string>() == "env_abc", "raw id preserved");
            check(vm.CurrentRaw["extra"]?["keep"]?.GetValue<string>() == "me", "raw keeps unshown fields");
            check(vm.CurrentRaw["fonts"] is JsonArray rawFonts && rawFonts.Count == 3, "raw keeps non-object array entries");
        }

        vm.AcceptCapture(b);
        check(ReferenceEquals(vm.Current, b) && ReferenceEquals(vm.Previous, a), "second capture shifts previous");
        check(vm.PreviousRaw?["id"]?.GetValue<string>() == "env_abc" && vm.CurrentRaw?["id"]?.GetValue<string>() == "env_new", "previous/current raw match views");

        vm.ClearCurrent();
        check(vm.Current is null && vm.CurrentRaw is null, "clear drops current");
        check(ReferenceEquals(vm.Previous, a) && vm.PreviousRaw?["id"]?.GetValue<string>() == "env_abc", "clear keeps previous (old ClearDisplay semantics)");

        vm.AcceptShown(c);
        check(ReferenceEquals(vm.Current, c) && ReferenceEquals(vm.Previous, a), "show sets current only");
        check(vm.CurrentRaw is not null && vm.CurrentRaw["id"]?.GetValue<string>() == "env_new", "show keeps raw object");
        check(vm.PreviousRaw?["id"]?.GetValue<string>() == "env_abc", "show does not replace previous raw");

        vm.AcceptCapture(b);
        check(ReferenceEquals(vm.Current, b) && ReferenceEquals(vm.Previous, c), "capture after show shifts shown into previous");
        check(vm.PreviousRaw is not null && vm.PreviousRaw["id"]?.GetValue<string>() == "env_new", "capture after show previous raw = shown");

        var manual = new EnvironmentFingerprintView { Id = "env_manual" };
        var vm2 = new EnvironmentPageViewModel();
        vm2.AcceptCapture(manual);
        check(vm2.CurrentRaw is not null && vm2.CurrentRaw.Count == 0, "manual view without raw still yields empty object");
    }

    private static void NullShapes(Action<bool, string> check)
    {
        check(EnvironmentViewParser.Fingerprint(Resp("[]")) is null, "fingerprint non-object -> null");
        check(EnvironmentViewParser.Fingerprint(Resp("null")) is null, "fingerprint null -> null");
        check(EnvironmentViewParser.Diff(Resp("[]")) is null, "diff non-object -> null");
        check(EnvironmentViewParser.Listing(Resp("\"x\"")) is null, "list non-object -> null");
        check(EnvironmentViewParser.Rebuild(Resp("[]")) is null, "rebuild non-object -> null");
        check(EnvironmentViewParser.Save(Resp("[]")) is null, "save non-object -> null");
        var err = CoreResponse.Parse("{\"ok\":false,\"exit\":3,\"error\":{\"code\":\"NF-ENV-005\",\"message\":\"m\",\"fix\":\"f\"}}");
        check(err.Result is null, "error response has no result");
        check(EnvironmentViewParser.Fingerprint(err) is null && EnvironmentViewParser.Diff(err) is null, "error response -> null");
        check(EnvironmentViewParser.Listing(err) is null && EnvironmentViewParser.Rebuild(err) is null && EnvironmentViewParser.Save(err) is null, "error response -> null (all)");
    }
}
