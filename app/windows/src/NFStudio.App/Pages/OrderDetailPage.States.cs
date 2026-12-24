using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

/// <summary>UX P0-5/P0-6：生产单详情的加载 / 错误状态、五段链 Stepper 与下一步主按钮。</summary>
public sealed partial class OrderDetailPage
{
    private void ShowLoading()
    {
        ErrorState.Hide();
        DetailContent.Visibility = Visibility.Collapsed;
        LoadingState.Show(PageStates.OrderDetailLoading());
    }

    private void ShowReadFailure(PageStateView state)
    {
        LoadingState.Hide();
        DetailContent.Visibility = Visibility.Collapsed;
        ErrorState.Show(state);
    }

    private void ShowDetail(OrderDetailViewModel vm)
    {
        LoadingState.Hide();
        ErrorState.Hide();
        DetailContent.Visibility = Visibility.Visible;
        ApplyDetail(vm);
        BindChain(vm);
        BindContinue(vm);
    }

    private void BindChain(OrderDetailViewModel vm)
    {
        OrderChain.SetSteps(vm.View is null ? Array.Empty<OrderChainStepView>() : OrderChainPresentation.Build(vm.View));
    }

    private void BindContinue(OrderDetailViewModel vm)
    {
        var visible = vm.View is not null && OrderChainPresentation.HasNextStep(vm.View);
        ContinueButton.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        if (!visible || vm.View is null) return;
        var text = OrderChainPresentation.PrimaryActionText(vm.View);
        ContinueButton.Content = text;
        AutomationProperties.SetName(ContinueButton, text);
    }

    private void OnStateAction(object? sender, EventArgs e)
    {
        if (ErrorState.State is not { Kind: PageStateKind.Error }) return;
        Load(_svc.Orders, _svc.Error);
    }

    private void ContinueChain()
    {
        if (_detailVm?.View is not { } view) return;
        var step = OrderChainPresentation.FindCurrent(view);
        if (step is null) return;
        BringStepIntoView(step.Key);
    }

    private void BringStepIntoView(string key)
    {
        FrameworkElement? target = key switch
        {
            "input" => InputsList,
            "recipe" => RecipeText,
            "run" => RunsList,
            "output" => RunsList,
            "deliver" => TargetsList,
            _ => null,
        };
        if (target is null) return;
        target.StartBringIntoView();
        if (target is Control control) control.Focus(FocusState.Programmatic);
    }
}
