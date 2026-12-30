using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Text.Json;

namespace WondershotBuilder;

/// What the play flow keeps over the Builder's own update, in the updater's resume ticket
sealed record PlayPlan(bool Play, string Builder, string Out, string? Profile, bool Cli, DateTime Created);

enum PlayOutcome { Play, Restarting, Exit }

/// --play with its updates, with or without a window: the Builder's update, then the game's rebuild (both nx2/make_wonder.py's
/// work, followed by its lines), then the game. A failure keeps what is installed and says why.
sealed class PlayFlow
{
    readonly PlayRequest request;
    readonly Tools? tools = Tools.Find();
    readonly bool cli, resumed;
    readonly Action<string> echo;
    readonly object gate = new();
    Runner? runner;
    bool cancelled;

    public UpdateProgress Progress { get; } = new();
    public string Folder { get; }
    public string Problem { get; private set; } = "";
    public bool Intact { get; private set; } = true;
    public bool Updates { get; }

    public PlayFlow(PlayRequest request, bool cli, Action<string> echo, PlayPlan? resume = null)
    {
        (this.request, this.cli, this.echo, resumed) = (request, cli, echo, resume != null);
        Folder = Path.GetFullPath(request.Out ?? MainWindow.SavedInstallFolder());
        Updates = Environment.GetEnvironmentVariable("RECOMPLAUNCHER") != "1" && !request.NoUpdate && tools != null;
        if (request.Profile != null) Environment.SetEnvironmentVariable("WONDERSHOT_PROFILE", request.Profile);
        if (resume != null && resume.Builder != MainWindow.InstalledAppVersion() ||
            Environment.GetEnvironmentVariable("WONDER_UPDATE_FAILED") == "1")
            Problem = "The Builder update could not be completed. You can still play the installed version.";
        Environment.SetEnvironmentVariable("WONDER_UPDATE_FAILED", null);
    }

    /// An install an update was stopped in the middle of is put back before anything reads it
    public async Task Recover()
    {
        if (!Directory.Exists(Path.Combine(Folder, ".wondershot-game.rollback"))) return;
        if (tools == null) throw new IOException("The Wondershot build tools are missing.");
        if (await Backend(["--recover-install", "--out", Folder], _ => { }, recovery: true) is { } why)
            throw new IOException("The game could not be restored after an interrupted update.\n" + why);
    }

    /// Whether there is anything to show before the game starts
    public bool HasWork => Problem.Length > 0 || Updates && (request.Update && !resumed || Pending(tools!) != null);

    public bool CanCancel { get { lock (gate) return !cancelled && !Progress.Installing; } }
    public bool Cancelled { get { lock (gate) return cancelled; } }

    /// False once the install is being changed
    public bool Cancel()
    {
        Runner? running;
        lock (gate)
        {
            if (Progress.Installing) return false;
            cancelled = true;
            running = runner;
        }
        running?.Cancel();
        return true;
    }

    public T Read<T>(Func<UpdateProgress, T> read) { lock (gate) return read(Progress); }

    void Step(string title) { lock (gate) Progress.Step(title); }

    public async Task<PlayOutcome> Update()
    {
        try
        {
            if (!Updates || GameRunning()) return PlayOutcome.Play;
            string? builderTag = null, sourceTag = null, sourceUrl = null;
            if (request.Update && !resumed)
            {
                Step("Checking for updates…");
                // (offline is no reason to keep anyone from playing: the check's failure is only logged)
                await Backend(["--check-update"], line =>
                {
                    var words = line.Split(' ');
                    if (words.Length == 2 && words[0] == "@@builder-update") builderTag = words[1];
                    else if (words.Length == 4 && words[0] == "@@update" && words[1] == "available")
                        (sourceTag, sourceUrl) = (words[2], words[3]);
                });
                if (Cancelled) return PlayOutcome.Play;
                if (builderTag != null && MainWindow.IsNewer(builderTag, MainWindow.InstalledAppVersion()) &&
                    await UpdateBuilder(builderTag)) return PlayOutcome.Restarting;
                if (Cancelled) return PlayOutcome.Play;
            }
            await Rebuild(sourceTag, sourceUrl);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or Win32Exception or ArgumentException)
        {
            Intact = !Progress.Installing || Progress.Restored;
            Problem = e.Message;
        }
        return PlayOutcome.Play;
    }

