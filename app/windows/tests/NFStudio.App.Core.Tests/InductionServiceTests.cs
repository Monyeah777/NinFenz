using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04：InductionService 真实行为测试——真核心 induction-*/canonical/sdir-import + 临时 home/样张隔离。
/// 覆盖样例读取（空/不存在/非 UTF-8/锁定/格式判定）、start 同源重开、decide（accept/reject/edit）、check（verified/blocked/stale/from-library）、apply（幂等/确认/摘要）。</summary>
internal static class InductionServiceTests
{
    private const string AText = "# 周报\n\n## 概述\n核心术语：北极星指标（NSM）已上线。\n\n## 风险\n- 风险一\n- 风险二\n";
    private const string BText = "# 周报\n\n## 概述\n核心术语：北极星指标（NSM）待复盘。\n\n## 风险\n- 风险三\n- 风险四\n";
    private const string CText = "# 只有一节\n\n一段就完。\n";

    private static string Sha(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    private static void WriteBytes(string path, byte[] bytes)
    {
        var dir = Path.GetDirectoryName(path);
        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
        File.WriteAllBytes(path, bytes);
    }
    private static JsonObject Obj(JsonNode? node) => node!.AsObject();
    private static JsonArray Arr(JsonNode? node) => node!.AsArray();
    private static string Str(JsonNode? node) => node?.GetValue<string>() ?? "";
    private static bool IsHex64(string s) => s.Length == 64 && s.All(c => (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'));
    private static JsonObject FindCandidate(JsonObject draft, string cid) =>
        Arr(draft["candidates"]).Select(c => c!.AsObject()).First(c => Str(c["cid"]) == cid);

    public static void Run(Action<bool, string> check)
    {
        RunWithoutCore(check);
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "g04.induction native core load: " + loadErr);
            return;
        }
        try { RunWithCore(check, client); }
        catch (Exception ex) { check(false, "g04.induction core tests crashed: " + ex.GetType().Name + ": " + ex.Message); }
    }

    // ------------------------------------------------------------------ 无原生核也可测的样张读取边界
    private static void RunWithoutCore(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("induction-bare");
        try
        {
            var svc = new InductionService(null!, home);
            check(svc.Root == home, "g04.induction explicit Root");
            var defaultSvc = new InductionService(null!);
            check(defaultSvc.Root.Length > 0 && defaultSvc.Root == HomePaths.DataHome(), "g04.induction default Root is DataHome");

            var sam = Path.Combine(home, "samples");
            Directory.CreateDirectory(sam);
            var empty = Path.Combine(sam, "empty.md");
            var nonutf = Path.Combine(sam, "nonutf.md");
            var blank = Path.Combine(sam, "blank.md");
            var locked = Path.Combine(sam, "locked.md");
            var missing = Path.Combine(sam, "missing.md");
            WriteBytes(empty, Array.Empty<byte>());
            WriteBytes(nonutf, new byte[] { 0xFF, 0xFE, 0x00, 0x62, 0x61, 0x64 });
            WriteBytes(blank, Encoding.UTF8.GetBytes("  \n\n"));
            WriteBytes(locked, Encoding.UTF8.GetBytes(AText));

            var rEmpty = svc.Start(new[] { empty });
            check(!rEmpty.Ok && rEmpty.Error?.Code == "NF-IND-002" && rEmpty.Error.Fix.Length > 0 && rEmpty.Error.Message.Contains("为空"), "g04.induction empty sample rejected");
            var rNonutf = svc.Start(new[] { nonutf });
            check(!rNonutf.Ok && rNonutf.Error?.Code == "NF-IND-002" && rNonutf.Error.Message.Contains("UTF-8"), "g04.induction non-utf8 sample rejected");
            var rMissing = svc.Start(new[] { missing });
            check(!rMissing.Ok && rMissing.Error?.Code == "NF-IND-002" && rMissing.Error.Message.Contains("不存在"), "g04.induction missing sample rejected");
            var rDir = svc.Start(new[] { sam });
            check(!rDir.Ok && rDir.Error?.Code == "NF-IND-002", "g04.induction directory sample rejected");
            var rBlankList = svc.Start(Array.Empty<string>());
            check(!rBlankList.Ok && rBlankList.Error?.Code == "NF-IND-001" && rBlankList.Error.Message.Contains("至少给一份"), "g04.induction empty sample list rejected");
            var rWhitespace = svc.Start(new string?[] { null, "", "   ", "\"\"" }.Select(x => x!)!);
            check(!rWhitespace.Ok && rWhitespace.Error?.Code == "NF-IND-001", "g04.induction blank/quoted-empty paths skipped then rejected");
            var rTailBad = svc.Start(new[] { locked, missing });
            check(!rTailBad.Ok && rTailBad.Error?.Code == "NF-IND-002", "g04.induction second bad path aborts start");

            using (var hold = new FileStream(locked, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
            {
                var rLocked = svc.Start(new[] { locked });
                check(!rLocked.Ok && rLocked.Error?.Code == "NF-IND-002" && rLocked.Error.Message.Contains("不可读"), "g04.induction locked sample unreadable -> NF-IND-002");
            }
            check(!Directory.Exists(Path.Combine(home, "inductions")), "g04.induction failed starts write nothing");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // ------------------------------------------------------------------ 真核心：全流程 + 失败分支
    private static void RunWithCore(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("induction-core");
        try
        {
            var svc = new InductionService(client, home);
            check(svc.Root == home, "g04.induction core service Root");
            var sam = Path.Combine(home, "samples");
            var pa = Path.Combine(sam, "a.md");
            var pb = Path.Combine(sam, "b.md");
            var pc = Path.Combine(sam, "c.md");
            var bytesA = Encoding.UTF8.GetBytes(AText);
            WriteBytes(pa, bytesA);
            WriteBytes(pb, Encoding.UTF8.GetBytes(BText));
            WriteBytes(pc, Encoding.UTF8.GetBytes(CText));

            // --- start：真实 induction-start + canonical 写盘
            var start = svc.Start(new[] { pa, pb }, "g04 反推");
            check(start.Ok && start.Error is null, "g04.induction start ok: " + (start.Error?.Code ?? "") + " " + (start.Error?.Message ?? ""));
            if (!start.Ok) return;
            var d0 = Obj(start.Result);
            var id = Str(d0["id"]);
            check(Str(d0["schema"]) == "nf-recipe-induction/1", "g04.induction start schema");
            check(d0["id"] is not null && id.StartsWith("rind_", StringComparison.Ordinal) && id.Length == 21 && id[5..].All(c => (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')), "g04.induction start id shape");
            check(Str(d0["state"]) == "draft" && Str(d0["title"]) == "g04 反推", "g04.induction start state/title");
            check(IsHex64(Str(d0["induction_digest"])), "g04.induction start digest is sha256 hex");
            var samples0 = Arr(d0["samples"]);
            check(samples0.Count == 2 && Str(samples0[0]!["sid"]) == "S1" && Str(samples0[0]!["format"]) == "markdown" && Str(samples0[0]!["source_digest"]) == Sha(bytesA), "g04.induction start samples metadata");
            check(Str(samples0[0]!["path"]) == Path.GetFullPath(pa) && Str(samples0[0]!["name"]) == "a.md", "g04.induction start sample path/name");
            check(Arr(d0["candidates"]).Count > 0, "g04.induction start candidates non-empty");
            var draftPath = Path.Combine(home, "inductions", id + ".json");
            check(File.Exists(draftPath), "g04.induction start writes draft under home/inductions");
            var onDisk = CoreTestSupport.ReadObject(draftPath);
            check(Str(onDisk["id"]) == id && Str(onDisk["state"]) == "draft" && Str(onDisk["induction_digest"]) == Str(d0["induction_digest"]), "g04.induction start persisted canonical draft");
            var draftBytes = File.ReadAllBytes(draftPath);
            check(draftBytes.Length > 0 && !(draftBytes.Length >= 3 && draftBytes[0] == 0xEF && draftBytes[1] == 0xBB && draftBytes[2] == 0xBF), "g04.induction draft written utf8 without BOM");

            // --- 同源重开：不覆盖已有决定（返回 show）
            var again = svc.Start(new[] { pa, pb });
            check(again.Ok && Str(again.Result?["id"]) == id && Str(again.Result?["title"]) == "g04 反推" && Str(again.Result?["induction_digest"]) == Str(d0["induction_digest"]), "g04.induction same-source reopen returns existing draft unchanged");
            // 引号包裹与空白路径仍指向同一样张（与单份样张起始的草案同 id -> 走重开分支）
            var single = svc.Start(new[] { pa });
            var quoted = svc.Start(new[] { "  \"" + pa + "\"  " });
            check(single.Ok && quoted.Ok && Str(quoted.Result?["id"]) == Str(single.Result?["id"]), "g04.induction quoted/trimmed path reopens existing draft");

            // --- 默认标题（title 空白不写入 req）：用新内容 c.md
            var startC = svc.Start(new[] { pc }, "   ");
            check(startC.Ok && Str(startC.Result?["title"]) == "c · 样例反推做法", "g04.induction blank title -> core default title");

            // --- 扩展名格式判定：.txt/.markdown/.rst/.MD 同字节 -> 同 id 重开；.json 走 sdir
            foreach (var variant in new[] { "a.txt", "a.markdown", "a.rst", "a.MD" })
            {
                var pv = Path.Combine(sam, variant);
                WriteBytes(pv, bytesA);
                var rv = svc.Start(new[] { pv });
                check(rv.Ok && Str(rv.Result?["samples"]?[0]?["format"]) == "markdown", "g04.induction sample ext " + variant + " -> markdown and cached draft reopened");
            }
            var badJson = Path.Combine(sam, "bad.json");
            WriteBytes(badJson, Encoding.UTF8.GetBytes("# not sdir\n"));
            var rBadJson = svc.Start(new[] { badJson });
            check(!rBadJson.Ok && rBadJson.Error?.Code == "NF-IND-003", "g04.induction .json sample is sdir -> core rejects non-sdir");
            var notJson = Path.Combine(sam, "notjson.json");
            WriteBytes(notJson, Encoding.UTF8.GetBytes("{not json"));
            var rNotJson = svc.Start(new[] { notJson });
            check(!rNotJson.Ok && rNotJson.Error?.Code == "NF-IND-003", "g04.induction .json invalid JSON -> NF-IND-003");

            // --- 合法 sdir/1 JSON：经真核心 sdir-import 生成，与同内容 .md 混用
            var imp = client.Call("sdir-import", new JsonObject
            {
                ["markdown"] = AText,
                ["created_at"] = "2026-12-16T00:00:00Z",
                ["source"] = new JsonObject { ["name"] = "a.md", ["mime"] = "text/markdown" },
            });
            check(imp.Ok && imp.Result is JsonObject, "g04.induction sdir-import fixture ok: " + (imp.Error?.Code ?? ""));
            if (imp.Ok && imp.Result is JsonObject impObj)
            {
                var pj = Path.Combine(sam, "a.json");
                CoreTestSupport.WriteJson(pj, impObj);
                var rSdir = svc.Start(new[] { pa, pj });
                check(rSdir.Ok, "g04.induction markdown+sdir start ok: " + (rSdir.Error?.Code ?? ""));
                if (rSdir.Ok)
                {
                    var fs = Arr(rSdir.Result?["samples"]).Select(s => Str(s!["format"])).ToArray();
                    check(fs.Length == 2 && fs[0] == "markdown" && fs[1] == "sdir", "g04.induction sdir sample format preserved");
                    check(Str(rSdir.Result?["samples"]?[1]?["source_digest"]) == Sha(File.ReadAllBytes(pj)), "g04.induction sdir source_digest is file bytes sha256");
                }
            }

            // --- 结构异构 / 重复 / 空白样张 由核心拒绝
            var het = svc.Start(new[] { pa, pc });
            check(!het.Ok && het.Error?.Code == "NF-IND-004" && het.Error.Message.Contains("异构"), "g04.induction heterogeneous samples rejected NF-IND-004");
            var dup = svc.Start(new[] { pa, pa });
            check(!dup.Ok && dup.Error?.Code == "NF-IND-004" && dup.Error.Message.Contains("重复"), "g04.induction duplicate sample rejected NF-IND-004");
            var blank = Path.Combine(sam, "blank.md");
            WriteBytes(blank, Encoding.UTF8.GetBytes("  \n\n"));
            var rBlank = svc.Start(new[] { blank });
            check(!rBlank.Ok && rBlank.Error?.Code == "NF-IND-002", "g04.induction whitespace-only sample rejected");

            // --- show / decide：真实 induction-show/decide + 重写 canonical 草案
            var showBad = svc.Show("bogus");
            check(!showBad.Ok && showBad.Error?.Code == "NF-IND-011", "g04.induction Show bad id -> NF-IND-011");
            var shown = svc.Show(id);
            check(shown.Ok && Str(shown.Result?["id"]) == id && Str(shown.Result?["state"]) == "draft", "g04.induction Show existing draft");

            var cur = Obj(shown.Result);
            var structCids = Arr(cur["candidates"]).Select(c => c!.AsObject()).Where(c => Str(c["kind"]) == "structure").Select(c => Str(c["cid"])).ToArray();
            var slotCids = Arr(cur["candidates"]).Select(c => c!.AsObject()).Where(c => Str(c["kind"]) == "slot").Select(c => Str(c["cid"])).ToArray();
            check(structCids.Length > 0 && slotCids.Length > 0, "g04.induction candidate kinds structure+slot present");

            var acc = svc.Accept(id, structCids[0]);
            check(acc.Ok && Str(acc.Result?["candidates"]?.AsArray().Select(c => c!.AsObject()).First(c => Str(c["cid"]) == structCids[0])?["status"]) == "accepted", "g04.induction Accept updates candidate status");
            var accBad = svc.Accept(id, "c-nope");
            check(!accBad.Ok && accBad.Error?.Code == "NF-IND-005", "g04.induction Accept unknown cid -> NF-IND-005");
            var rejCid = Arr(cur["candidates"]).Select(c => c!.AsObject()).Where(c => Str(c["kind"]) != "structure" && Str(c["kind"]) != "slot").Select(c => Str(c["cid"])).FirstOrDefault();
            if (rejCid is { Length: > 0 })
            {
                var rej = svc.Reject(id, rejCid);
                check(rej.Ok && Str(rej.Result?["candidates"]?.AsArray().Select(c => c!.AsObject()).First(c => Str(c["cid"]) == rejCid)?["status"]) == "rejected", "g04.induction Reject marks rejected");
            }

            // --- Edit：克隆真实 proposal 改 level，再还原；非法 proposal 被核心拒绝且不改盘
            var editCid = structCids[1];
            var editDraft = Obj(svc.Show(id).Result);
            var target = FindCandidate(editDraft, editCid);
            var originalProposal = target["proposal"]!.AsObject().DeepClone().AsObject();
            var modified = originalProposal.DeepClone().AsObject();
            modified["level"] = 3;
            var edited = svc.Edit(id, editCid, modified);
            var editedCand = Arr(edited.Result?["candidates"]).Select(c => c!.AsObject()).First(c => Str(c["cid"]) == editCid);
            check(edited.Ok && Str(editedCand["status"]) == "edited" && editedCand["diff"] is JsonArray { Count: > 0 } && editedCand["original_proposal"] is not null, "g04.induction Edit records edited status + diff + original_proposal");
            var digestAfterEdit = Str(edited.Result?["induction_digest"]);
            var badEdit = svc.Edit(id, editCid, new JsonObject { ["node"] = "Bogus" });
            check(!badEdit.Ok && badEdit.Error?.Code == "NF-IND-005", "g04.induction Edit invalid proposal -> NF-IND-005");
            check(Str(svc.Show(id).Result?["induction_digest"]) == digestAfterEdit, "g04.induction failed Edit leaves draft untouched");
            var restored = svc.Edit(id, editCid, originalProposal);
            var restoredCand = Arr(restored.Result?["candidates"]).Select(c => c!.AsObject()).First(c => Str(c["cid"]) == editCid);
            check(restored.Ok && Str(restoredCand["status"]) == "accepted", "g04.induction Edit back to original -> accepted with empty diff");

            // --- 未接受完的 check：真核心 induction-check op 直接返回 {report,draft}，report.ok=false/verdict=blocked
            var blockCheck = svc.Check(id);
            check(blockCheck.Ok && blockCheck.Result?["report"] is JsonObject br && Str(br["verdict"]) == "blocked" && br["ok"]!.GetValue<bool>() == false, "g04.induction partially accepted -> blocked report");

            // --- 接受全部 slot 后 check -> verified
            var fresh = Obj(svc.Show(id).Result);
            var pending = Arr(fresh["candidates"]).Select(c => c!.AsObject())
                .Where(c => Str(c["kind"]) is "structure" or "slot")
                .Where(c => Str(c["status"]) is not ("accepted" or "edited")).ToList();
            var needAccept = pending.Select(c => Str(c["cid"])).ToArray();
            check(needAccept.Length > 0, "g04.induction pending structure/slot candidates before verify");
            foreach (var cid in needAccept)
            {
                var ra = svc.Accept(id, cid);
                check(ra.Ok, "g04.induction accept remaining " + cid);
            }
            var verified = svc.Check(id);
            check(verified.Ok, "g04.induction Check ok after all structure+slot accepted: " + (verified.Error?.Code ?? "") + " " + (verified.Error?.Message ?? ""));
            if (!verified.Ok) return;
            var report = Obj(verified.Result?["report"]);
            check(report["ok"]!.GetValue<bool>() && Str(report["verdict"]) == "verified" && Str(report["state"]) == "verified", "g04.induction verified report");
            var verifiedDraft = Obj(verified.Result?["draft"]);
            check(Str(verifiedDraft["state"]) == "verified" && Str(verifiedDraft["induction_digest"]) == Str(report["induction_digest"]), "g04.induction verified draft written with digest");
            check(Str(CoreTestSupport.ReadObject(draftPath)["state"]) == "verified", "g04.induction verified state persisted on disk");
            var targetObj = Obj(verifiedDraft["draft"]?["target"]);
            var tid = Str(targetObj["template_id"]);
            check(tid.Length > 0 && !File.Exists(Path.Combine(home, "templates", tid, "template.md")), "g04.induction verified draft has target template_id not yet in library");

            // --- from-library：未 apply 前模板不存在 -> NF-IND-011；apply 后同一检查 verified
            var libBefore = svc.Check(id, fromLibrary: true);
            check(!libBefore.Ok && libBefore.Error?.Code == "NF-IND-011" && libBefore.Error.Message.Contains("库里没有已保存模板"), "g04.induction from-library before apply -> NF-IND-011");
            var checkBadId = svc.Check("rind_0000000000000000");
            check(!checkBadId.Ok && checkBadId.Error?.Code == "NF-IND-011", "g04.induction Check unknown id -> NF-IND-011");

            // --- apply：无效 id / 未确认 / 摘要不符 / 成功 / 幂等
            var apBadId = svc.Apply("rind_0000000000000000");
            check(!apBadId.Ok && apBadId.Error?.Code == "NF-IND-011", "g04.induction Apply unknown id -> NF-IND-011");
            var apNoConfirm = svc.Apply(id, null, false);
            check(!apNoConfirm.Ok && apNoConfirm.Error?.Code == "NF-IND-009", "g04.induction Apply confirm=false -> NF-IND-009");
            var apBadDigest = svc.Apply(id, new string('0', 64));
            check(!apBadDigest.Ok && apBadDigest.Error?.Code == "NF-IND-009", "g04.induction Apply expect_digest mismatch -> NF-IND-009");
            var apDigest = Str(verifiedDraft["induction_digest"]);
            var applied = svc.Apply(id, apDigest);
            check(applied.Ok && applied.Result?["applied"]!.GetValue<bool>() == true && applied.Result?["already_applied"]!.GetValue<bool>() == false, "g04.induction Apply with matching expect_digest ok");
            if (!applied.Ok) return;
            var appliedRes = Obj(applied.Result);
            check(Str(appliedRes["induction_id"]) == id && Str(appliedRes["induction_path"]) == "inductions/" + id + ".json", "g04.induction Apply result ids");
            check(Str(appliedRes["draft"]?["state"]) == "applied", "g04.induction Apply result draft state applied");
            var rid = Str(appliedRes["recipe"]?["id"]);
            var sid = Str(appliedRes["spec"]?["id"]);
            var gid = Str(appliedRes["graph"]?["id"]);
            var tplid = Str(appliedRes["template"]?["id"]);
            check(rid.Length > 0 && sid.Length > 0 && gid.Length > 0 && tplid.Length > 0, "g04.induction Apply returns recipe/spec/graph/template ids");
            check(File.Exists(Path.Combine(home, "recipes", rid + ".json")) && File.Exists(Path.Combine(home, "specs", sid + ".json")) && File.Exists(Path.Combine(home, "graphs", gid + ".json")), "g04.induction Apply writes recipe/spec/graph under temp home");
            check(File.Exists(Path.Combine(home, "templates", tplid, "template.md")) && File.Exists(Path.Combine(home, "templates", tplid + ".json")), "g04.induction Apply writes template doc + template.md");
            check(Str(CoreTestSupport.ReadObject(draftPath)["state"]) == "applied", "g04.induction Apply persists applied state on draft");
            var apAgain = svc.Apply(id);
            check(apAgain.Ok && apAgain.Result?["already_applied"]!.GetValue<bool>() == true, "g04.induction second Apply is idempotent already_applied");

            var libAfter = svc.Check(id, fromLibrary: true);
            check(libAfter.Ok, "g04.induction from-library Check after apply ok: " + (libAfter.Error?.Code ?? "") + " " + (libAfter.Error?.Message ?? ""));
            if (libAfter.Ok)
            {
                var libRep = Obj(libAfter.Result?["report"]);
                check(libRep["ok"]!.GetValue<bool>() && Str(libRep["verdict"]) == "verified" && libRep["shape_check"]?["same_shape"]!.GetValue<bool>() == true, "g04.induction from-library verified same_shape");
            }
        }
        catch (Exception ex) { check(false, "g04.induction with-core: " + ex.GetType().Name + ": " + ex.Message); }
        finally { CoreTestSupport.TryDelete(home); }

        RunStaleCases(check, client);
    }

    // ------------------------------------------------------------------ 源样张缺失/不可读/无 path 的 stale 分支
    private static void RunStaleCases(Action<bool, string> check, CoreNative client)
    {
        // 1) 源文件被删：CurrentSamples 给出空摘要 -> stale
        var h1 = CoreTestSupport.NewHome("induction-stale-missing");
        try
        {
            var sam = Path.Combine(h1, "samples");
            var pa = Path.Combine(sam, "a.md"); var pb = Path.Combine(sam, "b.md");
            WriteBytes(pa, Encoding.UTF8.GetBytes(AText)); WriteBytes(pb, Encoding.UTF8.GetBytes(BText));
            var svc = new InductionService(client, h1);
            var s = svc.Start(new[] { pa, pb });
            check(s.Ok, "g04.induction stale setup start");
            if (s.Ok)
            {
                var id = Str(s.Result?["id"]);
                File.Delete(pa); File.Delete(pb);
                var c = svc.Check(id);
                check(c.Ok && c.Result?["report"] is JsonObject rep && Str(rep["verdict"]) == "stale" && Str(rep["state"]) == "stale", "g04.induction deleted sample source -> Check stale report");
                check(Str(CoreTestSupport.ReadObject(Path.Combine(h1, "inductions", id + ".json"))["state"]) == "stale", "g04.induction stale state persisted");
            }
        }
        finally { CoreTestSupport.TryDelete(h1); }

        // 2) 源文件存在但被独占锁定：读字节抛错被 catch -> 空摘要 -> stale
        var h2 = CoreTestSupport.NewHome("induction-stale-locked");
        try
        {
            var sam = Path.Combine(h2, "samples");
            var pa = Path.Combine(sam, "a.md"); var pb = Path.Combine(sam, "b.md");
            WriteBytes(pa, Encoding.UTF8.GetBytes(AText)); WriteBytes(pb, Encoding.UTF8.GetBytes(BText));
            var svc = new InductionService(client, h2);
            var s = svc.Start(new[] { pa, pb });
            check(s.Ok, "g04.induction locked setup start");
            if (s.Ok)
            {
                var id = Str(s.Result?["id"]);
                using (var hold = new FileStream(pa, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
                {
                    var c = svc.Check(id);
                    check(c.Ok && c.Result?["report"] is JsonObject rep && Str(rep["verdict"]) == "stale", "g04.induction locked sample -> CurrentSamples catch -> stale report");
                }
            }
        }
        finally { CoreTestSupport.TryDelete(h2); }

        // 3) 草案样例无 path：CurrentSamples 直接返回 null（schema 允许 path 省略），Check 依摘要不符判 stale
        var h3 = CoreTestSupport.NewHome("induction-stale-nopath");
        try
        {
            var sam = Path.Combine(h3, "samples");
            var pa = Path.Combine(sam, "a.md"); var pb = Path.Combine(sam, "b.md");
            WriteBytes(pa, Encoding.UTF8.GetBytes(AText)); WriteBytes(pb, Encoding.UTF8.GetBytes(BText));
            var svc = new InductionService(client, h3);
            var s = svc.Start(new[] { pa, pb });
            check(s.Ok, "g04.induction nopath setup start");
            if (s.Ok)
            {
                var id = Str(s.Result?["id"]);
                var fp = Path.Combine(h3, "inductions", id + ".json");
                var doc = CoreTestSupport.ReadObject(fp);
                var sm = doc["samples"]![0]!.AsObject();
                sm.Remove("path");
                File.WriteAllText(fp, doc.ToJsonString(), new UTF8Encoding(false));
                var shown = svc.Show(id);
                check(shown.Ok && shown.Result?["samples"]?[0]?["path"] is null, "g04.induction draft without sample path still showable (schema-valid)");
                var c = svc.Check(id);
                check(c.Ok && c.Result?["report"] is JsonObject rep && Str(rep["verdict"]) == "stale" && Str(rep["state"]) == "stale", "g04.induction path-less samples -> CurrentSamples null -> stale report");
                var ap = svc.Apply(id);
                check(!ap.Ok && ap.Error?.Code == "NF-IND-008", "g04.induction Apply on stale/path-less draft -> NF-IND-008");
            }
        }
        finally { CoreTestSupport.TryDelete(h3); }
    }
}
