using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Microsoft.Win32;

namespace WondershotBuilder;

/// The Mods page: GameBanana's mods for the game and the ones installed. Everything it does is a command of
/// nx2/wonder_mods.py (ModsBackend); this class only draws the answers. Each view is built anew into Host, and the focused
/// control is found again by its Tag, so a list that changes under the player never drops focus.
public partial class ModsPage : UserControl
{
    static readonly string[] Sorts = ["downloads", "new", "updated", "likes"];
    static readonly string[] SortNames = ["Most downloaded", "Newest", "Recently updated", "Most liked"];

    MainWindow window = null!;
    ModsBackend? backend;
    readonly TextBox search = new() { Tag = "search", FontSize = 15, Padding = new Thickness(10, 8, 10, 8), MaxLength = 60 };
    readonly DispatcherTimer watch = new() { Interval = TimeSpan.FromSeconds(1.5) };
    readonly List<Control> actions = [];      // (what changes the install: off while the game runs)
    bool gameRunning;
    string shown = "";                        // (the view drawn last: a new one starts at its own first control)
    string? returnKey;
    Control? primary;

    // Find
    string query = "";
    long? category;
    int sort, page = 1;
    bool showMature;
    List<ModCategory> categories = [];
    ModList? list;
    bool listLoading, listStale = true;
    ModsException? listError;
    CancellationTokenSource? listCall;
    ModCard? opened;
    ModDetail? detail;
    ModsException? detailError;
    CancellationTokenSource? detailCall;
    readonly HashSet<long> revealed = [];

    // Installed
    InstalledList? installed;
    bool installedLoading;
    ModsException? installedError;
    string? openedInstalled, note;
    ModDetail? licence;
    bool busy;
    CancellationTokenSource? changeCall;

    // An install under way, or its questions and end
    Job? job;

    sealed class Job
    {
        public long? Id, File;
        public string? Path, Replace;
        public required string Title;
        public List<string> Variants = [];
        public List<ModVariant> Options = [];
        public string State = "running";      // running, variants, done, error, cancelled
        public string Stage = "download", Text = "Starting…";
        public double? Fraction;
        public InstalledMod? Result;
        public ModsException? Error;
        public CancellationTokenSource Call = new();
    }

    // Pictures: what is on screen wants them, one backend call fetches them
    readonly Dictionary<string, string> paths = [];
    readonly Dictionary<(string, int), BitmapSource> pictures = [];
    readonly Dictionary<string, List<(Image Target, int Width, TextBlock? Missing)>> wanted = [];
    CancellationTokenSource? imageCall;

    public ModsPage()
    {
        InitializeComponent();
        search.Background = new SolidColorBrush(Color.FromRgb(0x19, 0x19, 0x1A));
        search.Foreground = search.CaretBrush = Brush("#F6F8FB");
        search.BorderBrush = Brush("#46464B");
        System.Windows.Automation.AutomationProperties.SetName(search, "Search mods");
        search.KeyDown += (_, e) => { if (e.Key == Key.Enter) { Search(search.Text); e.Handled = true; } };
        watch.Tick += (_, _) => RefreshRunning();
        GotKeyboardFocus += (_, e) =>
        {
            if (e.NewFocus == FindTab || e.NewFocus == InstalledTab) Scroller.ScrollToTop();
            else if (e.NewFocus is FrameworkElement element && element != this)
            {
                // (by d-pad or keyboard, anything on the first screenful brings the page's heading back with it)
                if (Motion.GetCues(this) && Inside(element) &&
                    element.TransformToAncestor(Host).TransformBounds(new Rect(element.RenderSize)).Bottom <= Scroller.ViewportHeight)
                    Scroller.ScrollToTop();
                else element.BringIntoView();
            }
        };
        IsVisibleChanged += (_, _) =>
        {
            if (IsVisible) return;
            watch.Stop();
            imageCall?.Cancel();
        };
    }

    internal void Attach(MainWindow owner) => window = owner;

    static SolidColorBrush Brush(string color) => (SolidColorBrush)new BrushConverter().ConvertFromString(color)!;

    bool Usable => window.HasInstall && window.ModsTools != null;
    int Tab => InstalledTab.IsChecked == true ? 1 : 0;
    internal bool TabsShown => job == null && Usable;
    internal bool Installing => job is { State: "running" };
    internal Control Entry => !Usable && primary != null ? primary : Tab == 0 ? FindTab : InstalledTab;

    /// The page is about to be shown
    internal void Open()
    {
        backend = window.ModsTools is { } tools ? new ModsBackend(tools, Path.Combine(AppContext.BaseDirectory, "mods-cache")) : null;
        gameRunning = window.GameRunning();
        watch.Start();
        listStale = true;
        Render();
        if (!Usable || job != null) return;
        if (categories.Count == 0) LoadCategories();
        LoadList();
        LoadInstalled();
    }

    internal void Shutdown()
    {
        listCall?.Cancel();
        detailCall?.Cancel();
        imageCall?.Cancel();
        changeCall?.Cancel();
        job?.Call.Cancel();
    }

    internal void RefreshRunning()
    {
        var running = window.GameRunning();
        if (running == gameRunning) return;
        gameRunning = running;
        ApplyRunning();
    }

    void ApplyRunning()
    {
        Banner.Visibility = Show(gameRunning && Usable);
        foreach (var control in actions) control.IsEnabled = !gameRunning;
    }

    static Visibility Show(bool show) => show ? Visibility.Visible : Visibility.Collapsed;

    // ---- getting around ----
    void Tab_Click(object sender, RoutedEventArgs e)
    {
        returnKey = null;
        note = null;
        openedInstalled = null;
        Render();
        if (!Usable) return;
        if (Tab == 0 && listStale) LoadList();
        if (Tab == 1) LoadInstalled();
    }

    internal void SwitchTab(int step)
    {
        if (!TabsShown) return;
        var next = (Tab + step + 2) % 2 == 0 ? FindTab : InstalledTab;
        next.IsChecked = true;
        opened = null;
        Tab_Click(next, new RoutedEventArgs());
        next.Focus();
    }

    /// Back: one level up inside the page. False at its top, where Back leaves it
    internal bool GoBack()
    {
        if (job != null)
        {
            if (job.State == "running")
            {
                var mine = job;
                if (Prompt.Show(window, "Stop installing this mod?", buttons: MessageBoxButton.YesNo) == MessageBoxResult.Yes && job == mine)
                    CancelJob();
            }
            else CloseJob();
            return true;
        }
        if (!Usable) return false;
        if (Tab == 0 && opened != null)
        {
            returnKey = "card:" + opened.Id;
            opened = null;
            detailCall?.Cancel();
            Render();
            if (listStale) LoadList();
            return true;
        }
        if (Tab == 1 && openedInstalled != null)
        {
            returnKey = "details:" + openedInstalled;
            openedInstalled = null;
            Render();
            return true;
        }
        return false;
    }

