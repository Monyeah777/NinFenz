using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class RecipePage : Page
{
    private readonly RecipeStore _store = new();

    public RecipePage()
    {
        InitializeComponent();
        RootText.Text = _store.Root;
        var recipes = _store.List();
        foreach (var recipe in recipes) RecipeList.Items.Add(recipe.Title + " · " + recipe.Version + " · " + recipe.Id);
        StatusText.Text = recipes.Count == 0 ? "没有配方。" : recipes.Count + " 个配方";
    }
}
