using System.Diagnostics;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace WondershotBuilder;

public sealed class BuildTrack : FrameworkElement
{
    static readonly Brush Lime = Solid(0x9D, 0xF2, 0x49);
    static readonly Brush Brick = Solid(0x3B, 0x5A, 0x83);
    static readonly Brush BrickEdge = Solid(0x4E, 0x6C, 0x95);
    static readonly Brush Filled = Solid(0x43, 0xA6, 0xE6);
    static readonly Brush FilledEdge = Solid(0x83, 0xD3, 0xF9);
    static readonly BitmapSource Castle = LoadArt("castle.png");
    static readonly BitmapSource Flag = LoadArt("victory-flag.png");

    const int Cell = 18, Runners = 4, Frames = 6;
    const int Spacing = 40, CastleScale = 5, DoorCenter = 18 + 14 * CastleScale, DoorWidth = 6 * CastleScale;
    const double EntryStart = .60, EntrySpeed = 96;
    const double VictoryDuration = EntryStart + ((Runners - 1) * Spacing + DoorCenter + DoorWidth / 2 + Cell) / EntrySpeed;
    static readonly BitmapSource[,] Poses = LoadPoses();
    readonly Stopwatch clock = Stopwatch.StartNew();
    readonly DispatcherTimer timer;
    const double StrideSeconds = .30;
    double reported, shown, start, startedAt, wonAt;
    bool active, won;
    double jumpAt = double.NegativeInfinity;
    const double JumpSeconds = .46;

    internal bool Jumping => active && clock.Elapsed.TotalSeconds - jumpAt < JumpSeconds;

    internal void Jump()
    {
        if (!active || Jumping || ReducedMotion) return;
        jumpAt = clock.Elapsed.TotalSeconds;
        InvalidateVisual();
    }
    // The lead runner, as last drawn: a click on him jumps like A or Cross. Elsewhere the track lets clicks through.
    Rect lead = Rect.Empty;
    internal Rect Lead => lead;

    protected override HitTestResult? HitTestCore(PointHitTestParameters hit) =>
        active && Clickable().Contains(hit.HitPoint) ? new PointHitTestResult(this, hit.HitPoint) : null;

    Rect Clickable()
    {
        var area = lead;
        if (!area.IsEmpty) area.Inflate(4, 4);
        return area;
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (!active || !Clickable().Contains(e.GetPosition(this))) return;
        Jump();
        e.Handled = true;
    }

    protected override void OnQueryCursor(QueryCursorEventArgs e)
    {
        base.OnQueryCursor(e);
        e.Cursor = Cursors.Hand;
        e.Handled = true;
    }
    const double MaxLead = .12, EaseSeconds = 40, BeforeFinish = .999;
    bool ReducedMotion => !Motion.Enabled;

    public BuildTrack()
    {
        RenderOptions.SetBitmapScalingMode(this, BitmapScalingMode.NearestNeighbor);
        timer = new DispatcherTimer(DispatcherPriority.Render, Dispatcher)
            { Interval = TimeSpan.FromMilliseconds(33) };
        timer.Tick += (_, _) => RefreshTimer();
        IsVisibleChanged += (_, _) => RefreshTimer();
    }

    static Brush Solid(byte red, byte green, byte blue)
    {
        var brush = new SolidColorBrush(Color.FromRgb(red, green, blue));
        brush.Freeze();
        return brush;
    }

    static BitmapSource[,] LoadPoses()
    {
        var sheet = LoadArt("runner.png");
        var poses = new BitmapSource[Runners, Frames];
        for (int row = 0; row < Runners; row++)
        for (int frame = 0; frame < Frames; frame++)
        {
            var pose = new CroppedBitmap(sheet, new Int32Rect(frame * Cell, row * Cell, Cell, Cell));
            pose.Freeze();
            poses[row, frame] = pose;
        }
        return poses;
    }

    static BitmapSource LoadArt(string name)
    {
        var image = new BitmapImage(new Uri($"pack://application:,,,/WondershotBuilder;component/Art/{name}"));
        image.Freeze();
        return image;
    }

    public void Begin()
    {
        jumpAt = double.NegativeInfinity;
        start = shown = reported = 0;
        startedAt = clock.Elapsed.TotalSeconds;
        active = true;
        won = false;
        RefreshTimer();
    }

    public void AwaitReport()
    {
        RefreshTimer();
    }

