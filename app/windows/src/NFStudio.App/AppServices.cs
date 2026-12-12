using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App;

public static class AppServices
{
    public static ProductionWorkbench? Workbench { get; private set; }
    public static ProductionService? Production { get; private set; }
    public static ProjectEditor? ProjectEditor { get; private set; }
    public static PackInstaller? PackInstaller { get; private set; }
    public static IadeReceiptService? Iade { get; private set; }
    public static IadeWorkspaceService? IadeWorkspace { get; private set; }
    public static CcosService? Ccos { get; private set; }
    public static AgentService? Agent { get; private set; }
    public static IncrementalService? Incremental { get; private set; }
    public static MigrationService? Migration { get; private set; }
    public static DeliveryService? Delivery { get; private set; }
    public static ProjectValidator? Validator { get; private set; }
    public static AiProviderConfig AiConfig { get; } = new();
    public static string? Error { get; private set; }

    public static bool Ensure()
    {
        if (Workbench is not null) return true;
        var path = Environment.GetEnvironmentVariable("NF_CORE_DLL")
            ?? Path.Combine(AppContext.BaseDirectory, "nf_app_core.dll");
        if (!File.Exists(path))
        {
            Error = "找不到 nf_app_core.dll；设置 NF_CORE_DLL 或放到程序目录。";
            return false;
        }
        try
        {
            var client = CoreClient.CoreClient.Load(path);
            Production = new ProductionService(client);
            Workbench = new ProductionWorkbench(Production);
            ProjectEditor = new ProjectEditor(client);
            PackInstaller = new PackInstaller(client);
            var home = HomePaths.DataHome();
            Iade = new IadeReceiptService(home);
            IadeWorkspace = new IadeWorkspaceService(client, home);
            Ccos = new CcosService(client);
            Agent = new AgentService(client);
            Incremental = new IncrementalService(client);
            Migration = new MigrationService(client);
            Delivery = new DeliveryService(new ProductionService(client));
            Validator = new ProjectValidator(client);
            Error = null;
            return true;
        }
        catch (Exception ex)
        {
            Error = "加载核心失败：" + ex.Message;
            return false;
        }
    }
}
