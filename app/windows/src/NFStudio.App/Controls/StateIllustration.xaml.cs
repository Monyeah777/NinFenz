using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Controls;

/// <summary>UX P2-3：空态轻量矢量插画（纯装饰 Viewbox，颜色全部取 ThemeResource，随浅/深主题切换）。</summary>
public sealed partial class StateIllustration : UserControl
{
    public StateIllustration()
    {
        InitializeComponent();
    }

    /// <summary>当前展示的插画键；None 表示已隐藏。</summary>
    public StateIllustrationKind Kind { get; private set; } = StateIllustrationKind.None;

    /// <summary>按空态插画键切换场景；未知键/None 只隐藏，不回退到其它场景。</summary>
    public void Show(StateIllustrationKind kind)
    {
        Kind = kind;
        var empty = kind == StateIllustrationKind.Empty;
        var library = kind == StateIllustrationKind.EmptyLibrary;
        var search = kind == StateIllustrationKind.EmptySearch;
        var noHits = kind == StateIllustrationKind.EmptySearchNoHits;
        EmptyScene.Visibility = Visible(empty);
        EmptyLibraryScene.Visibility = Visible(library);
        EmptySearchScene.Visibility = Visible(search);
        EmptySearchNoHitsScene.Visibility = Visible(noHits);
        Visibility = empty || library || search || noHits ? Visibility.Visible : Visibility.Collapsed;
    }

    public void Hide()
    {
        Kind = StateIllustrationKind.None;
        Visibility = Visibility.Collapsed;
    }

    private static Visibility Visible(bool on) => on ? Visibility.Visible : Visibility.Collapsed;
}
