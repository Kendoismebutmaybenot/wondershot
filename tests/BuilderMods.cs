// Compiled only in the disposable WPF test project by builder_mods.py.
using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace WondershotBuilder;

public partial class MainWindow
{
    static readonly string? Shots = Environment.GetEnvironmentVariable("BUILDER_MODS_SHOTS");

    static string FocusName() => Keyboard.FocusedElement is FrameworkElement { Tag: string tag } ? tag : Keyboard.FocusedElement?.ToString() ?? "nothing";

    void Expect(bool condition, string label)
    {
        if (!condition) throw new Exception($"{label} (view {view}, focus {FocusName()})");
    }

    async Task Until(Func<bool> done, string label)
    {
        var clock = Stopwatch.StartNew();
        while (!done())
        {
            if (clock.ElapsedMilliseconds > 8000) Expect(false, "timed out: " + label);
            await Task.Delay(30);
        }
        await Task.Delay(60);
    }

    async Task Focused(string tag) => await Until(() => FocusName() == tag, "focus on " + tag);

    async Task Press(params PadKey[] keys)
    {
        foreach (var key in keys)
        {
            Navigate(key);
            await Task.Delay(40);
        }
    }

    Control? Tagged(string tag) => Descendants<Control>(ModsView).FirstOrDefault(c => c.Tag as string == tag && c.IsVisible);

    /// Move the focus to a control with the d-pad alone, the shortest way there is
    async Task Reach(string tag)
    {
        // (a list reloading behind the page replaces its controls: look again once it has settled)
        for (var tries = 0; !await TryReach(tag); tries++)
        {
            Expect(tries < 5, "not reachable by d-pad: " + tag);
            await Task.Delay(400);
        }
    }

    async Task<bool> TryReach(string tag)
    {
        await Until(() => Tagged(tag) != null, tag + " shown");
        var target = Tagged(tag)!;
        var from = Keyboard.FocusedElement;
        var seen = new HashSet<IInputElement> { from };
        var open = new Queue<(IInputElement At, List<PadKey> Path)>();
        open.Enqueue((from, []));
        while (open.Count > 0)
        {
            var (at, path) = open.Dequeue();
            if (at == target)
            {
                Keyboard.Focus(from);
                await Press([.. path]);
                return Keyboard.FocusedElement == target;
            }
            foreach (var key in new[] { PadKey.Down, PadKey.Right, PadKey.Up, PadKey.Left })
            {
                Keyboard.Focus(at);
                MovePadFocus(this, at, key);
                var next = Keyboard.FocusedElement;
                if (seen.Add(next)) open.Enqueue((next, [.. path, key]));
            }
        }
        return false;
    }

    async Task Activate(string tag)
    {
        await Reach(tag);
        await Press(PadKey.Confirm);
    }

    static void Save(Window window, string name, double scale)
    {
        if (Shots == null) return;
        window.UpdateLayout();
        var root = (FrameworkElement)VisualTreeHelper.GetChild(window, 0);
        var bitmap = new RenderTargetBitmap((int)Math.Ceiling(root.ActualWidth * scale), (int)Math.Ceiling(root.ActualHeight * scale), 96 * scale, 96 * scale, PixelFormats.Pbgra32);
        bitmap.Render(root);
        var png = new PngBitmapEncoder();
        png.Frames.Add(BitmapFrame.Create(bitmap));
        using var file = File.Create(Path.Combine(Shots, name + ".png"));
        png.Save(file);
    }

    async Task Shot(string name)
    {
        if (Shots == null) return;
        foreach (var (suffix, width, height, scale) in new[] { ("1440x900", 1440.0, 900.0, 1.0), ("1280x720", 1280, 720, 1), ("640x480", 640, 480, 1), ("150pct", 960, 600, 1.5) })
        {
            Width = width;
            Height = height;
            await Task.Delay(350);
            Motion.ShowCues(true);
            Controller.ShowPrompts(PadPrompts, false, false, false, view == "mods" && ModsView.TabsShown);
            await Task.Delay(120);
            Save(this, $"{name}-{suffix}", scale);
        }
        Width = 1440;
        Height = 900;
        await Task.Delay(250);
    }