    async Task<bool> UpdateBuilder(string tag)
    {
        var install = Path.TrimEndingDirectorySeparator(AppContext.BaseDirectory);
        var staging = Path.GetDirectoryName(install)!;
        if (Path.GetFileName(staging) != "WondershotBuilder-updates") staging = Path.Combine(staging, "WondershotBuilder-updates");
        string? download = null;
        string? exe = null;
        Step("Downloading the Builder update…");
        var why = await Backend(["--update-builder", tag], line =>
        {
            if (line.StartsWith("@@builder-ready ")) exe = line[16..];
            else if (line.StartsWith("@@builder-staging ") &&
                     System.Text.RegularExpressions.Regex.IsMatch(line[18..], @"\Adownload-[a-z0-9_]+\z"))
                download = Path.Combine(staging, line[18..]);
            else if (line.StartsWith("@@builder-timing ")) BuilderUpdate.LogTiming(line[17..]);
        });
        if (Cancelled)
        {
            // (a stopped download leaves its folder behind: only what this run made goes)
            if (download != null)
                try { Directory.Delete(download, recursive: true); }
                catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
            return false;
        }
        if (why == null && exe != null)
        {
            var plan = new PlayPlan(true, tag, Folder, request.Profile, cli, DateTime.UtcNow);
            try
            {
                BuilderUpdate.Start(exe, AppContext.BaseDirectory, JsonSerializer.Serialize(plan));
                return true;
            }
            catch (Exception e) when (e is IOException or Win32Exception) { why = e.Message; }
        }
        Problem = "The Builder could not be updated. " + (why ?? "The update did not return a Builder to open.");
        echo(Problem);
        return false;
    }

    Dictionary<string, string>? Stamp()
    {
        var path = Path.Combine(Folder, "wondershot_version.txt");
        if (!File.Exists(path) || !File.Exists(Path.Combine(Folder, "wonder.exe"))) return null;
        var map = new Dictionary<string, string>();
        foreach (var line in File.ReadAllLines(path))
            if (line.IndexOf('=') is var at and > 0) map[line[..at]] = line[(at + 1)..].Trim();
        return map;
    }

    /// The install's version file when these build tools (or the release named) are newer than it
    Dictionary<string, string>? Pending(Tools found, string? sourceTag = null)
    {
        try
        {
            var stamp = Stamp();
            var version = stamp?.GetValueOrDefault("version") ?? "";
            var target = Target(found, sourceTag);
            return MainWindow.IsNewer(version, "") && MainWindow.IsNewer(target, version) ? stamp : null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return null; }
    }

    static string Target(Tools found, string? sourceTag)
    {
        var file = Path.Combine(found.Root, "version.txt");
        var have = File.Exists(file) ? File.ReadAllText(file).Trim() : "dev";
        return sourceTag != null && MainWindow.IsNewer(sourceTag, have) ? sourceTag : have;
    }

