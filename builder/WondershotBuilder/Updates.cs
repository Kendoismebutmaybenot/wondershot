using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Windows;

namespace WondershotBuilder;

public partial class MainWindow
{
    sealed record UpdatePlan(string Builder, string Target, string Install, string Previous,
        string Source, string Mode, string Work, bool Dlss, DateTime Created, bool Fsr4Sdk240 = false, bool XessSdk20268 = false, bool Dlssd310916 = false,
        bool Dlssg21416 = false, bool FsrFg240 = false);
    UpdatePlan? currentUpdate, waiting;

    internal static bool IsNewer(string tag, string have) => Newer(tag, have);
    internal static string InstalledAppVersion() => AppVersion();

    static Settings? SavedSettings()
    {
        try
        {
            var path = File.Exists(SettingsPath) ? SettingsPath : LegacySettingsPath;
            return File.Exists(path) ? JsonSerializer.Deserialize<Settings>(File.ReadAllText(path)) : null;
        }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { return null; }
    }

    /// The folder and workspace the Builder's window uses, for --play without a window
    internal static string SavedInstallFolder() =>
        SavedSettings()?.Out is { } saved && !string.IsNullOrWhiteSpace(saved) ? saved
            : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Games", "Wondershot");

    internal static string SavedWorkspace(string install) =>
        Path.Combine(SavedSettings()?.PortableWorkspace ?? true ? install : AppContext.BaseDirectory, WorkspaceDirectory);

