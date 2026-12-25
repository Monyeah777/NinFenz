using System.Text.Json;
using System.Text.Json.Serialization;

namespace NFStudio.App.Core.Domain.Start;

/// <summary>A-02：StartPage 的 typed 读面（nf-start-options/1 与 nf-start-* 响应的页面所需字段）。
/// 核心响应只在 Domain/Start 解析；页面只读这些视图，不接触 JSON 节点。</summary>
public sealed class StartFormSourceView
{
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("pack_id")] public string? PackId { get; init; }
}

public sealed class StartFormOptionView
{
    [JsonPropertyName("form_id")] public string? FormId { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("version")] public string? Version { get; init; }
    [JsonPropertyName("form_digest")] public string? FormDigest { get; init; }
    [JsonPropertyName("source")] public StartFormSourceView? Source { get; init; }
    [JsonPropertyName("template_count")] public long? TemplateCount { get; init; }
    [JsonPropertyName("sample_count")] public long? SampleCount { get; init; }
}

public sealed class StartCountsView
{
    [JsonPropertyName("forms")] public long? Forms { get; init; }
    [JsonPropertyName("templates")] public long? Templates { get; init; }
    [JsonPropertyName("samples")] public long? Samples { get; init; }
}

/// <summary>start-options 结果；Options 为页面首屏的形态选项（旧页要求其为 JSON 数组）。</summary>
public sealed class StartOptionsView
{
    [JsonPropertyName("options")] public List<StartFormOptionView?>? Options { get; init; }
    [JsonPropertyName("options_digest")] public string? OptionsDigest { get; init; }
    [JsonPropertyName("registry_digest")] public string? RegistryDigest { get; init; }
    [JsonPropertyName("templates_registry_digest")] public string? TemplatesRegistryDigest { get; init; }
    [JsonPropertyName("samples_registry_digest")] public string? SamplesRegistryDigest { get; init; }
    [JsonPropertyName("counts")] public StartCountsView? Counts { get; init; }
}

/// <summary>choices.templates[]；target_formats 的元素旧页用 S() 显示（字符串原文或紧凑 JSON），故保留 JsonElement。</summary>
public sealed class StartTemplateView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("version")] public string? Version { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("template_digest")] public string? TemplateDigest { get; init; }
    [JsonPropertyName("unit_count")] public long? UnitCount { get; init; }
    [JsonPropertyName("target_formats")] public List<JsonElement?>? TargetFormats { get; init; }
}

/// <summary>choices.samples[]；export_formats 的元素同 target_formats 用 JsonElement 保留旧文本语义。</summary>
public sealed class StartSampleView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("order_id")] public string? OrderId { get; init; }
    [JsonPropertyName("sample_digest")] public string? SampleDigest { get; init; }
    [JsonPropertyName("template_id")] public string? TemplateId { get; init; }
    [JsonPropertyName("export_formats")] public List<JsonElement?>? ExportFormats { get; init; }
}

public sealed class StartMissingView
{
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
    [JsonPropertyName("fix")] public string? Fix { get; init; }
}

public sealed class StartChoicesView
{
    [JsonPropertyName("templates")] public List<StartTemplateView?>? Templates { get; init; }
    [JsonPropertyName("samples")] public List<StartSampleView?>? Samples { get; init; }
    [JsonPropertyName("missing")] public List<StartMissingView?>? Missing { get; init; }
}

public sealed class StartChosenFormView
{
    [JsonPropertyName("form_id")] public string? FormId { get; init; }
    [JsonPropertyName("version")] public string? Version { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("form_digest")] public string? FormDigest { get; init; }
}

public sealed class StartBlockerView
{
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
    [JsonPropertyName("fix")] public string? Fix { get; init; }
}

/// <summary>can_build 结论；evaluated/passed/witness_present 用 JsonElement 保留旧 B() 的严格布尔语义。</summary>
public sealed class StartCanBuildView
{
    [JsonPropertyName("evaluated")] public JsonElement? Evaluated { get; init; }
    [JsonPropertyName("passed")] public JsonElement? Passed { get; init; }
    [JsonPropertyName("verdict")] public string? Verdict { get; init; }
    [JsonPropertyName("can_build_digest")] public string? CanBuildDigest { get; init; }
    [JsonPropertyName("witness_present")] public JsonElement? WitnessPresent { get; init; }
    [JsonPropertyName("blockers")] public List<StartBlockerView?>? Blockers { get; init; }
}

public sealed class StartStateView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("status")] public string? Status { get; init; }
    [JsonPropertyName("start_kind")] public string? StartKind { get; init; }
    [JsonPropertyName("chosen_form")] public StartChosenFormView? ChosenForm { get; init; }
    [JsonPropertyName("choices")] public StartChoicesView? Choices { get; init; }
    [JsonPropertyName("order_id")] public string? OrderId { get; init; }
    [JsonPropertyName("order_path")] public string? OrderPath { get; init; }
    [JsonPropertyName("order_digest")] public string? OrderDigest { get; init; }
    [JsonPropertyName("can_build")] public StartCanBuildView? CanBuild { get; init; }
}

/// <summary>start-new/choose/back/start/show 的公共信封：state + state_digest + already（choose 才有 already）。</summary>
public sealed class StartTransitionView
{
    [JsonPropertyName("state")] public StartStateView? State { get; init; }
    [JsonPropertyName("state_digest")] public string? StateDigest { get; init; }
    [JsonPropertyName("already")] public JsonElement? Already { get; init; }
}
