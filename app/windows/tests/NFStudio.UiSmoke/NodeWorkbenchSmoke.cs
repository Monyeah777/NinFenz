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

    public static int RunWorkflows(ProcessStartInfo start)
    {
        var failures = new List<string>();
        foreach (var scenario in new[] { "review", "resume", "queue", "dense", "single" })
        {
            Console.WriteLine("WORKFLOW " + scenario);
            var code = Run(start, scenario);
            var crash = File.Exists(Path.Combine(start.Environment["NFSTUDIO_HOME"]!, "workbench-crash.log"));
            if (crash) Console.WriteLine("FAIL background UI exception in " + scenario);
            if (code != 0 || crash) failures.Add(scenario);
        }
        Console.WriteLine(failures.Count == 0 ? "PASS all four node workflows" : "FAILED " + string.Join(", ", failures));
        return failures.Count == 0 ? 0 : 1;
    }

    public static int Run(ProcessStartInfo start, string? scenario = null)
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
            AutomationElement DialogAction(string id)
            {
                var primary = new PropertyCondition(AutomationElement.AutomationIdProperty, "PrimaryButton");
                var process = new PropertyCondition(AutomationElement.ProcessIdProperty, app.Id);
                var windows = new List<AutomationElement> { root };
                for (var attempt = 0; attempt < 12; attempt++)
                {
                    if (attempt == 2)
                    {
                        foreach (AutomationElement window in AutomationElement.RootElement.FindAll(TreeScope.Children, process))
                            if (window.Current.NativeWindowHandle != root.Current.NativeWindowHandle) windows.Add(window);
                    }
                    foreach (var window in windows)
                    {
                        var yes = window.FindFirst(TreeScope.Descendants, primary);
                        if (yes == null || !yes.Current.IsEnabled) continue;
                        if (id == "PrimaryButton") return yes;
                        var parent = TreeWalker.ControlViewWalker.GetParent(yes);
                        var close = parent?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, "CloseButton"));
                        if (close != null) return close;
                    }
                    Thread.Sleep(200);
                }
                foreach (var window in windows)
                {
                    var buttons = window.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button))
                        .Cast<AutomationElement>().Select(b => b.Current.AutomationId).TakeLast(12);
                    Console.WriteLine("Dialog diagnostics " + window.Current.ClassName + " " + string.Join(" | ", buttons));
                }
                throw new Exception("No dialog action " + id + " · " + Find("AdeStatus")?.Current.Name);
            }
            void Click(string id)
            {
                var target = id is "PrimaryButton" or "CloseButton" ? DialogAction(id) : Need(id);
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
            if (scenario == "review")
            {
                Click("MergeNav");
                var a = Path.Combine(home, "left.md");
                var b = Path.Combine(home, "right.md");
                var output = Path.Combine(home, "combined.md");
                File.WriteAllText(a, "one\nleft");
                File.WriteAllText(b, "one\nright");
                Value("LeftBox").SetValue(a);
                Value("RightBox").SetValue(b);
                Value("OutBox").SetValue(a);
                Click("PreviewMerge");
                Check(Find("WriteResult") == null && File.ReadAllText(a) == "one\nleft", "source collision blocked");
                Value("OutBox").SetValue(output);
                Click("PreviewMerge");
                Check(Value("MergePreview").Current.Value.Contains("<<<<<<<") && !File.Exists(output), "preview is read-only");
                Click("ReviewLink");
                Value("ReviewQuery").SetValue("right");
                Thread.Sleep(250);
                Check(Value("ReviewContext").Current.Value.Contains("right"), "inspect matching lines");
                Click("ReviewPin");
                Click("ReviewClose");
                File.AppendAllText(b, "\nnew");
                Click("WriteResult");
                Check(!File.Exists(output), "file changed since preview");
                Click("PreviewMerge");
                Click("ReviewLink");
                Check(!Value("ReviewBaseline").Current.Value.Contains("new"), "snapshot survives refresh");
                Click("ReviewClose");
                Click("WriteResult");
                Check(File.ReadAllText(output).Contains("new"), "explicit save of updated merge");
                if (Find("ExpertWorkbenchToggle") == null) Click("NavToggleButton");
                Click("ExpertWorkbenchToggle");
                Click("PortableNav");
                var toggle = (TogglePattern)Need("OverwriteBox").GetCurrentPattern(TogglePattern.Pattern);
                if (toggle.Current.ToggleState == ToggleState.Off) toggle.Toggle();
                Thread.Sleep(180);
                Check(toggle.Current.ToggleState == ToggleState.On, "overwrite initially armed");
                Value("ZipBox").SetValue(Path.Combine(home, "other.zip"));
                Thread.Sleep(200);
                Check(toggle.Current.ToggleState == ToggleState.Off, "new target drops prior confirmation");
                return 0;
            }
            Click("WorkbenchNav");
            var dense = scenario == null ? Environment.GetEnvironmentVariable("NF_NODE_DENSE") == "1" : scenario == "dense";
            var resume = scenario == null ? Environment.GetEnvironmentVariable("NF_NODE_RESUME") == "1" : scenario is "resume" or "dense";
            var keys = scenario == null && Environment.GetEnvironmentVariable("NF_NODE_KEYS") == "1";
            TextPattern TextBox(string id) => (TextPattern)Need(id).GetCurrentPattern(TextPattern.Pattern);
            string Selection(string id) => TextBox(id).GetSelection().FirstOrDefault()?.GetText(-1) ?? "";
            void Highlight(string id, string part)
            {
                var range = TextBox(id).DocumentRange.FindText(part, false, false);
                if (range == null) throw new Exception("Cannot find sample text in " + id);
                range.Select();
                Thread.Sleep(180);
                Check(Selection(id) == part, "selected text in " + id);
            }
            Click(dense ? "PagingSampleButton" : "SampleButton");
            Value("BlockText").SetValue("unsaved body A");
            if (resume && !dense) Highlight("BlockText", "body");
            Click("NodeOpen");
            var cards = root.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button))
                .Cast<AutomationElement>().Select(x => x.Current.AutomationId).Where(x => x.StartsWith("AdeCanvasNode_n_blk-")).ToList();
            Check(cards.Count >= 2, "sample block cards");
            if (dense)
            {
                Check(cards.Count >= 60, "paging fixture loaded");
                var targetIndex = cards.FindIndex(id => Need(id).Current.Name.Contains("NEEDLE paragraph 4:"));
                Check(targetIndex > 0 && targetIndex + 1 < cards.Count, "fourth paragraph present");
                var target = cards[targetIndex];
                var next = cards[targetIndex + 1];
                Click(target);
                var y = Need(target).Current.BoundingRectangle.Top;
                Check(Need(cards[targetIndex - 1]).Current.Name.Contains("NEEDLE paragraph 3:") &&
                    Need(next).Current.Name.Contains("NEEDLE paragraph 5:") &&
                    Need(cards[targetIndex - 1]).Current.BoundingRectangle.Top < y &&
                    y < Need(next).Current.BoundingRectangle.Top, "adjacent source blocks ordered");
                if (Find("NodePreview") == null) Click("NodeShowInfo");
                var before = Value("NodePreview").Current.Value;
                RangeValuePattern Slider(string id) => (RangeValuePattern)Need(id).GetCurrentPattern(RangeValuePattern.Pattern);
                var overview = Slider("NodeOverviewNav");
                overview.SetValue(130);
                Thread.Sleep(400);
                Check(Math.Abs(overview.Current.Value - 130) <= 5, "overview moves viewport");
                var scale = Slider("NodeScale");
                scale.SetValue(120);
                Thread.Sleep(400);
                Check(Math.Abs(overview.Current.Value - 130) <= 20, "zoom preserves reading position");
                Click("NodeLocate");
                Check(overview.Current.Value > 700, "locate returns to selected card");
                var offset = overview.Current.Value;
                Click("NodeFocus");
                Check(Find(next) == null && Find(target) != null, "one-hop focus excludes unrelated siblings");
                Click("NodeFocus");
                Check(Find(next) != null && Value("NodePreview").Current.Value == before, "restored selection with original graph");
                var restoredScale = Slider("NodeScale").Current.Value;
                var restoredOffset = Slider("NodeOverviewNav").Current.Value;
                Console.WriteLine($"Focus return · {restoredScale}% · overview {offset} → {restoredOffset}");
                var restored = Math.Abs(restoredScale - 120) < 1 && Math.Abs(restoredOffset - offset) <= 5;
                AutomationElement[] Links() => root.FindAll(TreeScope.Descendants,
                    new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button))
                    .Cast<AutomationElement>().Where(x => x.Current.AutomationId.StartsWith("AdeLink_")).ToArray();
                Click(Links().First().Current.AutomationId);
                Check(Links().Length == 12, "large relationship list starts with twelve items");
                Click("NodeMore");
                Check(Links().Length == 24, "more relationships loaded on demand");
                Value("NodeLinkSearch").SetValue("NEEDLE paragraph 48:");
                Thread.Sleep(400);
                var matches = Links();
                Check(matches.Length == 1 && matches[0].Current.Name.Contains("NEEDLE paragraph 48:"), "search covers off-page relationships");
                if (resume)
                {
                    Click(matches[0].Current.AutomationId);
                    Click("NodeLinkBack");
                    Check(Value("NodeLinkSearch").Current.Value == "NEEDLE paragraph 48:" && Links().Length == 1,
                        "back restores the relationship query and result");
                    Value("NodeLinkSearch").SetValue("");
                    Thread.Sleep(350);
                    Click("NodeMore");
                    Click(Links()[18].Current.AutomationId);
                    Click("NodeLinkBack");
                    Check(Links().Length == 24, "back preserves expanded relationships");
                }
                Click("NodeLinkBack");
                Check(Value("NodePreview").Current.Value == before, "return from relationship keeps current block");
                if (Find("NodeSearch") == null) Click("NodeShowList");
                var search = Value("NodeSearch");
                search.SetValue("NEEDLE");
                search.SetValue("no-match-4732");
                Thread.Sleep(500);
                Check(Find(target) == null, "latest search wins");
                if (resume)
                {
                    Click("NodeLocate");
                    Check(Find(target) != null && Value("NodePreview").Current.Value == before, "reveal hidden selection without choosing a substitute");
                    Click("NodeLinkBack");
                    Check(Value("NodeSearch").Current.Value == "no-match-4732" && Find(target) == null, "back restores search and original pane");
                }
                Click("NodeClear");
                if (Find("NodePreview") == null) Click("NodeShowInfo");
                Check(Value("NodePreview").Current.Value == before, "filter restore keeps stable selection");
                Click("NodeReturn");
                Check(Value("BlockText").Current.Value == "unsaved body A", "dense browsing preserves editor");
                Check(restored, "focus restores zoom and viewport");
                return 0;
            }
            Click(cards[0]);
            if (resume)
            {
                if (Find("NodePreview") == null) Click("NodeShowInfo");
                Click("NodeEdit");
                Value("NodePreview").SetValue("retain this phrase here");
                Highlight("NodePreview", "this phrase");
                Click(cards[1]);
                Click(cards[0]);
                var keptRange = Selection("NodePreview") == "this phrase";
                Console.WriteLine($"Node selection survived = {keptRange}");
                Click("NodeEdit");
                Check(Value("NodePreview").Current.IsReadOnly, "explicit read mode");
                if (Find("NodeSearch") == null) Click("NodeShowList");
                Value("NodeSearch").SetValue("no-match-498");
                Thread.Sleep(300);
                Click("NodeClear");
                if (Find("NodePreview") == null) Click("NodeShowInfo");
                var keptMode = Value("NodePreview").Current.IsReadOnly;
                Console.WriteLine($"Read mode survived = {keptMode}");
                Click(cards[1]);
                var originalSecond = Value("NodePreview").Current.Value;
                Click("NodeDraftJump");
                Check(Value("NodePreview").Current.IsReadOnly && Selection("NodePreview") == "this phrase",
                    "jump to other draft preserves read mode and selection");
                Click("NodeLinkBack");
                Check(Value("NodePreview").Current.Value == originalSecond, "back from draft returns to the previous target");
                Click("NodeEdit");
                Value("NodePreview").SetValue("edited second node");
                Highlight("NodePreview", "second");
                Click("NodeReload");
                Click("PrimaryButton");
                Check(Value("NodePreview").Current.Value == originalSecond, "reload shows the saved source");
                Click("NodeUndoReload");
                Check(Value("NodePreview").Current.Value == "edited second node" && Selection("NodePreview") == "second",
                    "recover discarded text and selection without writing");
                Click("AdeApplyButton");
                Click("CloseButton");
                Check(Find("NodeEndTask") == null && Value("NodePreview").Current.Value == "edited second node",
                    "cancelled one-off review creates no task and keeps the draft");
                Click("AdeApplyButton");
                Click("PrimaryButton");
                Check(Value("NodePreview").Current.Value == "edited second node" && Value("NodePreview").Current.IsReadOnly,
                    "one-off review applied and returned to read mode");
                Click("AdeRollbackButton");
                Check(Value("NodePreview").Current.Value == originalSecond, "one-off change is reversible");
                Click("NodeReturn");
                Check(Value("BlockText").Current.Value == "unsaved body A", "preserved body after node write");
                var keptBody = Selection("BlockText") == "body";
                Console.WriteLine($"Body selection survived = {keptBody}");
                Check(keptRange && keptMode && keptBody, "preserve edit context through navigation, filter and apply");
                return 0;
            }
            if (keys)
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
            if (keys && GetForegroundWindow() == app.MainWindowHandle)
            {
                System.Windows.Forms.SendKeys.SendWait("^s");
                Thread.Sleep(260);
                Check(Value("NodePreview").Current.Value == "isolated node draft", "Ctrl+S keeps the node draft");
            }
            Click("AdeTaskButton");
            var queueTest = scenario == null ? Environment.GetEnvironmentVariable("NF_NODE_QUEUE") == "1" : scenario == "queue";
            if (queueTest)
            {
                var busyBlocked = !Need("AdeApplyButton").Current.IsEnabled;
                Console.WriteLine($"Unsaved body blocks review = {busyBlocked}");
                Click(cards[1]);
                Click("NodeGoTarget");
                Check(Value("NodePreview").Current.Value == "isolated node draft", "task target returns to correct draft");
                Click("NodeEndTask");
                Click(cards[1]);
                var before = Value("NodePreview").Current.Value;
                Click("NodeEdit");
                Value("NodePreview").SetValue("queued version one");
                Click("AdeTaskButton");
                Click("AdeAddStepButton");
                Value("NodePreview").SetValue("newer version two");
                Thread.Sleep(400);
                var staleBlocked = !Need("AdeApplyButton").Current.IsEnabled;
                Console.WriteLine($"Stale step blocks review = {staleBlocked}");
                Check(busyBlocked && staleBlocked, "known conflicts stop before review");
                Click("AdeAddStepButton");
                Check(Need("AdeApplyButton").Current.IsEnabled, "refreshed step can be reviewed");
                Click("NodeRemoveStep");
                Check(!Need("AdeApplyButton").Current.IsEnabled, "empty queue never falls back to implicit write");
                Check(Value("NodePreview").Current.Value == "newer version two", "removing a step keeps the draft");
                Click("AdeAddStepButton");
                Click(cards[2]);
                Click("NodeEdit");
                Value("NodePreview").SetValue("third excluded");
                Click("AdeAddStepButton");
                Click("NodeRemoveStep");
                Click("AdeApplyButton");
                Click("PrimaryButton");
                Click(cards[1]);
                Check(Value("NodePreview").Current.Value == "newer version two", "review writes refreshed version");
                Click(cards[2]);
                Check(Value("NodePreview").Current.Value == "third excluded", "excluded draft survives another write");
                Click("AdeTaskButton");
                var canResume = Need("AdeApplyButton").Current.IsEnabled;
                Console.WriteLine($"Can continue excluded draft = {canResume}");
                Click("NodeEndTask");
                Click("AdeRollbackButton");
                Click("CloseButton");
                Click(cards[1]);
                Check(Value("NodePreview").Current.Value == "newer version two", "cancelling cross-target rollback leaves content intact");
                Click("AdeRollbackButton");
                Check(Value("NodePreview").Current.Value == before, "rollback restores only applied block");
                Click("NodeReturn");
                Check(Value("BlockText").Current.Value == "unsaved body A", "editing another node preserves unsaved body");
                Check(canResume, "unrelated write does not strand a pending draft");
                Click("BodySaveBlock");
                Click("NodeOpen");
                Click(cards[0]);
                Check(Value("NodePreview").Current.Value == "isolated node draft", "same-block conflict preserves draft");
                Click("AdeTaskButton");
                Check(!Need("AdeApplyButton").Current.IsEnabled, "changed source cannot be silently replaced");
                Click("NodeChanges");
                Check(Need("AdeDiffText").Current.Name.Contains("unsaved body A"), "comparison includes latest saved source");
                return 0;
            }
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
            if (keys)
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
