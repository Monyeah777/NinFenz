using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Domain.Ui;
namespace NFStudio.App.Pages;

// A-03：OrderDetail 控件适配层（读控件 / 套 Core surface / 建参数表单）；展示映射与面板动作在 Core OrderDetailSurfaces/OrderDetailActions。
public sealed partial class OrderDetailPage
{
    private readonly Dictionary<string, Control> _paramControls = new();
    private string _paramOrderId = "";
    private readonly LocalDrafts _paramDrafts = new();
    private IOrderDetailHost? _host;
    private IOrderDetailHost Host => _host ??= new FrameworkElementOrderHost(this, id => Frame.Navigate(typeof(ReflowPage), id));
    private OrderDetailPanelsViewModel Panels() => _panels is not null && ReferenceEquals(_panels.Orders, _svc.Orders) ? _panels : (_panels = new OrderDetailPanelsViewModel(_svc.Orders));
    private string OrderIdText => _detailVm?.OrderIdText ?? "";
    private void Bind(UiSurface surface) => UiSurfaceBinder.Apply(this, surface);
    private void ApplyDetail(OrderDetailViewModel vm) { OrderDetailActions.DetailBound(Panels(), Host, vm); BuildParamForm(); }
    private void BuildParamForm()
    {
        var form = Panels().Param.Load(OrderIdText, _path); _paramOrderId = form.OrderId;
        Bind(OrderDetailSurfaces.ParamForm(form));
        if (UiFormBinder.Rebind(ParamFormPanel, form, _paramControls, _paramDrafts, _path))
            Bind(OrderDetailSurfaces.ParamStatus(UxText.Get("UxCode_Polish_Draft")));
    }
    private void SaveParams()
    {
        if (_detailVm is null) return;
        if (!_detailVm.RequestSaveParams(_paramOrderId, UiFormBinder.Collect(_paramControls))) { Bind(OrderDetailSurfaces.ParamStatus(_detailVm.ErrorMessage)); return; }
        var saved = _detailVm.ConfirmSaveParams();
        if (saved is { Ok: true }) _paramDrafts.Accept();
        if (saved is { Ok: true } && _detailVm.State == OrderUiState.Loaded && _detailVm.View is not null) { ShowDetail(_detailVm); return; }
        Bind(OrderDetailSurfaces.ParamStatus(_detailVm.ErrorMessage));
        if (_detailVm.State == OrderUiState.Error) ShowReadFailure(PageStates.OrderDetailReadFailed(_detailVm.ErrorMessage, _detailVm.ErrorFix));
    }
}
