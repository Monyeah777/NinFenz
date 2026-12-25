using System.Text.Json;
using NFStudio.App.Core.Domain.Start;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：StartPage typed view / parser / 文本语义 / ViewModel 单测（不依赖 core/UI）。</summary>
internal static class StartViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            OptionsShape(check);
            ChoicesShape(check);
            ResultShape(check);
            FallbackShapes(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "StartViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse Failed() => new(false, 1, null, null);

    private static JsonElement? E(string json) => JsonDocument.Parse(json).RootElement.Clone();

    private static readonly string OptionsJson = """
    {
      "schema": "nf-start-options/1",
      "first_question": "form",
      "options": [
        {"form_id": "longform", "title": "长文", "version": "1.0.0", "form_digest": "form-digest-longform",
         "source": {"kind": "builtin"}, "template_count": 2, "sample_count": 1,
         "has_template": true, "has_sample": true, "template_ids": ["tpl_a"], "sample_ids": ["sample_a"]},
        {"form_id": "custom_cards", "title": "自定义卡片", "version": "2.1.0", "form_digest": "form-digest-custom",
         "source": {"kind": "pack", "pack_id": "pack_demo"}, "template_count": "0", "sample_count": 0},
        {"form_id": "no_source", "title": "无来源", "version": "1", "form_digest": "d", "template_count": 0, "sample_count": 0},
        null
      ],
      "counts": {"forms": 3, "templates": 3, "samples": 4},
      "options_digest": "options-digest",
      "registry_digest": "registry-digest",
      "templates_registry_digest": "templates-registry-digest-long",
      "samples_registry_digest": "samples-registry-digest-long"
    }
    """;

    private static readonly string ChoicesJson = """
    {
      "schema": "nf-start-choose/1", "ok": true, "already": true,
      "state": {
        "schema": "nf-start-state/1", "id": "start_abc12345", "step": 2, "step_count": 2, "status": "open",
        "chosen_form": {"form_id": "longform", "version": "1.0.0", "title": "长文", "form_digest": "form-digest-longform",
                        "source": {"kind": "builtin"}},
        "choices": {
          "templates": [
            {"id": "tpl_longform_brief", "version": "1.0.0", "title": "长文模板",
             "template_digest": "template-digest-0123456789", "source": {"kind": "builtin"},
             "unit_count": 3, "target_formats": ["md", "docx"]},
            null
          ],
          "samples": [
            {"id": "sample_longform_cost_brief", "title": "成本样例", "order_id": "po_sample-longform-cost",
             "sample_digest": "sample-digest-0123456789", "template_id": "tpl_longform_brief",
             "export_formats": ["md", 1, true, null], "source": {"kind": "builtin"}}
          ],
          "missing": [
            {"kind": "sample", "available": false, "code": "NF-ST-011", "message": "没有样例", "fix": "用模板或空白"},
            null
          ],
          "blank": {"available": true, "requires": ["title"]}
        },
        "start_kind": null, "start_choice": null, "order_id": null, "order_path": null, "order_digest": null, "can_build": null
      },
      "state_digest": "state-digest-1"
    }
    """;

    private static readonly string CreatedJson = """
    {
      "schema": "nf-start-start/1", "ok": true, "already": false,
      "state": {
        "id": "start_created01", "status": "created", "start_kind": "sample",
        "chosen_form": {"form_id": "longform", "form_digest": "form-digest-longform"},
        "choices": null,
        "order_id": "po_sample-longform-cost", "order_path": "orders/po_sample-longform-cost.json",
        "order_digest": "order-digest-0123456789",
        "can_build": {
          "evaluated": true, "passed": true, "can_build": true, "verdict": "can_build",
          "can_build_digest": "can-build-digest-0123456789", "witness_present": true,
          "blocker_count": 0, "blockers": [], "reasons": ["ok"], "summary": "can build"
        }
      },
      "state_digest": "state-digest-2"
    }
    """;

    private static readonly string NotEvaluatedJson = """
    {
      "schema": "nf-start-start/1", "ok": true, "already": false,
      "state": {
        "id": "start_draft01", "status": "created", "start_kind": "blank",
        "chosen_form": {"form_id": "longform", "form_digest": "form-digest-longform"},
        "order_id": "po_draft01", "order_path": "orders/po_draft01.json", "order_digest": "draft-digest",
        "can_build": {
          "evaluated": false, "passed": false, "verdict": "not_evaluated", "witness_present": false,
          "blockers": [
            {"code": "missing_plan", "path": "$.build.plan", "message": "缺 plan", "fix": "准备 plan"},
            {"code": "missing_inventory", "path": "$.build.inventory", "message": "缺 inventory", "fix": "准备 inventory"},
            null
          ]
        }
      },
      "state_digest": "state-digest-3"
    }
    """;

    private static void TextSemantics(Action<bool, string> check)
    {
        check(StartText.Text(null) == "" && StartText.Text("原文") == "原文", "start text null/raw");
        check(StartText.Long(0) == "0" && StartText.Long(1234567890123) == "1234567890123", "start long number text");
        check(StartText.Long(null) == "", "start long missing empty");
        check(StartText.NodeText(null) == "" && StartText.NodeText(E("null")) == "", "start node text missing/json null empty");
        check(StartText.NodeText(E("\"raw\"")) == "raw", "start node text string raw");
        check(StartText.NodeText(E("12")) == "12" && StartText.NodeText(E("5.5")) == "5.5", "start node text number");
        check(StartText.NodeText(E("true")) == "true" && StartText.NodeText(E("false")) == "false", "start node text bool lowercase");
        check(StartText.NodeText(E("{\"a\":1}")) == "{\"a\":1}", "start node text object compact json");
        check(StartText.NodeText(E("[1,\"x\"]")) == "[1,\"x\"]", "start node text array compact json");
        check(StartText.StrictTrue(E("true")), "start strict true bool true");
        check(!StartText.StrictTrue(E("false")), "start strict true bool false");
        check(!StartText.StrictTrue(E("\"true\"")), "start strict true string true false");
        check(!StartText.StrictTrue(E("\"TRUE\"")), "start strict true string upper false");
        check(!StartText.StrictTrue(E("1")) && !StartText.StrictTrue(E("null")) && !StartText.StrictTrue(null), "start strict true other false");
        check(StartText.Short("short") == "short" && StartText.Short(null) == "", "start short short/null");
        check(StartText.Short("0123456789abcdefXYZ") == "0123456789abcdef…", "start short truncates 16 plus ellipsis");
        check(StartText.Short("0123456789abcdef") == "0123456789abcdef", "start short exact 16 unchanged");
    }

    private static void OptionsShape(Action<bool, string> check)
    {
        var view = StartViewParser.Options(Resp(OptionsJson));
        check(view is not null, "start options parsed");
        if (view is null) return;
        check(view.OptionsDigest == "options-digest" && view.RegistryDigest == "registry-digest", "start options digest fields");
        check(view.TemplatesRegistryDigest == "templates-registry-digest-long" && view.SamplesRegistryDigest == "samples-registry-digest-long", "start options registry digest fields");
        check(StartText.Short(view.TemplatesRegistryDigest) == "templates-regist…", "start options registry digest short text");
        check(view.Counts is not null && view.Counts.Forms == 3 && view.Counts.Templates == 3 && view.Counts.Samples == 4, "start options counts");
        check(StartText.Long(view.Counts?.Forms) == "3" && StartText.Long(view.Counts?.Templates) == "3" && StartText.Long(view.Counts?.Samples) == "4", "start options counts text");
        check(view.Options is not null && view.Options.Count == 4 && view.Options[3] is null, "start options list keeps json null slot");
        var forms = view.Options ?? new List<StartFormOptionView?>();
        var first = forms[0];
        check(first?.FormId == "longform" && first.Title == "长文" && first.Version == "1.0.0" && first.FormDigest == "form-digest-longform", "start options first form fields");
        check(first?.Source is not null && first.Source.Kind == "builtin" && first.Source.PackId is null, "start options builtin source");
        check(first?.TemplateCount == 2 && first.SampleCount == 1, "start options first form counts");
        var second = forms[1];
        check(second?.FormId == "custom_cards" && second.Source?.Kind == "pack" && second.Source.PackId == "pack_demo", "start options pack source");
        check(second?.TemplateCount == 0 && second.SampleCount == 0, "start options string number read");
        var third = forms[2];
        check(third?.FormId == "no_source" && third.Source is null, "start options source absent null");
    }

    private static void ChoicesShape(Action<bool, string> check)
    {
        var view = StartViewParser.Transition(Resp(ChoicesJson));
        check(view is not null, "start choose parsed");
        if (view is null) return;
        check(StartText.StrictTrue(view.Already), "start choose already true");
        check(view.StateDigest == "state-digest-1", "start choose state digest");
        var st = view.State;
        check(st is not null && st.Id == "start_abc12345" && st.Status == "open" && st.StartKind is null, "start choose state identity");
        check(st?.ChosenForm is not null && st.ChosenForm.FormId == "longform" && st.ChosenForm.FormDigest == "form-digest-longform" && st.ChosenForm.Version == "1.0.0" && st.ChosenForm.Title == "长文", "start choose chosen form");
        var choices = st?.Choices;
        check(choices is not null && choices.Templates is not null && choices.Templates.Count == 2 && choices.Templates[1] is null, "start choices templates list with null");
        var t = choices?.Templates?[0];
        check(t is not null && t.Id == "tpl_longform_brief" && t.Version == "1.0.0" && t.Title == "长文模板", "start template fields");
        check(t?.TemplateDigest == "template-digest-0123456789" && t.UnitCount == 3, "start template digest/unit count");
        check(t?.TargetFormats is not null && t.TargetFormats.Count == 2 && StartText.NodeText(t.TargetFormats[0]) == "md" && StartText.NodeText(t.TargetFormats[1]) == "docx", "start template target formats text");
        var s = choices?.Samples?[0];
        check(choices?.Samples is not null && choices.Samples.Count == 1, "start samples count");
        check(s is not null && s.Id == "sample_longform_cost_brief" && s.Title == "成本样例" && s.OrderId == "po_sample-longform-cost", "start sample fields");
        check(s?.SampleDigest == "sample-digest-0123456789" && s.TemplateId == "tpl_longform_brief", "start sample digest/template");
        check(s?.ExportFormats is not null && s.ExportFormats.Count == 4 && StartText.NodeText(s.ExportFormats[0]) == "md" && StartText.NodeText(s.ExportFormats[1]) == "1" && StartText.NodeText(s.ExportFormats[2]) == "true" && StartText.NodeText(s.ExportFormats[3]) == "", "start sample export formats text");
        var m = choices?.Missing?[0];
        check(choices?.Missing is not null && choices.Missing.Count == 2 && choices.Missing[1] is null, "start missing list with null");
        check(m is not null && m.Kind == "sample" && m.Code == "NF-ST-011" && m.Message == "没有样例" && m.Fix == "用模板或空白", "start missing fields");
    }

    private static void ResultShape(Action<bool, string> check)
    {
        var view = StartViewParser.Transition(Resp(CreatedJson));
        check(view is not null, "start created parsed");
        if (view is null) return;
        check(!StartText.StrictTrue(view.Already), "start created already false");
        var st = view.State;
        check(st is not null && st.Id == "start_created01" && st.Status == "created" && st.StartKind == "sample", "start created state fields");
        check(st?.OrderId == "po_sample-longform-cost" && st.OrderPath == "orders/po_sample-longform-cost.json" && st.OrderDigest == "order-digest-0123456789", "start created order fields");
        var cb = st?.CanBuild;
        check(cb is not null && StartText.StrictTrue(cb.Evaluated) && StartText.StrictTrue(cb.Passed) && StartText.StrictTrue(cb.WitnessPresent), "start created can_build truth");
        check(cb?.Verdict == "can_build" && cb.CanBuildDigest == "can-build-digest-0123456789", "start created can_build verdict/digest");
        check(cb?.Blockers is not null && cb.Blockers.Count == 0, "start created blockers empty");
        var draft = StartViewParser.Transition(Resp(NotEvaluatedJson));
        var ds = draft?.State;
        var dcb = ds?.CanBuild;
        check(draft is not null && ds is not null && ds.StartKind == "blank" && ds.OrderId == "po_draft01", "start draft state fields");
        check(dcb is not null && !StartText.StrictTrue(dcb.Evaluated) && !StartText.StrictTrue(dcb.Passed) && !StartText.StrictTrue(dcb.WitnessPresent), "start draft can_build false");
        check(dcb?.Verdict == "not_evaluated", "start draft can_build verdict");
        check(dcb?.Blockers is not null && dcb.Blockers.Count == 3 && dcb.Blockers[2] is null, "start draft blockers list with null");
        var b = dcb?.Blockers?[0];
        check(b is not null && b.Code == "missing_plan" && b.Path == "$.build.plan" && b.Message == "缺 plan" && b.Fix == "准备 plan", "start draft blocker fields");
        check(StartText.Short(ds?.OrderDigest) == "draft-digest", "start draft order digest short text");
    }

    private static void FallbackShapes(Action<bool, string> check)
    {
        check(StartViewParser.Options(Failed()) is null, "start options failed response null");
        check(StartViewParser.Options(Resp("[]")) is null, "start options non-object result null");
        check(StartViewParser.Options(Resp("{\"options\":null}")) is null, "start options missing options null");
        check(StartViewParser.Options(Resp("{\"options\":{}}")) is null, "start options non-array null");
        check(StartViewParser.Options(Resp("{\"options\":[1]}")) is null, "start options malformed element null");
        check(StartViewParser.Options(Resp("{\"options\":[{\"form_id\":\"x\",\"template_count\":{\"a\":1}}]}")) is null, "start options malformed nested count null");
        var empty = StartViewParser.Options(Resp("{\"options\":[]}"));
        check(empty is not null && empty.Options is not null && empty.Options.Count == 0, "start options empty array parsed");
        var nullOnly = StartViewParser.Options(Resp("{\"options\":[null]}"));
        check(nullOnly?.Options is not null && nullOnly.Options.Count == 1 && nullOnly.Options[0] is null, "start options null element parsed");
        check(StartViewParser.New(Failed()) is null, "start new failed response null");
        check(StartViewParser.New(Resp("[]")) is null, "start new non-object result null");
        check(StartViewParser.New(Resp("{\"state\":null}")) is null, "start new missing state null");
        check(StartViewParser.New(Resp("{\"state\":\"oops\"}")) is null, "start new malformed state null");
        check(StartViewParser.New(Resp(CreatedJson)) is not null, "start new created state parsed");
        check(StartViewParser.Transition(Failed()) is null, "start transition failed response null");
        check(StartViewParser.Transition(Resp("[]")) is null, "start transition non-object result null");
        var noState = StartViewParser.Transition(Resp("{\"state_digest\":\"d\"}"));
        check(noState is not null && noState.State is null && noState.StateDigest == "d", "start transition missing state tolerated");
        check(StartViewParser.Transition(Resp("{\"state\":\"oops\"}")) is null, "start transition malformed state null");
        check(StartViewParser.Transition(Resp("{\"state\":{\"chosen_form\":[1]}}")) is null, "start transition malformed nested chosen_form null");
        var stringBool = StartViewParser.Transition(Resp("{\"already\":\"true\",\"state\":{\"id\":\"start_strbool\",\"can_build\":{\"passed\":\"true\",\"evaluated\":\"true\"}}}"));
        check(stringBool is not null && !StartText.StrictTrue(stringBool.Already), "start already string true stays false");
        check(stringBool?.State?.CanBuild is not null && !StartText.StrictTrue(stringBool.State.CanBuild.Passed) && !StartText.StrictTrue(stringBool.State.CanBuild.Evaluated), "start can_build string true stays false");
        var statusOnly = StartViewParser.Transition(Resp("{\"state\":{\"id\":\"start_s\",\"status\":2}}"));
        check(statusOnly is null, "start status non-string malformed null");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new StartPageViewModel();
        check(vm.Options.Count == 0 && vm.Templates.Count == 0 && vm.Samples.Count == 0 && vm.StateId == "" && vm.FormId == "" && vm.Digest == "", "start vm starts empty");
        var options = StartViewParser.Options(Resp(OptionsJson));
        if (options is not null) vm.ApplyOptions(options);
        check(vm.Options.Count == 3 && vm.Options[0].FormId == "longform" && vm.Options[1].Source?.PackId == "pack_demo", "start vm apply options filters null");
        var choose = StartViewParser.Transition(Resp(ChoicesJson));
        var st = choose is null ? null : vm.ApplyState(choose);
        check(st is not null && st.Id == "start_abc12345" && vm.StateId == "start_abc12345" && vm.Digest == "state-digest-1" && vm.FormId == "longform", "start vm apply state identity");
        if (st?.Choices is not null) vm.ApplyChoices(st.Choices);
        check(vm.Templates.Count == 1 && vm.Templates[0].Id == "tpl_longform_brief" && vm.Samples.Count == 1 && vm.Samples[0].Id == "sample_longform_cost_brief", "start vm apply choices filters null");
        var missingState = vm.ApplyState(new StartTransitionView { State = null, StateDigest = "changed" });
        check(missingState is null && vm.StateId == "start_abc12345" && vm.Digest == "state-digest-1", "start vm missing state keeps identity");
        var back = vm.ApplyState(new StartTransitionView
        {
            State = new StartStateView { Id = "start_reset01", Status = "open", ChosenForm = null, Choices = null },
            StateDigest = "state-digest-back",
        });
        check(back is not null && vm.StateId == "start_reset01" && vm.Digest == "state-digest-back" && vm.FormId == "longform", "start vm back keeps prior form id");
        vm.ApplyChoices(null);
        check(vm.Templates.Count == 0 && vm.Samples.Count == 0, "start vm choices null empties lists");
        vm.SetStateId("start_manual");
        check(vm.StateId == "start_manual", "start vm set state id");
        vm.SetStateId(null);
        check(vm.StateId == "", "start vm set state id null empty");
        var created = StartViewParser.Transition(Resp(CreatedJson));
        var createdState = created is null ? null : vm.ApplyState(created);
        check(createdState?.CanBuild is not null && StartText.StrictTrue(createdState.CanBuild.Evaluated) && vm.StateId == "start_created01" && vm.FormId == "longform", "start vm apply created state");
        vm.ApplyOptions(new StartOptionsView { Options = new List<StartFormOptionView?> { null } });
        check(vm.Options.Count == 0, "start vm direct null options empty");
    }
}
