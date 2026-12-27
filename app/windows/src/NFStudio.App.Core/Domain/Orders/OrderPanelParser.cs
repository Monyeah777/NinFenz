using JArray = System.Text.Json.Nodes.JsonArray;
using JObject = System.Text.Json.Nodes.JsonObject;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-02：core 只读 op 的 JSON 结果 → typed 展示视图。所有 JSON 字段访问与旧页面文案集中在此，页面只绑定字符串/列表。</summary>
public static class OrderPanelParser
{
    // ---------------- V6-02 干跑 ----------------
    public static OrderDryRunView? ReadDryRun(object? node)
    {
        if (node is not JObject dry) return null;
        var verdict = OrderText.Str(dry["verdict"]);
        var blocking = OrderText.Arr(dry["blocking"]);
        var warnings = OrderText.Arr(dry["warnings"]);
        var status = verdict == "ready"
            ? CoreUxText.Get("UxCode_CoreA_OrderPanel_001")
            : "verdict=" + verdict + CoreUxText.Get("UxCode_CoreA_OrderPanel_002") + blocking.Count + CoreUxText.Get("UxCode_CoreA_OrderPanel_003");
        var oref = OrderText.Obj(dry["order_ref"]);
        var digest = "dry_run_digest: " + OrderText.Str(dry["dry_run_digest"]) + " · plan_digest: " + OrderText.Str(dry["plan_digest"])
            + " · order_ref: " + OrderText.Str(oref?["order_id"]) + " r" + OrderText.Number(oref?["revision"]);
        var summary = ReadDryRunSummary(OrderText.Obj(dry["summary"]));
        var slots = new List<string>();
        var details = new List<string>();
        ReadDryRunSlots(dry["slots"] as JArray, blocking, slots, details);
        var steps = new List<string>();
        ReadDryRunSteps(dry["steps"] as JArray, steps);
        var issues = new List<string>();
        foreach (var b in blocking.OfType<JObject>())
            issues.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_004") + OrderText.Str(b["code"]) + " " + OrderText.Str(b["path"]) + " · " + OrderText.Str(b["message"]) + " → " + OrderText.Str(b["fix"]));
        foreach (var w in warnings.OfType<JObject>())
            issues.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_005") + OrderText.Str(w["code"]) + " " + OrderText.Str(w["path"]) + " · " + OrderText.Str(w["message"]));
        if (blocking.Count == 0 && warnings.Count == 0) issues.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_006"));
        return new OrderDryRunView(verdict, status, digest, summary, slots, details, steps, issues);
    }

    private static string ReadDryRunSummary(JObject? sum)
    {
        if (sum is null) return "";
        return "summary: steps " + OrderText.Number(sum["steps_total"]) + CoreUxText.Get("UxCode_CoreA_OrderPanel_007") + OrderText.Number(sum["would_run"]) + " / would_gate " + OrderText.Number(sum["would_gate"])
            + CoreUxText.Get("UxCode_CoreA_OrderPanel_008") + OrderText.Number(sum["slots_total"]) + CoreUxText.Get("UxCode_CoreA_OrderPanel_009") + OrderText.Number(sum["slots_bound"]) + " / missing " + OrderText.Number(sum["slots_missing"]) + CoreUxText.Get("UxCode_CoreA_OrderPanel_010");
    }

