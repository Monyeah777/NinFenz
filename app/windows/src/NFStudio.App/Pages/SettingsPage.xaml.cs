using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class SettingsPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private bool _appearanceLoading;
    private ComboBox? _densityBox;
    private ComboBox? _motionBox;
    private TextBlock? _fontScaleValue;

    public SettingsPage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.SettingsTitle;
        VersionText.Text = "Version: " + BuildInfo.Display;
        _appearanceLoading = true;
        try
        {
            ThemeBox.SelectedIndex = ThemeIndex(AppSettings.Theme);
            BuildAppearanceSection();
        }
        finally
        {
            _appearanceLoading = false;
        }
        AiBaseBox.Text = _svc.AiConfig.BaseUrl;
        AiModelBox.Text = _svc.AiConfig.Model;
        AiNetworkToggle.IsOn = _svc.AiConfig.NetworkEnabled;
        AiStatus.Text = UxText.Get("UxCode_Settings_DefaultOfflineNote");
        AuditSurfaceToggle.IsOn = AppSettings.ShowAuditSurface;
        _ = RefreshCoreAsync();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => _ = RefreshCoreAsync();

    private void OnAuditSurface(object sender, RoutedEventArgs e) =>
        AppSettings.SetShowAuditSurface(AuditSurfaceToggle.IsOn);

    private void OnApplyAi(object sender, RoutedEventArgs e)
    {
        _svc.AiConfig.BaseUrl = AiBaseBox.Text.Trim();
        _svc.AiConfig.Model = AiModelBox.Text.Trim();
        _svc.AiConfig.ApiKey = AiKeyBox.Password;
        _svc.AiConfig.NetworkEnabled = AiNetworkToggle.IsOn;
        AiStatus.Text = _svc.AiConfig.IsConfigured
            ? UxText.Get("UxCode_Settings_NetworkEnabledNote")
            : UxText.Get("UxCode_Settings_NetworkDisabledNote");
    }

    private void OnOpenFolder(object sender, RoutedEventArgs e)
    {
        var dir = HomePaths.DataHome();
        Directory.CreateDirectory(dir);
        System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("explorer.exe", dir) { UseShellExecute = true });
    }

    /// <summary>UX P2-1：主题由 AppSettings 持久化；MainWindow 监听 Changed 后套用到所有窗口根元素。</summary>
    private void OnTheme(object sender, SelectionChangedEventArgs e)
    {
        if (_appearanceLoading) return;
        AppSettings.SetTheme(ThemeBox.SelectedIndex switch
        {
            1 => AppearanceOptions.ThemeLight,
            2 => AppearanceOptions.ThemeDark,
            _ => AppearanceOptions.ThemeSystem,
        });
    }

    private static int ThemeIndex(string theme) => theme switch
    {
        AppearanceOptions.ThemeLight => 1,
        AppearanceOptions.ThemeDark => 2,
        _ => 0,
    };

    /// <summary>
    /// 外观与可读性区在代码里构建：Pages 的 x:Uid（1893）与静态文本属性（1939）有硬计数门，
    /// 所以新标签走 UxText + UxCode_* resw，双语与代码引用由 test_windows_ux_i18n 校验。
    /// </summary>
    private void BuildAppearanceSection()
    {
        var section = new StackPanel { Spacing = 8, Margin = new Thickness(0, 16, 0, 0) };
        section.Children.Add(SectionHeading(UxText.Get("UxCode_Settings_AppearanceHeading")));
        section.Children.Add(HintText(UxText.Get("UxCode_Settings_AppearanceHint")));

        var densityLabel = UxText.Get("UxCode_Settings_DensityLabel");
        _densityBox = new ComboBox { Header = densityLabel };
        AutomationProperties.SetName(_densityBox, densityLabel);
        AutomationProperties.SetAutomationId(_densityBox, "AppearanceDensityBox");
        _densityBox.Items.Add(UxText.Get("UxCode_Settings_DensityComfortable"));
        _densityBox.Items.Add(UxText.Get("UxCode_Settings_DensityCompact"));
        _densityBox.SelectedIndex = AppSettings.InterfaceDensity == AppearanceOptions.DensityCompact ? 1 : 0;
        _densityBox.SelectionChanged += OnDensityChanged;
        section.Children.Add(_densityBox);
        section.Children.Add(HintText(UxText.Get("UxCode_Settings_DensityHint")));

        section.Children.Add(SectionLabel(UxText.Get("UxCode_Settings_FontScaleLabel")));
        var scaleRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        var decrease = ScaleButton("A−", UxText.Get("UxCode_Settings_FontScaleDecrease"));
        AutomationProperties.SetAutomationId(decrease, "AppearanceFontScaleDecrease");
        decrease.Click += OnFontScaleDecrease;
        scaleRow.Children.Add(decrease);
        _fontScaleValue = new TextBlock { VerticalAlignment = VerticalAlignment.Center, MinWidth = 56, TextAlignment = TextAlignment.Center };
        AutomationProperties.SetAutomationId(_fontScaleValue, "AppearanceFontScaleValue");
        scaleRow.Children.Add(_fontScaleValue);
        var increase = ScaleButton("A+", UxText.Get("UxCode_Settings_FontScaleIncrease"));
        AutomationProperties.SetAutomationId(increase, "AppearanceFontScaleIncrease");
        increase.Click += OnFontScaleIncrease;
        scaleRow.Children.Add(increase);
        section.Children.Add(scaleRow);
        section.Children.Add(HintText(UxText.Get("UxCode_Settings_FontScaleHint")));

        var motionLabel = UxText.Get("UxCode_Settings_MotionLabel");
        _motionBox = new ComboBox { Header = motionLabel };
        AutomationProperties.SetName(_motionBox, motionLabel);
        AutomationProperties.SetAutomationId(_motionBox, "AppearanceMotionBox");
        _motionBox.Items.Add(UxText.Get("UxCode_Settings_MotionSystem"));
        _motionBox.Items.Add(UxText.Get("UxCode_Settings_MotionReduce"));
        _motionBox.Items.Add(UxText.Get("UxCode_Settings_MotionFull"));
        _motionBox.SelectedIndex = AppSettings.Motion switch
        {
            AppearanceOptions.MotionReduce => 1,
            AppearanceOptions.MotionAllow => 2,
            _ => 0,
        };
        _motionBox.SelectionChanged += OnMotionChanged;
        section.Children.Add(_motionBox);
        section.Children.Add(HintText(UxText.Get("UxCode_Settings_MotionHint")));

        SettingsRoot.Children.Add(section);
        RefreshAppearanceControls();
    }

    private static TextBlock SectionHeading(string text)
    {
        var heading = new TextBlock { Text = text, FontWeight = Microsoft.UI.Text.FontWeights.Bold, Margin = new Thickness(0, 8, 0, 0) };
        AutomationProperties.SetHeadingLevel(heading, AutomationHeadingLevel.Level2);
        return heading;
    }

    private static TextBlock SectionLabel(string text) => new()
    {
        Text = text,
        FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
        Margin = new Thickness(0, 4, 0, 0),
    };

    private static TextBlock HintText(string text) => new() { Text = text, TextWrapping = TextWrapping.Wrap };

    private static Button ScaleButton(string content, string label)
    {
        var button = new Button { Content = content, MinWidth = 44 };
        AutomationProperties.SetName(button, label);
        ToolTipService.SetToolTip(button, label);
        return button;
    }

    /// <summary>每次外观偏好变化后刷新百分比读数与密度可用态（字体 ≥130% 时密度按规则回到舒适）。</summary>
    private void RefreshAppearanceControls()
    {
        if (_fontScaleValue is not null)
        {
            var text = AppSettings.FontScalePercent.ToString(CultureInfo.InvariantCulture) + "%";
            _fontScaleValue.Text = text;
            AutomationProperties.SetName(_fontScaleValue, UxText.Format("UxCode_Settings_FontScaleReadout", text));
        }
        if (_densityBox is not null)
            _densityBox.IsEnabled = AppSettings.FontScalePercent < AppearanceOptions.DenseFontScaleCutoffPercent;
    }

    private void OnDensityChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_appearanceLoading || _densityBox is null) return;
        AppSettings.SetInterfaceDensity(_densityBox.SelectedIndex == 1
            ? AppearanceOptions.DensityCompact
            : AppearanceOptions.DensityComfortable);
    }

    private void OnMotionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_appearanceLoading || _motionBox is null) return;
        AppSettings.SetMotion(_motionBox.SelectedIndex switch
        {
            1 => AppearanceOptions.MotionReduce,
            2 => AppearanceOptions.MotionAllow,
            _ => AppearanceOptions.MotionSystem,
        });
    }

    private void OnFontScaleDecrease(object sender, RoutedEventArgs e) => StepFontScale(-1);

    private void OnFontScaleIncrease(object sender, RoutedEventArgs e) => StepFontScale(1);

    private void StepFontScale(int direction)
    {
        if (_appearanceLoading) return;
        var current = AppSettings.FontScalePercent;
        var next = direction < 0 ? AppearanceOptions.PreviousFontScalePercent(current) : AppearanceOptions.NextFontScalePercent(current);
        AppSettings.SetFontScalePercent(next);
        RefreshAppearanceControls();
    }

    // SR-17/20：等待核心加载改为异步，不再在 UI 线程同步等 Ensure 的 Gate。
    private async Task RefreshCoreAsync()
    {
        if (!await _svc.EnsureAsync())
        {
            CoreText.Text = "Core: " + (_svc.Error ?? "unavailable");
            return;
        }
        var path = Environment.GetEnvironmentVariable("NF_CORE_DLL") ?? "(app dir) nf_app_core.dll";
        CoreText.Text = "Core: " + path + "\nABI: " + _svc.Workbench.Require().AbiVersion;
    }
}
