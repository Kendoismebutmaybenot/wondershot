using System.Diagnostics;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace WondershotBuilder;

/// Estimates movement between backend reports while the separate percentage label shows the reported value.
public sealed class BuildTrack : FrameworkElement
{
    static readonly Brush Brick = Solid(0x3B, 0x5A, 0x83);
    static readonly Brush BrickEdge = Solid(0x4E, 0x6C, 0x95);
    static readonly Brush Filled = Solid(0x43, 0xA6, 0xE6);
    static readonly Brush FilledEdge = Solid(0x83, 0xD3, 0xF9);
    static readonly BitmapSource Castle = LoadArt("castle.png");
    static readonly BitmapSource Flag = LoadArt("victory-flag.png");

    static readonly BitmapSource[] Poses = LoadPoses();
    readonly Stopwatch clock = Stopwatch.StartNew();
    readonly DispatcherTimer timer;
    const double Lead = .06;
    const double BeforeFinish = .99;
    double reported, shown, reportAt, pace, tickAt, wonAt;
    bool active, won, hasReport;
    bool ReducedMotion => !SystemParameters.ClientAreaAnimation;

    public BuildTrack()
    {
        RenderOptions.SetBitmapScalingMode(this, BitmapScalingMode.NearestNeighbor);
        timer = new DispatcherTimer(DispatcherPriority.Render, Dispatcher)
            { Interval = TimeSpan.FromMilliseconds(33) };
        timer.Tick += (_, _) => Tick();
        IsVisibleChanged += (_, _) => RefreshTimer();
    }

    static Brush Solid(byte red, byte green, byte blue)
    {
        var brush = new SolidColorBrush(Color.FromRgb(red, green, blue));
        brush.Freeze();
        return brush;
    }

    static BitmapSource[] LoadPoses()
    {
        var sheet = LoadArt("runner.png");
        return Enumerable.Range(0, 6).Select(index =>
        {
            var pose = new CroppedBitmap(sheet, new Int32Rect(index * 12, 0, 12, 12));
            pose.Freeze();
            return (BitmapSource)pose;
        }).ToArray();
    }

    static BitmapSource LoadArt(string name)
    {
        var image = new BitmapImage(new Uri($"pack://application:,,,/WondershotBuilder;component/Art/{name}"));
        image.Freeze();
        return image;
    }

    public void Begin()
    {
        shown = reported = 0;
        pace = .004;
        hasReport = false;
        active = true;
        won = false;
        RefreshTimer();
    }

    public void AwaitReport() => hasReport = false;

    public void Report(double fraction)
    {
        if (!active || !double.IsFinite(fraction)) return;
        var now = clock.Elapsed.TotalSeconds;
        var next = Math.Clamp(fraction, 0, 1);
        if (hasReport && next > reported)
        {
            var measured = (next - reported) / Math.Max(1, now - reportAt);
            pace = Math.Clamp(pace * .7 + measured * .3, .004, .018);
        }
        if (!hasReport || next != reported) reportAt = now;
        hasReport = true;
        reported = next;
        var cap = Math.Min(BeforeFinish, reported + Lead);
        shown = ReducedMotion ? Math.Min(BeforeFinish, reported) : Math.Min(shown, cap);
        RefreshTimer();
    }

    public void Complete()
    {
        active = false;
        won = true;
        shown = reported = 1;
        wonAt = clock.Elapsed.TotalSeconds;
        RefreshTimer();
    }

    public void Stop()
    {
        active = won = false;
        RefreshTimer();
    }

    void RefreshTimer()
    {
        var now = clock.Elapsed.TotalSeconds;
        var animate = IsVisible && !ReducedMotion && (active || won && now - wonAt < .57);
        var interval = TimeSpan.FromMilliseconds(active && shown >= reported ? 67 : 33);
        if (timer.Interval != interval) timer.Interval = interval;
        if (animate && !timer.IsEnabled) tickAt = now;
        timer.IsEnabled = animate;
        InvalidateVisual();
    }

    void Tick()
    {
        var now = clock.Elapsed.TotalSeconds;
        if (active && hasReport)
        {
            var drift = Lead * (1 - Math.Exp(-(now - reportAt) * pace / Lead));
            var target = Math.Min(BeforeFinish, reported + drift);
            var delta = Math.Max(0, target - shown);
            shown += Math.Min(delta, Math.Max(.09, delta * 5) * (now - tickAt));
        }
        tickAt = now;
        RefreshTimer();
    }

    protected override void OnRender(DrawingContext drawing)
    {
        base.OnRender(drawing);
        if (ActualWidth < 100 || ActualHeight < 48) return;
        var now = clock.Elapsed.TotalSeconds;
        var motion = !ReducedMotion;
        const double left = 14, top = 44;
        var finish = Math.Floor(ActualWidth) - 64;
        var track = finish - left;
        var end = left + track * shown;
        var blocks = Math.Max(1, (int)(track / 15));
        for (var index = 0; index < blocks; index++)
        {
            var start = Math.Round(left + track * index / blocks);
            var width = Math.Round(left + track * (index + 1) / blocks) - start - 2;
            drawing.DrawRectangle(Brick, null, new Rect(start, top, width, 8));
            drawing.DrawRectangle(BrickEdge, null, new Rect(start, top, width, 2));
            var fill = Math.Clamp(end - start, 0, width);
            if (fill <= 0) continue;
            drawing.DrawRectangle(Filled, null, new Rect(start, top, fill, 8));
            drawing.DrawRectangle(FilledEdge, null, new Rect(start, top, fill, 2));
        }
        var victory = now - wonAt;
        if (won && (!motion || victory >= .30))
        {
            var rise = motion ? Math.Clamp((victory - .30) / .24, 0, 1) : 1;
            drawing.PushClip(new RectangleGeometry(new Rect(finish + 32, 0, 32, 23)));
            drawing.DrawImage(Flag, new Rect(finish + 34, 1 + Math.Round(18 * (1 - rise)), 28, 24));
            drawing.Pop();
        }
        drawing.DrawImage(Castle, new Rect(finish + 8, top - 34, 56, 46));
        var hopping = won && motion && victory < .34;
        var pose = hopping ? 5 : motion && active ? 1 + (int)(now * 13 % 4) : 0;
        var offset = hopping ? Math.Sin(victory / .34 * Math.PI) * 13 : 0;
        drawing.DrawImage(Poses[pose], new Rect(Math.Floor(end) - 12, top - 24 - Math.Round(offset), 24, 24));
    }
}