    async Task Rebuild(string? sourceTag, string? sourceUrl)
    {
        if (Pending(tools!, sourceTag) is not { } stamp) return;
        Step("Checking your game…");
        var mode = stamp.GetValueOrDefault("files") ?? "link";
        string Source(Dictionary<string, string> s)
        {
            var named = s.GetValueOrDefault("game") ?? "";
            return named.Length == 0 || Path.IsPathRooted(named) || mode != "direct" ? named : Path.Combine(Folder, named);
        }
        var game = Source(stamp);
        if (mode == "direct" && game.Length > 0 && !File.Exists(game))
        {
            // (the install lost its .nup: the one inside the folder that is the very one it was built from is taken)
            await Backend(["--relink", "--out", Folder], _ => { });
            if (Cancelled) return;
            game = Source(Stamp() ?? stamp);
        }
        if (!Path.IsPathRooted(game) || !File.Exists(game) && !Directory.Exists(game))
        {
            Problem = "Your original game files were not found, so the game could not be updated.\nOpen the Builder and choose your game again.";
            echo(Problem);
            return;
        }
        var args = new List<string> { "--game", game, "--out", Folder, "--work", MainWindow.SavedWorkspace(Folder), "--game-files", mode };
        if (stamp.GetValueOrDefault("dlss") == "1") args.Add("--accept-nvidia-license");
        if (stamp.GetValueOrDefault("dlssd") == "1") args.Add("--ray-reconstruction");
        if (stamp.GetValueOrDefault("xess") == "1") args.Add("--accept-intel-license");
        if (stamp.GetValueOrDefault("fsr4") == "1") args.Add("--accept-amd-license");
        if (stamp.GetValueOrDefault("dlssg") == "1") args.Add("--frame-generation");
        if (stamp.GetValueOrDefault("fsrfg") == "1") args.Add("--fsr-frame-generation");
        var target = Target(tools!, sourceTag);
        if (sourceTag == target && sourceUrl != null) args.AddRange(["--update-to", sourceTag, "--update-url", sourceUrl]);
        Step("Updating your game…");
        var why = await Backend(args, _ => { });
        if (Cancelled) return;
        lock (gate)
        {
            if (why == null && Stamp()?.GetValueOrDefault("version") != target)
                why = "The installed version could not be verified.";
            if (why == null) return;
            Intact = !Progress.Installing || Progress.Restored;
        }
        Problem = "The game could not be updated.\n" + why;
    }

    /// nx2/make_wonder.py, followed: null when it succeeded, else why it did not
    async Task<string?> Backend(IEnumerable<string> args, Action<string> line, bool recovery = false)
    {
        var done = new TaskCompletionSource<string?>(TaskCreationOptions.RunContinuationsAsynchronously);
        var mine = new Runner(tools!, args);
        mine.Line += text =>
        {
            lock (gate)
            {
                Progress.Feed(text);
                line(text);
                echo(text);
            }
        };
        mine.Finished += why => done.TrySetResult(why);
        lock (gate)
        {
            if (cancelled && !recovery) return "cancelled";
            runner = mine;
            mine.Start();
        }
        var result = await done.Task;
        lock (gate) runner = null;
        if (result != null && result != "cancelled") echo(result);
        return result;
    }

    bool GameRunning()
    {
        var mine = Path.Combine(Folder, "wonder.exe");
        foreach (var process in Process.GetProcessesByName("wonder"))
            using (process)
            {
                try
                {
                    if (string.Equals(process.MainModule?.FileName, mine, StringComparison.OrdinalIgnoreCase)) return true;
                }
                catch (Exception e) when (e is InvalidOperationException or Win32Exception) { }
            }
        return false;
    }

    /// Starts the installed game and waits for it: its exit code. --cli goes through make_wonder.py --play, as before
    public int Launch()
    {
        var exe = Path.Combine(Folder, "wonder.exe");
        if (!File.Exists(exe)) throw new IOException($"No complete Wondershot build in {Folder}. Open the Builder and build the game first.");
        ProcessStartInfo info;
        if (cli)
        {
            if (tools == null) throw new IOException("The Wondershot build tools are missing.");
            info = tools.StartInfo(["--play", "--out", Folder]);
            info.RedirectStandardOutput = info.RedirectStandardError = true;
        }
        else info = new ProcessStartInfo(exe) { WorkingDirectory = Folder, UseShellExecute = false };
        using var process = Process.Start(info) ?? throw new IOException("The game could not be started.");
        if (cli)
        {
            var output = process.StandardOutput.BaseStream.CopyToAsync(Console.OpenStandardOutput());
            var error = process.StandardError.BaseStream.CopyToAsync(Console.OpenStandardError());
            process.WaitForExit();
            Task.WhenAll(output, error).GetAwaiter().GetResult();
        }
        else process.WaitForExit();
        return process.ExitCode;
    }
}
