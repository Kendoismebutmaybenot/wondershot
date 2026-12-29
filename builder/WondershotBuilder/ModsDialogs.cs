using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace WondershotBuilder;

/// A small keyboard for a controller. The d-pad moves over the keys as on any page, B closes; a real keyboard types too.
sealed class PadKeyboard : Window
{
    readonly TextBlock typed = new() { FontSize = 20, Margin = new Thickness(0, 0, 0, 10), TextWrapping = TextWrapping.NoWrap, TextTrimming = TextTrimming.CharacterEllipsis };
    string text;
    string? result;
    const int Limit = 60;
    readonly string done;

    internal static string? Ask(Window owner, string title, string start, string done = "Search")
    {
        var keyboard = new PadKeyboard(owner, title, start, done);
        var opener = Keyboard.FocusedElement;
        keyboard.ShowDialog();
        opener?.Focus();
        return keyboard.result;
    }

    PadKeyboard(Window owner, string title, string start, string done)
    {
        this.done = done;
        text = start;
        Owner = owner;
        Title = title;
        ShowInTaskbar = false;
        ResizeMode = ResizeMode.NoResize;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        Width = Math.Min(owner.ActualWidth, 560);
        SizeToContent = SizeToContent.Height;
        Background = (Brush)owner.FindResource("WindowBrush");
        var panel = new StackPanel { Margin = new Thickness(18) };
        panel.Children.Add(typed);
        Button? first = null;
        foreach (var row in new[] { "1234567890", "qwertyuiop", "asdfghjkl-", "zxcvbnm'.!" })
        {
            var keys = new System.Windows.Controls.Primitives.UniformGrid { Rows = 1 };
            foreach (var c in row)
            {
                var key = Make(c.ToString(), () => Add(c.ToString()));
                if (c == 'q') first = key;
                keys.Children.Add(key);
            }
            panel.Children.Add(keys);
        }
        var bottom = new System.Windows.Controls.Primitives.UniformGrid { Rows = 1 };
        bottom.Children.Add(Make("Space", () => Add(" ")));
        bottom.Children.Add(Make("Delete", Delete));
        bottom.Children.Add(Make("Clear", () => { text = ""; Show(); }));
        bottom.Children.Add(Make(done, () => { result = text; Close(); }));
        panel.Children.Add(bottom);
        Content = panel;
        PreviewTextInput += (_, e) => { Add(e.Text); e.Handled = true; };
        PreviewKeyDown += (_, e) =>
        {
            if (e.Key == Key.Escape) Close();
            else if (e.Key == Key.Back) Delete();
            else if (e.Key == Key.Space) Add(" ");
            else if (e.Key == Key.Enter && Keyboard.FocusedElement is not Button) { result = text; Close(); }
            else return;
            e.Handled = true;
        };
        Show();
        Loaded += (_, _) => { Motion.Enter(panel, true); first?.Focus(); };
    }

    Button Make(string label, Action act)
    {
        var button = new Button
        {
            Content = label, Margin = new Thickness(2), Padding = new Thickness(2, 8, 2, 8),
            Style = (Style)Owner.FindResource("GlassButton"),
        };
        button.Click += (_, _) => act();
        return button;
    }

    void Add(string more)
    {
        if (more.Any(char.IsControl)) return;
        text = (text + more)[..Math.Min(Limit, text.Length + more.Length)];
        Show();
    }

    void Delete()
    {
        if (text.Length > 0) text = text[..^1];
        Show();
    }

    new void Show() => typed.Text = text.Length == 0 ? done == "Search" ? "Type to search" : "Type a name" : text;
}

/// A mod's pictures, large: left and right, and Close.
sealed class PictureViewer : Window
{
    readonly Image picture = new() { Stretch = Stretch.Uniform, Margin = new Thickness(0, 0, 0, 10) };
    readonly TextBlock status = new() { HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
    readonly Func<int, CancellationToken, Task<ImageSource?>> load;
    readonly TextBlock count = new() { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(12, 0, 12, 0) };
    readonly int total;
    int index;
    CancellationTokenSource? loading;

    internal static void Show(Window owner, int total, int start, Func<int, CancellationToken, Task<ImageSource?>> load)
    {
        var viewer = new PictureViewer(owner, total, start, load);
        var opener = Keyboard.FocusedElement;
        viewer.ShowDialog();
        opener?.Focus();
    }

    PictureViewer(Window owner, int total, int start, Func<int, CancellationToken, Task<ImageSource?>> load)
    {
        this.total = total;
        this.load = load;
        index = start;
        Owner = owner;
        Title = "Picture";
        ShowInTaskbar = false;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        Width = owner.ActualWidth * .9;
        Height = owner.ActualHeight * .9;
        Background = Brushes.Black;
        var row = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Center };
        var previous = Make("‹  Previous", -1);
        var next = Make("Next  ›", 1);
        var close = Make("Close", 0);
        row.Children.Add(previous);
        row.Children.Add(count);
        row.Children.Add(next);
        row.Children.Add(close);
        previous.IsEnabled = next.IsEnabled = total > 1;
        var panel = new DockPanel { Margin = new Thickness(14) };
        DockPanel.SetDock(row, Dock.Bottom);
        panel.Children.Add(row);
        var area = new Grid();
        area.Children.Add(status);
        area.Children.Add(picture);
        panel.Children.Add(area);
        Content = panel;
        PreviewKeyDown += (_, e) => { if (e.Key == Key.Escape) { Close(); e.Handled = true; } };
        Loaded += (_, _) => { Motion.Enter(panel, true); (total > 1 ? next : close).Focus(); Turn(0); };
        Closed += (_, _) => loading?.Cancel();

        Button Make(string label, int step)
        {
            var button = new Button { Content = label, Style = (Style)owner.FindResource("GlassButton"), Margin = new Thickness(4, 0, 4, 0) };
            button.Click += (_, _) => { if (step == 0) Close(); else Turn(step); };
            return button;
        }
    }

    async void Turn(int step)
    {
        index = (index + step + total) % total;
        count.Text = $"{index + 1} of {total}";
        loading?.Cancel();
        var mine = loading = new CancellationTokenSource();
        picture.Source = null;
        status.Text = "Loading…";
        var source = await load(index, mine.Token);
        if (mine.IsCancellationRequested) return;
        picture.Source = source;
        status.Text = source == null ? "This picture could not be loaded." : "";
    }
}
