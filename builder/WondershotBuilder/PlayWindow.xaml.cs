using System.ComponentModel;
using System.Windows;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Threading;

namespace WondershotBuilder;

public partial class PlayWindow : Window
{
    const int Countdown = 15;
    readonly PlayFlow flow;
    readonly Controller controller;
    readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromMilliseconds(100) };
    readonly DispatcherTimer countdown = new() { Interval = TimeSpan.FromSeconds(1) };
    readonly TaskCompletionSource<PlayOutcome> result = new();
    bool finished, skipArmed, done;
    int left;

    internal PlayWindow(PlayFlow flow, string? tools)
    {
        InitializeComponent();
        this.flow = flow;
        Application.Current.MainWindow = this;
        controller = new Controller(tools, Prompts, Navigate);
        timer.Tick += (_, _) => Refresh();
        countdown.Tick += (_, _) => Count();
        Loaded += (_, _) =>
        {
            Motion.Enter((FrameworkElement)Content);
            if (Motion.Enabled)
                PulseAt.BeginAnimation(TranslateTransform.XProperty,
                    new DoubleAnimation(-110, 450, TimeSpan.FromSeconds(1.4)) { RepeatBehavior = RepeatBehavior.Forever });
            else PulseAt.X = 0;
            Activate();
        };
    }

    /// Shows the flow's work until there is an answer: play, restart (the Builder's update) or leave
    internal async Task<PlayOutcome> Run()
    {
        Show();
        timer.Start();
        Refresh();
        var outcome = await flow.Update();
        timer.Stop();
        finished = true;
        if (!done)
        {
            if (outcome == PlayOutcome.Restarting || flow.Problem.Length == 0) Finish(outcome);
            else Stopped();
        }
        var answer = await result.Task;
        controller.Dispose();
        return answer;
    }

    void Refresh()
    {
        var (title, detail, percent) = flow.Read(p => (p.Title, p.Detail, p.Percent));
        if (flow.Cancelled) (title, detail, percent) = ("Skipping the update…", "", null);
        Status.Text = title;
        Detail.Text = percent is int n ? detail.Length > 0 ? $"{n}% · {detail}" : $"{n}%" : detail;
        Bar.Value = (percent ?? 0) / 100.0;
        Pulse.Visibility = percent == null ? Visibility.Visible : Visibility.Collapsed;
        SkipButton.IsEnabled = flow.CanCancel;
    }

    void Stopped()
    {
        Status.Text = "Update stopped";
        Bars.Visibility = Visibility.Collapsed;
        Detail.Text = flow.Intact ? flow.Problem : flow.Problem + "\nThe game may be incomplete.";
        SkipButton.Content = "Close";
        SkipButton.IsEnabled = true;
        PlayButton.Visibility = Visibility.Visible;
        Activate();
        if (flow.Intact)
        {
            Keyboard.Focus(PlayButton);
            left = Countdown;
            Count();
            countdown.Start();
        }
        else
        {
            PlayButton.Content = "Try to play";
            Keyboard.Focus(SkipButton);
        }
    }

    void Count()
    {
        if (left <= 0) Finish(PlayOutcome.Play);
        else PlayButton.Content = $"Play ({left--})";
    }

    void Finish(PlayOutcome outcome)
    {
        if (done) return;
        done = true;
        countdown.Stop();
        result.TrySetResult(outcome);
        Close();
    }

    void Skip_Click(object sender, RoutedEventArgs e) => Back();
    void Play_Click(object sender, RoutedEventArgs e) => Finish(PlayOutcome.Play);

    void Back()
    {
        if (finished) { Finish(PlayOutcome.Exit); return; }
        if (!flow.CanCancel) return;
        if (!skipArmed)
        {
            // (one stray press, or a child mashing buttons, skips nothing)
            skipArmed = true;
            SkipButton.Content = "Press again to skip";
            var disarm = new DispatcherTimer { Interval = TimeSpan.FromSeconds(3) };
            disarm.Tick += (_, _) =>
            {
                disarm.Stop();
                skipArmed = false;
                if (!finished) SkipButton.Content = "Skip update";
            };
            disarm.Start();
        }
        else flow.Cancel();
    }

    void Navigate(PadKey key)
    {
        Motion.ShowCues(true);
        if (key == PadKey.Back) Back();
        else if (key == PadKey.Confirm)
        {
            if (Keyboard.FocusedElement is ButtonBase { IsEnabled: true, IsVisible: true } button)
                button.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent, button));
        }
        else if (key is PadKey.Left or PadKey.Right or PadKey.Up or PadKey.Down)
        {
            var next = key is PadKey.Right or PadKey.Down ? FocusNavigationDirection.Next : FocusNavigationDirection.Previous;
            if (Keyboard.FocusedElement is UIElement focus) focus.MoveFocus(new TraversalRequest(next));
            else Keyboard.Focus(PlayButton.IsVisible ? PlayButton : SkipButton);
        }
    }

    protected override void OnKeyDown(KeyEventArgs e)
    {
        if (e.Key == Key.Escape) { if (!e.IsRepeat) Back(); e.Handled = true; }
        base.OnKeyDown(e);
    }

    // Closing the window ends it all: no game starts. While the install is being changed it stays.
    protected override void OnClosing(CancelEventArgs e)
    {
        if (!done)
        {
            if (!finished && !flow.Cancel()) e.Cancel = true;
            else
            {
                done = true;
                countdown.Stop();
                timer.Stop();
                result.TrySetResult(PlayOutcome.Exit);
            }
        }
        base.OnClosing(e);
    }

    void Window_Drag(object sender, MouseButtonEventArgs e) { if (e.ButtonState == MouseButtonState.Pressed) DragMove(); }
}
