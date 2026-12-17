using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-32 长文→问答 Studio 页：qa-rule-list/show、qa-list/show/history/source-map 只读；qa-confirm/edit/delete/reproject 写（需勾选确认）。
/// 候选问答列表：每条 Q+A 成对，status/effective_status 文字标记；坏来源/无来源/outdated 的 confirmed 显示有效状态降级（不得显示已确认）。
/// 选中一条显示 source_refs（source_id/kind/ref/version/digest/path/locator/quote）可跳回原 point 块；qa-source-map 列出 source→items。
/// 全部经 QaService 调同一 core op（与 CLI/MCP 同 set_digest/map_digest）；键盘：列表回车；按钮 AccessKey；读屏 AutomationProperties.Name/LiveSetting；不只颜色。
/// 调用链：QaService（qa-show / qa-source-map / qa-confirm / qa-edit / qa-delete / qa-reproject 等核心 op）。本机 WinUI 构建/UI smoke 未实跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class QaPage : Page
{
    private string _setId = "";
    private string _currentDigest = "";
    private string _previousDigest = "";
    private readonly List<string> _itemIds = new();
    private readonly List<JsonObject> _items = new();
    private string _selectedItem = "";
    private JsonObject? _lastDiff;

    public QaPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "检查 qa set/rule 输入");

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Qa?.Root ?? "(未就绪)") +
            " · 来源：<root>/projections（V6-30 只读）+ <root>/point-units（V6-26 只读）；规则：<root>/qa-rules；问答集：<root>/qa-sets；旧版：<root>/qa-set-history";
        RefreshList();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void RefreshList()
    {
        if (AppServices.Qa is null)
        {
            StatusText.Text = "问答服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        SetList.Items.Clear();
        var res = AppServices.Qa.List();
        if (res.Result is not JsonObject list)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取问答集列表失败";
            return;
        }
        foreach (var it in (list["sets"] as JsonArray) ?? new JsonArray())
        {
            if (it is not JsonObject o) continue;
            var id = S(o["id"]);
            var pending = o["pending"] as JsonObject;
            var sc = o["status_counts"] as JsonObject;
            SetList.Items.Add(id + " · " + S(o["title"]) + " · state=" + S(o["state"]) + " · ready=" + S(o["ready"]) +
                " · items=" + S(o["item_count"]) + " · status(candidate=" + S(sc?["candidate"]) + " needs_review=" + S(sc?["needs_review"]) +
                " confirmed=" + S(sc?["confirmed"]) + " deleted=" + S(sc?["deleted"]) + ") · pending(changed=" + S(pending?["changed"]) +
                " added=" + S(pending?["added"]) + " removed=" + S(pending?["removed"]) + " unchanged=" + S(pending?["unchanged"]) + ") · digest=" + Short(S(o["set_digest"])));
        }
        StatusText.Text = "问答集数：" + S(list["count"]) + "（只读列表；选择后点「加载问答集」或回车）";
    }

    private void OnRefresh(object sender, RoutedEventArgs e) { RefreshList(); }

    private string IdFromSelection()
    {
        if (!string.IsNullOrWhiteSpace(SetIdBox.Text)) return SetIdBox.Text.Trim();
        var line = (SetList.SelectedItem?.ToString() ?? "").Trim();
        if (line.Length == 0) return "";
        return line.Split(' ')[0];
    }

    private void OnSetSelected(object sender, SelectionChangedEventArgs e)
    {
        var id = IdFromSelection();
        if (id.Length > 0) SetIdBox.Text = id;
    }

    private void OnSetKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadSet();
    }

    private void OnLoad(object sender, RoutedEventArgs e) => LoadSet();

    private void OnRule(object sender, RoutedEventArgs e)
    {
        if (AppServices.Qa is null) return;
        var res = AppServices.Qa.RuleShow("qa_one_per_point");
        if (res.Result is not JsonObject rr)
        {
            ErrorText.Text = Err(res);
            return;
        }
        var rule = rr["rule"] as JsonObject;
        StatusText.Text = "规则 " + S(rr["id"]) + "（builtin=" + S(rr["builtin"]) + "）：question=" + S(rule?["question"]) +
            " · answer=" + S(rule?["answer"]) + " · source_kind=" + S(rule?["source_kind"]) + " · one_per_source=" + S(rule?["one_per_source"]) +
            " · status=" + S(rule?["status"]) + " · max_items=" + S(rule?["max_items"]) + " · rule_digest=" + Short(S(rr["rule_digest"])) + " · valid=" + S(rr["valid"]);
    }

    private static string StatusTag(string status, string effective, string state)
    {
        if (status == "confirmed" && effective != "confirmed")
            return "[CONFIRMED→降级 " + effective + "，不得显示已确认]";
        return "[" + status + "/有效 " + effective + "]";
    }

    private void LoadSet()
    {
        if (AppServices.Qa is null) return;
        var id = IdFromSelection();
        if (id.Length == 0) { StatusText.Text = "请选择或输入 set id（qaset_...）"; return; }
        var res = AppServices.Qa.Show(id);
        if (res.Result is not JsonObject sh)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "加载问答集失败";
            return;
        }
        ErrorText.Text = "";
        _setId = id;
        _currentDigest = S(sh["set_digest"]);
        SetIdBox.Text = id;
        _lastDiff = sh["pending"] as JsonObject;
        var set = sh["set"] as JsonObject;
        ItemList.Items.Clear();
        _itemIds.Clear();
        _items.Clear();
        foreach (var c in (sh["items"] as JsonArray) ?? new JsonArray())
        {
            if (c is not JsonObject o) continue;
            var qid = S(o["qa_id"]);
            var state = S(o["state"]);
            var tag = state == "outdated" ? "[OUTDATED]" : (state == "invalid" ? "[INVALID]" : (state == "removed" ? "[REMOVED]" : (state == "deleted" ? "[DELETED]" : "[fresh]")));
            var q = S(o["question"]);
            var qShort = q.Length > 42 ? q.Substring(0, 42) + "…" : q;
            _itemIds.Add(qid);
            _items.Add(o);
            ItemList.Items.Add(tag + " #" + S(o["ordinal"]) + " " + StatusTag(S(o["status"]), S(o["effective_status"]), state) +
                " " + qid + " · " + qShort);
        }
        SetDigestText.Text = "set_digest=" + _currentDigest + " · state=" + S(sh["state"]) + " · ready=" + S(sh["ready"]) +
            " · rule=" + S(sh["rule_id"]) + " v" + S(sh["rule_version"]) + " digest=" + Short(S(sh["rule_digest"])) +
            " · rule_changed=" + S(sh["rule_changed"]) + " · source_graph=" + S((set?["source_graph"] as JsonObject)?["id"]) +
            " · effective_status_counts=" + S(sh["effective_status_counts"]) +
            (sh["historical"]?.GetValue<bool>() == true ? " · historical snapshot" : "");
        var issues = sh["issues"] as JsonArray;
        if (issues is not null && issues.Count > 0)
            ErrorText.Text = string.Join("\n", issues.Select(i => "[" + S(i?["code"]) + "] " + S(i?["path"]) + " " + S(i?["message"]) + " → 修复：" + S(i?["fix"])));
        var ps = sh["pending_summary"] as JsonObject;
        StatusText.Text = "已加载问答集 " + id + "（" + _itemIds.Count + " 条" +
            (S(sh["state"]) == "outdated" ? "；pending changed=" + S(ps?["changed"]) + " added=" + S(ps?["added"]) + " removed=" + S(ps?["removed"]) + " unchanged=" + S(ps?["unchanged"]) + "，点「重投影」应用" : "") +
            "；状态行有文字标记）";
        if (S(sh["state"]) == "invalid") StatusText.Text += " · 语义校验未通过（看错误区）；坏来源/无来源的 confirmed 显示为有效状态降级";
    }

    private void OnItemSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedItem();

    private void OnItemKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) ShowSelectedItem();
    }

    private void ShowSelectedItem()
    {
        var i = ItemList.SelectedIndex;
        if (i < 0 || i >= _items.Count) return;
        _selectedItem = _itemIds[i];
        var o = _items[i];
        var lines = new List<string>
        {
            "qa item " + _selectedItem + " · ordinal=" + S(o["ordinal"]) + " · state=" + S(o["state"]) + " · status=" + S(o["status"]) + " · effective_status=" + S(o["effective_status"]),
            "Q: " + S(o["question"]),
            "A: " + S(o["answer"]),
            "item_digest=" + S(o["item_digest"]) + " · edits_count=" + S(o["edits_count"]) + " · history_count=" + S(o["history_count"]),
            "edits=" + S(o["edits"]) + " · history=" + S(o["history"])
        };
        foreach (var r in (o["source_refs"] as JsonArray) ?? new JsonArray())
        {
            if (r is not JsonObject ro) continue;
            lines.Add("source_ref（可跳回原块）: source_id=" + S(ro["source_id"]) + " kind=" + S(ro["kind"]) + " ref=" + S(ro["ref"]) +
                " v" + S(ro["version"]) + " digest=" + S(ro["digest"]) + " path=" + S(ro["path"]) + " locator=" + S(ro["locator"]));
            lines.Add("quote: " + S(ro["quote"]));
        }
        ItemDetailText.Text = string.Join("\n", lines);
        QuestionBox.Text = S(o["question"]);
        AnswerBox.Text = S(o["answer"]);
    }

    private bool EnsureWritable()
    {
        if (AppServices.Qa is null) return false;
        if (_setId.Length == 0) { StatusText.Text = "请先加载问答集"; return false; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "写操作需先勾选「确认写入」（零副作用）"; return false; }
        return true;
    }

    private void OnConfirm(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_selectedItem.Length == 0) { StatusText.Text = "请先在候选问答列表里选一条"; return; }
        var res = AppServices.Qa!.Confirm(_setId, _selectedItem, true, NoteBox.Text, _currentDigest);
        HandleWrite(res, "已确认 " + _selectedItem + "（门槛：来源有效且非 outdated；无来源/坏来源不会 confirmed）");
    }

    private void OnEdit(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_selectedItem.Length == 0) { StatusText.Text = "请先在候选问答列表里选一条"; return; }
        var q = QuestionBox.Text;
        var a = AnswerBox.Text;
        if (string.IsNullOrWhiteSpace(q) && string.IsNullOrWhiteSpace(a)) { StatusText.Text = "qa-edit 至少填 question 或 answer 之一（非空）"; return; }
        var res = AppServices.Qa!.Edit(_setId, _selectedItem, string.IsNullOrWhiteSpace(q) ? null : q, string.IsNullOrWhiteSpace(a) ? null : a, true, NoteBox.Text, _currentDigest);
        HandleWrite(res, "已改写 " + _selectedItem + "（source_refs 保留；status→needs_review；追加 edits/history）");
    }

    private void OnDelete(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_selectedItem.Length == 0) { StatusText.Text = "请先在候选问答列表里选一条"; return; }
        var res = AppServices.Qa!.Delete(_setId, _selectedItem, true, NoteBox.Text, _currentDigest);
        HandleWrite(res, "已删除 " + _selectedItem + "（deleted tombstone 不消失；来源/历史保留；其它 item 不动）");
    }

    private void OnReproject(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var res = AppServices.Qa!.Reproject(_setId, true, _currentDigest);
        HandleWrite(res, "已重投影（保留 edits；只更新 changed/added/removed；confirmed 遇源改版降 needs_review；旧 set 快照保留）");
    }

    private void OnSourceMap(object sender, RoutedEventArgs e)
    {
        if (AppServices.Qa is null) return;
        if (_setId.Length == 0) { StatusText.Text = "请先加载问答集"; return; }
        var res = AppServices.Qa.SourceMap(_setId);
        if (res.Result is not JsonObject m)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取来源地图失败";
            return;
        }
        MapList.Items.Clear();
        foreach (var b in (m["by_source"] as JsonArray) ?? new JsonArray())
        {
            if (b is not JsonObject o) continue;
            var st = S(o["state"]);
            var tag = st == "valid" ? "[SOURCE VALID]" : (st == "outdated" ? "[SOURCE OUTDATED]" : (st == "invalid" ? "[SOURCE INVALID]" : (st == "zero" ? "[ZERO]" : "[EXCLUDED KIND]")));
            MapList.Items.Add(tag + " " + S(o["source_id"]) + " → " + S(o["count"]) + " item(s) · ref=" + S(o["ref"]) +
                " · recorded=" + Short(S(o["recorded_digest"])) + " current=" + Short(S(o["current_digest"])) +
                " · path=" + S(o["path"]) + " locator=" + S(o["locator"]));
            foreach (var mi in (o["items"] as JsonArray) ?? new JsonArray())
            {
                if (mi is not JsonObject mo) continue;
                MapList.Items.Add("   → " + S(mo["qa_id"]) + " " + StatusTag(S(mo["status"]), S(mo["effective_status"]), S(o["state"])) +
                    " · " + S(mo["question"]) + " · " + S(mo["path"]));
            }
        }
        foreach (var mm in (m["missing"] as JsonArray) ?? new JsonArray())
        {
            if (mm is not JsonObject o) continue;
            MapList.Items.Add("[MISSING SOURCE] " + S(o["source_id"]) + " · reason=" + S(o["reason"]) + " · " + S(o["message"]));
            foreach (var mi in (o["items"] as JsonArray) ?? new JsonArray())
            {
                if (mi is not JsonObject mo) continue;
                MapList.Items.Add("   → " + S(mo["qa_id"]) + " " + StatusTag(S(mo["status"]), S(mo["effective_status"]), "invalid") + " · " + S(mo["question"]));
            }
        }
        StatusText.Text = "qa-source-map state=" + S(m["state"]) + " · items=" + S(m["item_count"]) + " · sources=" + S(m["source_count"]) +
            " · links=" + S(m["link_count"]) + " · missing=" + ((m["missing"] as JsonArray)?.Count ?? 0) + " · map_digest=" + Short(S(m["map_digest"]));
    }

    private void HandleWrite(CoreResponse res, string okMessage)
    {
        if (res.Result is not JsonObject op)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "写操作失败（未写入/按核心错误零写入）";
            return;
        }
        ErrorText.Text = "";
        var previous = S(op["previous_set_digest"]);
        if (previous.Length > 0) _previousDigest = previous;
        var changed = (op["changed"] as JsonArray)?.Count ?? 0;
        StatusText.Text = okMessage + " · changed=" + changed + " · added=" + ((op["added"] as JsonArray)?.Count ?? 0) +
            " · removed=" + ((op["removed"] as JsonArray)?.Count ?? 0) + " · untouched=" + S(op["untouched"]) +
            " · set_digest=" + Short(S(op["set_digest"])) + (op["already"]?.GetValue<bool>() == true ? " · already（幂等，未写盘）" : "");
        RefreshList();
        LoadSet();
    }
}