    /// The resume ticket when it is a --play's. A window's update plan is left where it is for the window
    internal static PlayPlan? TakePlayPlan()
    {
        var token = Environment.GetEnvironmentVariable("WONDER_UPDATE_TICKET");
        if (Managed || !Guid.TryParseExact(token, "N", out _)) return null;
        try
        {
            var file = Path.Combine(AppContext.BaseDirectory, ".resume-" + token);
            if (!File.Exists(file) || new FileInfo(file).Length > 65536) return null;
            var plan = JsonSerializer.Deserialize<PlayPlan>(File.ReadAllBytes(file));
            if (plan is not { Play: true }) return null;
            File.Delete(file);
            Environment.SetEnvironmentVariable("WONDER_UPDATE_TICKET", null);
            return plan.Created <= DateTime.UtcNow && DateTime.UtcNow - plan.Created < TimeSpan.FromHours(2) ? plan : null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { return null; }
    }
    bool checkFailed;
    static bool Managed => Environment.GetEnvironmentVariable("RECOMPLAUNCHER") == "1";

    string GameTarget()
    {
        var best = ToolsVersion();
        foreach (var tag in new[] { updateTag, builderUpdateTag })
            if (tag != null && Newer(tag, best)) best = tag;
        return best;
    }

    void RefreshUpdates(string version, bool installed)
    {
        var target = GameTarget();
        bool app = builderUpdateTag != null;
        bool port = installed && VersionKey(version) != null && Newer(target, version);
        PrimaryUpdate.Visibility = Visible(!Managed && (port || app));
        PrimaryUpdate.Content = app && port ? "Update Builder & Game" : app ? "Update Builder" : "Update Game";
        PrimaryUpdate.IsEnabled = tools != null && !updatingBuilder;
        AdvancedButton.Visibility = Visible(!Managed);
        UpdateDescription.Text = Managed ? "RecompLauncher manages updates." :
            app && port ? $"Builder {builderUpdateTag} will reopen and update this game to {target}." :
            app ? $"Builder {builderUpdateTag} is available." :
            port ? $"Update this game from {version} to {target}." :
            checkFailed ? "Could not check for releases." :
            !checkSucceeded && tools != null ? "Checking for updates…" : "No updates available.";
        UpdateLocation.Text = installed ? outDir : "No game installed here.";
        if (port)
        {
            GameUpdateButton.Visibility = Visibility.Visible;
            GameUpdateStatus.Text = $"{target} is available.";
        }
    }

    void PrimaryUpdate_Click(object sender, RoutedEventArgs e)
    {
        if (Managed || building || updatingBuilder) return;
        var installed = ReadStamp(outDir)?.GetValueOrDefault("version") ?? "";
        if (VersionKey(installed) != null && Newer(GameTarget(), installed))
            RunUpdate(builderUpdateTag != null);
        else BeginBuilderUpdate(null);
    }

    bool GameClosed()
    {
        if (!GameRunning()) return true;
        Prompt.Show(this, "Close Wondershot, then try again.");
        return false;
    }

    internal bool GameRunning()
    {
        foreach (var process in Process.GetProcessesByName("wonder"))
        {
            using (process)
            {
                try
                {
                    if (process.MainModule?.FileName is string exe &&
                        !SamePath(exe, Path.Combine(outDir, "wonder.exe"))) continue;
                }
                catch (InvalidOperationException) { continue; }
                catch (Win32Exception) { /* Cannot rule out this install. */ }
                return true;
            }
        }
        return launched is { HasExited: false };
    }

    void RunUpdate(bool both)
    {
        if (game == null || !gameOk || !File.Exists(game) && !Directory.Exists(game))
        {
            Page("game");
            SetStatus(2, "Choose your original .nup or game folder to update this install.");
            return;
        }
        if (!GameClosed() || ReadStamp(outDir)?.GetValueOrDefault("version") is not string old) return;
        var plan = new UpdatePlan(both ? builderUpdateTag! : AppVersion(), GameTarget(), outDir, old,
            game, FilesChoice(), BuildWorkspace(), Dlss.IsChecked == true, DateTime.UtcNow, Fsr4.IsChecked == true, Xess.IsChecked == true, Dlssd.IsChecked == true,
            Dlssg.IsChecked == true, FsrFg.IsChecked == true);
        if (both) BeginBuilderUpdate(plan);
        else Resume(plan);
    }

    static UpdatePlan? TakeHandoff()
    {
        var token = Environment.GetEnvironmentVariable("WONDER_UPDATE_TICKET");
        Environment.SetEnvironmentVariable("WONDER_UPDATE_TICKET", null);
        if (Managed || !Guid.TryParseExact(token, "N", out _)) return null;
        try
        {
            var file = Path.Combine(AppContext.BaseDirectory, ".resume-" + token);
            using var stream = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.None,
                4096, FileOptions.DeleteOnClose);
            if (stream.Length > 65536) return null;
            var plan = JsonSerializer.Deserialize<UpdatePlan>(stream);
            return plan != null && plan.Created <= DateTime.UtcNow && DateTime.UtcNow - plan.Created < TimeSpan.FromHours(2) ? plan : null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { return null; }
    }

    void RetryGame_Click(object sender, RoutedEventArgs e)
    {
        if (currentUpdate != null) Resume(currentUpdate);
    }

    void Resume(UpdatePlan plan)
    {
        if (Managed || building || updatingBuilder) return;
        waiting = null;
        if (checker != null)
        {
            waiting = plan;
            Page("update");
            UpdatePhase.Text = $"Builder {AppVersion()} reopened. Checking your game…";
            SetupPage.IsEnabled = HomeButton.IsEnabled = AllowDrop = false;
            return;
        }
        SetupPage.IsEnabled = HomeButton.IsEnabled = AllowDrop = true;
        UpdatePhase.Text = "";
        if (AppVersion() != plan.Builder || !SamePath(plan.Install, outDir) ||
            ReadStamp(outDir)?.GetValueOrDefault("version") != plan.Previous ||
            !SamePath(plan.Work, BuildWorkspace()) || plan.Dlss != (Dlss.IsChecked == true) ||
            plan.Dlssd310916 != (Dlssd.IsChecked == true) ||
            plan.Dlssg21416 != (Dlssg.IsChecked == true) || plan.FsrFg240 != (FsrFg.IsChecked == true) ||
            plan.Fsr4Sdk240 != (Fsr4.IsChecked == true) || plan.XessSdk20268 != (Xess.IsChecked == true) ||
            game == null || !SamePath(plan.Source, game) || !gameOk || FilesChoice() != plan.Mode ||
            !File.Exists(game) && !Directory.Exists(game) || tools == null || !DeleteCacheButton.IsEnabled ||
            Newer(ToolsVersion(), plan.Target))
        {
            currentUpdate = null;
            Page("game");
            SetStatus(2, "The install, source or build options changed. Check your selection before updating the game.");
            return;
        }
        if (!GameClosed()) return;
        currentUpdate = plan;
        if (ToolsVersion() == plan.Target) StartBuild();
        else StartBuild("--update-to", plan.Target, "--update-url",
            $"https://api.github.com/repos/Kendoismebutmaybenot/wondershot/zipball/{plan.Target}");
        BuildTitle.Text = $"Updating game to {plan.Target}…";
    }
}
