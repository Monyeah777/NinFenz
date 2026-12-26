using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.WorkspaceBundle;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：WorkspaceBundlePage typed view / parser / 文本语义单测。
/// 逐项对照旧页的 PageUi.S（字符串原文/其它紧凑 JSON/缺键空串）、PageUi.Truth（bool true 或字符串 true，大小写不敏感）、
/// 数组原始 Count 与逐项遍历（含非对象条目）、StringBuilder.AppendLine 的结尾换行与旧文案。</summary>
internal static class WorkspaceBundleViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            JsonText(check);
            TruthSemantics(check);
            ExportView(check);
            ShowView(check);
            VerifyView(check);
            ListView(check);
            ImportView(check);
            DefaultsAndErrors(check);
        }
        catch (Exception ex)
        {
            check(false, "WorkspaceBundleViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Ok(JsonNode? result) => new(true, 0, result, null);

    // 旧 PageUi.S：null/缺失为空，字符串原文，其它值紧凑 JSON 文本。
    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return node.ToJsonString(); }
    }

    // 旧 PageUi.Truth：JSON bool true，或大小写不敏感的字符串 true。
    private static bool LegacyTruth(JsonNode? node)
    {
        if (node is null) return false;
        if (node is JsonValue v)
        {
            try { if (v.TryGetValue<bool>(out var b)) return b; } catch { }
            try { if (v.TryGetValue<string>(out var s)) return string.Equals(s, "true", StringComparison.OrdinalIgnoreCase); } catch { }
        }
        return false;
    }

    private static JsonObject Missing(string kind, string r, string slot, string reason, string by) => new()
    {
        ["kind"] = kind, ["ref"] = r, ["slot"] = slot, ["reason"] = reason, ["needed_by"] = by,
    };

    private static string LegacyExportSummary(JsonObject? c)
        => "工作区包：" + LegacyS(c?["bundle_id"]) +
           " · manifest_digest=" + LegacyS(c?["manifest_digest"]) + " · order=" + LegacyS(c?["order_id"]) +
           " · zip=" + LegacyS(c?["zip_path"]) + " · zip_sha256=" + LegacyS(c?["zip_sha256"]) + " · bytes=" + LegacyS(c?["zip_bytes"]) +
           " · files=" + LegacyS(c?["file_count"]) + " · already=" + LegacyS(c?["already"]) +
           " · complete=" + LegacyS(c?["complete"]) + " · ready_for_continue=" + LegacyS(c?["ready_for_continue"]) +
           " · missing=" + LegacyS(c?["missing_count"]) + " · external_refs=" + LegacyS(c?["external_ref_count"]) +
           " · included_roles=" + (c?["included_roles"]?.ToJsonString() ?? "") +
           " · at=" + LegacyS(c?["at"]) + " · by=" + LegacyS(c?["by"]);

    private static string LegacyExportContinue(JsonObject? c)
        => LegacyTruth(c?["complete"])
            ? "完整包：可携带此 zip 到另一 root 导入；导入 ready 后可用既有 nf rebuild verify / nf impact analyze 继续。"
            : "包不完整（missing=" + LegacyS(c?["missing_count"]) + "）：导入后 status=incomplete、ready_for_continue=false——不可声称可续跑；按缺件列表补件后重新导出。";

    private static string LegacyShow(JsonObject? c)
    {
        var man = c?["manifest"];
        var sb = new StringBuilder();
        sb.AppendLine("包 " + LegacyS(c?["bundle_id"]) + " · source=" + LegacyS(c?["source"]) + " · import_status=" + (LegacyS(c?["import_status"]) is var st && st.Length > 0 ? st : "null"));
        sb.AppendLine("manifest_digest=" + LegacyS(man?["manifest_digest"]) + " · project=" + LegacyS(man?["project"]?["id"]) + " " + LegacyS(man?["project"]?["name"]) + " · order=" + LegacyS(man?["order"]?["id"]));
        foreach (var f in (man?["files"] as JsonArray) ?? new JsonArray())
        {
            sb.AppendLine("[" + LegacyS(f?["role"]) + "] " + LegacyS(f?["root_path"]) + " ← " + LegacyS(f?["path"]) + " bytes=" + LegacyS(f?["bytes"]) + " sha256=" + LegacyS(f?["digest"]));
        }
        foreach (var d in (man?["dependencies"] as JsonArray) ?? new JsonArray())
        {
            if (LegacyS(d?["status"]) == "external")
                sb.AppendLine("[EXTERNAL] " + LegacyS(d?["kind"]) + " " + LegacyS(d?["ref"]) + " digest=" + LegacyS(d?["digest"]) + " needed_by=" + LegacyS(d?["needed_by"]));
        }
        var mcount = (man?["missing"] as JsonArray)?.Count ?? 0;
        sb.AppendLine("complete=" + (mcount == 0 ? "True" : "False") + " · missing=" + mcount);
        return sb.ToString();
    }

    private static string LegacyVerifyText(JsonObject? c)
    {
        var text = "复核 ok=" + LegacyS(c?["ok"]) + " · source=" + LegacyS(c?["source"]) + " · bundle_id=" + LegacyS(c?["bundle_id"]) +
                   " · manifest_digest=" + LegacyS(c?["manifest_digest"]) + " recomputed=" + LegacyS(c?["recomputed_manifest_digest"]) +
                   " · files_checked=" + LegacyS(c?["files_checked"]) + " · restored_files_checked=" + LegacyS(c?["restored_files_checked"]) +
                   " · restored_ok=" + LegacyS(c?["restored_ok"]) + " · complete=" + LegacyS(c?["complete"]) +
                   " · ready_for_continue=" + LegacyS(c?["ready_for_continue"]) + " · verify_digest=" + LegacyS(c?["verify_digest"]);
        foreach (var i in (c?["issues"] as JsonArray) ?? new JsonArray())
        {
            text += "\n[ISSUE] " + LegacyS(i?["code"]) + " @ " + LegacyS(i?["path"]) + ": " + LegacyS(i?["message"]) + " · fix: " + LegacyS(i?["fix"]);
        }
        return text;
    }

    private static string LegacyBundleLine(JsonNode? b)
        => LegacyS(b?["bundle_id"]) + " · project=" + LegacyS(b?["project_id"]) + " · order=" + LegacyS(b?["order_id"]) +
           " · digest=" + LegacyS(b?["manifest_digest"]) + " · files=" + LegacyS(b?["file_count"]) + " · complete=" + LegacyS(b?["complete"]) +
           " · ready=" + LegacyS(b?["ready_for_continue"]) + " · imported=" + LegacyS(b?["imported"]) + " · import_status=" + LegacyS(b?["import_status"]) + " · zip=" + LegacyS(b?["zip_path"]);

    private static string LegacyInvalidLine(JsonNode? i)
        => "[INVALID] " + LegacyS(i?["path"]) + " · " + LegacyS(i?["code"]) + ": " + LegacyS(i?["message"]) + " · fix: " + LegacyS(i?["fix"]);

    private static string LegacyImportSummary(JsonObject? c)
        => "已导入 " + LegacyS(c?["bundle_id"]) + " · accepted=" + LegacyS(c?["accepted"]) + " · already=" + LegacyS(c?["already"]) +
           " · status=" + LegacyS(c?["status"]) + " · complete=" + LegacyS(c?["complete"]) + " · ready_for_continue=" + LegacyS(c?["ready_for_continue"]) +
           " · continuable=" + LegacyS(c?["continuable"]) + " · files_total=" + LegacyS(c?["files_total"]) + " · written=" + LegacyS(c?["files_written"]) +
           " · already_files=" + LegacyS(c?["files_already"]) + " · missing=" + LegacyS(c?["missing_count"]) + " · receipt=" + LegacyS(c?["receipt_path"]) +
           " · import_digest=" + LegacyS(c?["import_digest"]);

    private static string LegacyImportContinue(JsonObject? c)
    {
        if (LegacyS(c?["status"]) == "ready")
            return "已就绪（status=ready，可续跑/重建）。在目标 root 运行既有命令：\n" +
                (c?["next_steps"] is JsonArray ns ? string.Join("\n", ns.Select(LegacyS)) : "");
        return "未就绪（status=incomplete，ready_for_continue=false，不可续跑）：missing=" + LegacyS(c?["missing_count"]) +
               " 项，见缺件列表；按 kind/ref/reason/needed_by 补件后重新导出完整包再导入。";
    }

    private static string LegacyListSummary(JsonObject? c)
        => "已存工作区包 " + LegacyS(c?["count"]) + " 个 · invalid=" + ((c?["invalid"] as JsonArray)?.Count ?? 0) + " · list_digest=" + LegacyS(c?["list_digest"]);

    private static void JsonText(Action<bool, string> check)
    {
        foreach (var json in new[] { "null", "\"abc\"", "\"\"", "5", "-2.5", "true", "false", "{}", "[]", "{\"a\":1,\"b\":[2,3]}" })
        {
            var node = JsonNode.Parse(json);
            var element = JsonSerializer.SerializeToElement(node);
            check(WorkspaceBundleJson.NodeText(element) == LegacyS(node), "workspacebundle text matches legacy S for " + json);
        }
        check(WorkspaceBundleJson.NodeText(null) == "", "workspacebundle missing node text empty");

        var root = JsonNode.Parse("{\"name\":\"x\",\"n\":3,\"ok\":true,\"o\":{\"k\":1}}")!.AsObject();
        var e = JsonSerializer.SerializeToElement(root);
        check(WorkspaceBundleJson.Text(e, "name") == "x" && WorkspaceBundleJson.Text(e, "n") == "3"
            && WorkspaceBundleJson.Text(e, "ok") == "true" && WorkspaceBundleJson.Text(e, "missing") == "",
            "workspacebundle text reads root fields with legacy S semantics");
        check(WorkspaceBundleJson.Text(e, "o") == LegacyS(root["o"]), "workspacebundle object text compact json");
        check(WorkspaceBundleJson.Compact(e, "o") == (root["o"]?.ToJsonString() ?? ""), "workspacebundle compact matches legacy ToJsonString");
        check(WorkspaceBundleJson.Compact(e, "name") == (root["name"]?.ToJsonString() ?? ""), "workspacebundle compact keeps quotes for strings");
        check(WorkspaceBundleJson.Compact(e, "missing") == "", "workspacebundle compact missing empty");

        var arr = JsonNode.Parse("{\"a\":[1,null,\"x\",{}],\"z\":\"no\"}")!.AsObject();
        var ae = JsonSerializer.SerializeToElement(arr);
        check(WorkspaceBundleJson.ArrayCount(ae, "a") == ((arr["a"] as JsonArray)?.Count ?? 0), "workspacebundle array count raw matches legacy");
        check(WorkspaceBundleJson.ArrayCount(ae, "z") == 0 && WorkspaceBundleJson.ArrayCount(ae, "missing") == 0, "workspacebundle array count non-array is zero");
        var items = WorkspaceBundleJson.ArrayItems(ae, "a");
        check(items.Count == 4, "workspacebundle array items keep all elements including non-objects");
        check(WorkspaceBundleJson.ArrayItems(ae, "z").Count == 0, "workspacebundle array items non-array empty");
        check(WorkspaceBundleJson.Compact(ae, "a") == (arr["a"]?.ToJsonString() ?? ""), "workspacebundle compact array matches legacy ToJsonString");

        check(WorkspaceBundleJson.Root(Ok(root)) is not null, "workspacebundle root object element");
        check(WorkspaceBundleJson.Root(Ok(JsonNode.Parse("[1]"))) is null, "workspacebundle root array null");
        check(WorkspaceBundleJson.Root(Ok(JsonValue.Create("x"))) is null, "workspacebundle root scalar null");
        check(WorkspaceBundleJson.Root(new CoreResponse(true, 0, null, null)) is null, "workspacebundle root null result null");
        check(WorkspaceBundleJson.Root(new CoreResponse(false, 1, null, new CoreError("NF-WSB-001", "m", "f", 1))) is null, "workspacebundle root error envelope null");
    }

    private static void TruthSemantics(Action<bool, string> check)
    {
        foreach (var json in new[] { "true", "false", "\"true\"", "\"TRUE\"", "\"TrUe\"", "\"false\"", "\"1\"", "1", "0", "1.0", "null", "{}", "[]" })
        {
            var node = JsonNode.Parse("{\"v\":" + json + "}")!.AsObject();
            var element = JsonSerializer.SerializeToElement(node);
            var legacy = LegacyTruth(node["v"]);
            check(WorkspaceBundleJson.Truth(element, "v") == legacy, "workspacebundle truth matches legacy for " + json);
        }
        var noKey = JsonSerializer.SerializeToElement(JsonNode.Parse("{}")!.AsObject());
        check(!WorkspaceBundleJson.Truth(noKey, "v"), "workspacebundle truth missing key false");
        check(!WorkspaceBundleJson.Truth(null), "workspacebundle truth null node false");
    }

    private static JsonObject ExportRoot()
    {
        var roles = new JsonObject
        {
            ["production_order"] = 1, ["locks"] = 2, ["inputs"] = 3, ["recipes"] = 1, ["runs"] = 1,
            ["history"] = 4, ["specs"] = 1, ["graphs"] = 1, ["templates"] = 0, ["datasets"] = 0, ["other"] = 0,
        };
        return new JsonObject
        {
            ["schema"] = "nf-workspace-bundle-export/1",
            ["bundle_id"] = "wsb_0123456789abcdef",
            ["manifest_digest"] = new string('a', 64),
            ["order_id"] = "po_demo",
            ["zip_path"] = "C:\\out\\x.zip",
            ["zip_sha256"] = new string('b', 64),
            ["zip_bytes"] = 12345,
            ["file_count"] = 7,
            ["included_roles"] = roles,
            ["complete"] = true,
            ["ready_for_continue"] = true,
            ["missing"] = new JsonArray(Missing("recipe", "rcp-x", "slot-1", "not found", "po_demo"),
                new JsonObject { ["kind"] = "input", ["ref"] = "brief.txt", ["reason"] = "moved" }),
            ["missing_count"] = 2,
            ["external_ref_count"] = 3,
            ["already"] = false,
            ["at"] = "2026-12-26T00:00:00Z",
            ["by"] = "studio",
        };
    }

    private static void ExportView(Action<bool, string> check)
    {
        var obj = ExportRoot();
        var v = WorkspaceBundleViewParser.Export(Ok(obj))!;
        check(WorkspaceBundleText.ExportSummary(v) == LegacyExportSummary(obj), "workspacebundle export summary matches legacy");
        check(v.BundleId == "wsb_0123456789abcdef" && v.ManifestDigest.Length == 64 && v.ZipPath.EndsWith("x.zip", StringComparison.Ordinal), "workspacebundle export identity fields");
        check(v.ZipBytes == "12345" && v.FileCount == "7" && v.Already == "false" && v.At == "2026-12-26T00:00:00Z" && v.By == "studio", "workspacebundle export scalar text fields");
        check(v.CompleteTruth && v.CompleteText == "true" && v.ReadyForContinue == "true", "workspacebundle export complete truth + text");
        check(v.IncludedRolesJson == (obj["included_roles"]?.ToJsonString() ?? "") && v.IncludedRolesJson.StartsWith("{\"production_order\":1", StringComparison.Ordinal), "workspacebundle export included_roles preserves order");
        check(v.Missing.Present && v.Missing.RawCount == 2 && v.Missing.Items.Count == 2, "workspacebundle export missing set");
        check(v.Missing.Items[0].Kind == "recipe" && v.Missing.Items[0].Ref == "rcp-x" && v.Missing.Items[0].Slot == "slot-1" && v.Missing.Items[0].Reason == "not found" && v.Missing.Items[0].NeededBy == "po_demo", "workspacebundle missing item fields");
        check(v.Missing.Items[1].Slot == "" && v.Missing.Items[1].NeededBy == "", "workspacebundle missing item missing fields empty");
        check(WorkspaceBundleText.MissingLine(v.Missing.Items[0]) == "[MISSING] kind=recipe ref=rcp-x slot=slot-1 reason=not found needed_by=po_demo", "workspacebundle missing line");
        check(WorkspaceBundleText.MissingLine(new WorkspaceBundleMissingView()) == "[MISSING] kind= ref= slot= reason= needed_by=", "workspacebundle missing line empty view");
        check(WorkspaceBundleText.MissingListLabel(2) == "缺件列表，共 2 项；缺件时不声称 ready 或可续跑", "workspacebundle missing list label");
        check(WorkspaceBundleText.ExportContinue(v) == LegacyExportContinue(obj), "workspacebundle export continue complete branch");
        check(WorkspaceBundleText.ExportContinue(v).Contains("完整包：", StringComparison.Ordinal), "workspacebundle complete copy");

        foreach (var json in new[] { "true", "\"true\"", "\"TRUE\"", "\"false\"", "1", "null", "{}", "[]" })
        {
            var o = (JsonObject)obj.DeepClone();
            o["complete"] = JsonNode.Parse(json);
            var vv = WorkspaceBundleViewParser.Export(Ok(o))!;
            check(vv.CompleteTruth == LegacyTruth(o["complete"]) && vv.CompleteTruth == (json is "true" or "\"true\"" or "\"TRUE\""), "workspacebundle export complete truth " + json);
            check(vv.CompleteText == LegacyS(o["complete"]), "workspacebundle export complete text " + json);
            check(WorkspaceBundleText.ExportContinue(vv) == LegacyExportContinue(o), "workspacebundle export continue parity " + json);
        }
        var incomplete = (JsonObject)obj.DeepClone();
        incomplete["complete"] = false;
        incomplete["missing_count"] = 2;
        var iv = WorkspaceBundleViewParser.Export(Ok(incomplete))!;
        check(!iv.CompleteTruth && WorkspaceBundleText.ExportContinue(iv) == LegacyExportContinue(incomplete), "workspacebundle export continue incomplete branch");
        check(WorkspaceBundleText.ExportContinue(iv).Contains("包不完整（missing=2）", StringComparison.Ordinal), "workspacebundle incomplete copy carries missing count");
        check(WorkspaceBundleText.ExportContinue(iv).Contains("不可声称可续跑", StringComparison.Ordinal), "workspacebundle incomplete copy forbids continue claim");
    }

    private static JsonObject ShowRoot()
    {
        var manifest = new JsonObject
        {
            ["manifest_digest"] = new string('c', 64),
            ["project"] = new JsonObject { ["id"] = "prj-1", ["name"] = "项目 一" },
            ["order"] = new JsonObject { ["id"] = "po_demo" },
            ["files"] = new JsonArray(
                new JsonObject { ["role"] = "production_order", ["root_path"] = "orders/po.json", ["path"] = "payload/orders/po.json", ["bytes"] = 12, ["digest"] = "dd" },
                new JsonObject { ["role"] = "input", ["root_path"] = "brief.txt", ["path"] = "payload/brief.txt", ["bytes"] = 3, ["digest"] = "ee" }),
            ["dependencies"] = new JsonArray(
                new JsonObject { ["kind"] = "pack", ["ref"] = "domain.x", ["status"] = "external", ["digest"] = "ff", ["needed_by"] = "form" },
                new JsonObject { ["kind"] = "input", ["ref"] = "brief.txt", ["status"] = "included", ["digest"] = "ee", ["needed_by"] = "" }),
            ["missing"] = new JsonArray(Missing("recipe", "rcp-y", "", "gone", "po_demo")),
        };
        return new JsonObject
        {
            ["bundle_id"] = "wsb_0123456789abcdef", ["source"] = "zip", ["import_status"] = "ready", ["manifest"] = manifest,
        };
    }

    private static void ShowView(Action<bool, string> check)
    {
        var root = ShowRoot();
        var v = WorkspaceBundleViewParser.Show(Ok(root))!;
        check(WorkspaceBundleText.Show(v) == LegacyShow(root), "workspacebundle show text matches legacy");
        check(v.Manifest.Files.Count == 2 && v.Manifest.Dependencies.Count == 2 && v.Manifest.Missing.RawCount == 1, "workspacebundle show parsed collections");
        check(v.Manifest.ProjectId == "prj-1" && v.Manifest.ProjectName == "项目 一" && v.Manifest.OrderId == "po_demo", "workspacebundle show project/order fields");
        check(v.Manifest.Files[0].Role == "production_order" && v.Manifest.Files[0].RootPath == "orders/po.json" && v.Manifest.Files[0].Path == "payload/orders/po.json" && v.Manifest.Files[0].Bytes == "12" && v.Manifest.Files[0].Digest == "dd", "workspacebundle show file fields");
        check(v.Manifest.Dependencies[0].Status == "external" && v.Manifest.Dependencies[0].Digest == "ff" && v.Manifest.Dependencies[0].NeededBy == "form", "workspacebundle show dependency fields");
        var text = WorkspaceBundleText.Show(v);
        check(text.Contains("[EXTERNAL] pack domain.x digest=ff needed_by=form", StringComparison.Ordinal), "workspacebundle show external dependency line");
        check(!text.Contains("[EXTERNAL] input", StringComparison.Ordinal), "workspacebundle show skips non-external dependency line");
        check(text.Contains("complete=False · missing=1", StringComparison.Ordinal), "workspacebundle show incomplete marker");
        check(text.EndsWith(Environment.NewLine, StringComparison.Ordinal), "workspacebundle show keeps trailing AppendLine newline");
        check(WorkspaceBundleText.ShowLabel(1) == "已显示工作区包 manifest 与文件摘要；missing=1", "workspacebundle show label");

        var noStatus = new JsonObject { ["bundle_id"] = "wsb_x", ["source"] = "imported" };
        var nv = WorkspaceBundleViewParser.Show(Ok(noStatus))!;
        check(WorkspaceBundleText.Show(nv) == LegacyShow(noStatus), "workspacebundle show without manifest matches legacy empty output");
        check(WorkspaceBundleText.Show(nv).Contains("import_status=null", StringComparison.Ordinal), "workspacebundle show absent import_status rendered as null");
        check(WorkspaceBundleText.Show(nv).Contains("complete=True · missing=0", StringComparison.Ordinal), "workspacebundle show absent missing is complete=true");

        var emptyStatus = new JsonObject { ["bundle_id"] = "wsb_x", ["import_status"] = "" };
        check(WorkspaceBundleText.Show(WorkspaceBundleViewParser.Show(Ok(emptyStatus))!) == LegacyShow(emptyStatus), "workspacebundle show empty string import_status rendered as null");

        var nullStatus = new JsonObject { ["bundle_id"] = "wsb_x", ["import_status"] = null };
        check(WorkspaceBundleText.Show(WorkspaceBundleViewParser.Show(Ok(nullStatus))!) == LegacyShow(nullStatus), "workspacebundle show json null import_status");

        var withNullMissing = (JsonObject)root.DeepClone();
        withNullMissing["manifest"]!.AsObject()["missing"] = new JsonArray(null, 5, "x");
        var nm = WorkspaceBundleViewParser.Show(Ok(withNullMissing))!;
        check(nm.Manifest.Missing.Present && nm.Manifest.Missing.RawCount == 3 && nm.Manifest.Missing.Items.Count == 3, "workspacebundle show missing raw count includes non-object entries");
        check(nm.Manifest.Missing.Items.All(m => m.Kind == ""), "workspacebundle show non-object missing entries parse as empty views");
        check(WorkspaceBundleText.Show(nm).Contains("complete=False · missing=3", StringComparison.Ordinal), "workspacebundle show raw missing count drives complete marker");
    }

    private static JsonObject VerifyRoot() => new()
    {
        ["ok"] = true, ["source"] = "imported", ["bundle_id"] = "wsb_0123456789abcdef",
        ["manifest_digest"] = new string('a', 64), ["recomputed_manifest_digest"] = new string('a', 64),
        ["files_checked"] = 5, ["restored_files_checked"] = 2, ["restored_ok"] = true,
        ["complete"] = true, ["ready_for_continue"] = false, ["verify_digest"] = new string('d', 64),
        ["issues"] = new JsonArray(
            new JsonObject { ["code"] = "NF-WSB-019", ["path"] = "orders/x.json", ["message"] = "digest mismatch", ["fix"] = "re-import" },
            new JsonObject { ["code"] = "NF-WSB-014", ["path"] = "recipes/y.json", ["message"] = "missing", ["fix"] = "补件" }),
        ["missing"] = new JsonArray(Missing("recipe", "rcp-z", "slot-2", "absent", "po_demo")),
    };

    private static void VerifyView(Action<bool, string> check)
    {
        var root = VerifyRoot();
        var v = WorkspaceBundleViewParser.Verify(Ok(root))!;
        check(WorkspaceBundleText.Verify(v) == LegacyVerifyText(root), "workspacebundle verify text matches legacy");
        check(v.OkTruth && v.OkText == "true", "workspacebundle verify ok truth + text");
        check(v.Issues.Count == 2 && v.Issues[0].Code == "NF-WSB-019" && v.Issues[0].Path == "orders/x.json" && v.Issues[0].Message == "digest mismatch" && v.Issues[0].Fix == "re-import", "workspacebundle verify issue fields");
        check(WorkspaceBundleText.Verify(v).Contains("\n[ISSUE] NF-WSB-019 @ orders/x.json: digest mismatch · fix: re-import", StringComparison.Ordinal), "workspacebundle verify issue line");
        check(WorkspaceBundleText.Verify(v).Contains("\n[ISSUE] NF-WSB-014 @ recipes/y.json: missing · fix: 补件", StringComparison.Ordinal), "workspacebundle verify second issue line");
        check(v.Missing.Present && v.Missing.RawCount == 1 && v.Missing.Items.Count == 1, "workspacebundle verify missing set");
        check(WorkspaceBundleText.VerifyFailureNote == "复核 ok=false：包/恢复文件被改或缺件，见 issues（NF-WSB-014/019）", "workspacebundle verify failure note");
        check(WorkspaceBundleText.VerifyLabel("abc") == "复核结果：abc", "workspacebundle verify label");

        foreach (var (json, expected) in new (string, bool)[] { ("true", true), ("\"true\"", true), ("\"TRUE\"", true), ("\"false\"", false), ("\"1\"", false), ("1", false), ("null", false), ("{}", false) })
        {
            var o = (JsonObject)root.DeepClone();
            o["ok"] = JsonNode.Parse(json);
            var vv = WorkspaceBundleViewParser.Verify(Ok(o))!;
            check(vv.OkTruth == expected && vv.OkTruth == LegacyTruth(o["ok"]), "workspacebundle verify ok truth " + json);
            check(vv.OkText == LegacyS(o["ok"]), "workspacebundle verify ok text " + json);
            check(WorkspaceBundleText.Verify(vv) == LegacyVerifyText(o), "workspacebundle verify text parity " + json);
        }
        var one = (JsonObject)root.DeepClone();
        one["ok"] = 1;
        var ov = WorkspaceBundleViewParser.Verify(Ok(one))!;
        check(!ov.OkTruth && WorkspaceBundleText.Verify(ov).StartsWith("复核 ok=1 ", StringComparison.Ordinal), "workspacebundle verify number ok is text but not truth");
    }

    private static JsonObject ListRoot() => new()
    {
        ["count"] = 2, ["list_digest"] = new string('e', 64),
        ["bundles"] = new JsonArray(
            new JsonObject { ["bundle_id"] = "wsb_a", ["project_id"] = "prj-1", ["order_id"] = "po_1", ["manifest_digest"] = "md1", ["file_count"] = 3,
                ["complete"] = true, ["ready_for_continue"] = true, ["imported"] = false, ["import_status"] = "ready", ["zip_path"] = "C:\\a.zip" },
            new JsonObject { ["bundle_id"] = "wsb_b", ["project_id"] = "prj-2", ["order_id"] = "po_2", ["manifest_digest"] = "md2", ["file_count"] = 1,
                ["complete"] = false, ["ready_for_continue"] = false, ["imported"] = true, ["import_status"] = "incomplete", ["zip_path"] = "C:\\b.zip" }),
        ["invalid"] = new JsonArray(
            new JsonObject { ["path"] = "workspace-bundles/bad.zip", ["code"] = "NF-WSB-010", ["message"] = "bad zip", ["fix"] = "重新导出" }),
    };

    private static void ListView(Action<bool, string> check)
    {
        var root = ListRoot();
        var v = WorkspaceBundleViewParser.List(Ok(root))!;
        check(WorkspaceBundleText.ListSummary(v) == LegacyListSummary(root), "workspacebundle list summary matches legacy");
        check(v.CountText == "2" && v.InvalidCount == 1 && v.Bundles.Count == 2 && v.Invalid.Count == 1, "workspacebundle list counts");
        check(WorkspaceBundleText.ListBundleLine(v.Bundles[0]) == LegacyBundleLine(root["bundles"]![0]), "workspacebundle list first bundle line matches legacy");
        check(WorkspaceBundleText.ListBundleLine(v.Bundles[1]) == LegacyBundleLine(root["bundles"]![1]), "workspacebundle list second bundle line matches legacy");
        check(WorkspaceBundleText.ListInvalidLine(v.Invalid[0]) == LegacyInvalidLine(root["invalid"]![0]), "workspacebundle list invalid line matches legacy");
        check(WorkspaceBundleText.ListInvalidLine(v.Invalid[0]) == "[INVALID] workspace-bundles/bad.zip · NF-WSB-010: bad zip · fix: 重新导出", "workspacebundle invalid line");
        check(WorkspaceBundleText.ListLabel(3) == "已存工作区包列表，共 3 行（含 invalid）", "workspacebundle list label");

        var mixed = (JsonObject)root.DeepClone();
        mixed["invalid"] = new JsonArray(root["invalid"]![0]!.DeepClone(), null, 5, "x");
        var mv = WorkspaceBundleViewParser.List(Ok(mixed))!;
        check(mv.InvalidCount == 4 && mv.Invalid.Count == 4, "workspacebundle list invalid raw count includes non-object entries");
        check(mv.Invalid[1].Code == "" && mv.Invalid[2].Path == "" && mv.Invalid[3].Message == "", "workspacebundle list non-object invalid entries parse as empty views");
        check(WorkspaceBundleText.ListSummary(mv) == LegacyListSummary(mixed), "workspacebundle list summary raw invalid count parity");

        var absent = (JsonObject)root.DeepClone();
        absent.Remove("invalid");
        absent.Remove("bundles");
        var av = WorkspaceBundleViewParser.List(Ok(absent))!;
        check(av.InvalidCount == 0 && av.Invalid.Count == 0 && av.Bundles.Count == 0, "workspacebundle list missing arrays give empty views");
        check(WorkspaceBundleText.ListSummary(av) == LegacyListSummary(absent), "workspacebundle list summary absent arrays parity");
        var nulls = (JsonObject)root.DeepClone();
        nulls["bundles"] = new JsonArray(root["bundles"]![0]!.DeepClone(), null);
        nulls["invalid"] = null;
        var nv = WorkspaceBundleViewParser.List(Ok(nulls))!;
        check(nv.Bundles.Count == 2 && nv.Bundles[1].BundleId == "" && nv.InvalidCount == 0, "workspacebundle list null entries tolerated");
        check(WorkspaceBundleText.ListBundleLine(nv.Bundles[1]) == LegacyBundleLine(null), "workspacebundle list null bundle line parity");
    }

    private static JsonObject ImportRoot(string status)
    {
        var root = new JsonObject
        {
            ["bundle_id"] = "wsb_0123456789abcdef", ["accepted"] = true, ["already"] = false, ["status"] = status,
            ["complete"] = status == "ready", ["ready_for_continue"] = status == "ready", ["continuable"] = status == "ready",
            ["files_total"] = 9, ["files_written"] = 7, ["files_already"] = 2, ["missing_count"] = status == "ready" ? 0 : 2,
            ["receipt_path"] = "/tmp/receipt.json", ["import_digest"] = new string('f', 64),
            ["missing"] = new JsonArray(),
        };
        if (status == "ready")
        {
            root["next_steps"] = new JsonArray("nf rebuild verify --root /tmp/target", "nf impact analyze --root /tmp/target");
        }
        return root;
    }

    private static void ImportView(Action<bool, string> check)
    {
        var ready = ImportRoot("ready");
        var rv = WorkspaceBundleViewParser.Import(Ok(ready))!;
        check(WorkspaceBundleText.ImportSummary(rv) == LegacyImportSummary(ready), "workspacebundle import summary matches legacy");
        check(WorkspaceBundleText.ImportContinue(rv) == LegacyImportContinue(ready), "workspacebundle import continue ready matches legacy");
        check(rv.NextSteps.Count == 2 && rv.NextSteps[0] == "nf rebuild verify --root /tmp/target" && rv.Status == "ready", "workspacebundle import next steps parsed");
        check(WorkspaceBundleText.ImportContinue(rv).StartsWith("已就绪（status=ready，可续跑/重建）。", StringComparison.Ordinal), "workspacebundle import ready copy");
        check(WorkspaceBundleText.ImportContinue(rv).Contains("nf rebuild verify --root /tmp/target\nnf impact analyze --root /tmp/target", StringComparison.Ordinal), "workspacebundle import ready lists next steps");
        check(rv.Missing.Present && rv.Missing.RawCount == 0 && rv.Missing.Items.Count == 0, "workspacebundle import empty missing array is present");

        var incomplete = ImportRoot("incomplete");
        incomplete["next_steps"] = new JsonArray("should-not-show");
        var iv = WorkspaceBundleViewParser.Import(Ok(incomplete))!;
        check(WorkspaceBundleText.ImportSummary(iv) == LegacyImportSummary(incomplete), "workspacebundle import summary incomplete parity");
        check(WorkspaceBundleText.ImportContinue(iv) == LegacyImportContinue(incomplete), "workspacebundle import continue incomplete matches legacy");
        check(WorkspaceBundleText.ImportContinue(iv).Contains("未就绪（status=incomplete，ready_for_continue=false，不可续跑）", StringComparison.Ordinal), "workspacebundle import incomplete copy");
        check(WorkspaceBundleText.ImportContinue(iv).Contains("missing=2 项", StringComparison.Ordinal), "workspacebundle import incomplete carries missing count");
        check(!WorkspaceBundleText.ImportContinue(iv).Contains("should-not-show", StringComparison.Ordinal), "workspacebundle import incomplete hides next steps");

        var noSteps = (JsonObject)ready.DeepClone();
        noSteps.Remove("next_steps");
        var nv = WorkspaceBundleViewParser.Import(Ok(noSteps))!;
        check(nv.NextSteps.Count == 0 && WorkspaceBundleText.ImportContinue(nv) == LegacyImportContinue(noSteps), "workspacebundle import absent next_steps empty");
        var nonArraySteps = (JsonObject)ready.DeepClone();
        nonArraySteps["next_steps"] = "nf something";
        var av = WorkspaceBundleViewParser.Import(Ok(nonArraySteps))!;
        check(av.NextSteps.Count == 0 && WorkspaceBundleText.ImportContinue(av) == LegacyImportContinue(nonArraySteps), "workspacebundle import non-array next_steps empty");
        var mixedSteps = (JsonObject)ready.DeepClone();
        mixedSteps["next_steps"] = new JsonArray("one", 5, true, new JsonObject { ["k"] = "v" }, null);
        var mv = WorkspaceBundleViewParser.Import(Ok(mixedSteps))!;
        check(WorkspaceBundleText.ImportContinue(mv) == LegacyImportContinue(mixedSteps), "workspacebundle import next steps text parity for non-string entries");
        check(mv.NextSteps.Count == 5 && mv.NextSteps[1] == "5" && mv.NextSteps[2] == "true" && mv.NextSteps[3] == "{\"k\":\"v\"}" && mv.NextSteps[4] == "", "workspacebundle import next steps legacy S text");

        var statusUpper = (JsonObject)ready.DeepClone();
        statusUpper["status"] = "READY";
        var uv = WorkspaceBundleViewParser.Import(Ok(statusUpper))!;
        check(WorkspaceBundleText.ImportContinue(uv) == LegacyImportContinue(statusUpper), "workspacebundle import status comparison is exact lowercase");
        check(WorkspaceBundleText.ImportContinue(uv).StartsWith("未就绪", StringComparison.Ordinal), "workspacebundle import non-lowercase status is incomplete copy");
    }

    private static void DefaultsAndErrors(Action<bool, string> check)
    {
        check(WorkspaceBundleText.ExportSummary(new WorkspaceBundleExportView()) == LegacyExportSummary(null), "workspacebundle export empty view matches legacy null root");
        check(WorkspaceBundleText.ExportContinue(new WorkspaceBundleExportView()) == LegacyExportContinue(null), "workspacebundle export empty view continue incomplete");
        check(WorkspaceBundleText.Show(new WorkspaceBundleShowView()) == LegacyShow(null), "workspacebundle show empty view matches legacy null root");
        check(WorkspaceBundleText.Verify(new WorkspaceBundleVerifyView()) == LegacyVerifyText(null), "workspacebundle verify empty view matches legacy null root");
        check(WorkspaceBundleText.ListSummary(new WorkspaceBundleListView()) == LegacyListSummary(null), "workspacebundle list empty view matches legacy null root");
        check(WorkspaceBundleText.ImportSummary(new WorkspaceBundleImportView()) == LegacyImportSummary(null), "workspacebundle import empty view matches legacy null root");
        check(WorkspaceBundleText.ImportContinue(new WorkspaceBundleImportView()) == LegacyImportContinue(null), "workspacebundle import empty view continue incomplete");

        check(WorkspaceBundleViewParser.Export(new CoreResponse(true, 0, null, null)) is null, "workspacebundle parser null export result null");
        check(WorkspaceBundleViewParser.Show(new CoreResponse(true, 0, null, null)) is null, "workspacebundle parser null show result null");
        check(WorkspaceBundleViewParser.Verify(new CoreResponse(true, 0, null, null)) is null, "workspacebundle parser null verify result null");
        check(WorkspaceBundleViewParser.List(new CoreResponse(true, 0, null, null)) is null, "workspacebundle parser null list result null");
        check(WorkspaceBundleViewParser.Import(new CoreResponse(true, 0, null, null)) is null, "workspacebundle parser null import result null");
        var array = JsonNode.Parse("[1,2]")!;
        check(WorkspaceBundleViewParser.Export(Ok(array)) is null, "workspacebundle parser array export result null");
        check(WorkspaceBundleViewParser.Show(Ok(array)) is null, "workspacebundle parser array show result null");
        check(WorkspaceBundleViewParser.Verify(Ok(array)) is null, "workspacebundle parser array verify result null");
        check(WorkspaceBundleViewParser.List(Ok(array)) is null, "workspacebundle parser array list result null");
        check(WorkspaceBundleViewParser.Import(Ok(array)) is null, "workspacebundle parser array import result null");
        check(WorkspaceBundleViewParser.Export(Ok(JsonValue.Create(5)!)) is null, "workspacebundle parser scalar export result null");

        var error = new CoreResponse(false, 1, JsonNode.Parse("{}"), new CoreError("NF-WSB-001", "bad", "fix", 1));
        check(WorkspaceBundleViewParser.Export(error) is not null, "workspacebundle parser only reads result envelope (page guards Ok)");

        var minimal = JsonNode.Parse("{\"missing\":null}")!.AsObject();
        var v = WorkspaceBundleViewParser.Export(Ok(minimal))!;
        check(!v.Missing.Present && v.Missing.RawCount == 0 && v.Missing.Items.Count == 0, "workspacebundle missing null is not present");
        var nonArray = JsonNode.Parse("{\"missing\":{}}")!.AsObject();
        var no = WorkspaceBundleViewParser.Export(Ok(nonArray))!;
        check(!no.Missing.Present && no.Missing.RawCount == 0, "workspacebundle missing non-array is not present");
        var empty = JsonNode.Parse("{\"missing\":[]}")!.AsObject();
        var ev = WorkspaceBundleViewParser.Export(Ok(empty))!;
        check(ev.Missing.Present && ev.Missing.RawCount == 0 && ev.Missing.Items.Count == 0, "workspacebundle empty missing array is present");
    }
}