    private static void ReadDryRunSlots(JArray? slots, JArray blocking, List<string> items, List<string> details)
    {
        if (slots is not null)
        {
            for (var i = 0; i < slots.Count; i++)
            {
                if (slots[i] is not JObject slot) continue;
                var slotName = OrderText.Str(slot["slot"]);
                var status = OrderText.Str(slot["status"]);
                var src = slot["source"] as JObject;
                var srcText = src is null ? "—" : OrderText.Str(src["kind"]) + " " + OrderText.Str(src["ref"]) + " digest=" + OrderText.Short(OrderText.Str(src["digest"]));
                var cands = slot["candidates"] as JArray ?? new JArray();
                var prod = slot["producers"] as JArray ?? new JArray();
                var codes = string.Join(",", blocking.OfType<JObject>().Where(b => OrderText.Str(b["path"]) == "$.slots[" + i + "]").Select(b => OrderText.Str(b["code"])));
                items.Add(slotName + " · [" + status + CoreUxText.Get("UxCode_CoreA_OrderPanel_011") + srcText + CoreUxText.Get("UxCode_CoreA_OrderPanel_012") + cands.Count + CoreUxText.Get("UxCode_CoreA_OrderPanel_013") + string.Join(",", prod.Select(p => OrderText.Str(p))) + (codes.Length > 0 ? CoreUxText.Get("UxCode_CoreA_OrderPanel_014") + codes : ""));
                var detail = CoreUxText.Get("UxCode_CoreA_OrderPanel_015") + slotName + " [" + status + "] reason: " + OrderText.Str(slot["reason"]) + CoreUxText.Get("UxCode_CoreA_OrderPanel_016") + (src is null ? CoreUxText.Get("UxCode_CoreA_OrderPanel_017") : src.ToJsonString())
                    + CoreUxText.Get("UxCode_CoreA_OrderPanel_018") + cands.ToJsonString() + "\nproducers: " + prod.ToJsonString();
                details.Add(detail);
            }
        }
        if (slots is null || slots.Count == 0) items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_019"));
    }

    private static void ReadDryRunSteps(JArray? steps, List<string> items)
    {
        if (steps is null) return;
        foreach (var s in steps.OfType<JObject>())
        {
            var g = s["gate"] as JObject;
            var gateText = g is null ? "" : " · gate: " + OrderText.Str(g["prompt"]) + " block_on=" + OrderText.Str(g["block_on"]);
            items.Add(OrderText.Str(s["id"]) + " · " + OrderText.Str(s["decision"]) + " · " + OrderText.Str(s["executor"]) + gateText + " · would_digest=" + OrderText.Short(OrderText.Str(s["would_artifact_digest"])));
        }
    }

    // ---------------- V6-05 可满足性预检 ----------------
    public static OrderCanBuildView? ReadCanBuild(object? node)
    {
        if (node is not JObject cb) return null;
        var verdict = OrderText.Str(cb["verdict"]);
        var verdictZh = verdict switch
        {
            "can_build" => CoreUxText.Get("UxCode_CoreA_OrderPanel_020"),
            "cannot_build" => CoreUxText.Get("UxCode_CoreA_OrderPanel_021"),
            "unknown" => CoreUxText.Get("UxCode_CoreA_OrderPanel_022"),
            _ => verdict,
        };
        var oref = cb["order_ref"] as JObject;
        var digest = "can_build_digest: " + OrderText.Str(cb["can_build_digest"])
            + " · plan_digest: " + OrderText.Str(cb["plan_digest"]) + " · inventory_digest: " + OrderText.Str(cb["inventory_digest"])
            + " · order " + OrderText.Str(oref?["order_id"]) + " r" + OrderText.Number(oref?["revision"]);
        var summary = ReadCanBuildSummary(cb["summary"] as JObject, cb["search"] as JObject);
        var reqs = new List<string>();
        ReadCanBuildRequirements(cb["requirements"] as JArray, reqs);
        var blockers = new List<string>();
        var details = new List<string>();
        var paths = new List<string>();
        ReadCanBuildBlockers(cb["blockers"] as JArray, blockers, details, paths);
        if (blockers.Count == 0)
            blockers.Add(verdict == "unknown" ? CoreUxText.Get("UxCode_CoreA_OrderPanel_023") : CoreUxText.Get("UxCode_CoreA_OrderPanel_024"));
        return new OrderCanBuildView(verdict, "verdict=" + verdict + " · " + verdictZh, digest, summary, reqs, blockers, details, paths);
    }

    private static string ReadCanBuildSummary(JObject? sum, JObject? sr)
    {
        if (sum is null) return "";
        return "summary: requirements " + OrderText.Number(sum["requirements_total"])
            + CoreUxText.Get("UxCode_CoreA_OrderPanel_025") + OrderText.Number(sum["met"]) + " / unmet " + OrderText.Number(sum["unmet"]) + " / unknown " + OrderText.Number(sum["unknown"])
            + CoreUxText.Get("UxCode_CoreA_OrderPanel_026") + OrderText.Number(sum["blockers"]) + " · node " + OrderText.Number(sr?["nodes"]) + "/" + OrderText.Number(sr?["limit"])
            + " hit_limit=" + OrderText.Str(sr?["hit_limit"]) + " exhausted=" + OrderText.Str(sr?["exhausted"]);
    }

