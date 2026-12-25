using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.DomainPackWizard;

/// <summary>A-02：DomainPackWizardPage 读/展示路径的 typed view。展示字段保留旧 PageUi.S 的字符串形态
/// （数组/对象为紧凑 JSON 文本）；可空对象承载旧 as JsonObject 的“有/无”分支；列表只收 JSON object 元素。</summary>
public sealed record DomainPackTemplateRefView(string Id, string Version, string Digest);

/// <summary>basis：Template 可为 null；CopiedFromText 是旧 S(basis.copied_from) 的原文（object 紧凑 JSON），
/// 页面沿用“长度 > 2 否则显示 null”；CopiedFromTreeDigest 只在 copied_from 是 object 时读取其 tree_digest。</summary>
public sealed record DomainPackBasisView(DomainPackTemplateRefView? Template, string CopiedFromText,
    string CopiedFromTreeDigest);

public sealed record DomainPackAllocationView(string PackId, string Category, string ModuleIds,
    string PipelineIds, string AssetKeys, string SampleIds);

public sealed record DomainPackDerivedFromView(string ParamsDigest);

public sealed record DomainPackParamsView(string Domain, string Category, string PackId, string Title,
    string ModulePrefix, string Version, string License, string Language, string Description);

public sealed record DomainPackCheckItemView(string Name, bool Ok);

public sealed record DomainPackIssueView(string Code, string Source, string Path, string Message, string Fix);

/// <summary>validation：Ok 是旧 Truth(validation.ok)；IssuesCount 是 issues 数组原始长度（含非 object 元素），
/// Issues 只列 object 元素。</summary>
public sealed record DomainPackValidationView(bool Ok, string ValidatedDigest, int IssuesCount,
    IReadOnlyList<DomainPackCheckItemView> Checks, IReadOnlyList<DomainPackIssueView> Issues);

public sealed record DomainPackFileView(string Kind, string Path, string Digest, string Content);

public sealed record DomainPackInstallView(string Status, string Path, string InstalledAt,
    string TreeDigest, string LocalRepo);

public sealed record DomainPackDraftView(string Id, string State, string DraftDigest,
    DomainPackParamsView? Params, DomainPackBasisView? Basis, DomainPackAllocationView? Allocation,
    DomainPackDerivedFromView? DerivedFrom, DomainPackValidationView? Validation,
    DomainPackInstallView? Install, IReadOnlyList<DomainPackFileView> Files);

public sealed record DomainPackDraftRowView(string Id, string State, string PackId,
    string DraftDigest, string Installed);

public sealed record DomainPackListView(IReadOnlyList<DomainPackDraftRowView> Drafts);

public sealed record DomainPackConflictView(string Namespace, string Value, string Owner, string Fix);

public sealed record DomainPackSuggestionsView(string PipelineIds, string PackIds, string Categories);

public sealed record DomainPackCheckView(bool Ok, DomainPackAllocationView? Allocation,
    DomainPackSuggestionsView? Suggestions, string Message, string Fix,
    IReadOnlyList<DomainPackConflictView> Conflicts);

public sealed record DomainPackTemplateView(string Id, string Version, string Digest, string Renderer,
    string Placeholders, int FilesCount);

public sealed record DomainPackRepoView(string Path, string Packs, string WorkbenchHint);
