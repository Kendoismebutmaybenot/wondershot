using System.IO;
using System.Text.RegularExpressions;

namespace WondershotBuilder;

/// "--play [--update | --no-update] [--out PATH] [--profile ID]", the command line front ends and scripts start the game with
sealed record PlayRequest(bool Update, bool NoUpdate, string? Out, string? Profile, string? Error = null)
{
    public static bool ValidProfile(string id) => Regex.IsMatch(id, @"\A(default|[0-9a-f]{16})\z");

    /// Null when the arguments are not a plain play request (the window, or the backend, takes them as before)
    public static PlayRequest? Parse(IReadOnlyList<string> args)
    {
        bool play = false, update = false, skip = false;
        string? folder = null, profile = null, error = null;
        for (int i = 0; i < args.Count; i++)
        {
            var arg = args[i];
            var equals = arg.IndexOf('=');
            var name = arg.StartsWith("--") && equals > 0 ? arg[..equals] : arg;
            string? Value()
            {
                if (name != arg) return arg[(equals + 1)..];
                if (i + 1 < args.Count && !args[i + 1].StartsWith("--")) return args[++i];
                error = $"{name} needs a value.";
                return null;
            }
            if (arg == "--play") play = true;
            else if (arg == "--update") update = true;
            else if (arg == "--no-update") skip = true;
            else if (name == "--out") folder = Value();
            else if (name == "--profile") profile = Value();
            else return null;
        }
        if (!play) return null;
        if (update && skip) error = "--update cannot be combined with --no-update.";
        if (profile != null && !ValidProfile(profile)) error = "Invalid Wondershot profile ID.";
        if (folder is { Length: 0 }) error = "--out needs a value.";
        return new PlayRequest(update, skip, folder, profile, error);
    }
}