    private static void ReadCanBuildRequirements(JArray? reqs, List<string> items)
    {
        if (reqs is null) return;
        foreach (var r in reqs.OfType<JObject>())
        {
            var ev = r["evidence"] as JObject;
            var evText = ev is null ? "" : (OrderText.Str(ev["producer"]).Length > 0 ? "producer " + OrderText.Str(ev["producer"]) : OrderText.Str(ev["detail"]));
            items.Add(OrderText.Str(r["id"]) + " · [" + OrderText.Str(r["status"]) + "] · " + OrderText.Str(r["path"]) + " · " + evText);
        }
    }

    private static void ReadCanBuildBlockers(JArray? blockers, List<string> items, List<string> details, List<string> paths)
    {
        if (blockers is null) return;
        foreach (var b in blockers.OfType<JObject>())
        {
            var fixes = b["fix_options"] as JArray ?? new JArray();
            var detail = CoreUxText.Get("UxCode_CoreA_OrderPanel_004") + OrderText.Str(b["id"]) + " [" + OrderText.Str(b["kind"]) + "] " + OrderText.Str(b["path"]) + "\n"
                + CoreUxText.Get("UxCode_CoreA_OrderPanel_027") + OrderText.Str(b["message"]) + "\n"
                + CoreUxText.Get("UxCode_CoreA_OrderPanel_028") + OrderText.Str(b["reason"]) + CoreUxText.Get("UxCode_CoreA_OrderPanel_029") + OrderText.Str(b["reason_code"]) + CoreUxText.Get("UxCode_CoreA_OrderPanel_030");
            foreach (var f in fixes.OfType<JObject>())
                detail += CoreUxText.Get("UxCode_CoreA_OrderPanel_031") + OrderText.Str(f["action"]) + " → " + OrderText.Str(f["target"]) + " · " + OrderText.Str(f["why"]) + "\n";
            if (OrderText.Str(b["fix_note"]).Length > 0) detail += CoreUxText.Get("UxCode_CoreA_OrderPanel_032") + OrderText.Str(b["fix_note"]) + "\n";
            detail += CoreUxText.Get("UxCode_CoreA_OrderPanel_033") + string.Join(",", (b["requirements"] as JArray ?? new JArray()).Select(x => OrderText.Str(x)));
            details.Add(detail);
            paths.Add(OrderText.Str(b["path"]));
            items.Add(OrderText.Str(b["id"]) + " · [" + OrderText.Str(b["kind"]) + "] " + OrderText.Str(b["path"]) + " · " + OrderText.Str(b["message"]) + CoreUxText.Get("UxCode_CoreA_OrderPanel_034") + fixes.Count + CoreUxText.Get("UxCode_CoreA_OrderPanel_035"));
        }
    }

    // ---------------- V6-03 装配解释 ----------------
    public static OrderExplainListView? ReadExplainList(object? node)
    {
        if (node is not JObject cov) return null;
        var unexplained = cov["unexplained"] as JArray;
        var status = "fragments " + OrderText.Number(cov["total"]) + " · explained " + OrderText.Number(cov["explained"]) + "/" + OrderText.Number(cov["total"])
            + " · unexplained " + OrderText.Number(unexplained?.Count)
            + " · provenance_digest " + OrderText.Short(OrderText.Str(cov["provenance_digest"]));
        var ids = new List<string>();
        var items = new List<string>();
        if (cov["fragments"] is JArray frags)
            foreach (var fo in frags.OfType<JObject>())
            {
                var fid = OrderText.Str(fo["fragment_id"]);
                ids.Add(fid);
                items.Add(fid + CoreUxText.Get("UxCode_CoreA_OrderPanel_036") + (OrderText.Str(fo["slot"]).Length > 0 ? OrderText.Str(fo["slot"]) : "—")
                    + CoreUxText.Get("UxCode_CoreA_OrderPanel_037") + OrderText.Str(fo["generated_by"]) + " · [" + OrderText.Number(fo["start"]) + "," + OrderText.Number(fo["end"])
                    + ") · text_digest " + OrderText.Short(OrderText.Str(fo["text_digest"])));
            }
        return new OrderExplainListView(status, ids, items);
    }