    /// A controller's A on the search box: its own keyboard
    internal bool TypeByPad(object? focus)
    {
        if (focus != search) return false;
        if (PadKeyboard.Ask(window, "Search mods", search.Text) is { } typed) Search(typed);
        return true;
    }

    bool Inside(IInputElement element) => element is Visual visual && Host.IsAncestorOf(visual);

    Rect Seen(FrameworkElement element) => element.TransformToAncestor(Scroller).TransformBounds(new Rect(element.RenderSize));

    /// Up or Down with the next control far off: scroll towards it instead, so what lies between can be read
    internal bool ScrollPast(IInputElement focus, IInputElement? target, bool down)
    {
        var offset = Scroller.VerticalOffset;
        if (!Inside(focus) || (down ? offset >= Scroller.ScrollableHeight - .5 : offset <= .5)) return false;
        var step = Scroller.ViewportHeight * .4;
        if (target is FrameworkElement next && Inside(next) &&
            (down ? Seen(next).Top - Scroller.ViewportHeight : -Seen(next).Bottom) <= step) return false;
        Scroller.ScrollToVerticalOffset(offset + (down ? step : -step));
        Scroller.UpdateLayout();
        return true;
    }

    /// A on a control that is scrolled out of sight only brings it back
    internal bool Reveal(IInputElement focus)
    {
        if (focus is not FrameworkElement element || !Inside(focus)) return false;
        var at = Seen(element);
        if (at.Bottom > 0 && at.Top < Scroller.ViewportHeight) return false;
        element.BringIntoView();
        return true;
    }

    // ---- loading ----
    async void LoadCategories()
    {
        if (backend == null) return;
        try
        {
            var found = new List<ModCategory>();
            await backend.Run(window.InstallDir, ["categories"], (kind, e) =>
            {
                if (kind == "categories") found = ModsBackend.Read<List<ModCategory>>(e.GetProperty("items"));
            }, CancellationToken.None);
            categories = found;
            if (Tab == 0 && opened == null && job == null) Render();
        }
        catch (Exception e) when (Expected(e)) { }   // (the list says what is wrong; the chips come with its next try)
    }

    static bool Expected(Exception e) =>
        e is ModsException or JsonException or KeyNotFoundException or InvalidOperationException or OperationCanceledException or IOException;

    static ModsException Problem(Exception e) => e as ModsException ?? new ModsException("internal", "The mod manager's answer could not be read.", true);

    async void LoadList()
    {
        if (backend == null) return;
        listCall?.Cancel();
        var call = listCall = new CancellationTokenSource();
        listLoading = true;
        listStale = false;
        listError = null;
        Render();
        var command = new List<string> { "browse", "--page", page.ToString(CultureInfo.InvariantCulture), "--sort", Sorts[sort] };
        if (category is { } id) command.AddRange(["--category", id.ToString(CultureInfo.InvariantCulture)]);
        if (query.Length > 0) command.AddRange(["--search=" + query]);
        ModList? found = null;
        try
        {
            await backend.Run(window.InstallDir, command, (kind, e) =>
            {
                if (kind == "list") found = ModsBackend.Read<ModList>(e);
            }, call.Token);
            list = found ?? throw new JsonException("No list.");
        }
        catch (Exception e) when (Expected(e))
        {
            if (call.IsCancellationRequested) return;
            listError = Problem(e);
            listStale = true;
        }
        if (call != listCall) return;
        listLoading = false;
        if (categories.Count == 0 && listError == null) LoadCategories();
        Render();
    }

    void Search(string text)
    {
        query = search.Text = text.Trim();
        page = 1;
        LoadList();
    }

    async void Open(ModCard card)
    {
        if (backend == null) return;
        returnKey = null;
        opened = card;
        detail = null;
        detailError = null;
        detailCall?.Cancel();
        var call = detailCall = new CancellationTokenSource();
        Scroller.ScrollToTop();
        Render();
        try
        {
            var found = await Info(card.Id, call.Token);
            if (call != detailCall) return;
            detail = found;
            // (still on the button the loading page started on: on to Install)
            if (Keyboard.FocusedElement is Button { Tag: "allmods" }) returnKey = "install";
        }
        catch (Exception e) when (Expected(e))
        {
            if (call.IsCancellationRequested) return;
            detailError = Problem(e);
        }
        if (opened == card && job == null) Render();
    }

    async Task<ModDetail> Info(long id, CancellationToken cancel)
    {
        ModDetail? found = null;
        await backend!.Run(window.InstallDir, ["info", "--id", id.ToString(CultureInfo.InvariantCulture)], (kind, e) =>
        {
            if (kind == "info") found = ModsBackend.Read<ModDetail>(e.GetProperty("mod"));
        }, cancel);
        return found ?? throw new JsonException("No mod.");
    }

    async void LoadInstalled()
    {
        if (backend == null || busy) return;
        installedLoading = true;
        installedError = null;
        if (Tab == 1) Render();
        InstalledList? found = null;
        try
        {
            await backend.Run(window.InstallDir, ["list"], (kind, e) =>
            {
                if (kind == "installed_list") found = ModsBackend.Read<InstalledList>(e);
            }, CancellationToken.None);
            installed = found ?? throw new JsonException("No list.");
        }
        catch (Exception e) when (Expected(e)) { installedError = Problem(e); }
        installedLoading = false;
        InstalledTab.Content = installed?.Mods is { Count: > 0 } mods ? $"Installed mods ({mods.Count})" : "Installed mods";
        if (job == null && Tab == 1) Render();
    }

    /// enable, disable, move, prefer, remove and updates: each answers with the new list
    async void Change(params string[] command)
    {
        if (backend == null || busy) return;
        RefreshRunning();
        if (gameRunning && command[0] != "updates") return;
        busy = true;
        note = command[0] == "updates" ? "Checking for updates…" : null;
        installedError = null;
        if (command[0] == "updates") Render();
        InstalledList? found = null;
        changeCall = new CancellationTokenSource();
        try
        {
            await backend.Run(window.InstallDir, command, (kind, e) =>
            {
                if (kind == "installed_list") found = ModsBackend.Read<InstalledList>(e);
            }, changeCall.Token);
            installed = found ?? throw new JsonException("No list.");
            listStale = true;
            if (command[0] == "updates")
            {
                var n = installed.Mods?.Count(m => m.Update != null) ?? 0;
                note = n == 0 ? "Everything is up to date." : n == 1 ? "1 mod has an update." : $"{n} mods have updates.";
            }
        }
        catch (Exception e) when (Expected(e))
        {
            note = null;
            installedError = Problem(e);
        }
        busy = false;
        InstalledTab.Content = installed?.Mods is { Count: > 0 } mods ? $"Installed mods ({mods.Count})" : "Installed mods";
        if (job == null && Tab == 1) Render();
    }

    // ---- installing ----
    void Install(long id, long? file, string title, string? replace = null) => Start(new Job { Id = id, File = file, Title = title, Replace = replace });

