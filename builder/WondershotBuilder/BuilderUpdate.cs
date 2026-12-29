using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;

namespace WondershotBuilder;

static class BuilderUpdate
{
    public static void Start(string downloadedExe, string installFolder, string? resume = null)
    {
        var source = Path.GetDirectoryName(Path.GetFullPath(downloadedExe))!;
        var patch = File.Exists(Path.Combine(source, "builder-base.json"));
        var python = Path.Combine(patch ? installFolder : source, "tools", "python", "python.exe");
        var script = Path.Combine(source, "tools", "nx2", "builder_update.py");
        if (!File.Exists(python) || !File.Exists(script))
            throw new IOException("The downloaded Builder does not contain its updater.");
        var info = new ProcessStartInfo(python)
        {
            WorkingDirectory = source, UseShellExecute = false, CreateNoWindow = true,
        };
        foreach (var arg in new[] { "-I", "-B", "-u", "-X", "utf8", script, "--target", installFolder,
                                   "--wait-pid", Environment.ProcessId.ToString() })
            info.ArgumentList.Add(arg);
        if (resume != null) info.Environment["WONDER_UPDATE_PLAN"] = resume;
        if (!Environment.UserInteractive) info.Environment["WONDERSHOT_HEADLESS"] = "1";
        using var started = Process.Start(info);
        if (started == null) throw new IOException("The Builder updater could not be started.");
    }

    public static void Cleanup(string[] args)
    {
        if (args.Length != 3 || args[0] != "--cleanup-builder-update" || !int.TryParse(args[2], out var pid) || pid <= 0)
            return;
        try
        {
            var source = Path.GetFullPath(args[1]);
            var install = Path.TrimEndingDirectorySeparator(Path.GetFullPath(AppContext.BaseDirectory));
            var root = Path.GetDirectoryName(install)!;
            if (Path.GetFileName(root) != "WondershotBuilder-updates") root = Path.Combine(root, "WondershotBuilder-updates");
            if (!IsStagedDownload(source, root, install)) return;
            var phases = Environment.GetEnvironmentVariable("WONDER_UPDATE_TIMES");
            Environment.SetEnvironmentVariable("WONDER_UPDATE_TIMES", null);
            _ = Task.Run(() =>
            {
                try
                {
                    try { using var updater = Process.GetProcessById(pid); if (!updater.WaitForExit(120_000)) return; }
                    catch (ArgumentException) { } // It has already exited.
                    var clock = Stopwatch.StartNew();
                    RemoveStagedDownload(source, root, install);
                    LogTiming($"{phases} staging={clock.Elapsed.TotalSeconds:F3}s");
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception) { }
            });
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException) { }
    }

    internal static void LogTiming(string message)
    {
        try
        {
            var folder = Path.Combine(AppContext.BaseDirectory, "logs");
            Directory.CreateDirectory(folder);
            File.AppendAllText(Path.Combine(folder, "builder-update-times.log"),
                $"{DateTime.Now:s} {message}{Environment.NewLine}");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
    }

    // Delete only a sibling update download that records this exact installation.
    static bool IsStagedDownload(string source, string root, string install) =>
        string.Equals(Path.GetDirectoryName(source), root, StringComparison.OrdinalIgnoreCase) &&
        !string.Equals(source, install, StringComparison.OrdinalIgnoreCase) &&
        (File.GetAttributes(root) & FileAttributes.ReparsePoint) == 0 &&
        (File.GetAttributes(source) & FileAttributes.ReparsePoint) == 0 &&
        string.Equals(File.ReadAllText(Path.Combine(source, "builder_update_target.txt")), install,
                      StringComparison.OrdinalIgnoreCase);

    // Bytecode the download's own Python wrote: Builders before v0.1.4-alpha.5 start the updater without -B.
    static bool IsPythonCache(string name) =>
        name.StartsWith("tools/", StringComparison.Ordinal) && name.EndsWith(".pyc", StringComparison.Ordinal) &&
        Path.GetFileName(Path.GetDirectoryName(name)) == "__pycache__";

    internal static void RemoveStagedDownload(string source, string root, string install)
    {
        // Recheck the temporary paths after the old updater has let go of its files.
        if (!IsStagedDownload(source, root, install)) return;
        // Do not recurse through a junction or delete extra files placed here
        // during restart. Legacy downloads without an inventory are left intact.
        var marker = Path.Combine(source, "builder_update_target.txt");
        var manifest = Path.Combine(source, "builder-manifest.json");
        if (File.Exists(manifest))
        {
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllBytes(manifest));
                var files = doc.RootElement.GetProperty("files");
                var entries = Directory.EnumerateFileSystemEntries(source, "*", new EnumerationOptions
                {
                    RecurseSubdirectories = true, AttributesToSkip = FileAttributes.ReparsePoint, IgnoreInaccessible = false
                }).ToList();
                var remove = new List<string>();
                foreach (var path in entries)
                {
                    if (Directory.Exists(path) || path == manifest || path == marker ||
                        path == Path.Combine(source, "builder-base.json")) continue;
                    var relative = Path.GetRelativePath(source, path).Replace('\\', '/');
                    if (!files.TryGetProperty(relative, out var entry))
                    {
                        if (!IsPythonCache(relative)) return;
                        remove.Add(path);
                        continue;
                    }
                    using var input = File.OpenRead(path);
                    if (!string.Equals(Convert.ToHexString(SHA256.HashData(input)), entry[1].GetString(),
                        StringComparison.OrdinalIgnoreCase)) return;
                    remove.Add(path);
                }
                foreach (var file in remove) File.Delete(file);
                foreach (var dir in entries.Where(Directory.Exists).OrderByDescending(d => d.Length)) Directory.Delete(dir);
                File.Delete(Path.Combine(source, "builder-base.json"));
                File.Delete(manifest);
            }
            catch (Exception ex) when (ex is JsonException or InvalidOperationException or KeyNotFoundException
                or IndexOutOfRangeException) { return; }
        }
        if (Directory.EnumerateFileSystemEntries(source).Any(item => item != marker)) return;
        File.Delete(marker);
        Directory.Delete(source);

        // Only remove an empty staging root. It may contain another Builder's download,
        // an older portable installation, or files that the user put there.
        try { Directory.Delete(root, recursive: false); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