    public void Report(double fraction)
    {
        if (!active || !double.IsFinite(fraction)) return;
        var next = Math.Clamp(fraction, 0, 1);
        if (next == reported) return;
        // A backward report resets the estimate, even between build stages.
        var now = clock.Elapsed.TotalSeconds;
        if (next < reported) shown = Math.Min(next, BeforeFinish);
        else Advance(now);
        start = shown;
        startedAt = now;
        reported = next;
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

    void Advance(double now)
    {
        if (!active) return;
        var confirmed = Math.Min(reported, BeforeFinish);
        if (ReducedMotion)
        {
            shown = confirmed;
            return;
        }

        // Catch up to large jumps, then ease toward a limited lead during quiet periods.
        // Start from the last displayed position if a new report trails the estimate.
        var elapsed = Math.Max(0, now - startedAt);
        var anchor = Math.Max(start, confirmed);
        var limit = Math.Min(confirmed + MaxLead, BeforeFinish);
        var catchUp = Math.Min(1, elapsed / StrideSeconds);
        shown = start + (anchor - start) * catchUp + (limit - anchor) * (elapsed / (EaseSeconds + elapsed));
    }

    void RefreshTimer()
    {
        var now = clock.Elapsed.TotalSeconds;
        Advance(now);
        timer.IsEnabled = IsVisible && !ReducedMotion && (active || won && now - wonAt < VictoryDuration);
        InvalidateVisual();
    }

    protected override void OnRender(DrawingContext drawing)
    {
        base.OnRender(drawing);
        lead = Rect.Empty;
        if (ActualWidth < 180 || ActualHeight < 125) return;
        var now = clock.Elapsed.TotalSeconds;
        var motion = !ReducedMotion;
        const double left = 14;
        var top = ActualHeight - 14;
        var finish = Math.Floor(ActualWidth) - DoorCenter - 14 * CastleScale;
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
            var roof = top + 8 - 21 * CastleScale;
            var flagX = finish + DoorCenter + CastleScale / 2 - Flag.PixelWidth / 2;
            drawing.PushClip(new RectangleGeometry(new Rect(flagX, 0, Flag.PixelWidth, roof)));
            drawing.DrawImage(Flag, new Rect(flagX, roof - Math.Round(Flag.PixelHeight * rise),
                                             Flag.PixelWidth, Flag.PixelHeight));
            drawing.Pop();
        }
        var castle = new Rect(finish + 18, top + 8 - Castle.PixelHeight * CastleScale,
                              Castle.PixelWidth * CastleScale, Castle.PixelHeight * CastleScale);
        drawing.DrawImage(Castle, castle);
        var hopping = won && motion && victory < .34;
        var offset = hopping ? Math.Sin(victory / .34 * Math.PI) * 7 : 0;
        if (won && (!motion || victory >= VictoryDuration)) return;
        var entering = won && victory >= EntryStart;
        var travel = entering ? Math.Floor((victory - EntryStart) * EntrySpeed) : 0;
        // The right jamb hides each runner as they cross the threshold.
        if (entering)
            drawing.PushClip(new RectangleGeometry(new Rect(0, 0, finish + DoorCenter + DoorWidth / 2, ActualHeight)));
        for (int row = 0; row < Runners; row++)
        {
            var center = Math.Floor(end) - row * Spacing + travel;
            if (center < left) break;
            var jump = (now - jumpAt) / JumpSeconds;
            var leadJump = row == 0 && active && motion && jump is >= 0 and < 1;
            var rise = leadJump ? 4 * 23 * jump * (1 - jump) : 0;
            var pose = hopping || leadJump ? 5 : motion && (active || entering) ? 1 + ((int)(now * 13) + row) % 4 : 0;
            // Descend to the sill without rescaling the pixel grid.
            var approach = Math.Clamp((center - finish) / DoorCenter, 0, 1);
            var feet = top - Math.Round(offset + rise) + Math.Round(8 * approach);
            var sprite = new Rect(center - Cell, feet - 2 * Cell, 2 * Cell, 2 * Cell);
            if (row == 0 && active) lead = sprite;
            drawing.DrawImage(Poses[row, pose], sprite);
            // The extended hand in the two long strides was only touching the
            // wrist at one corner. Keep a continuous bent arm on the pixel grid.
            if (row == 3 && pose is 1 or 3)
            {
                drawing.DrawRectangle(Lime, null, new Rect(center + 4, feet - 14, 6, 4));
                drawing.DrawRectangle(Lime, null, new Rect(center + 6, feet - 16, 4, 2));
            }
        }
        if (entering)
        {
            drawing.Pop();
            // Draw the far half of the arch in front of the runners.
            drawing.PushClip(new RectangleGeometry(new Rect(finish + DoorCenter, 0, DoorWidth / 2, ActualHeight)));
            drawing.DrawImage(Castle, castle);
            drawing.Pop();
        }
    }
}
