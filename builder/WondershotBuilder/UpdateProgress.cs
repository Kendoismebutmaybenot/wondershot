using System.Globalization;

namespace WondershotBuilder;

/// What nx2/make_wonder.py's @@ lines mean for the update's progress: the stage, its figures, download speed and time left, and
/// whether the installed game is being changed (nothing is cancelled then). Percent is null while there is no figure.
sealed class UpdateProgress(Func<double>? clock = null)
{
    // (nothing of the installed game changes before these stages)
    static readonly string[] InstallStages = ["files", "layer", "assemble", "hdr", "shader-census", "shaders", "finish"];
    static readonly string[] SafeStages = ["update", "tools", "dump", "lift", "compile"];

    readonly Func<double> now = clock ?? (() => Environment.TickCount64 / 1000.0);
    (double Time, long Bytes)? started;
    string files = "", eta = "";

    public string Title { get; private set; } = "Checking for updates…";
    public string Detail { get; private set; } = "";
    public int? Percent { get; private set; }
    public bool Installing { get; private set; }
    public bool Restored { get; private set; }
    public string Error { get; private set; } = "";

    public static string Duration(double seconds) =>
        seconds < 60 ? "less than a minute left" : seconds < 90 ? "about a minute left" : $"about {Math.Round(seconds / 60)} minutes left";

    public void Step(string title, string detail = "")
    {
        (Title, Detail, Percent) = (title, detail, null);
        files = eta = "";
        started = null;
    }

    public void Download(long done, long total)
    {
        var time = now();
        if (started == null || done < started.Value.Bytes) started = (time, done);
        double seconds = time - started.Value.Time;
        long moved = done - started.Value.Bytes;
        Percent = total > 0 ? (int)Math.Min(100, 100 * done / total) : null;
        var invariant = CultureInfo.InvariantCulture;
        var parts = new List<string>
        {
            total > 0 ? string.Create(invariant, $"{done / 1e6:F0} of {total / 1e6:F0} MB") : string.Create(invariant, $"{done / 1e6:F0} MB"),
        };
        if (seconds >= 1 && moved > 0)
        {
            double rate = moved / seconds;
            parts.Add(string.Create(invariant, $"{rate / 1e6:F1} MB/s"));
            if (total > 0 && seconds >= 3) parts.Add(Duration((total - done) / rate));
        }
        Detail = string.Join(" · ", parts);
    }

    void Phase(string name)
    {
        if (name == "install")
        {
            Installing = true;
            Step("Installing the update…", "Please don't turn the computer off.");
        }
        else if (name == "restored") Restored = true;
        else if (name == "download") Step("Downloading…");
        else if (name == "verify") Step("Verifying the download…");
        else if (name == "extract") Step("Unpacking…");
    }

    public void Feed(string line)
    {
        if (!line.StartsWith("@@")) return;
        var space = line.IndexOf(' ');
        var kind = space < 0 ? line : line[..space];
        var rest = space < 0 ? "" : line[(space + 1)..].Trim();
        var words = rest.Split(' ', StringSplitOptions.RemoveEmptyEntries);
        var invariant = CultureInfo.InvariantCulture;
        switch (kind)
        {
            case "@@stage":
                var id = words.Length > 0 ? words[0] : "";
                if (InstallStages.Contains(id)) Installing = true;
                else if (SafeStages.Contains(id)) Installing = false;
                Step(rest.Length > id.Length ? rest[(id.Length + 1)..] : id);
                break;
            case "@@progress" when double.TryParse(rest, NumberStyles.Float, invariant, out var value) && value is >= 0 and <= 1:
                Percent = (int)Math.Floor(value * 100 + 1e-9);
                break;
            case "@@files" when words.Length == 2 && int.TryParse(words[0], out var done) && int.TryParse(words[1], out var total):
                files = $"{done} of {total} files";
                Detail = Join(files, eta);
                break;
            case "@@eta" when double.TryParse(rest, NumberStyles.Float, invariant, out var seconds) && double.IsFinite(seconds):
                eta = Duration(seconds);
                Detail = Join(files, eta);
                break;
            case "@@bytes" when words.Length == 2 && long.TryParse(words[0], out var got) && long.TryParse(words[1], out var size) && got >= 0:
                Download(got, size);
                break;
            case "@@phase":
                Phase(rest);
                break;
            case "@@builder-progress":
                Builder(rest);
                break;
            case "@@error":
                Error = rest;
                break;
        }
    }

    // "Downloading 45%", "Unpacking 10%", "Verifying installed files…"
    void Builder(string text)
    {
        var last = text.LastIndexOf(' ');
        if (last > 0 && text.EndsWith('%') && int.TryParse(text[(last + 1)..^1], out var percent) && percent is >= 0 and <= 100)
        {
            var title = text[..last] == "Downloading" ? "Downloading the Builder update…" : "Unpacking the update…";
            if (title != Title) Step(title);
            Percent = percent;
        }
        else if (text.StartsWith("Verifying")) Step("Verifying the update…");
    }

    static string Join(string a, string b) => a.Length > 0 && b.Length > 0 ? $"{a} · {b}" : a + b;
}