    public static OrderExplainCardView? ReadExplainCard(object? node)
    {
        if (node is not JObject card) return null;
        var text = ReadExplainCardText(card);
        var items = new List<string>();
        var kinds = new List<string>();
        var docs = new List<string>();
        var refs = new List<string>();
        var ids = new List<string>();
        if (card["links"] is JArray links)
            foreach (var lo in links.OfType<JObject>())
            {
                var kind = OrderText.Str(lo["kind"]);
                var doc = OrderText.Str(lo["doc"]);
                var reference = OrderText.Str(lo["ref"]);
                var id = OrderText.Str(lo["id"]);
                kinds.Add(kind); docs.Add(doc); refs.Add(reference); ids.Add(id);
                items.Add(kind + " → " + doc + ":" + reference + " · " + id);
            }
        return new OrderExplainCardView(text, items, kinds, docs, refs, ids);
    }

    private static string ReadExplainCardText(JObject card)
    {
        var a = card["anchor"] as JObject;
        var slots = string.Join(",", OrderText.Arr(card["slots"]).OfType<JObject>().Select(x => OrderText.Str(x["slot"])));
        var mod = card["module"] as JObject;
        var modtxt = mod is null ? "—" : OrderText.Str(mod["id"]) + "@" + OrderText.Str(mod["version"]) + " digest=" + OrderText.Short(OrderText.Str(mod["digest"]));
        var assets = string.Join(",", OrderText.Arr(card["assets"]).OfType<JObject>().Select(x => OrderText.Str(x["key"])));
        var vars = string.Join(",", OrderText.Arr(card["variables"]).OfType<JObject>().Select(x => OrderText.Str(x["name"])));
        var transforms = string.Join(",", OrderText.Arr(card["transforms"]).OfType<JObject>().Select(x => OrderText.Str(x["step"]) + "/" + OrderText.Str(x["executor"])));
        var gate = card["gate"] as JObject;
        var gtxt = gate is null ? "—" : OrderText.Str(gate["step"]) + " " + OrderText.Str(gate["prompt"]) + " block_on=" + OrderText.Str(gate["block_on"]);
        return CoreUxText.Get("UxCode_CoreA_OrderPanel_038") + OrderText.Str(card["fragment_id"])
            + CoreUxText.Get("UxCode_CoreA_OrderPanel_036") + (slots.Length > 0 ? slots : "—")
            + CoreUxText.Get("UxCode_CoreA_OrderPanel_039") + modtxt
            + CoreUxText.Get("UxCode_CoreA_OrderPanel_040") + (assets.Length > 0 ? assets : "—")
            + CoreUxText.Get("UxCode_CoreA_OrderPanel_041") + (vars.Length > 0 ? vars : "—")
            + CoreUxText.Get("UxCode_CoreA_OrderPanel_042") + (transforms.Length > 0 ? transforms : "—")
            + CoreUxText.Get("UxCode_CoreA_OrderPanel_043") + gtxt
            + "\nquote: " + (a is null ? "" : OrderText.Str(a["quote"]))
            + "\nprovenance_digest: " + OrderText.Str(card["provenance_digest"]);
    }

    // ---------------- V6-09 装配参数 ----------------
    public static OrderParamFormView ReadParamForm(string orderId, object? node)
    {
        var root = node as JObject;
        if (root is null || !OrderText.Bool(root["has_schema"]))
            return new OrderParamFormView(orderId, false, false, CoreUxText.Get("UxCode_CoreA_OrderPanel_044"), Array.Empty<OrderParamFieldView>());
        var table = root["table"] as JObject;
        var rows = table?["rows"] as JArray ?? new JArray();
        var check = root["check"] as JObject;
        var eff = check?["effective"] as JObject;
        var fields = new List<OrderParamFieldView>();
        foreach (var rn in rows)
        {
            if (rn is not JObject rr) continue;
            var name = OrderText.Str(rr["name"]);
            if (name.Length == 0) continue;
            var title = OrderText.Str(rr["title"]);
            if (title.Length == 0) title = name;
            var ty = OrderText.Str(rr["type"]);
            var req = OrderText.Bool(rr["required"]);
            var label = title + " (" + name + ") · " + ty + (req ? CoreUxText.Get("UxCode_CoreA_OrderPanel_045") : CoreUxText.Get("UxCode_CoreA_OrderPanel_046"))
                + (OrderText.Str(rr["description"]).Length > 0 ? " · " + OrderText.Str(rr["description"]) : "");
            fields.Add(ReadParamField(rr, name, label, ty, eff));
        }
        var status = CoreUxText.Get("UxCode_CoreA_OrderPanel_047") + rows.Count + CoreUxText.Get("UxCode_CoreA_OrderPanel_048") + OrderText.Str(table?["schema_digest"]);
        return new OrderParamFormView(orderId, true, OrderText.Str(root["state"]) == "draft", status, fields);
    }

