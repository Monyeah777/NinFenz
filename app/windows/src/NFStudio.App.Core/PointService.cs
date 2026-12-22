using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-26 要点单元（Point Unit）Studio 控制面：薄桥接同一 Rust 核心 op
/// （point-list / point-show / point-usage / point-view-show / point-create / point-edit / point-view-create / point-render）。
/// 不在 C# 另造 statement/digest/usage 规则；CLI/MCP/Studio 调同一 core op → 同 point_digest / render_digest / usage_digest。
/// 只读免 consent；写（create/edit/view-create/render）必须 confirm=true（Studio 勾选确认；MCP 另需 capability grant + consent）。
/// 要点只有一个 canonical statement；view 只存 point_id/version/digest + 模板 + bind，不复制正文；改 point → 旧 view stale → point-render 三形态同步。
/// </summary>
public sealed class PointService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public PointService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：要点库列表（可选 query 搜索 / label 过滤；含 state 与 usage 计数）。</summary>
    public CoreResponse List(string? query = null, string? label = null)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(query)) req["query"] = query.Trim();
        if (!string.IsNullOrWhiteSpace(label)) req["label"] = label.Trim();
        return _client.CallOp(CoreOps.op_point_list, req);
    }

    /// <summary>只读：要点详情（来源/证据状态/版本/digest/usage 摘要；可选旧版本）。</summary>
    public CoreResponse Show(string id, int? version = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = id };
        if (version is int v) req["version"] = v;
        return _client.CallOp(CoreOps.op_point_show, req);
    }

    /// <summary>只读：谁在用（by_form/used_by/count/locator/stale，nf-point-usage/1）。</summary>
    public CoreResponse Usage(string id) => _client.CallOp(CoreOps.op_point_usage, new JsonObject { ["root"] = _home, ["id"] = id });

    /// <summary>只读：该点全部三形态 view（从 point 重算 rendered_text；旧 view 标 stale）。</summary>
    public CoreResponse Views(string pointId) => _client.CallOp(CoreOps.op_point_view_show, new JsonObject { ["root"] = _home, ["point_id"] = pointId });

    /// <summary>只读：单条 view 状态（含 rendered_text / render_digest / stale）。</summary>
    public CoreResponse ViewShow(string viewId) => _client.CallOp(CoreOps.op_point_view_show, new JsonObject { ["root"] = _home, ["id"] = viewId });

    /// <summary>写 op（confirm 必需）：创建要点（真实 claim/input 来源校验；无来源拒）。</summary>
    public CoreResponse Create(string title, string statement, JsonObject source, string? labelsCsv = null, bool confirm = false, string? note = null, string? by = null, string? at = null)
    {
        var req = new JsonObject { ["root"] = _home, ["title"] = title, ["statement"] = statement, ["source"] = source.DeepClone(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(labelsCsv))
        {
            var arr = new JsonArray();
            foreach (var l in labelsCsv.Split(',')) if (!string.IsNullOrWhiteSpace(l)) arr.Add(l.Trim());
            req["labels"] = arr;
        }
        if (note is not null) req["note"] = note;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by.Trim();
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        return _client.CallOp(CoreOps.op_point_create, req);
    }

    /// <summary>写 op（confirm + ifMatchDigest 必需）：改 statement/title/labels/source → version++；旧版本保留；旧 view stale。</summary>
    public CoreResponse Edit(string id, string ifMatchDigest, string? statement = null, string? title = null, JsonObject? source = null, bool rerender = false, bool confirm = false, string? note = null, string? by = null, string? at = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = id, ["if_match_digest"] = ifMatchDigest, ["confirm"] = confirm };
        if (statement is not null) req["statement"] = statement;
        if (title is not null) req["title"] = title;
        if (source is not null) req["source"] = source.DeepClone();
        req["rerender"] = rerender;
        if (note is not null) req["note"] = note;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by.Trim();
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        return _client.CallOp(CoreOps.op_point_edit, req);
    }

    /// <summary>写 op（confirm 必需）：绑定 longform/card/qa view 到 point（只存引用/模板/bind，不存正文）。</summary>
    public CoreResponse ViewCreate(string form, string pointId, string doc, string path, bool confirm, string? question = null, string? by = null, string? at = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["form"] = form, ["point_id"] = pointId,
            ["bind"] = new JsonObject { ["doc"] = doc, ["path"] = path }, ["confirm"] = confirm,
        };
        if (question is not null) req["question"] = question;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by.Trim();
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        return _client.CallOp(CoreOps.op_point_view_create, req);
    }

    /// <summary>写 op（confirm 必需）：从当前 point 重渲染（pointId = 同步该点全部/所选 form 的 view；viewId = 单条）。</summary>
    public CoreResponse Render(string? pointId, bool confirm, string? form = null, string? viewId = null, string? by = null, string? at = null)
    {
        var req = new JsonObject { ["root"] = _home, ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(pointId)) req["point_id"] = pointId;
        if (!string.IsNullOrWhiteSpace(form)) req["form"] = form;
        if (!string.IsNullOrWhiteSpace(viewId)) req["view_id"] = viewId;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by.Trim();
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        return _client.CallOp(CoreOps.op_point_render, req);
    }
}
