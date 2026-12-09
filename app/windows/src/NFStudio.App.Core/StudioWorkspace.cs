namespace NFStudio.App.Core;

public sealed class StudioWorkspace
{
    private readonly List<StudioRoute> _tabs = new();
    private readonly Stack<StudioRoute> _back = new();
    private int _active = -1;

    public StudioWorkspace(StudioRoute? initial = null)
    {
        _tabs.Add(initial ?? StudioRoutes.Home);
        _active = 0;
    }

    public StudioRoute Current => _tabs[_active];
    public IReadOnlyList<StudioRoute> Tabs => _tabs;
    public bool CanGoBack => _back.Count > 0;

    public void Open(StudioRoute route, bool newTab = false)
    {
        _back.Push(Current);
        if (newTab || _active < 0)
        {
            _tabs.Add(route);
            _active = _tabs.Count - 1;
        }
        else
        {
            _tabs[_active] = route;
        }
    }

    public bool Back()
    {
        if (_back.Count == 0) return false;
        var previous = _back.Pop();
        var existing = _tabs.IndexOf(previous);
        if (existing >= 0)
        {
            _active = existing;
        }
        else
        {
            _tabs[_active] = previous;
        }
        return true;
    }

    public bool CloseActive()
    {
        if (_tabs.Count <= 1) return false;
        _tabs.RemoveAt(_active);
        _active = Math.Clamp(_active, 0, _tabs.Count - 1);
        _back.Clear();
        return true;
    }

    public IReadOnlyList<StudioRoute> Commands(string query)
    {
        if (string.IsNullOrWhiteSpace(query)) return StudioRoutes.All;
        return StudioRoutes.All
            .Where(r => r.Title.Contains(query, StringComparison.OrdinalIgnoreCase) ||
                        r.Id.Contains(query, StringComparison.OrdinalIgnoreCase))
            .ToList();
    }
}
