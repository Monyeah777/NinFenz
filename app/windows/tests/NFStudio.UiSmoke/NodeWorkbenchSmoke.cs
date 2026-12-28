using System.Diagnostics;
using System.IO;
using System.Windows.Automation;

internal static class NodeWorkbenchSmoke
{
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    private static void TestMovement(AutomationElement card, Process app, string home)
    {
        card.SetFocus();
        Thread.Sleep(300);
        void Key(string keys)
        {
            if (GetForegroundWindow() != app.MainWindowHandle) throw new Exception("Smoke window lost foreground");
            System.Windows.Forms.SendKeys.SendWait(keys);
            Thread.Sleep(220);
        }
        var file = Path.Combine(home, "workbench-node-canvas.json");
        var at = card.Current.BoundingRectangle;
        Key("{DOWN}");
        if (File.Exists(file)) throw new Exception("Navigation wrote layout");
        card.SetFocus();
        Key("{F2}");
        Key("{RIGHT}");
        Key("{ESC}");
        if (File.Exists(file) || card.Current.BoundingRectangle.X != at.X) throw new Exception("Cancelled move leaked");
        Key("{F2}");
        Key("{RIGHT}");
        Key("{RIGHT}");
        Key("{ENTER}");
        if (!File.Exists(file)) throw new Exception("Move was not persisted");
        Console.WriteLine("PASS browse, cancel and commit");
    }

