namespace NFStudio.App.Core.Domain.DeliveryForm;

/// <summary>A-02：DeliveryFormPage 的 typed 状态，替代旧 _forms 表单数组字段。
/// AcceptRegistry 只在 form-list 成功解析后调用（失败时保留上一份注册表，与旧页一致）；
/// FindForm 按旧顺序取首个 id 相等的对象条目。VM 不发服务调用、不碰 UI、不保留 JSON 节点类型。</summary>
public sealed class DeliveryFormPageViewModel
{
    private DeliveryFormRegistryView _registry = new();

    public IReadOnlyList<DeliveryFormEntryView> Forms => _registry.Forms;
    public int FormsCount => _registry.FormsCount;

    /// <summary>旧 RefreshList 成功分支的 _forms 赋值。</summary>
    public void AcceptRegistry(DeliveryFormRegistryView registry)
    {
        ArgumentNullException.ThrowIfNull(registry);
        _registry = registry;
    }

    /// <summary>旧 FormById：遍历 forms 对象条目，返回首个 id 相等的形态；找不到返回 null。</summary>
    public DeliveryFormEntryView? FindForm(string id)
    {
        foreach (var form in _registry.Forms)
            if (form.Id == id) return form;
        return null;
    }
}
