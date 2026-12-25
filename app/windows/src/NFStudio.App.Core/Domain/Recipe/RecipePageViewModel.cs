using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Recipe;

/// <summary>A-02：一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供旧 Err 文案。
/// MissingRecipe 表示“找不到目标新 recipe 快照”，此时 Response 是占位信封、页面不读取。 </summary>
public sealed class RecipeCall<T> where T : class
{
    public RecipeCall(T value, CoreResponse response)
    {
        Value = value;
        Response = response;
    }

    public T Value { get; }
    public CoreResponse Response { get; }
    public bool MissingRecipe { get; init; }
}

/// <summary>A-02：RecipePage 做法卡（V6-08）的 typed view model；原样转发 RecipeCardService 的调用。</summary>
public sealed class RecipeCardPageViewModel
{
    private readonly RecipeCardService _service;

    public RecipeCardPageViewModel(RecipeCardService service) { _service = service; }

    public RecipeCall<RecipeCardView> CardForRecipe(string recipeId)
    {
        var response = _service.CardForRecipe(recipeId);
        return new RecipeCall<RecipeCardView>(RecipeViewParser.Card(response), response);
    }

    public RecipeCall<RecipeDraftView> StartDraft(string recipeId)
    {
        var response = _service.StartDraft(recipeId);
        return new RecipeCall<RecipeDraftView>(RecipeViewParser.StartDraft(response), response);
    }
}

/// <summary>A-02：RecipePage 做法升级/迁移（V6-18）的 typed view model；
/// 原样转发 RecipeUpgradeService 的调用与参数（confirm=true / by=user 仍在 VM 内保持旧行为）。</summary>
public sealed class RecipeUpgradePageViewModel
{
    private readonly RecipeUpgradeService _service;

    public RecipeUpgradePageViewModel(RecipeUpgradeService service) { _service = service; }

    private static RecipeCall<T> Missing<T>() where T : class, new() =>
        new(new T(), new CoreResponse(false, 1, null, null)) { MissingRecipe = true };

    public RecipeCall<RecipeUpgradeListView> Upgrades(string? recipeId = null)
    {
        var response = _service.Upgrades(recipeId);
        return new RecipeCall<RecipeUpgradeListView>(RecipeViewParser.Upgrades(response), response);
    }

    public RecipeCall<RecipeDiffView> Diff(string recipeId, string fromDigest, string toDigest)
    {
        var response = _service.Diff(recipeId, fromDigest, toDigest);
        return new RecipeCall<RecipeDiffView>(RecipeViewParser.Diff(response), response);
    }

    public RecipeCall<RecipePreviewResultView> Preview(string recipeId, string toDigest, string orderId,
        string? parametersJson = null, string? planPath = null, string? inventoryPath = null, int? revision = null)
    {
        var recipe = _service.RecipeByDigest(recipeId, toDigest);
        if (recipe is null) return Missing<RecipePreviewResultView>();
        var response = _service.Preview(orderId, recipe, parametersJson, planPath, inventoryPath, revision);
        return new RecipeCall<RecipePreviewResultView>(RecipeViewParser.Preview(response), response);
    }

    public RecipeCall<RecipeApplyResultView> Apply(string recipeId, string toDigest, string orderId,
        string? expectedDigest, string? reason, string? parametersJson = null, string? planPath = null,
        string? inventoryPath = null, int? revision = null)
    {
        var recipe = _service.RecipeByDigest(recipeId, toDigest);
        if (recipe is null) return Missing<RecipeApplyResultView>();
        var response = _service.Apply(orderId, recipe, expectedDigest, true, reason, "user", parametersJson,
            planPath, inventoryPath, revision);
        return new RecipeCall<RecipeApplyResultView>(RecipeViewParser.Apply(response), response);
    }

    public RecipeCall<RecipeStayResultView> Stay(string recipeId, string toDigest, string orderId,
        string? expectedDigest, string? reason, string? parametersJson = null, string? planPath = null,
        string? inventoryPath = null, int? revision = null)
    {
        var recipe = _service.RecipeByDigest(recipeId, toDigest);
        if (recipe is null) return Missing<RecipeStayResultView>();
        var response = _service.Stay(orderId, recipe, expectedDigest, true, reason, "user", parametersJson,
            planPath, inventoryPath, revision);
        return new RecipeCall<RecipeStayResultView>(RecipeViewParser.Stay(response), response);
    }

    public RecipeCall<RecipeMigrationListView> List(string? orderId = null)
    {
        var response = _service.List(orderId);
        return new RecipeCall<RecipeMigrationListView>(RecipeViewParser.List(response), response);
    }

    public RecipeCall<RecipeVerifyView> Verify(string migrationId)
    {
        var response = _service.Verify(migrationId);
        return new RecipeCall<RecipeVerifyView>(RecipeViewParser.Verify(response), response);
    }

    public RecipeCall<RecipeRollbackPreviewResultView> RollbackPreview(string migrationId,
        string? planPath = null, string? inventoryPath = null)
    {
        var response = _service.RollbackPreview(migrationId, planPath, inventoryPath);
        return new RecipeCall<RecipeRollbackPreviewResultView>(RecipeViewParser.RollbackPreview(response), response);
    }

    public RecipeCall<RecipeRollbackResultView> Rollback(string migrationId, string? expectedDigest, string? reason,
        string? planPath = null, string? inventoryPath = null)
    {
        var response = _service.Rollback(migrationId, true, reason, "user", expectedDigest, planPath, inventoryPath);
        return new RecipeCall<RecipeRollbackResultView>(RecipeViewParser.Rollback(response), response);
    }
}