    internal void Import(string path)
    {
        if (!Usable || job != null) return;
        RefreshRunning();
        if (gameRunning) return;
        var name = Path.GetFileName(path.TrimEnd('\\', '/'));
        Start(new Job { Path = path, Title = name.Length > 0 ? name : path });
    }

    async void Start(Job next)
    {
        if (backend == null || busy) return;
        RefreshRunning();
        if (gameRunning) return;
        job = next;
        next.State = "running";
        next.Text = "Starting…";
        next.Fraction = null;
        next.Error = null;
        var call = next.Call = new CancellationTokenSource();
        var command = next.Id is { } id
            ? new List<string> { "install", "--id", id.ToString(CultureInfo.InvariantCulture) }
            : new List<string> { "import", "--path", next.Path! };
        if (next.File is { } file) command.AddRange(["--file", file.ToString(CultureInfo.InvariantCulture)]);
        if (next.Replace != null) command.AddRange(["--replace", next.Replace]);
        if (next.Variants.Count > 0) command.AddRange(["--variant", string.Join(",", next.Variants)]);
        Scroller.ScrollToTop();
        Render();
        string end = "";
        try
        {
            await backend.Run(window.InstallDir, command, (kind, e) =>
            {
                if (call.IsCancellationRequested) return;
                switch (kind)
                {
                    case "progress":
                        next.Stage = e.TryGetProperty("stage", out var stage) ? stage.GetString() ?? "" : "";
                        next.Text = e.TryGetProperty("text", out var text) ? text.GetString() ?? "" : "";
                        next.Fraction = e.TryGetProperty("fraction", out var at) && at.ValueKind == JsonValueKind.Number ? at.GetDouble() : null;
                        if (job == next) ShowProgress(next);
                        break;
                    case "variants":
                        next.Options = ModsBackend.Read<List<ModVariant>>(e.GetProperty("options"));
                        next.Variants = next.Options.Take(1).Select(o => o.Id).ToList();
                        end = "variants";
                        break;
                    case "installed":
                        next.Result = ModsBackend.Read<InstalledMod>(e.GetProperty("mod"));
                        end = "done";
                        break;
                }
            }, call.Token);
            next.State = end.Length > 0 ? end : throw new JsonException("No result.");
        }
        catch (Exception e) when (Expected(e))
        {
            if (call.IsCancellationRequested) return;   // (CancelJob has drawn that)
            next.Error = Problem(e);
            next.State = "error";
        }
        if (next.State == "done")
        {
            listStale = true;
            LoadInstalled();
        }
        if (job == next) Render();
    }

    void CancelJob()
    {
        if (job is not { State: "running" }) return;
        job.Call.Cancel();
        job.State = "cancelled";
        Render();
        LoadInstalled();
    }

    void CloseJob()
    {
        job = null;
        Render();
        if (Tab == 0 && opened != null && detail != null) Open(opened);
        else if (Tab == 0 && listStale) LoadList();
        if (Tab == 1) LoadInstalled();
    }