    /// Runs keys inside a dialog, which blocks the press that opens it
    void InDialog<T>(Func<T, Task> inside) where T : Window =>
        _ = Dispatcher.BeginInvoke(async () =>
        {
            try
            {
                await Until(() => Application.Current.Windows.OfType<T>().Any(w => w.IsActive && w != (Window)this), typeof(T).Name);
                await inside(Application.Current.Windows.OfType<T>().First(w => w.IsActive && w != (Window)this));
            }
            catch (Exception ex) { File.WriteAllText("failed.txt", ex.ToString()); Application.Current.Shutdown(); }
        });

    async Task Home()
    {
        for (var i = 0; view != "home" && i < 6; i++) await Press(PadKey.Back);
        Expect(view == "home", "back home");
    }

    async Task BackToList()
    {
        await Press(PadKey.Back);
        await Until(() => Tagged("card:1") != null, "list again");
    }

    async Task OpenMod(int id)
    {
        await Activate("card:" + id);
        await Focused("install");
    }

    async void ExerciseMods()
    {
        var log = new List<string>();
        // (a step that waits on a dialog nobody closes must still say where it stopped)
        var watchdog = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(180) };
        watchdog.Tick += (_, _) =>
        {
            File.WriteAllText("failed.txt", string.Join("\n", log) + $"\nstuck on {view}, focus {FocusName()}, windows {string.Join(",", Application.Current.Windows.OfType<Window>().Select(w => w.Title))}");
            Environment.Exit(1);
        };
        watchdog.Start();
        try
        {
            Left = -10000;
            Activate();
            await Task.Delay(500);
            Expect(DockMods.Focus(), "Mods button");
            await Shot("home");
            Activate();
            Expect(DockMods.Focus(), "Mods button again");
            await Press(PadKey.Confirm);
            Expect(view == "mods", "Mods opens");
            await Focused("tab:find");
            await Until(() => Tagged("card:1") != null && Tagged("cat:1") != null, "cards and categories");
            await Task.Delay(1200);
            await Shot("browse");

            // the d-pad follows the grid's rows and columns
            await Reach("card:1");
            await Press(PadKey.Right);
            await Focused("card:2");
            await Press(PadKey.Down);
            var below = FocusName();
            Expect(below.StartsWith("card:") && below != "card:1", "Down stays in the grid");
            await Press(PadKey.Up);
            await Focused("card:2");
            await Press(PadKey.Left);
            await Focused("card:1");
            // Up goes to the row right above, never past the chips to the search box
            await Reach("card:3");
            await Press(PadKey.Up);
            await Focused("mature");
            await Press(PadKey.Down, PadKey.Down);
            Expect(FocusName().StartsWith("card:"), "back into the grid");
            log.Add("grid rows and columns");

            // text by controller
            await Reach("search");
            InDialog<PadKeyboard>(async keyboard =>
            {
                Save(keyboard, "keyboard", 1);
                await Press(PadKey.Confirm, PadKey.Down, PadKey.Down, PadKey.Down);
                for (var i = 0; i < 4 && Keyboard.FocusedElement is not Button { Content: "Search" }; i++) await Press(PadKey.Right);
                await Press(PadKey.Confirm);
            });
            await Press(PadKey.Confirm);
            await Until(() => search == "q" && Tagged("clear") != null, "typed search");
            await Activate("clear");
            log.Add("controller keyboard");

            // search results: nothing, and no connection with Retry
            foreach (var (text, expect, shot) in new[] { ("nothing", "go", "empty"), ("offline", "retry", "offline") })
            {
                SearchFor(text);
                await Until(() => Tagged(expect) != null && Tagged("card:1") == null, text);
                await Shot(shot);
            }
            await Activate("retry");
            await Until(() => Tagged("retry") != null, "retry asks again");
            SearchFor("");
            await Until(() => Tagged("card:1") != null, "list back");

            // paging keeps the focus on the pager
            await Activate("next");
            await Until(() => Tagged("card:13") != null, "page 2");
            await Focused("next");
            await Activate("prev");
            await Until(() => Tagged("card:1") != null, "page 1");
            log.Add("search, offline, empty, paging");

            // a mod's page, pictures, a plain install
            await OpenMod(1);
            await Task.Delay(900);
            await Shot("mod");
            await Reach("picture:0");
            await Press(PadKey.Up);
            await Focused("install");
            await Press(PadKey.Up);
            await Focused("tab:find");
            await Press(PadKey.Down, PadKey.Down);
            await Focused("picture:0");
            InDialog<PictureViewer>(async viewer =>
            {
                await Task.Delay(500);
                Save(viewer, "picture", 1);
                await Press(PadKey.Back);
            });
            await Press(PadKey.Confirm);
            await Focused("picture:0");
            await Activate("install");
            await Focused("done");
            await Shot("installed-result");
            await Press(PadKey.Confirm);
            await Focused("install");
            await BackToList();
            await Focused("card:1");
            log.Add("detail, picture, install, Back returns to the card");

            await OpenMod(2);
            await Press(PadKey.Confirm);
            await Focused("variant:red");
            await Shot("variants");
            await Activate("variant:blue");
            await Activate("variantgo");
            await Focused("done");
            await Press(PadKey.Confirm);
            await BackToList();

            log.Add("variants");

            await OpenMod(4);
            await Press(PadKey.Confirm);
            await Focused("done");
            await Shot("partial");
            await Press(PadKey.Confirm);
            await BackToList();
            await OpenMod(5);
            await Press(PadKey.Confirm);
            await Focused("done");
            await Until(() => Tagged("rebuild") != null, "rebuild offered");
            await Press(PadKey.Confirm);
            await BackToList();

            await OpenMod(6);
            await Press(PadKey.Confirm);
            await Focused("cancel");
            await Task.Delay(600);
            await Shot("progress");
            Expect(ModsView.Installing, "installing");
            InDialog<Window>(async _ => await Press(PadKey.Left, PadKey.Confirm));
            await Press(PadKey.Back);
            await Focused("retryjob");
            Expect(!ModsView.Installing, "cancelled");
            await Activate("done");
            await BackToList();
            await OpenMod(7);
            await Press(PadKey.Confirm);
            await Focused("retryjob");
            await Shot("failed");
            await Press(PadKey.Confirm);
            await Focused("done");
            await Press(PadKey.Confirm);
            await BackToList();
            log.Add("partial, rebuild, cancel, failure and retry");

            // installed mods: RB, switches, order, conflicts, details, updates, remove
            await Press(PadKey.NextTab);
            await Focused("tab:installed");
            await Until(() => Tagged("toggle:local/Green Caps") != null, "installed list");
            await Task.Delay(300);
            await Shot("list");
            await Activate("toggle:local/Green Caps");
            await Until(() => Tagged("toggle:local/Green Caps") is CheckBox { IsChecked: false }, "switched off");
            await Focused("toggle:local/Green Caps");
            await Press(PadKey.Confirm);
            await Until(() => Tagged("toggle:local/Green Caps") is CheckBox { IsChecked: true }, "switched on");
            await Activate("down:local/Green Caps");
            await Task.Delay(700);
            await Focused("down:local/Green Caps");
            var toggles = Descendants<CheckBox>(ModsView).Where(c => c.Tag is string t && t.StartsWith("toggle:")).Select(c => (string)c.Tag).ToList();
            Expect(toggles[1] == "toggle:local/Green Caps", "moved down");
            await Activate("prefer:local/Green Caps:local/Sunny Palette");
            await Task.Delay(700);
            Expect(Keyboard.FocusedElement is Control { Tag: string } && ModsView.IsKeyboardFocusWithin, "focus kept after prefer");
            await Activate("updates");
            await Until(() => Tagged("update:local/Sunny Palette") != null, "update shown");
            await Activate("details:local/Night Sky");
            await Focused("tolist");
            await Task.Delay(600);
            await Shot("details");
            // text below the last button: Down scrolls through it, Up comes back to the heading
            var pages = Descendants<ScrollViewer>(ModsView).First(v => v.Name == "Scroller");
            Height = 480;
            await Task.Delay(400);
            await Press(PadKey.Down);
            await Task.Delay(100);
            Expect(pages.ScrollableHeight > 0 && pages.VerticalOffset > 0, "Down scrolls the report");
            for (var i = 0; i < 12 && pages.VerticalOffset < pages.ScrollableHeight - .5; i++) await Press(PadKey.Down);
            Expect(pages.VerticalOffset >= pages.ScrollableHeight - .5, "the whole report can be reached");
            for (var i = 0; i < 12 && pages.VerticalOffset > .5; i++) await Press(PadKey.Up);
            Expect(pages.VerticalOffset <= .5, "Up returns to the top");
            Height = 900;
            await Task.Delay(400);
            await Press(PadKey.Back);
            await Focused("details:local/Night Sky");
            await Reach("remove:local/Night Sky");
            InDialog<Window>(async _ => await Press(PadKey.Left, PadKey.Confirm));
            await Press(PadKey.Confirm);
            await Until(() => Tagged("toggle:local/Night Sky") == null, "removed");
            Expect(ModsView.IsKeyboardFocusWithin, "focus kept after remove");
            await Reach("importfile");
            InDialog<PadPicker>(async _ => await Press(PadKey.Back));
            await Press(PadKey.Confirm);
            await Focused("importfile");
            log.Add("installed: switch, order, conflicts, updates, details, remove");

            // the game running: no changes
            var sleeper = Process.Start(new ProcessStartInfo("python", "-c \"import time; time.sleep(60)\"") { CreateNoWindow = true, UseShellExecute = false })!;
            launched = sleeper;
            ModsView.RefreshRunning();
            await Task.Delay(100);
            Expect(Descendants<Button>(ModsView).Single(b => b.Tag as string == "importfile").IsEnabled == false, "changes off while the game runs");
            await Shot("game-running");
            sleeper.Kill();
            sleeper.WaitForExit();
            launched = null;
            ModsView.RefreshRunning();
            Activate();
            await Task.Delay(100);
            await Press(PadKey.PrevTab);
            await Focused("tab:find");
            await Home();
            Expect(DockMods.IsKeyboardFocused, "home returns to Mods");
            log.Add("game running, LB, Back to home");

            var install = outDir;
            outDir = Path.Combine(outDir, "nothing-here");
            await Press(PadKey.Confirm);
            await Focused("nobuild");
            await Shot("no-install");
            await Press(PadKey.Left);
            await Focused("nogame");
            await Press(PadKey.Confirm);
            Expect(view == "game", "to Your Game");
            await Press(PadKey.Back);
            Expect(view == "mods", "and back");
            await Home();
            outDir = install;
            log.Add("no install");
            File.WriteAllLines("passed.txt", log);
        }
        catch (Exception ex) { File.WriteAllText("failed.txt", string.Join("\n", log) + "\n" + ex); }
        Application.Current.Shutdown();
    }

    string search => Descendants<TextBox>(ModsView).FirstOrDefault(b => b.Tag as string == "search")?.Text ?? "";

    void SearchFor(string text)
    {
        var box = Descendants<TextBox>(ModsView).First(b => b.Tag as string == "search");
        box.Focus();
        box.Text = text;
        box.RaiseEvent(new KeyEventArgs(Keyboard.PrimaryDevice, PresentationSource.FromVisual(box), 1, Key.Enter) { RoutedEvent = Keyboard.KeyDownEvent });
    }

    static IEnumerable<T> Descendants<T>(DependencyObject parent) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
        {
            var child = VisualTreeHelper.GetChild(parent, i);
            if (child is T match) yield return match;
            foreach (var sub in Descendants<T>(child)) yield return sub;
        }
    }
}