    private static OrderParamFieldView ReadParamField(JObject rr, string name, string label, string ty, JObject? eff)
    {
        var en = rr["enum"] as JArray;
        if (en is not null && en.Count > 0)
        {
            var options = new List<string>();
            foreach (var e in en) options.Add(OrderText.Str(e));
            var selected = eff?[name] is null ? OrderText.Str(en[0]) : OrderText.Str(eff?[name]);
            return new OrderParamFieldView(name, label, OrderParamFieldKind.Enum, options, selected, false, "");
        }
        if (ty == "boolean")
            return new OrderParamFieldView(name, label, OrderParamFieldKind.Boolean, Array.Empty<string>(), "", OrderText.Bool(eff?[name]), "");
        return new OrderParamFieldView(name, label, OrderParamFieldKind.Text, Array.Empty<string>(), "", false, eff?[name] is null ? "" : OrderText.Str(eff?[name]));
    }

    // ---------------- V6-10 一键复现包 ----------------
    public static OrderReproView ReadRepro(object? node, OrderReproMode mode)
    {
        var r = node as JObject;
        var ok = OrderText.Bool(r?["ok"]);
        var digest = "bundle_id=" + OrderText.Str(r?["bundle_id"]) + " · repro_digest=" + OrderText.Str(r?["repro_digest"]) + " · state=" + OrderText.Str(r?["state"]);
        var bundleDir = OrderText.Str(r?["bundle_dir"]);
        var outputs = new List<string>();
        string status;
        if (mode == OrderReproMode.Export)
            status = (ok ? CoreUxText.Get("UxCode_CoreA_OrderPanel_049") : CoreUxText.Get("UxCode_CoreA_OrderPanel_050")) + " · outputs=" + ((r?["outputs"] as JArray)?.Count ?? 0) + " · " + OrderText.Str(r?["bundle_dir"]);
        else if (mode == OrderReproMode.Verify)
        {
            status = (ok ? CoreUxText.Get("UxCode_CoreA_OrderPanel_051") : CoreUxText.Get("UxCode_CoreA_OrderPanel_052")) + " · bag_valid=" + OrderText.Number(r?["bag_valid"]) + " · crate_valid=" + OrderText.Number(r?["crate_valid"]) + " · bundle_valid=" + OrderText.Number(r?["bundle_valid"]);
            ReadReproVerifyOutputs(r?["outputs"] as JArray, outputs);
        }
        else
        {
            var sm = r?["summary"] as JObject;
            status = (ok ? CoreUxText.Get("UxCode_CoreA_OrderPanel_053") : CoreUxText.Get("UxCode_CoreA_OrderPanel_054")) + " · matched=" + OrderText.Number(sm?["matched"]) + " differs=" + OrderText.Number(sm?["differs"]) + " missing=" + OrderText.Number(sm?["missing"]) + " extra=" + OrderText.Number(sm?["extra"]) + " · run_dir=" + OrderText.Str(r?["run_dir"]);
            ReadReproRebuildOutputs(r?["outputs"] as JArray, outputs);
        }
        return new OrderReproView(status, digest, bundleDir, outputs, ReadReproMissing(r?["missing"] as JArray), ReadReproDivergences(r?["divergences"] as JArray));
    }

    private static void ReadReproVerifyOutputs(JArray? outs, List<string> items)
    {
        if (outs is not null)
            foreach (var o in outs.OfType<JObject>())
                items.Add(OrderText.Str(o["path"]) + " [" + OrderText.Str(o["state"]) + "] rule=" + OrderText.Str(o["compare_rule"]));
        if (outs is null || outs.Count == 0) items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_055"));
    }

