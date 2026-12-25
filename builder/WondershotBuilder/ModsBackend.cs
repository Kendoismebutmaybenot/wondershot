using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace WondershotBuilder;

// What nx2/wonder_mods.py says. Every line it prints is one JSON object with "event"; the records below are those objects.
// Everything in them may come from a mod page or a mod, so it is only ever shown as plain text.
record ModCard(long Id, string? Name, string? Author, string? Category, long Likes, long Views, string? Version, long Added,
    long Updated, string? Thumb, string? Url, bool Mature, bool Installed, bool Update);
sealed record ModCredit(string? Group, List<string>? Names);
sealed record ModImage(string? Thumb, string? Full);
sealed record ModFile(long Id, string? Name, long Size, long Added, long Downloads, string? Description, bool Clean);
sealed record ModDetail(long Id, string? Name, string? Author, string? Category, long Likes, long Views, string? Version, long Added,
    long Updated, string? Thumb, string? Url, bool Mature, bool Installed, bool Update, string? Description, string? License,
    long Downloads, List<ModCredit>? Credits, List<ModImage>? Images, List<ModFile>? Files)
    : ModCard(Id, Name, Author, Category, Likes, Views, Version, Added, Updated, Thumb, Url, Mature, Installed, Update);
sealed record ModCategory(long Id, string? Name, int Count);
sealed record ModList(int Page, int Pages, int Total, List<ModCard>? Mods);

sealed record ReportItem(string? Path, string? Result, string? Note);
sealed record ModReport(string? Summary, int Converted, int Copied, int Skipped, List<ReportItem>? Items);
sealed record ModUpdate(string? Version, long File, long Date);
sealed record InstalledMod(string Id, string? Folder, string? Name, string? Author, string? Version, string? Url, long? GbId,
    long? GbFile, bool Enabled, int Order, long Size, int Files, string? Status, string? Origin, string? Online, ModReport? Report,
    ModUpdate? Update, string? Picture);
sealed record ModConflict(List<string>? Mods, string? Winner, int Files, List<string>? Examples);
sealed record InstalledList(List<InstalledMod>? Mods, List<ModConflict>? Conflicts);
sealed record ModVariant(string Id, string? Name, JsonElement Files)
{
    public int Count => Files.ValueKind == JsonValueKind.Number && Files.TryGetInt32(out var n) ? n :
        Files.ValueKind == JsonValueKind.Array ? Files.GetArrayLength() : 0;
}

/// A failure the backend reported (or one of starting it): the text is for the player
sealed class ModsException(string code, string text, bool retry) : Exception(text)
{
    public string Code { get; } = code;
    public bool Retry { get; } = retry;
}

/// nx2/wonder_mods.py, one process per command. Cancelling kills the process: the backend leaves the install as it was.
sealed class ModsBackend(Tools tools, string cache)
{
    static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        NumberHandling = JsonNumberHandling.AllowReadingFromString,
    };

    public string Script => Path.Combine(tools.Root, "nx2", "wonder_mods.py");

    public static T Read<T>(JsonElement e) => e.Deserialize<T>(Json) ?? throw new JsonException("Empty answer.");

    /// Runs a command; each line's object goes to onEvent, on the caller's thread. Throws ModsException when it fails.
    public async Task Run(string? install, IEnumerable<string> command, Action<string, JsonElement> onEvent, CancellationToken cancel)
    {
        if (!File.Exists(Script))
            throw new ModsException("internal", "These build tools do not include the mod manager. Update the Builder.", false);
        var args = command.ToList();
        if (install != null) args.AddRange(["--install", install]);
        args.AddRange(["--cache", cache]);
        var info = tools.StartInfo(args, Script);
        info.RedirectStandardOutput = info.RedirectStandardError = true;
        info.StandardOutputEncoding = info.StandardErrorEncoding = Encoding.UTF8;
        info.Environment["PYTHONIOENCODING"] = "utf-8";
        cancel.ThrowIfCancellationRequested();
        Process process;
        try { process = Process.Start(info) ?? throw new IOException("No process."); }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or IOException)
        {
            throw new ModsException("internal", "Python could not be started: " + e.Message, true);
        }
        using (process)
        {
            using var stop = cancel.Register(() =>
            {
                try { process.Kill(true); }
                catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception) { }
            });
            var errors = process.StandardError.ReadToEndAsync();
            ModsException? failure = null;
            while (await process.StandardOutput.ReadLineAsync() is { } line)
            {
                if (cancel.IsCancellationRequested) break;
                try
                {
                    using var doc = JsonDocument.Parse(line);
                    var root = doc.RootElement;
                    if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("event", out var kind)) continue;
                    if (kind.GetString() == "error")
                        failure = new ModsException(Field(root, "code") ?? "internal", Field(root, "text") ?? "Something went wrong.",
                            root.TryGetProperty("retry", out var retry) && retry.ValueKind == JsonValueKind.True);
                    else onEvent(kind.GetString() ?? "", root.Clone());
                }
                catch (Exception e) when (e is JsonException or InvalidOperationException)
                {
                    failure ??= new ModsException("internal", "The mod manager's answer could not be read.", true);
                }
            }
            await process.WaitForExitAsync();
            var said = await errors;
            cancel.ThrowIfCancellationRequested();
            if (failure != null) throw failure;
            if (process.ExitCode != 0)
            {
                var last = string.Join("\n", said.Split('\n', StringSplitOptions.RemoveEmptyEntries).TakeLast(6));
                throw new ModsException("internal", $"The mod manager stopped (exit code {process.ExitCode}).\n{last}".Trim(), true);
            }
        }
    }

    static string? Field(JsonElement e, string name) =>
        e.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;
}
