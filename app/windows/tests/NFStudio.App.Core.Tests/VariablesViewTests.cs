using NFStudio.App.Core.Domain.Variables;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：VariablesPage typed view / parser / 文案 / ViewModel 边界单测（不依赖 core/UI）。</summary>
internal static class VariablesViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            ManifestViews(check);
            ManifestCountAndOptionalFields(check);
            ListingViews(check);
            UsageViews(check);
            AuditViews(check);
            ReceiptViews(check);
            ViewModelState(check);
            NullShapes(check);
        }
        catch (Exception ex)
        {
            check(false, "VariablesViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string ManifestJson = """
        {
          "schema":"nf-runtime-variables/1","id":"rv_abc","variables_digest":"dig123",
          "captured_at":"2026-12-18T00:30:00Z","revision":3,
          "variables":[
            {"name":"today","value":"2026-12-18","kind":"date","timezone":"Asia/Shanghai",
             "frozen":true,"source":"clock","seed":"s1","draw":2,"env":"X",
             "used_by":[
               {"slot":"SLT-01","path":"sections[0].slots[0]","artifact":"result.md","anchor":"a"},
               {"slot":"SLT-02"},
               "skip",
               {}
             ]},
            {"name":"rnd","value":"abc","kind":"random","frozen":false,"source":"seed",
             "seed":"","draw":null,"used_by":[]},
            {"name":"plain","value":12,"kind":"number","frozen":"false","source":null,
             "timezone":null,"used_by":"nope"},
            "skip"
          ],
          "extra":{"keep":"me"}
        }
        """;

    private static void ManifestViews(Action<bool, string> check)
    {
        var m = VariablesViewParser.Manifest(Resp(ManifestJson));
        check(m is not null, "manifest parsed");
        if (m is null) return;
        check(m.Id == "rv_abc" && m.Schema == "nf-runtime-variables/1" && m.VariablesDigest == "dig123", "manifest header");
        check(m.CapturedAt == "2026-12-18T00:30:00Z" && m.Revision == "3", "manifest captured/revision");
        check(m.VariableCount == 4 && m.Variables.Count == 3, "manifest counts objects only in list, array length in header");
        var v = m.Variables[0];
        check(v.Name == "today" && v.Value == "2026-12-18" && v.Kind == "date", "variable basic fields");
        check(v.Frozen == "true" && v.Source == "clock" && v.Timezone == "Asia/Shanghai" && v.Env == "X", "variable extra fields");
        check(v.Seed == "s1" && v.Draw == "2", "seed/draw text");
        check(v.HasUsedBy && v.UsedBy.Count == 4, "used_by keeps array entries");
        check(v.UsedBy[0].IsObject && v.UsedBy[0].Slot == "SLT-01" && v.UsedBy[0].Path == "sections[0].slots[0]" && v.UsedBy[0].Artifact == "result.md" && v.UsedBy[0].Anchor == "a", "used_by object parse");
        check(!v.UsedBy[2].IsObject && v.UsedBy[3].IsObject, "used_by non-object flagged");
        check(v.UsedBy[1].IsObject && v.UsedBy[1].Slot == "SLT-02" && v.UsedBy[1].Path == "", "used_by missing fields empty");
        var rnd = m.Variables[1];
        check(rnd.Seed == "" && rnd.Draw is null && rnd.HasUsedBy && rnd.UsedBy.Count == 0, "empty seed present vs null draw");
        var plain = m.Variables[2];
        check(plain.Value == "12" && plain.Frozen == "false" && plain.Source == "" && plain.Timezone == "" && plain.Seed is null && plain.Draw is null, "number/string/null fields");
        check(!plain.HasUsedBy && plain.UsedBy.Count == 0, "non-array used_by ignored");

        var display = VariablesPageText.Manifest(m);
        var lines = display.Text.Split('\n');
        Eq(check, lines[0], "运行时变量清单 rv_abc · schema=nf-runtime-variables/1 · 变量 4 个", "manifest header line");
        Eq(check, lines[1], "today = 2026-12-18 [date · frozen=true · source=clock · timezone=Asia/Shanghai · seed=s1 · draw=2 · env=X]", "manifest variable line");
        Eq(check, lines[2], "    ↳ 用于 slot=SLT-01 · path=sections[0].slots[0] · artifact=result.md · anchor=a", "used_by full line");
        Eq(check, lines[3], "    ↳ 用于 slot=SLT-02", "used_by partial line");
        Eq(check, lines[4], "    ↳ 用于 ", "used_by non-object line");
        Eq(check, lines[5], "    ↳ 用于 （无定位符）", "used_by empty object line");
        Eq(check, lines[6], "rnd = abc [random · frozen=false · source=seed · seed=]", "empty seed rendered");
        Eq(check, lines[7], "    （未声明 used_by：若产物中实际出现该值，审计会报 NF-VAR-020 未记录用法）", "empty used_by note");
        Eq(check, lines[8], "plain = 12 [number · frozen=false · source=]", "plain variable line");
        check(lines.Length == 9 && display.ListItems.Count == 7, "manifest line/item counts");
        check(display.ListItems[0] == lines[1] && display.ListItems[1] == lines[2] && display.ListItems[5] == lines[6] && display.ListItems[6] == lines[8], "list items exclude header and empty used_by note");
        Eq(check, VariablesPageText.Digest(m),
            "变量摘要 variables_digest=dig123 · id=rv_abc · captured_at=2026-12-18T00:30:00Z · revision=3 · schema=nf-runtime-variables/1（captured_at/revision 不进摘要；与 CLI/MCP 同摘要）",
            "digest text");
        Eq(check, VariablesPageText.ResolveStatus(m), "已解析变量清单：rv_abc（未冻结：frozen=false；要挂 run 需先冻结 freeze）", "resolve status");
        Eq(check, VariablesPageText.ShowStatus(), "已显示可变项清单：校验通过", "show status");
        Eq(check, VariablesPageText.ListStatus(), "已列出运行时变量快照与运行清单", "list status");
    }

    private static void ManifestCountAndOptionalFields(Action<bool, string> check)
    {
        var empty = VariablesViewParser.Manifest(Resp("{}"));
        check(empty is not null, "empty manifest parsed");
        if (empty is not null)
        {
            check(empty.VariableCount == 0 && empty.Variables.Count == 0, "empty manifest counts");
            Eq(check, VariablesPageText.Manifest(empty).Text, "运行时变量清单  · schema= · 变量 0 个", "empty manifest header");
            Eq(check, VariablesPageText.Digest(empty),
                "变量摘要 variables_digest= · id= · captured_at= · revision= · schema=（captured_at/revision 不进摘要；与 CLI/MCP 同摘要）",
                "empty manifest digest");
        }
        var bad = VariablesViewParser.Manifest(Resp("{\"variables\":{}}"));
        check(bad is not null && bad.VariableCount == 0 && bad.Variables.Count == 0, "non-array variables ignored");
        var mixed = VariablesViewParser.Manifest(Resp("{\"variables\":[1,2,{\"name\":\"a\"}]}"));
        check(mixed is not null && mixed.VariableCount == 3 && mixed.Variables.Count == 1 && mixed.Variables[0].Name == "a", "mixed variables array count");
        var opt = VariablesViewParser.Manifest(Resp("{\"variables\":[{\"name\":\"n\",\"timezone\":\"  \",\"env\":\"E\",\"seed\":{\"a\":1},\"draw\":false}]}"));
        check(opt is not null && opt.Variables.Count == 1, "optional fields manifest parsed");
        if (opt is not null)
        {
            var n = opt.Variables[0];
            check(n.Timezone == "  " && n.Env == "E", "whitespace timezone kept in view");
            check(n.Seed == "{\"a\":1}" && n.Draw == "false", "compact JSON and bool text semantics");
            Eq(check, VariablesPageText.Manifest(opt).ListItems[0],
                "n =  [ · frozen= · source= · timezone=   · seed={\"a\":1} · draw=false · env=E]", "optional extras text");
            check(VariablesPageText.Manifest(opt).ListItems.Count == 1, "missing used_by adds no line");
        }
    }

    private const string ListingJson = """
        {
          "root":"D:/data","count":2,"active_id":"rv_abc","active_valid":true,"runs_count":1,
          "snapshots":[
            {"id":"rv_abc","valid":true,"issues_count":0,"revision":3,"frozen_all":true,"variables_digest":"dig123","path":"runtime-variables/rv_abc.json"},
            "skip"
          ],
          "runs":[{"run_id":"r1-01","run_dir":"runs/po_x/r1-01","has_runtime_variables":true,"valid":true,"variables_id":"rv_abc","variables_digest":"dig123"}],
          "invalid":[{"path":"bad.json","code":"NF-VAR-002","message":"被改"}]
        }
        """;

    private static void ListingViews(Action<bool, string> check)
    {
        var l = VariablesViewParser.Listing(Resp(ListingJson));
        check(l is not null, "listing parsed");
        if (l is null) return;
        check(l.Root == "D:/data" && l.Count == "2" && l.ActiveId == "rv_abc" && l.ActiveValid == "true" && l.RunsCount == "1", "listing header fields");
        check(l.Snapshots.Count == 1 && l.Runs.Count == 1 && l.Invalid.Count == 1, "listing arrays skip non-objects");
        check(l.Snapshots[0].Revision == "3" && l.Snapshots[0].FrozenAll == "true" && l.Snapshots[0].VariablesDigest == "dig123", "snapshot fields");
        Eq(check, VariablesPageText.Listing(l), string.Join("\n", new[]
        {
            "运行时变量清单库（root=D:/data）：快照 2 份 · active=rv_abc（valid=true） · runs 1 个",
            "[SNAPSHOT] rv_abc · valid=true issues=0 · rev=3 · frozen_all=true · digest=dig123 · runtime-variables/rv_abc.json",
            "[RUN] r1-01 · runs/po_x/r1-01 · has_runtime_variables=true · valid=true · rv=rv_abc · digest=dig123",
            "[INVALID] bad.json · NF-VAR-002 · 被改",
        }), "listing text");
        var empty = VariablesViewParser.Listing(Resp("{}"));
        check(empty is not null && empty.Snapshots.Count == 0 && empty.Runs.Count == 0 && empty.Invalid.Count == 0, "empty listing parsed");
        if (empty is not null)
            Eq(check, VariablesPageText.Listing(empty), "运行时变量清单库（root=）：快照  份 · active=（valid=） · runs  个", "empty listing text");
    }

    private const string UsageJson = """
        {
          "id":"rv_abc","artifact_checked":true,"summary":"1 declared / 1 missing",
          "locations":[
            {"variable":"today","value":"2026-12-18","slot":"SLT-01","path":"sections[0].slots[0]","artifact":"result.md","anchor":"a","resolved":true,"reason":"found","artifact_path":"runs/x/result.md"},
            {"variable":"today","value":"2026-12-18","slot":"SLT-02","resolved":false,"reason":"missing artifact"},
            {"variable":"today","value":"2026-12-18","anchor":"z"},
            {"variable":"today","value":"2026-12-18","resolved":"TRUE","artifact_path":"a.md"},
            "skip"
          ]
        }
        """;

    private static void UsageViews(Action<bool, string> check)
    {
        var u = VariablesViewParser.Usage(Resp(UsageJson));
        check(u is not null, "usage parsed");
        if (u is null) return;
        check(u.Id == "rv_abc" && u.ArtifactChecked == "true" && u.Summary == "1 declared / 1 missing", "usage header fields");
        check(u.Locations.Count == 4, "usage locations skip non-objects");
        var l0 = u.Locations[0];
        check(l0.HasResolved && l0.ResolvedIsTrue && l0.Reason == "found" && l0.ArtifactPath == "runs/x/result.md", "resolved true location");
        check(u.Locations[1].HasResolved && !u.Locations[1].ResolvedIsTrue, "resolved false location");
        check(!u.Locations[2].HasResolved && !u.Locations[2].ResolvedIsTrue, "missing resolved is unverified");
        check(u.Locations[3].HasResolved && u.Locations[3].ResolvedIsTrue, "string TRUE is truthy");
        Eq(check, VariablesPageText.Usage(u), string.Join("\n", new[]
        {
            "变量使用位置（rv_abc · artifact_checked=true）· 1 declared / 1 missing",
            "today = 2026-12-18 → slot=SLT-01 · path=sections[0].slots[0] · artifact=result.md · anchor=a  [RESOLVED] 已定位 · reason=found · runs/x/result.md",
            "today = 2026-12-18 → slot=SLT-02  [UNRESOLVED] 未找到 · reason=missing artifact",
            "today = 2026-12-18 → anchor=z  [UNVERIFIED] 未核验",
            "today = 2026-12-18 →   [RESOLVED] 已定位 · a.md",
        }), "usage text");
        Eq(check, VariablesPageText.UsageStatus(), "已查看变量使用位置（哪里用了「今天」/ 哪个槽位 / 产物）", "usage status");
        var none = VariablesViewParser.Usage(Resp("{\"id\":\"rv_x\",\"locations\":[1,2]}"));
        check(none is not null && none.Locations.Count == 0, "usage non-object locations filtered");
        if (none is not null)
            Eq(check, VariablesPageText.Usage(none), "变量使用位置（rv_x · artifact_checked=）· \n（没有任何 used_by 位置；可读性缺口，不伪造位置）", "usage empty placeholder");
        var missing = VariablesViewParser.Usage(Resp("{\"id\":\"rv_y\"}"));
        check(missing is not null && missing.Locations.Count == 0, "usage missing locations");
        if (missing is not null) check(VariablesPageText.Usage(missing).EndsWith("（没有任何 used_by 位置；可读性缺口，不伪造位置）", StringComparison.Ordinal), "missing locations placeholder");
        var nullResolved = VariablesViewParser.Usage(Resp("{\"locations\":[{\"resolved\":null}]}"));
        check(nullResolved is not null && nullResolved.Locations.Count == 1 && !nullResolved.Locations[0].HasResolved, "json null resolved is unverified");
    }

    private const string AuditJson = """
        {
          "id":"rv_abc","verdict":"warn","run_dir":"runs/po_x/r1-01",
          "summary":{"artifacts":3,"occurrences":5,"reported":2,"unreported":1,"unresolved":2,"declared_missing":0},
          "matches":[
            {"declared":true,"variable":"today","artifact":"result.md","occurrences":2},
            {"declared":"true","variable":"today","artifact":"result.html","occurrences":1},
            {"declared":false,"variable":"x","artifact":"result.md","occurrences":3},
            "skip"
          ],
          "issues":[{"code":"NF-VAR-020","message":"未记录用法","fix":"补 used_by"},"skip"]
        }
        """;

    private static void AuditViews(Action<bool, string> check)
    {
        var a = VariablesViewParser.Audit(Resp(AuditJson));
        check(a is not null, "audit parsed");
        if (a is null) return;
        check(a.Id == "rv_abc" && a.Verdict == "warn" && a.RunDir == "runs/po_x/r1-01", "audit header fields");
        check(a.Summary.Artifacts == "3" && a.Summary.Occurrences == "5" && a.Summary.Reported == "2" && a.Summary.Unreported == "1" && a.Summary.Unresolved == "2" && a.Summary.DeclaredMissing == "0", "audit summary fields");
        check(a.Matches.Count == 3 && a.Issues.Count == 1, "audit arrays skip non-objects");
        check(a.Matches[0].Declared && a.Matches[1].Declared && !a.Matches[2].Declared, "declared truth semantics");
        Eq(check, VariablesPageText.Audit(a), string.Join("\n", new[]
        {
            "变量使用审计：rv_abc · verdict=warn · run_dir=runs/po_x/r1-01 · 扫描产物 3 个 · 值出现 5 次 · 已声明 2 · 未声明 1 · artifact 缺失 2 · 声明未出现 0",
            "[已声明] today 在 result.md 出现 2 次",
            "[已声明] today 在 result.html 出现 1 次",
            "[未声明] x 在 result.md 出现 3 次",
            "[NF-VAR-020] 未记录用法 · 修复：补 used_by",
        }), "audit text");
        Eq(check, VariablesPageText.AuditStatus(a), "已审计变量实际用法：verdict=warn", "audit status");
        var notChecked = VariablesViewParser.Audit(Resp("{\"id\":\"rv_x\",\"verdict\":\"not_checked\"}"));
        check(notChecked is not null && notChecked.Summary.Artifacts == "" && notChecked.Matches.Count == 0 && notChecked.Issues.Count == 0, "not_checked audit parsed");
        if (notChecked is not null)
        {
            var lines = VariablesPageText.Audit(notChecked).Split('\n');
            check(lines.Length == 2, "not_checked adds one line");
            Eq(check, lines[0], "变量使用审计：rv_x · verdict=not_checked · run_dir= · 扫描产物  个 · 值出现  次 · 已声明  · 未声明  · artifact 缺失  · 声明未出现 ", "not_checked audit header");
            Eq(check, lines[1], "未检查：没有给 run 目录（用 运行目录 输入框）→ 无法扫描产物；不是通过", "not_checked note");
        }
    }

    private static string ReceiptJson(string manifest) =>
        "{\"action\":\"freeze\",\"id\":\"rv_abc\",\"changed\":false,\"already\":true,\"revision\":3,\"variables_digest\":\"dig123\",\"manifest\":" + manifest + "}";

    private static void ReceiptViews(Action<bool, string> check)
    {
        var r = VariablesViewParser.Receipt(Resp(ReceiptJson("{\"id\":\"rv_abc\",\"variables\":[{\"name\":\"today\",\"value\":\"2026-12-18\",\"kind\":\"date\",\"frozen\":true,\"source\":\"clock\"}]}")));
        check(r is not null, "receipt parsed");
        if (r is null) return;
        check(r.Action == "freeze" && r.Id == "rv_abc" && r.Changed == "false" && r.Already == "true" && r.Revision == "3" && r.VariablesDigest == "dig123", "receipt fields");
        check(r.Manifest is not null && r.Manifest.Id == "rv_abc" && r.Manifest.Variables.Count == 1, "receipt nested manifest parsed");
        Eq(check, VariablesPageText.Receipt(r),
            "已完成 freeze：rv_abc · changed=false · already=true · revision=3 · digest=dig123（值未变化：不伪造新值/新摘要；refresh 可用新 at 或 random draw+1）",
            "receipt text changed=false");
        var changed = VariablesViewParser.Receipt(Resp("{\"action\":\"refresh\",\"id\":\"rv_new\",\"changed\":true,\"already\":false,\"revision\":4,\"variables_digest\":\"dig456\"}"));
        check(changed is not null && changed.Manifest is null, "receipt without manifest");
        if (changed is not null)
            Eq(check, VariablesPageText.Receipt(changed), "已完成 refresh：rv_new · changed=true · already=false · revision=4 · digest=dig456", "receipt text changed=true");
        var missing = VariablesViewParser.Receipt(Resp("{\"manifest\":\"nope\"}"));
        check(missing is not null && missing.Manifest is null, "non-object receipt manifest ignored");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new VariablesPageViewModel();
        check(vm.Current is null, "vm starts empty");
        var m = VariablesViewParser.Manifest(Resp(ManifestJson));
        check(m is not null, "vm manifest parsed");
        if (m is not null)
        {
            vm.AcceptManifest(m);
            check(ReferenceEquals(vm.Current, m), "vm accepts manifest");
            vm.ClearCurrent();
            check(vm.Current is null, "vm clears current");
        }
        var threw = false;
        try { vm.AcceptManifest(null!); } catch (ArgumentNullException) { threw = true; }
        check(threw, "vm rejects null manifest");
        Eq(check, VariablesPageText.UsedByText(new VariableUsedByView { IsObject = true }), "（无定位符）", "used_by empty object text");
        Eq(check, VariablesPageText.UsedByText(new VariableUsedByView { IsObject = false }), "", "used_by non-object text");
        Eq(check, VariablesPageText.UsedByText(new VariableUsedByView { IsObject = true, Slot = "S", Path = "P", Artifact = "A", Anchor = "K" }),
            "slot=S · path=P · artifact=A · anchor=K", "used_by text order");
    }

    private static void NullShapes(Action<bool, string> check)
    {
        var notObject = Resp("[]");
        check(VariablesViewParser.Manifest(notObject) is null, "array result not manifest");
        check(VariablesViewParser.Listing(notObject) is null, "array result not listing");
        check(VariablesViewParser.Usage(notObject) is null, "array result not usage");
        check(VariablesViewParser.Audit(notObject) is null, "array result not audit");
        check(VariablesViewParser.Receipt(notObject) is null, "array result not receipt");
        var scalar = Resp("\"str\"");
        check(VariablesViewParser.Manifest(scalar) is null, "string result not manifest");
        var nullResult = Resp("null");
        check(VariablesViewParser.Manifest(nullResult) is null && VariablesViewParser.Listing(nullResult) is null, "null result returns null");
        var error = CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-VAR-004\",\"message\":\"bad\",\"fix\":\"fix\"}}");
        check(VariablesViewParser.Manifest(error) is null && VariablesViewParser.Usage(error) is null && VariablesViewParser.Audit(error) is null && VariablesViewParser.Receipt(error) is null, "error envelope returns null");
        var compact = VariablesViewParser.Manifest(Resp("{\"id\":\"rv_q\",\"variables\":[{\"name\":\"a\",\"value\":\"x\",\"kind\":\"date\"}]}"));
        check(compact is not null && compact.Id == "rv_q" && compact.Variables[0].Frozen == "" && compact.Variables[0].Source == "", "minimal manifest defaults");
        check(compact is not null && !compact.Variables[0].HasUsedBy, "missing used_by is not an array");
    }
}