    // ---- drawing ----
    void Scroller_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (e.WidthChanged && window != null && IsVisible) Render();
    }

    // (room for the scroll bar is always left, so cards keep their size when it comes)
    double Wide => Scroller.ActualWidth > 0 ? Scroller.ActualWidth - 14 : 900;

    void Render()
    {
        var had = IsKeyboardFocusWithin;
        var keys = Keyed().ToList();
        var focused = Keyboard.FocusedElement as Control;
        var key = had ? focused?.Tag as string : null;
        var at = focused == null ? -1 : keys.IndexOf(focused);
        var view = !Usable ? "none" : job != null ? "job:" + job.State : Tab == 0
            ? opened == null ? "browse" : "mod:" + opened.Id + (detail == null ? "?" : "")
            : openedInstalled == null ? "installed" : "installed:" + openedInstalled;

        actions.Clear();
        wanted.Clear();
        primary = null;
        (search.Parent as Panel)?.Children.Remove(search);
        Host.Children.Clear();
        FindTab.Visibility = InstalledTab.Visibility = Show(Usable);
        FindTab.IsEnabled = InstalledTab.IsEnabled = job == null;

        if (!Usable) DrawNoInstall();
        else if (job != null) DrawJob(job);
        else if (Tab == 0 && opened == null) DrawBrowse();
        else if (Tab == 0) DrawMod();
        else if (openedInstalled != null && installed?.Mods?.FirstOrDefault(m => m.Id == openedInstalled) is { } mod) DrawInstalledMod(mod);
        else { openedInstalled = null; DrawInstalled(); }
        ApplyRunning();
        FetchPictures();

        var changed = view != shown;
        if (changed && shown.Length > 0) Motion.Enter(Host, true);
        shown = view;
        if (!IsVisible) return;
        var want = returnKey;
        if (!had && want == null) return;
        UpdateLayout();
        var now = Keyed().ToList();
        Control? next = null;
        if (want != null) next = now.FirstOrDefault(c => (string)c.Tag == want);
        if (next != null) returnKey = null;
        next ??= now.FirstOrDefault(c => (string)c.Tag == key);
        if (next == null && !changed && at >= 0 && now.Count > 0) next = now[Math.Min(at, now.Count - 1)];
        next ??= primary is { IsEnabled: true, IsVisible: true } ? primary : (Tab == 0 ? FindTab : InstalledTab);
        if (next.IsVisible && next.IsEnabled) next.Focus();
    }

    /// The page's controls that can hold focus, in the order they are drawn
    IEnumerable<Control> Keyed()
    {
        static IEnumerable<Control> Walk(DependencyObject node)
        {
            if (node is Control { Tag: string } control && control is ButtonBase or TextBox)
            {
                if (control.IsEnabled && control.Visibility == Visibility.Visible) yield return control;
                yield break;
            }
            for (var i = 0; i < VisualTreeHelper.GetChildrenCount(node); i++)
                foreach (var found in Walk(VisualTreeHelper.GetChild(node, i))) yield return found;
        }
        return Walk(this);
    }

    Button Make(string label, string key, Action act, bool main = false, bool changes = false)
    {
        var button = new Button
        {
            Content = label, Tag = key, Margin = new Thickness(0, 0, 8, 8), Padding = new Thickness(14, 8, 14, 8),
            Style = (Style)FindResource(main ? "PinkButton" : "GlassButton"),
        };
        if (main) button.MinHeight = 38;
        button.Click += (_, _) => act();
        if (changes) actions.Add(button);
        return button;
    }

    static TextBlock Words(string? text, double size = 14, bool dim = false, bool bold = false, Thickness? margin = null) => new()
    {
        Text = text ?? "", FontSize = size, Foreground = Brush(dim ? "#BCC5D2" : "#F6F8FB"),
        FontWeight = bold ? FontWeights.SemiBold : FontWeights.Normal, Margin = margin ?? new Thickness(0),
    };

    static WrapPanel Row(params UIElement[] children)
    {
        var row = new WrapPanel();
        foreach (var child in children) row.Children.Add(child);
        return row;
    }

    Border Box(UIElement child, Thickness? margin = null) => new()
    {
        Style = (Style)window.FindResource("Panel"), Child = child, Margin = margin ?? new Thickness(0, 0, 0, 10),
    };

    static StackPanel Stack(params UIElement[] children)
    {
        var stack = new StackPanel();
        foreach (var child in children) stack.Children.Add(child);
        return stack;
    }

    void Add(UIElement child) => Host.Children.Add(child);

    static string Date(long when) => when <= 0 ? "" :
        DateTimeOffset.FromUnixTimeSeconds(Math.Min(when, 253402000000)).LocalDateTime.ToString("d MMM yyyy", CultureInfo.InvariantCulture);

    static string Size(long bytes) => bytes >= 1L << 30 ? $"{bytes / (double)(1L << 30):0.0} GB" :
        bytes >= 1 << 20 ? $"{bytes / (double)(1 << 20):0.0} MB" : $"{Math.Max(1, bytes / 1024)} KB";

    static string Count(long n) => n.ToString("N0", CultureInfo.InvariantCulture);

    static string Named(string? name) => string.IsNullOrWhiteSpace(name) ? "Unnamed mod" : name;

    static string Joined(params string?[] parts) => string.Join("  ·  ", parts.Where(p => !string.IsNullOrWhiteSpace(p)));

    void DrawError(ModsException error, string key, Action retry)
    {
        var title = error.Code == "network" ? "Can't reach GameBanana" : error.Code == "space" ? "Not enough space" : "That did not work";
        var button = Make("Retry", key, retry, true);
        primary = button;
        Add(Box(Stack(Words(title, 19, bold: true), Words(error.Message, 14, true, margin: new Thickness(0, 6, 0, 12)), Row(button))));
    }

    void DrawNoInstall()
    {
        var game = Make("Your Game", "nogame", () => window.GoTo("game"));
        var build = Make("Build", "nobuild", () => window.GoTo("prepare"), true);
        primary = build;
        Add(Box(Stack(Words("Mods need an installed game.", 19, bold: true),
            Words(window.ModsTools == null ? "The build tools were not found next to this program." : "Choose your game and build Wondershot first. Then mods can be added here.",
                14, true, margin: new Thickness(0, 6, 0, 14)),
            Row(game, build))));
    }

    // ---- Find on GameBanana ----
    void DrawBrowse()
    {
        var row = new DockPanel { Margin = new Thickness(0, 0, 0, 8) };
        var go = Make("Search", "go", () => Search(search.Text));
        go.Margin = new Thickness(8, 0, 0, 0);
        DockPanel.SetDock(go, Dock.Right);
        row.Children.Add(go);
        if (query.Length > 0)
        {
            var clear = Make("Clear", "clear", () => Search(""));
            clear.Margin = new Thickness(8, 0, 0, 0);
            DockPanel.SetDock(clear, Dock.Right);
            row.Children.Add(clear);
        }
        row.Children.Add(search);
        Add(row);

        var chips = new WrapPanel();
        chips.Children.Add(Chip("All", "cat:", "modcat", category == null, () => Filter(null)));
        foreach (var one in categories)
            chips.Children.Add(Chip($"{one.Name} ({one.Count})", "cat:" + one.Id, "modcat", category == one.Id, () => Filter(one.Id)));
        Add(chips);
        var sorting = new WrapPanel { Margin = new Thickness(0, 0, 0, 4) };
        for (var i = 0; i < Sorts.Length; i++)
        {
            var mine = i;
            sorting.Children.Add(Chip(SortNames[i], "sort:" + Sorts[i], "modsort", sort == i, () => { sort = mine; page = 1; LoadList(); }));
        }
        var mature = new CheckBox { Content = "Show mature pictures", Tag = "mature", IsChecked = showMature, Foreground = Brush("#F6F8FB"), FontSize = 13, Margin = new Thickness(6, 6, 0, 6), VerticalAlignment = VerticalAlignment.Center };
        mature.Click += (_, _) => { showMature = mature.IsChecked == true; Render(); };
        sorting.Children.Add(mature);
        Add(sorting);

        if (listLoading) Add(Words("Loading mods…", 16, true, margin: new Thickness(4, 4, 0, 8)));
        if (!listLoading && listError != null) DrawError(listError, "retry", LoadList);
        else if (listLoading && list == null) { }
        else if (list?.Mods is not { Count: > 0 } mods)
            Add(Box(Words(query.Length > 0 ? $"No mods match “{query}”." : "No mods here yet.", 16)));
        else
        {
            var columns = Math.Clamp((int)(Wide / 225), 1, 5);
            var width = Wide / columns - 12;
            var grid = new UniformGrid { Columns = columns };
            foreach (var mod in mods) grid.Children.Add(CardFor(mod, width));
            Add(grid);
            var pager = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 6, 0, 0) };
            var previous = Make("‹  Previous", "prev", () => Turn(-1));
            var next = Make("Next  ›", "next", () => Turn(1));
            previous.IsEnabled = list.Page > 1;
            next.IsEnabled = list.Page < list.Pages;
            pager.Children.Add(previous);
            pager.Children.Add(Words($"Page {list.Page} of {Math.Max(1, list.Pages)}  ·  {Count(list.Total)} mods", 13, true, margin: new Thickness(6, 9, 14, 0)));
            pager.Children.Add(next);
            Add(pager);
        }
    }

    RadioButton Chip(string label, string key, string group, bool on, Action act)
    {
        var chip = new RadioButton
        {
            Content = Words(label, 13), Tag = key, GroupName = group, IsChecked = on,
            Style = (Style)FindResource("ChoiceCard"), Margin = new Thickness(0, 0, 6, 6),
        };
        chip.Click += (_, _) => act();
        return chip;
    }

    void Filter(long? id)
    {
        category = id;
        page = 1;
        LoadList();
    }

    void Turn(int step)
    {
        page = Math.Max(1, page + step);
        returnKey = null;
        LoadList();
        Scroller.ScrollToTop();
    }

    Button CardFor(ModCard mod, double width)
    {
        var picture = Picture(mod.Thumb, width - 14, (width - 14) * 9 / 16, mod.Mature && !showMature && !revealed.Contains(mod.Id));
        if (mod.Update || mod.Installed)
            picture.Children.Add(Badge(mod.Update ? "Update" : "Installed", mod.Update ? "#B46A12" : "#1F7A4D"));
        var name = Words(Named(mod.Name), 14, bold: true, margin: new Thickness(2, 6, 2, 0));
        name.Height = 38;
        name.TextTrimming = TextTrimming.CharacterEllipsis;
        var by = Words(mod.Author, 12, true, margin: new Thickness(2, 2, 2, 0));
        by.TextWrapping = TextWrapping.NoWrap;
        by.TextTrimming = TextTrimming.CharacterEllipsis;
        var about = Words(Joined("♥ " + Count(mod.Likes), mod.Category), 12, true, margin: new Thickness(2, 0, 2, 0));
        about.TextWrapping = TextWrapping.NoWrap;
        about.TextTrimming = TextTrimming.CharacterEllipsis;
        var card = new Button { Style = (Style)FindResource("Card"), Tag = "card:" + mod.Id, Content = Stack(picture, name, by, about), ToolTip = Named(mod.Name) };
        System.Windows.Automation.AutomationProperties.SetName(card, Named(mod.Name));
        card.Click += (_, _) => Open(mod);
        primary ??= card;
        return card;
    }

    static Border Badge(string text, string color) => new()
    {
        Background = Brush(color), CornerRadius = new CornerRadius(5), Padding = new Thickness(7, 2, 7, 3), Margin = new Thickness(5),
        HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top, Child = Words(text, 11, bold: true),
    };

    /// A picture's place: filled when the backend has it. A mature one is decoded tiny, so only a blur of it is ever drawn
    Grid Picture(string? url, double width, double height, bool blurred)
    {
        var box = new Grid { Width = width, Height = height, Background = Brush("#19191A"), ClipToBounds = true };
        var missing = Words(string.IsNullOrEmpty(url) ? "No picture" : "Loading…", 12, true);
        missing.HorizontalAlignment = HorizontalAlignment.Center;
        missing.VerticalAlignment = VerticalAlignment.Center;
        var image = new Image { Stretch = Stretch.UniformToFill, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
        box.Children.Add(missing);
        box.Children.Add(image);
        if (blurred)
        {
            var mark = Words("Mature", 13, bold: true);
            var tag = new Border { Background = Brush("#C0000000"), CornerRadius = new CornerRadius(5), Padding = new Thickness(8, 3, 8, 4), Child = mark, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
            box.Children.Add(tag);
        }
        if (!string.IsNullOrEmpty(url)) Want(url, image, blurred ? 14 : (int)Math.Clamp(width * 1.5, 64, 640), missing);
        return box;
    }

    // ---- one mod's page ----
    void DrawMod()
    {
        var card = opened!;
        var mod = (ModCard?)detail ?? card;
        Add(Words(Named(mod.Name), 24, bold: true));
        Add(Words(Joined("by " + (mod.Author ?? "unknown"), mod.Category, "♥ " + Count(mod.Likes), Count(mod.Views) + " views",
            detail == null ? null : Count(detail.Downloads) + " downloads"), 13, true, margin: new Thickness(0, 2, 0, 2)));
        Add(Words(Joined(string.IsNullOrEmpty(mod.Version) ? null : "Version " + mod.Version,
            mod.Added > 0 ? "Added " + Date(mod.Added) : null, mod.Updated > 0 ? "Updated " + Date(mod.Updated) : null), 13, true, margin: new Thickness(0, 0, 0, 10)));
        var bar = new WrapPanel();
        if (detail != null)
        {
            var choices = detail.Files?.Count(f => f.Clean) ?? 0;
            if (choices > 1) Add(Words("This mod has several files. Choose the ones you want.", 15, margin: new Thickness(0, 0, 0, 10)));
            else
            {
                var install = Make(mod.Update ? "Update" : mod.Installed ? "Install again" : "Install", "install",
                    () => Install(mod.Id, null, Named(mod.Name)), true, true);
                primary = install;
                bar.Children.Add(install);
            }
        }
        if (Web(mod.Url) is { } url) bar.Children.Add(Make("Open on GameBanana", "web", () => Browse(url)));
        var up = Make("All mods", "allmods", () => GoBack());
        bar.Children.Add(up);
        primary ??= up;
        Add(bar);

        if (detailError != null) { DrawError(detailError, "retrymod", () => Open(card)); return; }
        if (detail == null) { Add(Words("Loading this mod…", 16, true, margin: new Thickness(4, 10, 0, 0))); return; }

        var severalFiles = detail.Files?.Count(f => f.Clean) > 1;
        Button? first = null;
        var files = Stack(Words("FILES", 12, bold: true));
        foreach (var file in detail.Files ?? [])
        {
            var one = file;
            var install = Make("Install this file", "file:" + file.Id, () => Install(mod.Id, one.Id, Named(mod.Name)), changes: true);
            install.Margin = new Thickness(12, 0, 0, 0);
            install.VerticalAlignment = VerticalAlignment.Center;
            var line = new DockPanel { Margin = new Thickness(0, 10, 0, 0) };
            DockPanel.SetDock(install, Dock.Right);
            line.Children.Add(install);
            line.Children.Add(Stack(Words(file.Name, bold: true),
                Words(Joined(Size(file.Size), Date(file.Added), Count(file.Downloads) + " downloads", file.Clean ? "Virus scan passed" : "Not scanned as clean"), 12, true),
                Words(file.Description, 12, true)));
            if (one.Clean && severalFiles) first ??= install;
            files.Children.Add(line);
        }
        if (first != null) primary = first;
        if (severalFiles) Add(Box(files));
        var images = detail.Images ?? [];
        var blurred = detail.Mature && !showMature && !revealed.Contains(detail.Id);
        if (blurred)
            Add(Row(Make("Show mature pictures", "reveal", () => { revealed.Add(detail.Id); Render(); })));
        if (images.Count > 0)
        {
            var strip = new WrapPanel { Margin = new Thickness(0, 0, 0, 6) };
            for (var i = 0; i < images.Count && i < 12; i++)
            {
                var mine = i;
                var button = new Button
                {
                    Style = (Style)FindResource("Card"), Tag = "picture:" + i, Margin = new Thickness(0, 0, 8, 8),
                    Content = Picture(images[i].Thumb ?? images[i].Full, 180, 102, blurred),
                };
                System.Windows.Automation.AutomationProperties.SetName(button, $"Picture {i + 1}");
                button.Click += (_, _) =>
                {
                    if (blurred) { revealed.Add(detail.Id); Render(); }
                    else Enlarge(images, mine);
                };
                strip.Children.Add(button);
            }
            Add(strip);
        }
        Add(Box(Stack(Words("DESCRIPTION", 12, bold: true), Words(string.IsNullOrWhiteSpace(detail.Description) ? "No description." : detail.Description, margin: new Thickness(0, 6, 0, 0)))));
        var credits = Stack(Words("CREDITS", 12, bold: true));
        foreach (var credit in detail.Credits ?? [])
            credits.Children.Add(Words($"{credit.Group}: {string.Join(", ", credit.Names ?? [])}", margin: new Thickness(0, 6, 0, 0)));
        if (detail.Credits is not { Count: > 0 }) credits.Children.Add(Words(detail.Author ?? "Unknown", margin: new Thickness(0, 6, 0, 0)));
        credits.Children.Add(Words("LICENSE", 12, bold: true, margin: new Thickness(0, 14, 0, 0)));
        credits.Children.Add(Words(string.IsNullOrWhiteSpace(detail.License) ? "The author did not give a license." : detail.License, margin: new Thickness(0, 6, 0, 0)));
        Add(Box(credits));
        if (!severalFiles) Add(Box(files));
    }

    void Enlarge(List<ModImage> images, int start) =>
        PictureViewer.Show(window, images.Count, start, async (index, cancel) =>
        {
            var url = images[index].Full ?? images[index].Thumb;
            if (string.IsNullOrEmpty(url) || backend == null) return null;
            try
            {
                if (!paths.ContainsKey(url))
                    await backend.Run(window.InstallDir, ["image", url], (_, e) => Took(e), cancel);
                return paths.TryGetValue(url, out var path) ? await Decode(path, 1600) : null;
            }
            catch (Exception e) when (Expected(e)) { return null; }
        });

    static string? Web(string? url) => Uri.TryCreate(url, UriKind.Absolute, out var at) && at.Scheme == Uri.UriSchemeHttps &&
        (at.Host == "gamebanana.com" || at.Host.EndsWith(".gamebanana.com", StringComparison.Ordinal)) ? at.AbsoluteUri : null;

    void Browse(string url)
    {
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
        catch (Win32Exception) { Prompt.Show(window, url); }
    }

    // ---- pictures ----
    void Want(string url, Image target, int width, TextBlock? missing)
    {
        if (pictures.TryGetValue((url, width), out var ready))
        {
            target.Source = ready;
            if (missing != null) missing.Text = "";
            return;
        }
        if (!wanted.TryGetValue(url, out var list)) wanted[url] = list = [];
        list.Add((target, width, missing));
    }

    void Took(JsonElement e)
    {
        if (e.TryGetProperty("url", out var url) && url.GetString() is { } from && e.TryGetProperty("path", out var path) && path.GetString() is { } at)
            paths[from] = at;
    }

    async void FetchPictures()
    {
        imageCall?.Cancel();
        if (wanted.Count == 0 || backend == null) return;
        var call = imageCall = new CancellationTokenSource();
        var places = wanted.ToDictionary(p => p.Key, p => p.Value.ToList());
        var fills = new List<Task>();
        var missing = new List<string>();
        foreach (var url in places.Keys)
            if (paths.ContainsKey(url)) fills.Add(Fill(url));
            else missing.Add(url);
        try
        {
            if (missing.Count > 0)
                await backend.Run(window.InstallDir, ["image", .. missing], (kind, e) =>
                {
                    if (e.TryGetProperty("error", out _)) Failed(e);
                    Took(e);
                    if (e.TryGetProperty("url", out var url) && url.GetString() is { } from && places.ContainsKey(from) && paths.ContainsKey(from))
                        fills.Add(Fill(from));
                }, call.Token);
        }
        catch (Exception e) when (Expected(e))
        {
            if (!call.IsCancellationRequested)
                foreach (var url in missing.Where(u => !paths.ContainsKey(u)))
                    foreach (var place in places[url]) if (place.Missing != null) place.Missing.Text = "No picture";
        }
        await Task.WhenAll(fills);

        void Failed(JsonElement e)
        {
            if (e.TryGetProperty("url", out var url) && url.GetString() is { } from && places.TryGetValue(from, out var list))
                foreach (var place in list) if (place.Missing != null) place.Missing.Text = "No picture";
        }

        async Task Fill(string url)
        {
            foreach (var (target, width, text) in places[url])
            {
                if (!pictures.TryGetValue((url, width), out var source))
                {
                    source = (BitmapSource?)await Decode(paths[url], width);
                    if (source != null)
                    {
                        if (pictures.Count > 150) pictures.Clear();
                        pictures[(url, width)] = source;
                    }
                }
                target.Source = source;
                if (text != null) text.Text = source == null ? "No picture" : "";
            }
        }
    }

    /// Read whole and let go of the file, off the window's thread
    static Task<ImageSource?> Decode(string path, int width) => Task.Run<ImageSource?>(() =>
    {
        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            var bitmap = new BitmapImage();
            bitmap.BeginInit();
            bitmap.CacheOption = BitmapCacheOption.OnLoad;
            bitmap.DecodePixelWidth = width;
            bitmap.StreamSource = stream;
            bitmap.EndInit();
            bitmap.Freeze();
            return bitmap;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or NotSupportedException or ArgumentException or InvalidOperationException or FormatException or System.Runtime.InteropServices.COMException)
        {
            return null;
        }
    });

    // ---- installing: progress, questions, result ----
    ProgressBar? meter;
    TextBlock? stageText, percentText, progressText;

    static string StageName(string stage) => stage switch
    {
        "download" => "Downloading", "unpack" => "Unpacking", "check" => "Checking", "convert" => "Converting for Switch 2",
        "install" => "Installing", _ => "Working",
    };

    void ShowProgress(Job now)
    {
        if (meter == null) return;
        var stage = StageName(now.Stage);
        if (stageText!.Text != stage) stageText.Text = stage;
        progressText!.Text = now.Text;
        meter.Value = Math.Clamp(now.Fraction ?? 0, 0, 1);
        percentText!.Text = now.Fraction is { } f ? $"{Math.Floor(Math.Clamp(f, 0, 1) * 100 + 1e-9)}%" : "";
    }

    void DrawJob(Job now)
    {
        Add(Words(now.Title, 22, bold: true, margin: new Thickness(0, 0, 0, 10)));
        switch (now.State)
        {
            case "running":
                stageText = Words("", 17, bold: true);
                percentText = Words("", 15, bold: true);
                progressText = Words("", 13, true, margin: new Thickness(0, 8, 0, 0));
                meter = new ProgressBar { Margin = new Thickness(0, 10, 0, 6) };
                var cancel = Make("Cancel", "cancel", CancelJob);
                primary = cancel;
                Add(Box(Stack(stageText, meter, percentText, progressText)));
                Add(Row(cancel));
                ShowProgress(now);
                break;
            case "variants":
                DrawVariants(now);
                break;
            case "done":
                DrawResult(now.Result!);
                break;
            case "cancelled":
            case "error":
                var error = now.Error;
                var again = Make("Retry", "retryjob", () => Start(now), true, true);
                primary = again;
                Add(Box(Stack(Words(now.State == "cancelled" ? "Installing was stopped" : "The mod was not installed", 19, bold: true),
                    Words(now.State == "cancelled" ? now.Stage == "install" ? "It was already being saved. Installed mods shows whether it is there." : now.Stage == "download" ? "No mod was installed. Retry can resume the download if the server supports it." : "Nothing was changed." : error!.Message, margin: new Thickness(0, 8, 0, 14)),
                    Row(again, Make("Done", "done", CloseJob)))));
                break;
        }
    }

    void DrawVariants(Job now)
    {
        var box = Stack(Words("Which parts do you want?", 19, bold: true),
            Words("This mod comes in several versions. Choose one or more.", 13, true, margin: new Thickness(0, 4, 0, 10)));
        var install = Make("Install", "variantgo", () => Start(now), true, true);
        install.IsEnabled = now.Variants.Count > 0;
        foreach (var option in now.Options)
        {
            var mine = option;
            var check = new CheckBox
            {
                Tag = "variant:" + option.Id, IsChecked = now.Variants.Contains(option.Id), Foreground = Brush("#F6F8FB"), FontSize = 15,
                Margin = new Thickness(0, 0, 0, 10),
                Content = Words(option.Count > 0 ? $"{option.Name ?? option.Id}  ({option.Count} files)" : option.Name ?? option.Id, 15),
            };
            check.Click += (_, _) =>
            {
                now.Variants.Remove(mine.Id);
                if (check.IsChecked == true) now.Variants.Add(mine.Id);
                install.IsEnabled = now.Variants.Count > 0 && !gameRunning;
            };
            box.Children.Add(check);
            primary ??= check;
        }
        box.Children.Add(Row(install, Make("Not now", "notnow", CloseJob)));
        Add(Box(box));
    }

    string? Dialog(string title, bool file, string filter)
    {
        if (file)
        {
            var open = new OpenFileDialog { Title = title, Filter = filter };
            return open.ShowDialog(window) == true ? open.FileName : null;
        }
        var folder = new OpenFolderDialog { Title = title };
        return folder.ShowDialog(window) == true ? folder.FolderName : null;
    }

    static string Status(InstalledMod mod) => mod.Status switch
    {
        "ready" => "Ready", "partial" => "Parts missing", "needs_build" => "Needs a rebuild", "failed" => "Failed", _ => "Unknown",
    };

    static string Origin(string? origin) => origin switch { "switch1" => "Made for Switch 1", "switch2" => "Made for Switch 2", _ => "" };

    void DrawResult(InstalledMod mod)
    {
        var (title, say) = mod.Status switch
        {
            "partial" => ("Installed, but switched off", "Parts of this mod could not be converted, so it is off. You can turn it on in Installed mods, but it may not work."),
            "needs_build" => ("Installed: a rebuild is needed", "This mod changes the game's code. It works after Wondershot is rebuilt."),
            "failed" => ("It did not work", "This mod could not be made to work."),
            _ => ("Installed and ready", mod.Enabled ? "It is on, and takes effect the next time you start the game." : "It is installed and switched off."),
        };
        var done = Make("Done", "done", CloseJob, true);
        primary = done;
        var buttons = Row(done);
        if (mod.Status == "needs_build") buttons.Children.Add(Make("Rebuild now", "rebuild", () => { job = null; window.RebuildForMods(); }, changes: true));
        buttons.Children.Add(Make("Installed mods", "toinstalled", () =>
        {
            job = null;
            InstalledTab.IsChecked = true;
            openedInstalled = null;
            Render();
            LoadInstalled();
        }));
        Add(Box(Stack(Words(title, 19, bold: true), Words(say, margin: new Thickness(0, 8, 0, 4)),
            Words(mod.Report?.Summary, 13, true, margin: new Thickness(0, 0, 0, 12)), buttons)));
        if (mod.Status is "partial" or "failed" && ReportBox(mod.Report, true) is { } report) Add(report);
    }

    Border? ReportBox(ModReport? report, bool problemsOnly)
    {
        var items = report?.Items?.Where(i => !problemsOnly || i.Result is "skipped" or "unsupported").ToList() ?? [];
        if (items.Count == 0) return null;
        var box = Stack(Words(problemsOnly ? "NOT CONVERTED" : "FILES IN THE REPORT", 12, bold: true));
        foreach (var item in items.Take(100))
            box.Children.Add(Words(Joined(item.Result, item.Path, item.Note), 12, item.Result is not ("unsupported" or "skipped"), margin: new Thickness(0, 4, 0, 0)));
        if (items.Count > 100) box.Children.Add(Words($"and {items.Count - 100} more", 12, true, margin: new Thickness(0, 6, 0, 0)));
        return Box(box);
    }

    // ---- Installed mods ----
    void DrawInstalled()
    {
        var file = Make("Import file…", "importfile", () => Pick(true), changes: true);
        var folder = Make("Import folder…", "importfolder", () => Pick(false), changes: true);
        var check = Make("Check for updates", "updates", () => Change("updates"));
        Add(Row(file, folder, check));
        primary = file;
        if (note != null) Add(Words(note, 13, true, margin: new Thickness(2, 0, 0, 8)));
        if (installedError != null) DrawError(installedError, "retryinstalled", LoadInstalled);
        var mods = (installed?.Mods ?? []).OrderBy(m => m.Order).ToList();
        if (mods.Count == 0)
        {
            if (installedLoading) Add(Words("Loading your mods…", 16, true, margin: new Thickness(4, 10, 0, 0)));
            else if (installedError == null)
            {
                var find = Make("Find mods", "find", () => SwitchTab(-1), true);
                primary = find;
                Add(Box(Stack(Words("No mods yet", 19, bold: true),
                    Words("Find one on GameBanana, or drop a ZIP, RAR, 7z file or a folder onto this window.", 13, true, margin: new Thickness(0, 6, 0, 12)), Row(find))));
            }
            return;
        }
        foreach (var conflict in installed?.Conflicts ?? []) DrawConflict(conflict, mods);
        Add(Words("Lower in the list wins when two mods change the same file.", 12, true, margin: new Thickness(2, 0, 0, 6)));
        for (var i = 0; i < mods.Count; i++) Add(RowFor(mods[i], i, mods.Count));
    }

    void Pick(bool file)
    {
        var title = file ? "Choose a mod to import" : "Choose a mod folder to import";
        var chosen = window.ByController ? PadPicker.Choose(window, title, file, null, "*.zip", "*.rar", "*.7z")
            : Dialog(title, file, "Mod archives (*.zip;*.rar;*.7z)|*.zip;*.rar;*.7z|All files|*.*");
        if (chosen != null) Import(chosen);
    }

    void DrawConflict(ModConflict conflict, List<InstalledMod> mods)
    {
        var involved = (conflict.Mods ?? []).Select(id => mods.FirstOrDefault(m => m.Id == id)).OfType<InstalledMod>().ToList();
        if (involved.Count < 2) return;
        var winner = involved.FirstOrDefault(m => m.Id == conflict.Winner);
        var box = Stack(Words($"{string.Join(" and ", involved.Select(m => Named(m.Name)))} change the same {(conflict.Files == 1 ? "file" : conflict.Files + " files")}.", bold: true),
            Words(winner == null ? "" : $"{Named(winner.Name)} wins now.", 13, true, margin: new Thickness(0, 2, 0, 0)),
            Words(string.Join("\n", (conflict.Examples ?? []).Take(3)), 12, true, margin: new Thickness(0, 2, 0, 8)));
        var buttons = new WrapPanel();
        foreach (var mod in involved.Where(m => m != winner))
        {
            var mine = mod;
            var over = winner ?? involved.First(m => m != mine);
            buttons.Children.Add(Make($"Let {Named(mod.Name)} win", $"prefer:{mod.Id}:{over.Id}", () => Change("prefer", "--mod", mine.Id, "--over", over.Id), changes: true));
        }
        box.Children.Add(buttons);
        var panel = Box(box);
        panel.BorderBrush = Brush("#B46A12");
        Add(panel);
    }

    Border RowFor(InstalledMod mod, int index, int count)
    {
        var toggle = new CheckBox
        {
            Tag = "toggle:" + mod.Id, IsChecked = mod.Enabled, Content = Words(mod.Enabled ? "On" : "Off", 13),
            Foreground = Brush("#F6F8FB"), VerticalAlignment = VerticalAlignment.Center, Width = 58, Margin = new Thickness(0, 0, 10, 0),
        };
        System.Windows.Automation.AutomationProperties.SetName(toggle, "Use " + Named(mod.Name));
        toggle.Click += (_, _) =>
        {
            var on = toggle.IsChecked == true;
            if (on && mod.Status is "partial" or "failed" && Prompt.Show(window,
                    "Parts of this mod could not be converted. Turn it on anyway?", buttons: MessageBoxButton.YesNo) != MessageBoxResult.Yes)
            {
                toggle.IsChecked = false;
                return;
            }
            Change(on ? "enable" : "disable", "--mod", mod.Id);
        };
        actions.Add(toggle);
        var words = Stack(Words(Named(mod.Name), 15, bold: true),
            Words(Joined(mod.Author, mod.Version, Status(mod), Origin(mod.Origin), mod.Online == "gameplay" ? "Changes gameplay" : null,
                mod.Update != null ? "Update available" : null), 12, mod.Status == "ready" && mod.Update == null));
        var buttons = new WrapPanel { VerticalAlignment = VerticalAlignment.Center };
        if (mod.Update is { } update && mod.GbId is { } gb)
            buttons.Children.Add(Make("Update", "update:" + mod.Id, () => Install(gb, update.File > 0 ? update.File : null, Named(mod.Name), mod.Id), changes: true));
        buttons.Children.Add(Make("Details", "details:" + mod.Id, () => OpenInstalled(mod)));
        // (the ends stay focusable and do nothing, so focus never drops from a button that has just moved a mod there)
        void Move(int to)
        {
            if (to >= 0 && to < count) Change("move", "--mod", mod.Id, "--to", to.ToString(CultureInfo.InvariantCulture));
        }
        var up = Make("▲", "up:" + mod.Id, () => Move(index - 1), changes: true);
        var down = Make("▼", "down:" + mod.Id, () => Move(index + 1), changes: true);
        System.Windows.Automation.AutomationProperties.SetName(up, "Move up");
        System.Windows.Automation.AutomationProperties.SetName(down, "Move down");
        if (index == 0) up.Opacity = .35;
        if (index == count - 1) down.Opacity = .35;
        buttons.Children.Add(up);
        buttons.Children.Add(down);
        buttons.Children.Add(Make("Remove", "remove:" + mod.Id, () => Remove(mod), changes: true));
        foreach (FrameworkElement button in buttons.Children) button.Margin = new Thickness(6, 3, 0, 3);

        var row = new Grid();
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        row.ColumnDefinitions.Add(new ColumnDefinition());
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        row.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        row.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        row.Children.Add(toggle);
        Grid.SetColumn(words, 1);
        row.Children.Add(words);
        if (Wide < 760)
        {
            Grid.SetRow(buttons, 1);
            Grid.SetColumnSpan(buttons, 3);
            buttons.HorizontalAlignment = HorizontalAlignment.Right;
        }
        else Grid.SetColumn(buttons, 2);
        row.Children.Add(buttons);
        return new Border
        {
            Child = row, Background = Brush("#2D2D30"), BorderBrush = Brush("#46464B"), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(10), Padding = new Thickness(12, 7, 10, 7), Margin = new Thickness(0, 0, 0, 7),
        };
    }

    void Remove(InstalledMod mod)
    {
        if (Prompt.Show(window, $"Remove {Named(mod.Name)}? Its files are deleted from the game folder.", "Remove mod",
                MessageBoxButton.YesNo, MessageBoxImage.Warning) != MessageBoxResult.Yes) return;
        if (openedInstalled == mod.Id) openedInstalled = null;
        Change("remove", "--mod", mod.Id);
    }

    async void OpenInstalled(InstalledMod mod)
    {
        openedInstalled = mod.Id;
        licence = null;
        Scroller.ScrollToTop();
        Render();
        if (mod.GbId is not { } gb || backend == null) return;
        try
        {
            var found = await Info(gb, CancellationToken.None);
            if (openedInstalled != mod.Id) return;
            licence = found;
            if (job == null && Tab == 1) Render();
        }
        catch (Exception e) when (Expected(e)) { }   // (offline: the page says where the license is)
    }

    void DrawInstalledMod(InstalledMod mod)
    {
        Add(Words(Named(mod.Name), 24, bold: true));
        Add(Words(Joined("by " + (mod.Author ?? "unknown"), mod.Version == null ? null : "Version " + mod.Version, Status(mod), mod.Enabled ? "On" : "Off",
            Origin(mod.Origin), mod.Online == "gameplay" ? "Changes gameplay" : mod.Online == "cosmetic" ? "Looks only" : null,
            Count(mod.Files) + " files", Size(mod.Size)), 13, true, margin: new Thickness(0, 2, 0, 10)));
        var back = Make("Installed list", "tolist", () => GoBack(), true);
        primary = back;
        var bar = Row(back);
        if (Web(mod.Url) is { } url) bar.Children.Add(Make("Open on GameBanana", "web", () => Browse(url)));
        if (mod.Status == "needs_build") bar.Children.Add(Make("Rebuild now", "rebuild", window.RebuildForMods, changes: true));
        bar.Children.Add(Make("Remove", "remove:" + mod.Id, () => Remove(mod), changes: true));
        Add(bar);
        if (mod.Picture != null)
        {
            var image = new Image { MaxHeight = 220, HorizontalAlignment = HorizontalAlignment.Left, Margin = new Thickness(0, 0, 0, 10) };
            Add(image);
            _ = ShowFile(image, mod.Picture);
        }
        Add(Box(Stack(Words("REPORT", 12, bold: true), Words(mod.Report?.Summary ?? "No report.", margin: new Thickness(0, 6, 0, 0)),
            Words($"{mod.Report?.Converted ?? 0} converted  ·  {mod.Report?.Copied ?? 0} copied  ·  {mod.Report?.Skipped ?? 0} skipped", 12, true, margin: new Thickness(0, 4, 0, 0)))));
        if (ReportBox(mod.Report, false) is { } report) Add(report);
        Add(Box(Stack(Words("LICENSE", 12, bold: true), Words(
            !string.IsNullOrWhiteSpace(licence?.License) ? licence!.License :
            mod.GbId == null ? "Imported from your own files: see the license that came with them." : "See the mod's GameBanana page.", margin: new Thickness(0, 6, 0, 0)))));
    }

    static async Task ShowFile(Image image, string path) => image.Source = await Decode(path, 600);
}