    private static void ReadReproRebuildOutputs(JArray? outs, List<string> items)
    {
        if (outs is not null)
            foreach (var o in outs.OfType<JObject>())
                items.Add(OrderText.Str(o["path"]) + " [" + OrderText.Str(o["state"]) + "] rule=" + OrderText.Str(o["rule"]) + " expected=" + OrderText.Short(OrderText.Str(o["expected_sha256"])) + " actual=" + OrderText.Short(OrderText.Str(o["actual_sha256"])));
        if (outs is null || outs.Count == 0) items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_056"));
    }

    private static List<string> ReadReproMissing(JArray? missing)
    {
        var items = new List<string>();
        if (missing is not null)
            foreach (var m in missing.OfType<JObject>())
                items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_057") + OrderText.Str(m["kind"]) + " · slot=" + OrderText.Str(m["slot"]) + " · " + OrderText.Str(m["reason"]) + " · expected=" + OrderText.Short(OrderText.Str(m["expected_digest"])) + " · where=" + OrderText.Str(m["where"]) + " · fix: " + OrderText.Str(m["fix"]));
        if (missing is null || missing.Count == 0) items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_058"));
        return items;
    }

    private static List<string> ReadReproDivergences(JArray? divs)
    {
        var items = new List<string>();
        if (divs is not null)
            foreach (var d in divs.OfType<JObject>())
                items.Add(OrderText.Str(d["code"]) + " · " + OrderText.Str(d["path"]) + " · " + OrderText.Str(d["message"]) + " · fix: " + OrderText.Str(d["fix"]));
        if (divs is null || divs.Count == 0) items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_059"));
        return items;
    }

    // ---------------- V6-16 运行锁 ----------------
    public static OrderLockView ReadLockShow(object? node)
    {
        var r = node as JObject;
        var packages = ReadLockPackages(r?["lock"] as JObject);
        var upgrades = new List<string>();
        if (r?["upgrades"] is JObject up) upgrades.AddRange(ReadLockUpgradeItems(up));
        else upgrades.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_060"));
        return new OrderLockView(
            "lock_digest=" + OrderText.Str(r?["lock_digest"]) + " · source=" + OrderText.Str(r?["source"]) + " · " + OrderText.Str(r?["lock_path"]),
            CoreUxText.Get("UxCode_CoreA_OrderPanel_061"),
            packages, upgrades, new List<string>());
    }

    public static OrderLockView ReadLockUpgrades(object? node)
    {
        var r = node as JObject;
        return new OrderLockView(
            "lock_digest=" + OrderText.Str(r?["lock_digest"]) + " · advisory=true · changes_lock=false",
            CoreUxText.Get("UxCode_CoreA_OrderPanel_062"),
            new List<string>(), ReadLockUpgradeItems(r), new List<string>());
    }

    public static OrderLockView ReadLockVerify(object? node)
    {
        var r = node as JObject;
        var ok = OrderText.Bool(r?["ok"]);
        var status = (ok ? CoreUxText.Get("UxCode_CoreA_OrderPanel_051") : CoreUxText.Get("UxCode_CoreA_OrderPanel_063"))
            + " · digest_match=" + OrderText.Str(r?["digest_match"]) + " normalized=" + OrderText.Str(r?["normalized"]) + " catalog=" + OrderText.Str(r?["catalog_checked"]) + " content=" + OrderText.Str(r?["content_checked"]);
        return new OrderLockView(
            "lock_digest=" + OrderText.Str(r?["lock_digest"]) + " · computed=" + OrderText.Short(OrderText.Str(r?["computed_digest"])) + " · registry_match=" + OrderText.Str(r?["registry_match"]),
            status, new List<string>(), new List<string>(), ReadLockIssues(r));
    }

