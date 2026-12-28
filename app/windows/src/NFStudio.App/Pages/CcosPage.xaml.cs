using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class CcosPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public CcosPage()
    {
        InitializeComponent();
    }

    private async void OnImport(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var result = await picker.PickSingleFileAsync();
            if (result is null) return;
            var taskPath = Path.Combine(Path.GetDirectoryName(result.Path).Require(), "..", "tasks", TaskBox.Text.Trim() + ".json");
            _taskPath = Path.GetFullPath(taskPath);
            _resultPath = result.Path;
            var response = _svc.Ccos.Require().ImportResult(taskPath, result.Path);
            StatusText.Text = response.Ok ? UxText.Get("UxCode_Ccos_ImportValidated") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnImport"); }
    }

    private string _taskPath = "";
    private string _resultPath = "";

    private void OnApprove(object sender, RoutedEventArgs e) => Review(true);
    private void OnReject(object sender, RoutedEventArgs e) => Review(false);

    private void Review(bool approve)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        if (_taskPath.Length == 0 || _resultPath.Length == 0) { StatusText.Text = UxText.Get("UxCode_Ccos_ImportFirst"); return; }
        var response = _svc.Ccos.Require().ReviewResult(_taskPath, _resultPath, approve, ReviewerBox.Text.Trim(), NoteBox.Text.Trim());
        StatusText.Text = response.Ok ? (approve ? UxText.Get("UxCode_Ccos_ReviewApproved") : UxText.Get("UxCode_Ccos_ReviewRejected")) : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        if (!int.TryParse(BudgetBox.Text.Trim(), out var seconds) || seconds <= 0) { StatusText.Text = UxText.Get("UxCode_Ccos_InvalidMaxSeconds"); return; }
        var response = _svc.Ccos.Require().BuildTask(ProjectBox.Text.Trim(), TaskBox.Text.Trim(), CreatedBox.Text.Trim(), seconds);
        StatusText.Text = response.Ok ? UxText.Get("UxCode_Ccos_TaskBuilt") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
        if (response.Ok) _taskPath = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(ProjectBox.Text.Trim())).Require(), "ccos", "tasks", TaskBox.Text.Trim() + ".json");
    }
}
