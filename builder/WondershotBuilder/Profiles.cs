using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;

namespace WondershotBuilder;

sealed record LocalUser(string Id, string Name, string Picture, bool Selected, bool Running, bool Damaged);

/// The local users of an install. The game itself keeps them (host/wonder_profiles.c): "wonder.exe --profiles <command>".
static class Profiles
{
    // (a game without the users would take "--profiles" for its image, so it is looked at before it is asked)
    static readonly byte[] Mark = Encoding.ASCII.GetBytes("wondershot-local-profiles-v1");
    static (string Path, DateTime Written, bool Has) seen;

    internal static bool Supported(string folder)
    {
        var exe = Path.Combine(folder, "wonder.exe");
        if (!File.Exists(exe)) return false;
        var written = File.GetLastWriteTimeUtc(exe);
        if (seen.Path == exe && seen.Written == written) return seen.Has;
        var has = false;
        using (var stream = File.OpenRead(exe))
        {
            var buffer = new byte[1 << 20];
            var kept = 0;
            int read;
            while (!has && (read = stream.Read(buffer, kept, buffer.Length - kept)) > 0)
            {
                var length = kept + read;
                has = buffer.AsSpan(0, length).IndexOf(Mark) >= 0;
                kept = Math.Min(length, Mark.Length - 1);
                Buffer.BlockCopy(buffer, length - kept, buffer, 0, kept);
            }
        }
        seen = (exe, written, has);
        return has;
    }

    /// Runs one command (list, create, rename, select, picture, remove-picture, delete): the users after it
    internal static async Task<List<LocalUser>> Run(string folder, params string[] words)
    {
        var info = new ProcessStartInfo(Path.Combine(folder, "wonder.exe"))
        {
            WorkingDirectory = folder, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true, StandardOutputEncoding = Encoding.UTF8,
        };
        info.ArgumentList.Add("--profiles");
        foreach (var word in words) info.ArgumentList.Add(word);
        using var game = Process.Start(info) ?? throw new InvalidOperationException("Wondershot did not start.");
        var output = game.StandardOutput.ReadToEndAsync();
        var errors = game.StandardError.ReadToEndAsync();
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(60));
        try { await game.WaitForExitAsync(limit.Token); }
        catch (OperationCanceledException)
        {
            game.Kill();
            throw new InvalidOperationException("Wondershot did not answer.");
        }
        await errors;
        foreach (var line in (await output).Split('\n'))
        {
            if (line.StartsWith("@@error ")) throw new InvalidOperationException(line[8..].Trim());
            if (!line.StartsWith("@@profiles ")) continue;
            using var json = JsonDocument.Parse(line[11..]);
            return json.RootElement.GetProperty("users").EnumerateArray().Select(u => new LocalUser(
                u.GetProperty("id").GetString()!, u.GetProperty("name").GetString()!, u.GetProperty("picture").GetString()!,
                u.GetProperty("selected").GetBoolean(), u.GetProperty("running").GetBoolean(),
                u.GetProperty("damaged").GetBoolean())).ToList();
        }
        throw new InvalidOperationException("Wondershot did not list its users.");
    }
}
