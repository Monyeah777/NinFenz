using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Core.Tests;

/// <summary>UX P2-3：空态轻量插画键（纯展示枚举）与 PageStates 映射；不触碰既有 CTA/文字契约。</summary>
internal static class UxIllustrationTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            Keys(check);
        }
        catch (Exception ex)
        {
            check(false, "UxIllustrationTests crashed: " + ex.Message);
        }
    }

    private static void Keys(Action<bool, string> check)
    {
        var generic = PageStates.Empty("h", "m", "a");
        check(generic.Kind == PageStateKind.Empty && generic.Illustration == StateIllustrationKind.Empty, "p2-3: empty defaults to generic art");
        check(generic.HasAction && generic.ActionLabel == "a", "p2-3: empty keeps its CTA");
        var library = PageStates.LibraryEmpty();
        check(library.Illustration == StateIllustrationKind.EmptyLibrary && library.HasAction && library.ActionLabel == "去导入资料", "p2-3: library art keeps CTA");
        var initial = PageStates.SearchInitial();
        check(initial.Illustration == StateIllustrationKind.EmptySearch && initial.HasAction, "p2-3: search initial art keeps CTA");
        var noHits = PageStates.SearchNoHits();
        check(noHits.Illustration == StateIllustrationKind.EmptySearchNoHits && noHits.HasAction, "p2-3: search no-hit art keeps CTA");
        check(initial.Illustration != noHits.Illustration, "p2-3: initial and no-hit search use distinct art");
        check(PageStates.OrderDetailLoading().Illustration == StateIllustrationKind.None, "p2-3: loading takes no empty illustration");
        check(PageStates.ProjectUnreadable().Illustration == StateIllustrationKind.None, "p2-3: error takes no empty illustration");
        var overridden = generic with { Illustration = StateIllustrationKind.EmptyLibrary };
        check(overridden.Illustration == StateIllustrationKind.EmptyLibrary && overridden.Headline == generic.Headline, "p2-3: art key is decoration only");
        check(Enum.GetNames<StateIllustrationKind>().Distinct().Count() == Enum.GetNames<StateIllustrationKind>().Length, "p2-3: illustration keys unique");
    }
}