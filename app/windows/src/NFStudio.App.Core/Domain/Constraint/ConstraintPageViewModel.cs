namespace NFStudio.App.Core.Domain.Constraint;

/// <summary>A-02：ConstraintPage 的 typed 选择状态：包列表（constraint-pack-list）与规则清单（constraint-pack-show）。
/// 只保存已解析的 typed view，页面不再持有 JSON 节点；两个列表各自替换（旧页 OnList 不清规则清单、Show 不清包列表）。</summary>
public sealed class ConstraintPageViewModel
{
    public IReadOnlyList<ConstraintPackSummaryView> Packs { get; private set; } = Array.Empty<ConstraintPackSummaryView>();
    public IReadOnlyList<ConstraintRuleView> Rules { get; private set; } = Array.Empty<ConstraintRuleView>();

    /// <summary>constraint-pack-list 成功：替换包列表；规则清单保持不变。</summary>
    public void ApplyList(ConstraintListView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        Packs = view.Packs;
    }

    /// <summary>constraint-pack-show 成功：替换规则清单（响应无 rules 数组即清空）；包列表保持不变。</summary>
    public void ApplyPack(ConstraintPackView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        Rules = view.Rules;
    }

    /// <summary>旧页 _packs[idx] 的越界保护语义：越界返回 null（旧页先判 idx &lt; _packs.Count）。</summary>
    public ConstraintPackSummaryView? PackAt(int index) =>
        index >= 0 && index < Packs.Count ? Packs[index] : null;

    /// <summary>旧页 _rules[idx] 的越界保护语义：越界返回 null（旧页先判 idx &lt; _rules.Count）。</summary>
    public ConstraintRuleView? RuleAt(int index) =>
        index >= 0 && index < Rules.Count ? Rules[index] : null;
}