    public static OrderLockView ReadLockChange(object? node)
    {
        var rec = node as JObject;
        var diff = rec?["diff"] as JObject;
        var changed = diff?["changed"] as JArray;
        var items = new List<string>();
        if (changed is not null)
            foreach (var c in changed.OfType<JObject>())
            {
                var before = c["before"] as JObject;
                var after = c["after"] as JObject;
                var incompatible = OrderText.Bool(c["incompatible"]);
                items.Add((incompatible ? CoreUxText.Get("UxCode_CoreA_OrderPanel_064") : CoreUxText.Get("UxCode_CoreA_OrderPanel_065")) + OrderText.Str(c["semver_relation"]) + "] "
                    + OrderText.Str(c["kind"]) + ":" + OrderText.Str(c["id"]) + " " + OrderText.Str(before?["version"]) + " → " + OrderText.Str(after?["version"])
                    + " · " + OrderText.Str(before?["digest"]) + " → " + OrderText.Str(after?["digest"]));
            }
        if (changed is null || changed.Count == 0) items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_066"));
        return new OrderLockView(
            "old_lock_digest=" + OrderText.Str(rec?["old_lock_digest"]) + " · new_lock_digest=" + OrderText.Str(rec?["new_lock_digest"]),
            CoreUxText.Get("UxCode_CoreA_OrderPanel_067") + OrderText.Number(rec?["change_revision"]) + CoreUxText.Get("UxCode_CoreA_OrderPanel_068") + OrderText.Str(rec?["by"]) + " · reason=" + OrderText.Str(rec?["reason"])
                + CoreUxText.Get("UxCode_CoreA_OrderPanel_069"),
            new List<string>(), items, new List<string>());
    }

    private static List<string> ReadLockPackages(JObject? lockData)
    {
        var items = new List<string>();
        var pkgs = lockData?["packages"] as JArray;
        if (pkgs is not null)
            foreach (var p in pkgs.OfType<JObject>())
                items.Add(OrderText.Str(p["kind"]) + ":" + OrderText.Str(p["id"]) + "@" + OrderText.Str(p["version"]) + " · digest=" + OrderText.Str(p["digest"]));
        if (pkgs is null || pkgs.Count == 0) items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_070"));
        var caps = lockData?["capabilities"] as JObject;
        if (caps is not null)
            items.Add("capabilities · registry_digest=" + OrderText.Str(caps["registry_digest"]) + " · used=" + ((caps["used"] as JArray)?.Count ?? 0));
        return items;
    }

    private static List<string> ReadLockUpgradeItems(JObject? up)
    {
        var items = new List<string>();
        var rows = up?["available_upgrades"] as JArray;
        if (rows is not null)
            foreach (var u in rows.OfType<JObject>())
            {
                var incompatible = OrderText.Bool(u["incompatible"]);
                var tag = incompatible ? CoreUxText.Get("UxCode_CoreA_OrderPanel_071") : CoreUxText.Get("UxCode_CoreA_OrderPanel_072");
                var change = OrderText.Str(u["change"]);
                items.Add("[" + tag + " · " + OrderText.Str(u["semver_relation"]) + (change == "digest_drift" ? CoreUxText.Get("UxCode_CoreA_OrderPanel_073") : "") + "] "
                    + OrderText.Str(u["kind"]) + ":" + OrderText.Str(u["id"]) + " " + OrderText.Str(u["locked_version"]) + " → " + OrderText.Str(u["current_version"]) + CoreUxText.Get("UxCode_CoreA_OrderPanel_074"));
            }
        if (rows is null || rows.Count == 0) items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_075"));
        return items;
    }

    private static List<string> ReadLockIssues(JObject? r)
    {
        var items = new List<string>();
        var missing = r?["missing"] as JArray;
        if (missing is not null)
            foreach (var m in missing.OfType<JObject>())
                items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_057") + OrderText.Str(m["kind"]) + ":" + OrderText.Str(m["id"]) + "@" + OrderText.Str(m["version"])
                    + " · expected=" + OrderText.Str(m["expected_digest"]) + " · " + OrderText.Str(m["reason"]) + " · fix: " + OrderText.Str(m["fix"]));
        var issues = r?["issues"] as JArray;
        if (issues is not null)
            foreach (var it in issues.OfType<JObject>())
                items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_076") + OrderText.Str(it["code"]) + " · " + OrderText.Str(it["path"]) + " · " + OrderText.Str(it["message"]) + " · fix: " + OrderText.Str(it["fix"]));
        if ((missing?.Count ?? 0) == 0 && (issues?.Count ?? 0) == 0) items.Add(CoreUxText.Get("UxCode_CoreA_OrderPanel_077"));
        return items;
    }

}

