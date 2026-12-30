using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Threading;
using System.Windows.Media;
using Microsoft.Win32;

namespace WondershotBuilder;

/// The status under a HOME tile.
sealed class Step : INotifyPropertyChanged
{
    string sub;
    public Step(string sub) { this.sub = sub; }
    public string Sub { get => sub; set { sub = value; Raise(nameof(Sub)); } }
    public event PropertyChangedEventHandler? PropertyChanged;
    void Raise(string name) => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(name));
}

public partial class MainWindow : Window
{
    sealed record Settings(string? Game, string? Out, bool Copy = false, bool PortableWorkspace = true, string? Files = null, bool Dlss310916 = false, bool Fsr4Sdk240 = false, bool XessSdk20268 = false, bool Dlssd310916 = false, bool Dlssg21416 = false, bool FsrFg240 = false);
    string? pickedFiles;   // the game-files card the player clicked; null: the install's own choice, else the .nup in place

    const string WorkspaceDirectory = "build-workspace";
    static readonly string SettingsPath = Path.Combine(AppContext.BaseDirectory, "settings.json");
    static readonly string LegacySettingsPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "WondershotBuilder", "settings.json");
    static readonly string LogsDir = Path.Combine(AppContext.BaseDirectory, "logs");

    readonly Tools? tools = Tools.Find();
    readonly ObservableCollection<Step> steps = new()
    {
        new Step("Choose your copy"),
        new Step("Compiler and libraries"),
        new Step("Recompile the game"),
        new Step("Build first"),
    };
    readonly StringBuilder log = new();
    StreamWriter? logFile;   // (every build's lines, as they come: a logs folder beside the Builder, one build-<time>.log each)
    string? logPath;
    Runner? runner, checker;
    string? game;
    string outDir;
    bool gameOk, building;
    bool relinkReady;     // (the chosen .nup is the one this install was built from, and the install has lost track of its own)
    bool relinkOffered;   // (the big button says Relink: nothing is built)
    string? relinkTried;  // (the install folder whose own .nup was looked for inside it already: once each)
    bool upToDate;   // (the install folder already holds what a build would make: the big button is Play)
    bool rrOnly;     // (only Ray Reconstruction differs from the install: its runtime is added or removed, nothing is built)
    string? builtFolder;
    string? buildWarning;   // (a step that did not finish but left a working game: "@@warn <text>", shown on the Done page)
    string? updateTag, updateUrl;   // (a newer release of the port than this install: its tag and its sources on GitHub)
    string? builderUpdateTag;
    bool updatingBuilder, uiReady, chooseMissingNup;
    string view = "home";
    Button? homeFocus;
    Control? pageEntry;   // (where the page shown now starts: Down from Back goes there)
    bool initialSizing = true;
    bool compactSetup;
    static readonly string AlertPath = Path.Combine(AppContext.BaseDirectory, "last-update-alert.txt");
    string? alerted;
    bool checkSucceeded;
    readonly Stack<(string Page, Control? Opener)> history = new();

    public MainWindow()
    {
        InitializeComponent();
        ModsView.Attach(this);
        HomeTiles.DataContext = steps;
        VersionText.Text = AppVersion();
        ToolsStatus.Text = tools == null ? "Build tools were not found." : "Build tools found";
        ToolsLocation.Text = tools?.Root ?? "Keep the Windows Builder beside its tools folder.";
        outDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Games", "Wondershot");
        try
        {
            var path = File.Exists(SettingsPath) ? SettingsPath : LegacySettingsPath;
            if (File.Exists(path) && JsonSerializer.Deserialize<Settings>(File.ReadAllText(path)) is { } s)
            {
                if (!string.IsNullOrWhiteSpace(s.Out)) outDir = s.Out;
                pickedFiles = s.Files ?? (s.Copy ? "copy" : null);
                if (pickedFiles == "copy") FilesCopy.IsChecked = true;
                PortableWorkspace.IsChecked = s.PortableWorkspace;
                Dlss.IsChecked = s.Dlss310916;
                Dlssd.IsChecked = s.Dlss310916 && s.Dlssd310916;
                Dlssg.IsChecked = s.Dlss310916 && s.Dlssg21416;
                Fsr4.IsChecked = s.Fsr4Sdk240;
                FsrFg.IsChecked = s.Fsr4Sdk240 && s.FsrFg240;
                Xess.IsChecked = s.XessSdk20268;

                if (!string.IsNullOrWhiteSpace(s.Game) && (Directory.Exists(s.Game) || File.Exists(s.Game))) game = s.Game;
            }
        }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { }
        OutText.Text = outDir;
        try { alerted = File.ReadAllText(AlertPath); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
        uiReady = true;
        RefreshWorkspacePath();
        DragOver += (_, e) =>
        {
            var ok = !building && !updatingBuilder && e.Data.GetDataPresent(DataFormats.FileDrop);
            e.Effects = ok ? DragDropEffects.Copy : DragDropEffects.None;
            if (ok && view != "mods") DropGlow.BorderBrush = (Brush)FindResource("FocusBrush");
            else DropGlow.ClearValue(Border.BorderBrushProperty);
            e.Handled = true;
        };
        DragLeave += (_, _) => DropGlow.ClearValue(Border.BorderBrushProperty);
        Drop += OnDrop;
        if (tools == null) SetStatus(2, "The build tools were not found next to this program.");
        else if (game != null) UseGame(game);
        RefreshInstalled();
        homeFocus = ReadStamp(outDir) == null ? GameTile : InstallTile;
        Closed += (_, _) => controller?.Dispose();
        var handoff = TakeHandoff();
        Loaded += (_, _) =>
        {
            Page("home");
            StartController();
            if (handoff != null) Resume(handoff);
            else CheckForUpdate();
        };
    }

    static string AppVersion()
    {
        try
        {
            var version = File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "builder_version.txt")).Trim();
            if (version.Length > 0) return version;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
        return typeof(MainWindow).Assembly.GetName().Version?.ToString(3) ?? "";
    }

    // ---- the window ----
    [StructLayout(LayoutKind.Sequential)]
    struct MonitorInfo
    {
        public int Size, MonitorLeft, MonitorTop, MonitorRight, MonitorBottom;
        public int WorkLeft, WorkTop, WorkRight, WorkBottom, Flags;
    }

    [DllImport("user32.dll")]
    static extern IntPtr MonitorFromWindow(IntPtr hwnd, uint flags);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);

    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);

    void Window_SourceInitialized(object? sender, EventArgs e)
    {
        var hwnd = new WindowInteropHelper(this).Handle;
        var dark = 1;
        _ = DwmSetWindowAttribute(hwnd, 20, ref dark, sizeof(int));
        FitDisplay(VisualTreeHelper.GetDpi(this));
        initialSizing = false;
    }

    protected override void OnDpiChanged(DpiScale oldDpi, DpiScale newDpi)
    {
        base.OnDpiChanged(oldDpi, newDpi);
        FitDisplay(newDpi);
    }

    void FitDisplay(DpiScale dpi)
    {
        var info = new MonitorInfo { Size = Marshal.SizeOf<MonitorInfo>() };
        if (!GetMonitorInfo(MonitorFromWindow(new WindowInteropHelper(this).Handle, 2), ref info)) return;
        var width = (info.WorkRight - info.WorkLeft) / dpi.DpiScaleX;
        var height = (info.WorkBottom - info.WorkTop) / dpi.DpiScaleY;
        MinWidth = Math.Min(640, width);
        MinHeight = Math.Min(440, height);
        if (!initialSizing) return;
        Width = Math.Min(1440, width);
        Height = Math.Min(900, height);
    }

    void Window_Closing(object? sender, CancelEventArgs e)
    {
        e.Cancel = updatingBuilder || building &&
            Prompt.Show(this, "The build is still running. Stop it and close?", "Wondershot Builder", MessageBoxButton.YesNo, MessageBoxImage.Question) != MessageBoxResult.Yes;
        if (!e.Cancel && ModsView.Installing)
            e.Cancel = Prompt.Show(this, "A mod is being installed. Stop it and close?", buttons: MessageBoxButton.YesNo) != MessageBoxResult.Yes;
        if (e.Cancel) return;
        ModsView.Shutdown();
        runner?.Cancel();
        checker?.Cancel();
    }

    void Body_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        var compact = ActualHeight < 630 || ActualWidth < 800;
        HeaderRow.Height = new GridLength(compact ? 56 : 73);
        FooterRow.Height = new GridLength(compact ? 37 : 53);
        WindowLayout.Margin = new Thickness(compact ? 20 : 36, 0, compact ? 20 : 36, 0);
        SetupContent.Width = Math.Clamp(e.NewSize.Width, 590, 910);
        compactSetup = e.NewSize.Height < 438;
        LayoutGameFields();
    }

    void LayoutGameFields()
    {
        GameSourceFields.Visibility = Visible(view != "files");
        GameModeFields.Visibility = Visible(view == "files" || !compactSetup);
        SourceBackButton.Visibility = Visible(view == "files");
        ModesNextButton.Visibility = Visible(view == "game" && compactSetup);
        ToolsNextButton.Visibility = Visible(view == "files" || !compactSetup);
    }

    void Home_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        var size = e.NewSize;
        var edge = Math.Max(0, Math.Min(286, Math.Min(size.Width / 4, size.Height - 170)));
        HomeTiles.Width = edge * 4;
        HomeTiles.Height = edge - 12 + 58;
    }

    void Window_PreviewKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.Tab && Keyboard.Modifiers.HasFlag(ModifierKeys.Control) && view == "mods")
        {
            ModsView.SwitchTab(Keyboard.Modifiers.HasFlag(ModifierKeys.Shift) ? -1 : 1);
            e.Handled = true;
            return;
        }
        if (e.Key == Key.Enter && Keyboard.FocusedElement is ComboBox box && !box.IsDropDownOpen)
        {
            box.IsDropDownOpen = true;
            e.Handled = true;
            return;
        }
        if (e.Key != Key.Escape || building || updatingBuilder || view == "home") return;
        if (WorkspaceChoice.IsDropDownOpen) return;
        if (!e.IsRepeat) Back();
        e.Handled = true;
    }

    void Tile_Click(object sender, RoutedEventArgs e)
    {
        if (building || updatingBuilder || sender is not Button { Tag: string target } tile) return;
        if (view == "home") homeFocus = tile == UpdateAlert ? DockUpdate : tile;
        if (tile == SourceBackButton) Back();
        else Page(target, tile == UpdateAlert ? DockUpdate : tile);
    }

    void Home_Click(object sender, RoutedEventArgs e) => Back();

    void Back()
    {
        if (building || updatingBuilder || waiting != null || view == "home") return;
        if (view == "mods" && ModsView.GoBack()) return;
        if (view == "error") currentUpdate = null;
        var (page, control) = history.TryPop(out var entry) ? entry : ("home", homeFocus);
        Page(page, control, true);
    }

    void WorkspaceChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!uiReady) return;
        if (PortableWorkspace.IsChecked == (WorkspaceChoice.SelectedIndex == 0)) return;
        PortableWorkspace.IsChecked = WorkspaceChoice.SelectedIndex == 0;
        RefreshWorkspacePath();
        SaveSettings();
    }

    // ---- the game ----
    void OnDrop(object sender, DragEventArgs e)
    {
        DropGlow.ClearValue(Border.BorderBrushProperty);
        if (building || updatingBuilder || e.Data.GetData(DataFormats.FileDrop) is not string[] files || files.Length == 0) return;
        if (view == "mods") { ModsView.Import(files[0]); return; }
        UseGame(files[0]);
        Page("game");
    }

    void ChooseFolder_Click(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFolderDialog { Title = "Choose the folder with your game's exefs and romfs" };
        var chosen = controllerClick ? PadPicker.Choose(this, dialog.Title, false, game) :
            dialog.ShowDialog(this) == true ? dialog.FolderName : null;
        if (chosen != null) UseGame(chosen);
    }

    void ChooseNup_Click(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFileDialog { Title = "Choose your game's .nup file", Filter = "Nintendo Switch 2 update package (*.nup)|*.nup|All files|*.*" };
        var chosen = controllerClick ? PadPicker.Choose(this, dialog.Title, true, game) :
            dialog.ShowDialog(this) == true ? dialog.FileName : null;
        if (chosen != null) UseGame(chosen);
    }

    void UseGame(string path)
    {
        ChooseFiles(path);
        game = path;
        gameOk = false;
        relinkReady = false;
        RefreshBuildButton();
        DropTitle.Text = Path.GetFileName(path.TrimEnd('\\', '/')) is { Length: > 0 } n ? n : path;
        DropTitle.ToolTip = path;
        DropSub.Text = Directory.Exists(path) ? "Game folder" : "Game file";
        SetStatus(0, "Checking your game…");
        steps[0].Sub = "Checking…";
        if (tools == null) return;
        checker?.Cancel();
        var mine = checker = new Runner(tools, ["--check", "--game", path]);
        string? verdict = null;
        mine.Line += line =>
        {
            if (line.StartsWith("@@check ")) verdict = line[8..];
        };
        mine.Finished += why => Dispatcher.Invoke(() =>
        {
            if (mine != checker || why == "cancelled") return;
            checker = null;
            if (verdict != null && verdict.StartsWith("ok "))
            {
                gameOk = true;
                SetStatus(1, verdict[3..]);
                steps[0].Sub = "Found";
                CheckRelink(path);
            }
            else
            {
                SetStatus(2, verdict != null && verdict.StartsWith("bad ") ? verdict[4..] : why ?? "This isn't the game.");
                steps[0].Sub = "Choose your copy";
            }
            RefreshBuildButton();
            if (waiting != null) Resume(waiting);
        });
        mine.Start();
    }

    /// A direct-read install that has lost its .nup (the folder or the .nup moved, and the index names a path from before) and the
    /// .nup the player chose: whether it is the very one the install was built from. Then the big button is Relink, not Rebuild
    void CheckRelink(string path)
    {
        relinkReady = false;
        if (tools == null || !IsNup(path) || ReadStamp(outDir) is not { } stamp || stamp.GetValueOrDefault("files") != "direct") return;
        if (StampGame(outDir, stamp) is not { } own || File.Exists(own)) return;   // (its own is there: another .nup means Rebuild)
        var folder = outDir;
        var asker = new Runner(tools, ["--check-relink", "--out", folder, "--game", path]);
        asker.Finished += why => Dispatcher.BeginInvoke(() =>
        {
            if (why == "cancelled" || game != path || outDir != folder) return;
            relinkReady = why == null;
            RefreshBuildButton();
        });
        asker.Start();
    }

    /// An install whose .nup is gone from where it says: the one .nup inside the install that is the very one it was built from
    /// is linked again, without a build. More than one, none or too many files: nothing is chosen for the player
    void FindOwnNup()
    {
        if (tools == null || building || relinkTried == outDir) return;
        relinkTried = outDir;
        var folder = outDir;
        var finder = new Runner(tools, ["--relink", "--out", folder]);
        finder.Finished += why => Dispatcher.BeginInvoke(() =>
        {
            if (why == "cancelled" || outDir != folder) return;
            if (why == null) { RefreshInstalled(); return; }
            if (game == null) SetStatus(2, why.Split('\n')[0]);
        });
        finder.Start();
    }

    void StartRelink()
    {
        if (tools == null || game == null || !relinkOffered || building) return;
        var chosen = game;
        BuildButton.IsEnabled = false;
        BuildHint.Text = "Linking your .nup…";
        var linker = new Runner(tools, ["--relink", "--out", outDir, "--game", chosen]);
        linker.Finished += why => Dispatcher.BeginInvoke(() =>
        {
            if (why == null)
            {
                relinkReady = false;
                RefreshInstalled();
                SetStatus(1, "Linked. Wondershot reads its files from your .nup again; nothing was built.");
            }
            else Prompt.Show(this, why, "Wondershot Builder", MessageBoxButton.OK, MessageBoxImage.Warning);
            RefreshBuildButton();
        });
        linker.Start();
    }

    /// 0 waiting, 1 good, 2 problem
    void SetStatus(int kind, string text)
    {
        StatusText.Text = text;
        if (kind == 2) steps[0].Sub = "Check your game";
        StatusDot.Fill = new SolidColorBrush(kind == 1 ? Color.FromRgb(0x4C, 0xB8, 0x80) : kind == 2 ? Color.FromRgb(0xE0, 0x5A, 0x64) : Color.FromRgb(0x7C, 0x8A, 0xA0));
        StatusIcon.Data = Geometry.Parse(kind == 1 ? "M0,6 L4,10 L11,1" : kind == 2 ? "M1,1 L10,10 M10,1 L1,10" : "M1,5.5 L10,5.5");
        StatusPill.BorderBrush = new SolidColorBrush(kind == 1 ? Color.FromArgb(0xB0, 0x9A, 0xF0, 0xC0) : kind == 2 ? Color.FromArgb(0xB0, 0xFF, 0x9A, 0xA2) : Color.FromArgb(0x38, 0xFF, 0xFF, 0xFF));
    }

    void ChangeOut_Click(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFolderDialog { Title = "Choose where Wondershot goes" };
        var chosen = controllerClick ? PadPicker.Choose(this, dialog.Title, false, outDir) :
            dialog.ShowDialog(this) == true ? dialog.FolderName : null;
        if (chosen == null) return;
        var before = outDir;
        try { outDir = InstallFolder(chosen); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Prompt.Show(this, ex.Message);
            return;
        }
        OutText.Text = outDir;
        RefreshWorkspacePath();
        // A direct-read install keeps its choice, and one holding its own .nup (moved, or copied) builds from that .nup
        if (ReadStamp(outDir) is { } stamp && stamp.GetValueOrDefault("files") == "direct")
        {
            var own = StampGame(outDir, stamp);
            pickedFiles = null;
            if (own != null && File.Exists(own) && (game == null || !File.Exists(game) || Inside(game, before)))
                UseGame(own);
        }
        if (game != null) ChooseFiles(game);
        RefreshInstalled();
    }

    static bool IsNup(string path) => path.EndsWith(".nup", StringComparison.OrdinalIgnoreCase) && !Directory.Exists(path);

    /// A .nup is read in place unless the player or the install in this folder chose otherwise. Reading it needs a .nup:
    /// with an extracted folder the choice is linking, as before
    void ChooseFiles(string path)
    {
        FilesDirect.IsEnabled = IsNup(path);
        var choice = pickedFiles ?? ReadStamp(outDir)?.GetValueOrDefault("files") ?? "direct";
        if (choice == "direct" && !FilesDirect.IsEnabled) choice = "link";
        (choice == "direct" ? FilesDirect : choice == "copy" ? FilesCopy : FilesLink).IsChecked = true;
    }

    void FilesChoice_Click(object sender, RoutedEventArgs e)
    {
        pickedFiles = FilesChoice();
        SaveSettings();
    }

    string FilesChoice() => FilesDirect.IsChecked == true ? "direct" : FilesCopy.IsChecked == true ? "copy" : "link";

    /// The game an install was built from: a direct-read one names a .nup inside it relative to its own folder
    static string? StampGame(string folder, Dictionary<string, string> stamp)
    {
        if (stamp.GetValueOrDefault("game") is not { Length: > 0 } from) return null;
        try { return Path.GetFullPath(from, Path.GetFullPath(folder)); }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or PathTooLongException) { return null; }
    }

    static bool Inside(string path, string folder)
    {
        var relative = Path.GetRelativePath(folder, path);
        return !Path.IsPathRooted(relative) && relative != ".." && !relative.StartsWith(".." + Path.DirectorySeparatorChar);
    }

    string InstallFolder(string selected)
    {
        if (!Directory.Exists(selected) || File.Exists(Path.Combine(selected, "wonder.exe"))) return selected;
        // A first build may have stopped after creating its workspace. Reuse that install folder on retry.
        var workspace = Path.Combine(selected, WorkspaceDirectory);
        if (Directory.EnumerateFileSystemEntries(selected).Any(entry =>
            (!string.Equals(entry, workspace, StringComparison.OrdinalIgnoreCase) || !Directory.Exists(entry))
            // (the game's own .nup, put into the folder first so that both can be moved together: chosen already, or not yet.
            // A .nup alone is no clutter: putting it in a folder is how a player says the install goes there)
            && !(File.Exists(entry) && IsNup(entry))
            && !(game != null && IsNup(game) && (SamePath(entry, game) || (Directory.Exists(entry) && Inside(game, entry))))))
            return Path.Combine(selected, "Wondershot");
        return selected;
    }

    string BuildWorkspace() => Path.Combine(
        PortableWorkspace.IsChecked == true ? outDir : AppContext.BaseDirectory, WorkspaceDirectory);

    void RefreshWorkspacePath()
    {
        var path = BuildWorkspace();
        WorkspaceChoice.SelectedIndex = PortableWorkspace.IsChecked == true ? 0 : 1;
        WorkspaceText.Text = path;
        WorkspaceText.ToolTip = path;
    }

    void PortableWorkspace_Click(object sender, RoutedEventArgs e)
    {
        RefreshWorkspacePath();
        SaveSettings();
    }

    async void DeleteCache_Click(object sender, RoutedEventArgs e)
    {
        if (building || updatingBuilder) return;
        var workspace = BuildWorkspace();
        var cache = Path.Combine(workspace, "sa");
        if (!Directory.Exists(cache))
        {
            Prompt.Show(this, "There is no build cache in the selected workspace.", "Wondershot Builder");
            return;
        }
        if (Prompt.Show(this, $"Delete the compiled build cache here?\n\n{cache}\n\nThe next build will take longer. Extracted game files and saves are kept.",
                            "Delete build cache", MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes)
            return;

        DeleteCacheButton.IsEnabled = false;
        try
        {
            await Task.Run(() =>
            {
                if ((File.GetAttributes(workspace) & FileAttributes.ReparsePoint) != 0 ||
                    (File.GetAttributes(cache) & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("The workspace or cache is a link. Choose a workspace stored in a regular folder.");
                Directory.Delete(cache, recursive: true);
            });
            Prompt.Show(this, "Build cache deleted.", "Wondershot Builder");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Prompt.Show(this, "Could not delete the build cache. " + ex.Message, "Wondershot Builder");
        }
        finally { DeleteCacheButton.IsEnabled = true; }
    }

    void SaveSettings()
    {
        try
        {
            File.WriteAllText(SettingsPath, JsonSerializer.Serialize(new Settings(
                game, outDir, FilesCopy.IsChecked == true, PortableWorkspace.IsChecked == true, pickedFiles, Dlss.IsChecked == true, Fsr4.IsChecked == true, Xess.IsChecked == true, Dlssd.IsChecked == true,
                Dlssg.IsChecked == true, FsrFg.IsChecked == true)));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
    }

    // ---- the build ----
    void Page(string which, Control? opener = null, bool returning = false)
    {
        if (!returning && view != which && view is not ("build" or "error"))
            history.Push((view, opener ?? Keyboard.FocusedElement as Control));
        if (which == "home") history.Clear();
        else UpdateAlert.Visibility = Visibility.Collapsed;
        SettingsButton.Visibility = Visible(which == "home");
        UsersButton.Visibility = Visible(which == "home" && HasInstall);
        if (which != "settings") WorkspaceChoice.IsDropDownOpen = false;
        view = which;
        HomeButton.Visibility = which == "home" || building || updatingBuilder ? Visibility.Collapsed : Visibility.Visible;
        HomePage.Visibility = Visible(which == "home");
        SetupPage.Visibility = Visible(which is "game" or "files" or "tools" or "prepare" or "install" or "update" or "advanced" or "settings");
        BuildPage.Visibility = Visible(which == "build");
        ErrorPage.Visibility = Visible(which == "error");
        ModsView.Visibility = Visible(which == "mods");
        if (which == "mods") ModsView.Open();
        GameFields.Visibility = Visible(which is "game" or "files");
        LayoutGameFields();
        ToolFields.Visibility = Visible(which is "tools" or "settings");
        WorkspacePanel.Visibility = Visible(which == "settings");
        WorkspaceCard.Visibility = Visible(which == "tools");
        BuildFields.Visibility = Visible(which == "prepare");
        InstallFields.Visibility = Visible(which == "install");
        UpdateFields.Visibility = Visible(which is "update" or "advanced");
        UpdateSummary.Visibility = Visible(which == "update");
        AdvancedFields.Visibility = Visible(which == "advanced");
        SetupTitle.Text = which switch
        {
            "game" => "Your Game", "files" => "Your Game · Files", "tools" => "Build Tools", "prepare" => "Build",
            "advanced" => "Advanced updates", "settings" => "Settings", "install" => "Play", "update" => "Update", _ => "",
        };
        Control focus = which switch
        {
            "home" => homeFocus ?? GameTile, "game" => ChooseGameFolder, "files" => FilesLink,
            "update" => PrimaryUpdate.Visibility == Visibility.Visible ? PrimaryUpdate : AdvancedButton,
            "advanced" when GameUpdateButton.Visibility == Visibility.Visible => GameUpdateButton,
            "advanced" when BuilderUpdateButton.Visibility == Visibility.Visible => BuilderUpdateButton,
            "settings" => WorkspaceChoice, "tools" => Dlss,
            "prepare" when BuildButton.IsEnabled => BuildButton,
            "build" when building => CancelButton, "build" => ReadyPlay,
            // never open on Back when the page has something to do
            "prepare" => SourceButton,
            "install" => InstalledStrip.Visibility == Visibility.Visible ? InstalledPlay : GoToBuild,
            "error" => RetryGame.Visibility == Visibility.Visible ? RetryGame : BackToBuildButton,
            "mods" => ModsView.Entry,
            _ => HomeButton,
        };
        if (which == "home") RefreshBuildButton();
        if (controller != null) controller.Building = building;
        controller?.ReleaseFirst();
        Motion.Enter(Body);
        if (returning && opener is { IsEnabled: true, Visibility: Visibility.Visible }) focus = opener;
        pageEntry = focus;
        Body.UpdateLayout();
        if (returning && opener is { IsEnabled: true, Visibility: Visibility.Visible }) pageEntry = null;
        if (!focus.Focus()) HomeButton.Focus();
    }

    // ---- what the Mods page asks of the window ----
    internal Tools? ModsTools => tools;
    internal string InstallDir => outDir;
    internal bool HasInstall => ReadStamp(outDir) != null;
    internal bool ByController => controllerClick;
    internal void GoTo(string page) => Page(page);
    internal void RebuildForMods()
    {
        if (game != null && gameOk) Rebuild();
        else Page("game");
    }

    static Visibility Visible(bool show) => show ? Visibility.Visible : Visibility.Collapsed;

    void BackToBuild()
    {
        currentUpdate = null;
        steps[1].Sub = tools == null ? "Tools missing" : "Compiler and libraries";
        RefreshBuildButton();
        Page("prepare");
    }

    void OpenNvidiaLicense(object sender, RoutedEventArgs e)
    {
        const string url = "https://github.com/NVIDIA/DLSS/blob/9981c6350dc58c0ce21f024fd65e31e851c31689/LICENSE.txt";
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
        catch (Win32Exception) { Prompt.Show(this, url); }
    }

    void OpenIntelLicense(object sender, RoutedEventArgs e)
    {
        const string url = "https://github.com/intel/xess/blob/de0fb9c1c510661c571164e1418ceca8101dab69/LICENSE.txt";
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
        catch (Win32Exception) { Prompt.Show(this, url); }
    }

    void OpenAmdLicense(object sender, RoutedEventArgs e)
    {
        const string url = "https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/blob/7539ae8b6568ad29ed78a753404351daf3b5cca7/Kits/FidelityFX/docs/license.md";
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
        catch (Win32Exception) { Prompt.Show(this, url); }
    }

    void OpenStreamlineLicense(object sender, RoutedEventArgs e)
    {
        const string url = "https://github.com/NVIDIA-RTX/Streamline/blob/v2.14.16/license.txt";
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
        catch (Win32Exception) { Prompt.Show(this, url); }
    }

    // (Ray Reconstruction and Frame Generation need DLSS: checking one checks DLSS, whose text beside it is the licence
    // accepted; AMD's frame generation DLL goes with FSR 4 the same way, under the same licence)
    void Dlssg_Click(object sender, RoutedEventArgs e)
    {
        if (Dlssg.IsChecked == true) Dlss.IsChecked = true;
        UpscalerKit_Click(sender, e);
    }

    void Fsr4_Click(object sender, RoutedEventArgs e)
    {
        if (Fsr4.IsChecked != true) FsrFg.IsChecked = false;
        UpscalerKit_Click(sender, e);
    }

    void FsrFg_Click(object sender, RoutedEventArgs e)
    {
        if (FsrFg.IsChecked == true) Fsr4.IsChecked = true;
        UpscalerKit_Click(sender, e);
    }

    void Dlss_Click(object sender, RoutedEventArgs e)
    {
        if (Dlss.IsChecked != true) Dlssd.IsChecked = Dlssg.IsChecked = false;
        UpscalerKit_Click(sender, e);
    }

    void Dlssd_Click(object sender, RoutedEventArgs e)
    {
        if (Dlssd.IsChecked == true) Dlss.IsChecked = true;
        UpscalerKit_Click(sender, e);
    }

    void UpscalerKit_Click(object sender, RoutedEventArgs e)
    {
        SaveSettings();
        RefreshBuildButton();
    }

    void Build_Click(object sender, RoutedEventArgs e)
    {
        if (chooseMissingNup) Page("game");
        else if (relinkOffered) StartRelink();
        else if (upToDate) PlaySetup_Click(sender, e);
        else if (rrOnly) ApplyRayReconstruction();
        else Rebuild();
    }

    /// A build, from the newer release's sources when there is one the tools folder does not have yet
    void Rebuild()
    {
        if (ReadStamp(outDir) != null && updateTag != null && updateUrl != null && Newer(updateTag, ToolsVersion()))
            StartBuild("--update-to", updateTag, "--update-url", updateUrl);
        else StartBuild();
    }

    void FilesChoice_Checked(object sender, RoutedEventArgs e)
    {
        if (uiReady) RefreshBuildButton();
    }

    void StartBuild(params string[] extra)
    {
        if (tools == null || game == null || !gameOk || building || updatingBuilder || !DeleteCacheButton.IsEnabled) return;
        if (currentUpdate == null && !GameClosed()) return;
        var work = BuildWorkspace();
        var args = new List<string> { "--game", game, "--out", outDir, "--work", work, "--game-files", FilesChoice() };
        if (Dlss.IsChecked == true) args.Add("--accept-nvidia-license");
        if (Dlss.IsChecked == true && Dlssd.IsChecked == true) args.Add("--ray-reconstruction");
        if (Xess.IsChecked == true) args.Add("--accept-intel-license");
        if (Fsr4.IsChecked == true) args.Add("--accept-amd-license");
        if (Dlss.IsChecked == true && Dlssg.IsChecked == true) args.Add("--frame-generation");
        if (Fsr4.IsChecked == true && FsrFg.IsChecked == true) args.Add("--fsr-frame-generation");
        args.AddRange(extra);
        Run(args, work);
    }

    void ApplyRayReconstruction()
    {
        if (tools == null || building || updatingBuilder || !DeleteCacheButton.IsEnabled || !GameClosed()) return;
        var args = new List<string> { "--ray-reconstruction-only", "--out", outDir, "--accept-nvidia-license" };
        if (Dlssd.IsChecked == true) args.Add("--ray-reconstruction");
        Run(args, BuildWorkspace());
    }

    void Run(List<string> args, string work)
    {
        SaveSettings();
        log.Clear();
        OpenLogFile(work);
        buildWarning = null;
        builtFolder = null;
        LogBox.Clear();
        Bar.Begin();
        BarPercent.Text = "";
        DoneWarnText.Visibility = ReadyPlay.Visibility = ReadyFolder.Visibility = ReadyAgain.Visibility = Visibility.Collapsed;
        CancelButton.Visibility = Visibility.Visible;
        CancelButton.IsEnabled = true;
        BarEta.Text = "";
        BuildTitle.Text = "Starting…";
        BuildSub.Text = "Getting things ready";
        steps[1].Sub = "Starting…";
        building = true;
        Page("build");
        var mine = runner = new Runner(tools!, args);   // (every caller has checked it)
        mine.Line += line => Dispatcher.BeginInvoke(() => OnLine(line));
        mine.Finished += why => Dispatcher.BeginInvoke(() => OnFinished(why));
        mine.Start();
    }

    /// A file for this build's log, the last ten kept: what a player sends when a build stops
    void OpenLogFile(string work)
    {
        CloseLogFile();
        logPath = null;
        try
        {
            Directory.CreateDirectory(LogsDir);
            foreach (var old in new DirectoryInfo(LogsDir).GetFiles("build-*.log").OrderByDescending(f => f.Name).Skip(9))
                try { old.Delete(); } catch (IOException) { } catch (UnauthorizedAccessException) { }
            logPath = Path.Combine(LogsDir, $"build-{DateTime.Now:yyyyMMdd-HHmmss}.log");
            logFile = new StreamWriter(new FileStream(logPath, FileMode.Create, FileAccess.Write, FileShare.ReadWrite), new UTF8Encoding(false)) { AutoFlush = true };
            logFile.WriteLine($"Wondershot Builder {typeof(MainWindow).Assembly.GetName().Version?.ToString(3)}, {DateTime.Now:s}");
            logFile.WriteLine($"game: {game}");
            logFile.WriteLine($"out: {outDir}");
            logFile.WriteLine($"work: {work}");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { logFile = null; logPath = null; }
    }

    void CloseLogFile()
    {
        try { logFile?.Dispose(); } catch (IOException) { }
        logFile = null;
    }

    void OnLine(string line)
    {
        if (line.StartsWith("@@files "))
        {
            var counts = line.Split(' ');
            if (counts.Length == 3 && int.TryParse(counts[1], out var done) && int.TryParse(counts[2], out var total)
                && done >= 0 && done <= total && total > 0)
                BuildSub.Text = $"{done} of {total} files";
            return;
        }
        log.AppendLine(line);
        try { if (!line.StartsWith("@@progress ") && !line.StartsWith("@@eta ")) logFile?.WriteLine(line); } catch (IOException) { }
        if (line.StartsWith("@@stage "))
        {
            var rest = line[8..];
            var sp = rest.IndexOf(' ');
            var id = sp < 0 ? rest : rest[..sp];
            var text = sp < 0 ? "" : rest[(sp + 1)..];
            BuildTitle.Text = text.Length > 0 ? text : id;
            BarEta.Text = BarPercent.Text = "";
            Bar.AwaitReport();
            BuildSub.Text = id switch
            {
                "update" => "Fetching the new release's sources from GitHub.",
                "tools" => "Checking the compiler and libraries.",
                "dump" => "Reading your game's files. They stay on your PC.",
                "lift" => "Translating the game's code. This is the long part.",
                "compile" => "Compiling it for your PC.",
                "files" => "Placing your game's ROMFS and DLC into the folder, sharing private extracted data where possible.",
                "layer" => "Your dump keeps the Switch 2 Edition's files in its add-on: they go over the romfs in the game folder. Your dump is not changed.",
                "assemble" => "Putting the game folder together.",
                "hdr" => "Preparing HDR overrides from your game.",
                _ => "",
            };
            if (id is "tools" or "update") steps[1].Sub = text;
            else { steps[1].Sub = "Ready"; steps[2].Sub = text; }
        }
        else if (line.StartsWith("@@progress ") && double.TryParse(line[11..], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var p) && double.IsFinite(p))
        {
            Bar.Report(p);
            BarPercent.Text = $"{Math.Floor(Math.Clamp(p, 0, 1) * 100 + 1e-9)}%";
        }
        else if (line.StartsWith("@@eta ") && double.TryParse(line[6..], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var s))
        {
            BarEta.Text = s < 90 ? "about a minute left" : $"about {Math.Round(s / 60)} minutes left";
        }
        else if (line.StartsWith("@@done "))
        {
            builtFolder = line[7..].Trim();
        }
        else if (line.StartsWith("@@warn "))
        {
            buildWarning = line[7..].Trim();
        }
        if (!line.StartsWith("@@progress ") && !line.StartsWith("@@eta "))
        {
            // follow the newest line unless the player has scrolled up to read
            bool follow = LogBox.VerticalOffset + LogBox.ViewportHeight >= LogBox.ExtentHeight - 2;
            LogBox.AppendText(line + Environment.NewLine);
            if (follow) LogBox.ScrollToEnd();
        }
    }

    void OnFinished(string? why)
    {
        building = false;
        if (why == null && currentUpdate is { } plan &&
            (AppVersion() != plan.Builder || ToolsVersion() != plan.Target ||
             ReadStamp(plan.Install)?.GetValueOrDefault("version") != plan.Target ||
             builtFolder != null && !SamePath(plan.Install, builtFolder)))
            why = "The installed versions could not be verified. Retry the game update.";
        if (why == null || why == "cancelled") currentUpdate = null;
        RetryGame.Visibility = Visible(currentUpdate != null);
        try { if (why != null && why != "cancelled") logFile?.WriteLine("-- stopped: " + why); } catch (IOException) { }
        CloseLogFile();
        if (why == "cancelled") { Bar.Stop(); BackToBuild(); return; }
        if (why != null)
        {
            ErrorBox.Text = logPath == null ? why : why + "\n\nThe full log is saved at:\n" + logPath;
            Bar.Stop();
            steps[2].Sub = "Stopped";
            Page("error");
            return;
        }
        builtFolder ??= outDir;
        RefreshInstalled();
        steps[1].Sub = "Ready";
        steps[2].Sub = "Built";
        steps[3].Sub = "Ready";
        BuildTitle.Text = "Ready to play";
        BuildSub.Text = "Wondershot is in " + builtFolder;
        DoneWarnText.Visibility = Visible(!string.IsNullOrEmpty(buildWarning));
        DoneWarnText.Text = buildWarning ?? "";
        BarEta.Text = "";
        BarPercent.Text = "100%";
        Bar.Complete();
        CancelButton.Visibility = Visibility.Collapsed;
        ReadyPlay.Visibility = ReadyFolder.Visibility = ReadyAgain.Visibility = Visibility.Visible;
        Page("build");
    }

    void Cancel_Click(object sender, RoutedEventArgs e)
    {
        Bar.Stop();
        CancelButton.IsEnabled = false;
        BuildTitle.Text = "Stopping…";
        runner?.Cancel();
    }

    void Back_Click(object sender, RoutedEventArgs e) => BackToBuild();
    void Again_Click(object sender, RoutedEventArgs e) => BackToBuild();

    void OpenLogs_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            Directory.CreateDirectory(LogsDir);
            if (logPath != null && File.Exists(logPath)) Process.Start(new ProcessStartInfo("explorer.exe", $"/select,\"{logPath}\"") { UseShellExecute = true });
            else Process.Start(new ProcessStartInfo(LogsDir) { UseShellExecute = true });
        }
        catch (Exception ex) when (ex is IOException or System.ComponentModel.Win32Exception) { }
    }
    void CopyLog_Click(object sender, RoutedEventArgs e)
    {
        try { Clipboard.SetText(ErrorBox.Text + Environment.NewLine + Environment.NewLine + log); } catch (System.Runtime.InteropServices.ExternalException) { }
    }

    // ---- an install that is already there, and a newer release of the port ----
    /// What a Wondershot folder says about itself (wondershot_version.txt, written when it was built): version, built, game
    Dictionary<string, string>? ReadStamp(string folder)
    {
        try
        {
            var path = Path.Combine(folder, "wondershot_version.txt");
            if (!File.Exists(path) || !File.Exists(Path.Combine(folder, "wonder.exe"))) return null;
            var map = new Dictionary<string, string>();
            foreach (var line in File.ReadAllLines(path))
                if (line.IndexOf('=') is var at and > 0) map[line[..at]] = line[(at + 1)..].Trim();
            return map;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return null; }
    }

    /// The install folder holds a Wondershot: say so, and make the big button Play, or Update when a build would change it
    void RefreshInstalled()
    {
        var stamp = ReadStamp(outDir);
        InstalledStrip.Visibility = Visible(stamp != null);
        NoInstall.Visibility = Visible(stamp == null);
        DockSettings.IsEnabled = stamp != null;
        UsersButton.Visibility = Visible(view == "home" && stamp != null);
        steps[3].Sub = stamp == null ? "Build first" : "Installed";
        InstallLocation.Text = outDir;
        if (stamp != null)
        {
            stamp.TryGetValue("version", out var version);
            stamp.TryGetValue("built", out var built);
            InstalledTitle.Text = "Wondershot is installed here";
            InstalledSub.Text = $"Release {(string.IsNullOrEmpty(version) || version == "dev" ? "from source" : version)}" + (string.IsNullOrEmpty(built) ? "" : $" · built {built}");
        }
        RefreshBuildButton();
        // (no game chosen yet: the one this folder was built from, when it is still where it was)
        if (stamp != null && game == null && StampGame(outDir, stamp) is { } g && (Directory.Exists(g) || File.Exists(g)))
        {
            UseGame(g);
        }
        else if (stamp != null && stamp.GetValueOrDefault("files") == "direct" && StampGame(outDir, stamp) is { } lost && !File.Exists(lost))
            FindOwnNup();
    }

    /// Update: the installed release is older than the tools' or than GitHub's newest (the same build, from the game it was made
    /// from, with the compiler's work kept). Rebuild: another game or game-files choice. Otherwise there is nothing to build: Play.
    void RefreshBuildButton()
    {
        var stamp = ReadStamp(outDir);
        var version = stamp?.GetValueOrDefault("version") ?? "";
        var have = ToolsVersion();
        // (a build from source has no release to compare: it can always be built again)
        var outdated = stamp != null && (VersionKey(version) == null || VersionKey(have) == null
                                         || Newer(have, version) || (updateTag != null && Newer(updateTag, version)));
        var changed = stamp != null && !outdated
                      && ((stamp.GetValueOrDefault("dlss") == "1") != (Dlss.IsChecked == true)
                          || (stamp.GetValueOrDefault("xess") == "1") != (Xess.IsChecked == true)
                          || Xess.IsChecked == true && (!File.Exists(Path.Combine(outDir, "libxess.dll"))
                              || !File.Exists(Path.Combine(outDir, "LICENSE-INTEL-XESS-SDK.txt"))
                              || !File.Exists(Path.Combine(outDir, "THIRD-PARTY-INTEL-XESS-SDK.txt")))
                          || (stamp.GetValueOrDefault("fsr4") == "1") != (Fsr4.IsChecked == true)
                          || Fsr4.IsChecked == true && (!File.Exists(Path.Combine(outDir, "amd_fidelityfx_loader_vk.dll"))
                              || !File.Exists(Path.Combine(outDir, "amd_fidelityfx_upscaler_vk.dll"))
                              || !File.Exists(Path.Combine(outDir, "LICENSE-AMD-FSR-SDK.md")))
                          || (stamp.GetValueOrDefault("dlssg") == "1") != (Dlssg.IsChecked == true)
                          || Dlssg.IsChecked == true && (!File.Exists(Path.Combine(outDir, "ngx", "streamline", "sl.interposer.dll"))
                              || !File.Exists(Path.Combine(outDir, "ngx", "streamline", "nvngx_dlssg.dll")))
                          || (stamp.GetValueOrDefault("fsrfg") == "1") != (FsrFg.IsChecked == true)
                          || FsrFg.IsChecked == true
                              && !File.Exists(Path.Combine(outDir, "ngx", "fsr", "amd_fidelityfx_framegeneration_vk.dll"))
                          || (stamp.GetValueOrDefault("files") is { Length: > 0 } files && files != FilesChoice())
                          || (gameOk && game != null && StampGame(outDir, stamp) is { } from && !SamePath(from, game)));
        var rrDiffers = stamp != null && !outdated
                        && ((stamp.GetValueOrDefault("dlssd") == "1") != (Dlssd.IsChecked == true)
                            || Dlssd.IsChecked == true && !File.Exists(Path.Combine(outDir, "ngx", "nvngx_dlssd.dll")));
        rrOnly = rrDiffers && !changed && stamp!.GetValueOrDefault("dlss") == "1";
        changed |= rrDiffers;
        // (the install lost track of its .nup, and the chosen one is the very one it was built from: link it, build nothing)
        relinkOffered = relinkReady && stamp != null && !outdated && gameOk && game != null;
        // (a direct-read install whose .nup is not where it says, and no game chosen: say what to do instead of offering a rebuild)
        var lostNup = stamp != null && !outdated && game == null && stamp.GetValueOrDefault("files") == "direct"
                      && StampGame(outDir, stamp) is { } lostAt && !File.Exists(lostAt);
        upToDate = stamp != null && !outdated && !changed;
        chooseMissingNup = lostNup;

        BuildButton.Content = stamp == null ? "BUILD WONDERSHOT" : outdated ? "UPDATE WONDERSHOT" : relinkOffered ? "RELINK .NUP" : lostNup ? "CHOOSE YOUR .NUP" : rrOnly ? "APPLY CHANGE" : changed ? "REBUILD WONDERSHOT" : "PLAY";
        BuildButton.IsEnabled = upToDate || relinkOffered || (rrOnly && tools != null) || (gameOk && tools != null);
        BuildRequirements.Text = tools == null ? ToolsStatus.Text : !gameOk && !upToDate && !rrOnly
            ? "Choose a supported game dump in Your Game." : "";
        BuildRequirements.Visibility = Visible(BuildRequirements.Text.Length > 0);
        steps[2].Sub = outdated ? "Update available" : relinkOffered ? "Relink your .nup" : changed ? "Rebuild" : upToDate ? "Up to date" : "Recompile the game";
        BuildHint.Text = stamp == null ? "The first build takes a while (your PC recompiles the whole game). After that, just press Play."
                         : outdated ? "Updating builds again from the same game, and only recompiles what changed: it is quick."
                         : relinkOffered ? "This is the .nup Wondershot was built from, but it is not where the install looks. Relink it: nothing is built."
                         : lostNup ? "Wondershot cannot find the .nup it was built from. Choose it above: when it is the same game, it is linked again and nothing is built."
                         : rrOnly ? "Ray Reconstruction is added or removed without building the game again."
                         : changed ? "Your choices differ from this install: rebuild to apply them."
                         : "Wondershot is up to date.";
        StripButton.Visibility = Visible(upToDate && !lostNup);
        StripButton.IsEnabled = gameOk && tools != null;

        var remoteUpdate = updateTag != null && Newer(updateTag, stamp != null ? version : have);
        GameUpdateButton.Visibility = Visible(remoteUpdate || outdated);
        GameUpdateButton.IsEnabled = tools != null;
        GameUpdateButton.Content = stamp == null ? "Build this release" : "Update Wondershot";
        GameUpdateButton.Tag = remoteUpdate;
        GameUpdateStatus.Text = tools == null ? ToolsStatus.Text :
            remoteUpdate ? $"{updateTag} is available." : outdated ? $"Update this install with the current build tools ({have})." :
            stamp == null ? "Build Wondershot to create a game install." : "This game install is up to date.";
        if ((remoteUpdate || outdated) && tools != null && !gameOk)
            GameUpdateStatus.Text += " Choose your game to continue.";
        BuilderUpdateStatus.Text = builderUpdateTag != null ? $"{builderUpdateTag} is available." : "No Builder update is available.";
        RefreshUpdates(version, stamp != null);
        var pending = builderUpdateTag ?? (remoteUpdate ? updateTag :
            stamp != null && VersionKey(version) != null && Newer(have, version) ? have : null);
        if (Environment.GetEnvironmentVariable("RECOMPLAUNCHER") == "1") pending = null;
        UpdateRing.BorderBrush = pending == null ? null : (Brush)FindResource("GreenBrush");
        UpdateLabel.Text = pending == null ? "Update" : "Update available";
        DockUpdate.ToolTip = UpdateLabel.Text;
        if (pending == null) UpdateAlert.Visibility = Visibility.Collapsed;
        else if (checkSucceeded && view == "home" && alerted != pending)
        {
            alerted = pending;
            UpdateAlert.Content = $"Update available · {pending}";
            UpdateAlert.Visibility = Visibility.Visible;
            Motion.Enter(UpdateAlert, true);
            try { File.WriteAllText(AlertPath, pending); }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
        }
    }

    void Rebuild_Click(object sender, RoutedEventArgs e) => Rebuild();

    static bool SamePath(string a, string b)
    {
        try { return string.Equals(Path.TrimEndingDirectorySeparator(Path.GetFullPath(a)), Path.TrimEndingDirectorySeparator(Path.GetFullPath(b)), StringComparison.OrdinalIgnoreCase); }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or PathTooLongException) { return false; }
    }

    /// The release a build would make now: tools\version.txt, which an update rewrites ("dev" when run from source)
    string ToolsVersion()
    {
        try { return tools == null ? "dev" : File.ReadAllText(Path.Combine(tools.Root, "version.txt")).Trim(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return "dev"; }
    }

    /// make_wonder.py's version_key: v1.2.3-alpha.2 < -beta.1 < -rc.1 < v1.2.3. Null for what is not a release tag
    static (Version Numbers, int Final, int Stage, long Number)? VersionKey(string tag)
    {
        var m = Regex.Match(tag.Trim(), @"^v?(\d+(?:\.\d+){1,3})(.*)$");
        if (!m.Success || !Version.TryParse(m.Groups[1].Value, out var numbers)) return null;
        var pre = m.Groups[2].Value.TrimStart('-', '+', '.').Trim().ToLowerInvariant();
        if (pre.Length == 0) return (numbers, 1, 0, 0);
        var p = Regex.Match(pre, @"^([a-z]*)\.?(\d*)");
        long.TryParse(p.Groups[2].Value, out var number);
        return (numbers, 0, Math.Max(0, Array.IndexOf(new[] { "alpha", "beta", "rc" }, p.Groups[1].Value)), number);
    }

    static bool Newer(string tag, string have) =>
        VersionKey(tag) is { } a && (VersionKey(have) is not { } b || Comparer<(Version, int, int, long)>.Default.Compare(a, b) > 0);

    void PlaySetup_Click(object sender, RoutedEventArgs e) { builtFolder = outDir; Play_Click(sender, e); }
    void GameSettingsSetup_Click(object sender, RoutedEventArgs e) { builtFolder = outDir; GameSettings_Click(sender, e); }

    /// Asks GitHub (through the build script, which knows the release the sources are) whether the port has a newer release
    void CheckForUpdate()
    {
        if (tools == null || Environment.GetEnvironmentVariable("RECOMPLAUNCHER") == "1") return;
        var asker = new Runner(tools, ["--check-update"]);
        string? answer = null, builderTag = null;
        asker.Line += line =>
        {
            if (line.StartsWith("@@update ")) answer = line[9..];
            else if (line.StartsWith("@@builder-update ")) builderTag = line[17..];
        };
        asker.Finished += why => Dispatcher.BeginInvoke(() =>
        {
            if (why != null || answer == null || answer.StartsWith("unknown"))
            {
                checkFailed = true;
                RefreshBuildButton();
                return;
            }
            checkSucceeded = true;
            if (builderTag != null && Newer(builderTag, AppVersion()))
            {
                builderUpdateTag = builderTag;
                BuilderUpdateButton.ToolTip = $"Update Wondershot Builder to {builderTag} and reopen it.";
                BuilderUpdateButton.Visibility = Visibility.Visible;
            }
            if (answer == null || !answer.StartsWith("available ")) { RefreshBuildButton(); return; }
            var parts = answer.Split(' ', 3);
            if (parts.Length < 3) return;
            updateTag = parts[1];
            updateUrl = parts[2];
            RefreshBuildButton();
        });
        asker.Start();
    }

    void GameUpdate_Click(object sender, RoutedEventArgs e)
    {
        if (Managed || building || updatingBuilder) return;
        if (!gameOk || game == null) { Page("game"); return; }
        if (ReadStamp(outDir) == null) { Rebuild(); return; }
        RunUpdate(false);
    }

    void BuilderUpdate_Click(object sender, RoutedEventArgs e) => BeginBuilderUpdate(null);

    void BeginBuilderUpdate(UpdatePlan? plan)
    {
        if (Managed || tools == null || builderUpdateTag == null || building || updatingBuilder) return;
        UpdatePhase.Text = $"Downloading Builder {builderUpdateTag}…";
        updatingBuilder = true;
        SetupPage.IsEnabled = false;
        HomeButton.IsEnabled = false;
        BuilderUpdateButton.IsEnabled = false;
        BuilderUpdateButton.Content = "Updating Builder…";
        SaveSettings();
        var updater = new Runner(tools, ["--update-builder", builderUpdateTag]);
        string? exe = null;
        updater.Line += line =>
        {
            if (line.StartsWith("@@builder-timing ")) BuilderUpdate.LogTiming(line[17..]);
            else if (line.StartsWith("@@builder-ready ")) exe = line[16..];
            else if (line.StartsWith("@@builder-progress "))
                Dispatcher.BeginInvoke(() => UpdatePhase.Text = line["@@builder-progress ".Length..]);
        };
        updater.Finished += why => Dispatcher.BeginInvoke(() =>
        {
            if (why == null && exe != null)
            {
                try
                {
                    BuilderUpdate.Start(exe, AppContext.BaseDirectory, plan == null ? null : JsonSerializer.Serialize(plan));
                    updatingBuilder = false;
                    Close();
                    return;
                }
                catch (Exception ex) when (ex is IOException or Win32Exception) { why = ex.Message; }
            }
            updatingBuilder = false;
            UpdatePhase.Text = "Builder update stopped.";
            SetupPage.IsEnabled = true;
            HomeButton.IsEnabled = true;
            BuilderUpdateButton.IsEnabled = true;
            BuilderUpdateButton.Content = "Update Builder app";
            Prompt.Show(this, why ?? "The update did not return a Builder to open.", "Wondershot Builder",
                            MessageBoxButton.OK, MessageBoxImage.Error);
        });
        updater.Start();
    }

    void Users_Click(object sender, RoutedEventArgs e)
    {
        if (!building && !updatingBuilder) ProfilesWindow.Show(this, outDir);
    }

    void Play_Click(object sender, RoutedEventArgs e) => Launch(false);

    /// The game's settings are its Insert menu, which a key opens in the game: this starts the game with it open already
    /// (WONDER_MENU_AT_START, read by the renderer's menu), so they can be set without going through the title first
    void GameSettings_Click(object sender, RoutedEventArgs e) => Launch(true);

    async void Launch(bool openMenu)
    {
        var folder = builtFolder ?? outDir;
        if (Directory.Exists(Path.Combine(folder, ".wondershot-game.rollback")))
        {
            try
            {
                var flow = new PlayFlow(new PlayRequest(false, true, folder, null), false, _ => { });
                await flow.Recover();
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or Win32Exception)
            {
                Prompt.Show(this, ex.Message);
                return;
            }
        }
        var exe = Path.Combine(folder, "wonder.exe");
        if (!File.Exists(exe)) { Prompt.Show(this, "wonder.exe is not in " + folder, "Wondershot Builder"); return; }
        var psi = new ProcessStartInfo(exe) { WorkingDirectory = folder, UseShellExecute = false };
        if (openMenu) psi.Environment["WONDER_MENU_AT_START"] = "1";
        try
        {
            if (launched is { HasExited: false }) return;
            launched = Process.Start(psi);
            if (launched == null) return;
            controller?.Dispose();
            launched.Exited += (_, _) => Dispatcher.BeginInvoke(() =>
            {
                if (!IsLoaded) return;
                StartController();
                ModsView.RefreshRunning();
            });
            launched.EnableRaisingEvents = true;
        }
        catch (Win32Exception ex) { Prompt.Show(this, ex.Message); }
    }

    void OpenFolder_Click(object sender, RoutedEventArgs e)
    {
        var folder = view == "install" ? outDir : builtFolder ?? outDir;
        if (Directory.Exists(folder)) Process.Start(new ProcessStartInfo("explorer.exe", $"\"{folder}\"") { UseShellExecute = true });
    }
}