    public static int Run(ProcessStartInfo start)
    {
        var home = Path.Combine(AppContext.BaseDirectory, "nf-nodes-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Path.Combine(home, "state"));
        File.WriteAllText(Path.Combine(home, "state", "legacy-migrated.txt"), "isolated test");
        start.Environment["NFSTUDIO_HOME"] = home;
        using var app = Process.Start(start)!;
        try
        {
            if (!SpinWait.SpinUntil(() => { app.Refresh(); return app.MainWindowHandle != IntPtr.Zero; }, 20000))
                throw new Exception("No main window");
            var root = AutomationElement.FromHandle(app.MainWindowHandle);
            AutomationElement? Find(string id) => root.FindFirst(TreeScope.Descendants,
                new PropertyCondition(AutomationElement.AutomationIdProperty, id));
            AutomationElement Need(string id)
            {
                for (int i = 0; i < 20; i++)
                {
                    if (Find(id) is { } found) return found;
                    Thread.Sleep(150);
                }
                var ids = root.FindAll(TreeScope.Descendants, Condition.TrueCondition).Cast<AutomationElement>()
                    .Select(a => a.Current.AutomationId).Where(s => !string.IsNullOrEmpty(s) && !System.Text.RegularExpressions.Regex.IsMatch(s, "private.*key|token|secret|credentials|\\.env", System.Text.RegularExpressions.RegexOptions.IgnoreCase)).Take(35);
                throw new Exception("Missing " + id + " in " + string.Join(",", ids));
            }
            void Click(string id)
            {
                var target = Need(id);
                if (target.TryGetCurrentPattern(InvokePattern.Pattern, out var pattern)) ((InvokePattern)pattern).Invoke();
                else ((SelectionItemPattern)target.GetCurrentPattern(SelectionItemPattern.Pattern)).Select();
                Thread.Sleep(360);
                Console.WriteLine("Invoked " + id);
            }
            ValuePattern Value(string id) => (ValuePattern)Need(id).GetCurrentPattern(ValuePattern.Pattern);
            static void Check(bool condition, string message)
            {
                if (!condition) throw new Exception(message);
                Console.WriteLine("PASS " + message);
            }
            if (Find("ExpertWorkbenchToggle") == null && Find("NavToggleButton") != null) Click("NavToggleButton");
            if (Find("WorkbenchNav") == null) Click("ExpertWorkbenchToggle");
            Click("WorkbenchNav");
            Click("SampleButton");
            Value("BlockText").SetValue("unsaved body A");
            Click("NodeOpen");
            var cards = root.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button))
                .Cast<AutomationElement>().Select(x => x.Current.AutomationId).Where(x => x.StartsWith("AdeCanvasNode_n_blk-")).ToList();
            Check(cards.Count >= 2, "sample block cards");
            Click(cards[0]);
            if (Environment.GetEnvironmentVariable("NF_NODE_KEYS") == "1")
            {
                TestMovement(Need(cards[0]), app, home);
                Click("AdeUndoMoveButton");
                Check(!File.ReadAllText(Path.Combine(home, "workbench-node-canvas.json")).Contains(cards[0]["AdeCanvasNode_".Length..]),
                    "one undo restores automatic layout");
                Click("AdeRedoMoveButton");
                Check(File.ReadAllText(Path.Combine(home, "workbench-node-canvas.json")).Contains(cards[0]["AdeCanvasNode_".Length..]),
                    "redo restores manual position");
            }
            if (Find("NodeEdit") == null) Click("NodeShowInfo");
            Check(Value("NodePreview").Current.IsReadOnly, "read-only initial preview");
            Click("NodeEdit");
            Value("NodePreview").SetValue("isolated node draft");
            if (Environment.GetEnvironmentVariable("NF_NODE_KEYS") == "1" && GetForegroundWindow() == app.MainWindowHandle)
            {
                System.Windows.Forms.SendKeys.SendWait("^s");
                Thread.Sleep(260);
                Check(Value("NodePreview").Current.Value == "isolated node draft", "Ctrl+S keeps the node draft");
            }
            Click("AdeTaskButton");
            if (Find(cards[1]) == null) Click("NodeShowMap");
            Click(cards[1]);
            if (Find("AdeApplyButton") == null) Click("NodeShowInfo");
            Check(!Need("AdeApplyButton").Current.IsEnabled, "different target cannot apply");
            if (Find("NodeSearch") == null) Click("NodeShowList");
            Value("NodeSearch").SetValue("no-match-4732");
            Thread.Sleep(300);
            Check(Find(cards[0]) == null, "filter hides nodes");
            Click("NodeClear");
            if (Find(cards[0]) == null) Click("NodeShowMap");
            Click(cards[0]);
            if (Find("NodePreview") == null) Click("NodeShowInfo");
            Check(Value("NodePreview").Current.Value == "isolated node draft", "draft survives filtering");
            Click("NodeEndTask");
            if (Find(cards[1]) == null) Click("NodeShowMap");
            Click(cards[1]);
            if (Find("NodePreview") == null) Click("NodeShowInfo");
            var original = Value("NodePreview").Current.Value;
            Click("NodeEdit");
            Value("NodePreview").SetValue("apply to second node");
            Click("AdeTaskButton");
            Click("AdeApplyButton");
            Click("PrimaryButton");
            Check(Value("NodePreview").Current.Value == "apply to second node", "confirmed write");
            Click("AdeRollbackButton");
            Check(Value("NodePreview").Current.Value == original, "rollback restores node");
            Click("NodeReturn");
            Check(Value("BlockText").Current.Value == "unsaved body A", "body unchanged");
            if (Environment.GetEnvironmentVariable("NF_NODE_KEYS") == "1")
            {
                Need("BlockText").SetFocus();
                if (GetForegroundWindow() != app.MainWindowHandle) throw new Exception("Smoke window lost foreground");
                System.Windows.Forms.SendKeys.SendWait("^s");
                Thread.Sleep(450);
                Click("NodeOpen");
                Click(cards[0]);
                if (Find("NodePreview") == null) Click("NodeShowInfo");
                Click("NodeReload");
                Click("PrimaryButton");
                Check(Value("NodePreview").Current.Value == "unsaved body A", "Ctrl+S on body writes only its own block");
            }
            return 0;
        }
        catch (Exception error)
        {
            Console.WriteLine("FAIL " + error + " — " + home);
            return 1;
        }
        finally
        {
            if (!app.HasExited) app.CloseMainWindow();
        }
    }
}
