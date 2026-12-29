using System.ComponentModel;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

namespace WondershotBuilder;

/// The Users window. Plain buttons, so a controller moves over it as over any page and B closes it.
sealed class ProfilesWindow : Window
{
    readonly MainWindow owner;
    readonly string folder;
    readonly StackPanel list = new() { Margin = new Thickness(4, 4, 4, 0) };   // (room for the focus ring)
    readonly WrapPanel actions = new() { Margin = new Thickness(0, 12, 0, 0) };
    readonly TextBlock status = new() { TextWrapping = TextWrapping.Wrap, FontSize = 13, Margin = new Thickness(2, 10, 2, 0) };
    readonly Image picture = new() { Width = 72, Height = 72, Margin = new Thickness(14, 0, 0, 0), VerticalAlignment = VerticalAlignment.Top };
    List<LocalUser> users = [];
    string? chosen;
    bool busy;

    internal static void Show(MainWindow owner, string folder)
    {
        var opener = Keyboard.FocusedElement;
        new ProfilesWindow(owner, folder).ShowDialog();
        opener?.Focus();
    }

    ProfilesWindow(MainWindow owner, string folder)
    {
        this.owner = owner;
        this.folder = folder;
        Owner = owner;
        Title = "Users";
        ShowInTaskbar = false;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        Width = Math.Min(owner.ActualWidth, 640);
        Height = Math.Min(owner.ActualHeight, 520);
        Background = (Brush)owner.FindResource("WindowBrush");
        status.Foreground = (Brush)owner.FindResource("DimBrush");
        var panel = new DockPanel { Margin = new Thickness(18) };
        var bottom = new StackPanel();
        bottom.Children.Add(actions);
        bottom.Children.Add(status);
        DockPanel.SetDock(bottom, Dock.Bottom);
        DockPanel.SetDock(picture, Dock.Right);
        panel.Children.Add(bottom);
        panel.Children.Add(picture);
        panel.Children.Add(new ScrollViewer { Content = list, VerticalScrollBarVisibility = ScrollBarVisibility.Auto });
        Content = panel;
        PreviewKeyDown += (_, e) => { if (e.Key == Key.Escape) { Close(); e.Handled = true; } };
        Loaded += async (_, _) => { Motion.Enter(panel, true); await Ask("list"); };
    }

    Button Make(Panel into, string label, Action act, bool enabled = true)
    {
        var button = new Button
        {
            Content = label, Margin = new Thickness(0, 0, 8, 8), Style = (Style)owner.FindResource("GlassButton"),
            IsEnabled = enabled && !busy,
        };
        button.Click += (_, _) => act();
        into.Children.Add(button);
        return button;
    }

    async Task Ask(params string[] words)
    {
        if (busy) return;
        busy = true;
        status.Text = "";
        Fill();
        try
        {
            if (!await Task.Run(() => Profiles.Supported(folder)))
            {
                status.Text = "This Wondershot has no local users yet. Update it first (Update, then Rebuild).";
                return;
            }
            var before = users.Select(u => u.Id).ToHashSet();
            users = await Profiles.Run(folder, words);
            var made = words[0] == "create" ? users.FirstOrDefault(u => !before.Contains(u.Id)) : null;
            chosen = made?.Id ?? (users.Any(u => u.Id == chosen) ? chosen : users.FirstOrDefault(u => u.Selected)?.Id);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidOperationException
            or Win32Exception or JsonException or KeyNotFoundException)
        {
            status.Text = e.Message;
        }
        finally
        {
            busy = false;
            Fill();
        }
    }

    void Fill()
    {
        list.Children.Clear();
        actions.Children.Clear();
        picture.Source = null;
        Button? focus = null;
        foreach (var user in users)
        {
            var notes = (user.Selected ? " · plays next" : "") + (user.Running ? " · playing now" : "") +
                        (user.Damaged ? " · cannot be read" : "");
            var row = Make(list, (user.Id == chosen ? "●  " : "○  ") + user.Name.Replace("_", "__") + notes, () =>
            {
                chosen = user.Id;
                status.Text = "";
                Fill();
            });
            row.HorizontalContentAlignment = HorizontalAlignment.Left;
            if (user.Id == chosen) focus = row;
        }
        var current = users.FirstOrDefault(u => u.Id == chosen);
        if (users.Count > 0) Make(actions, "New user", () => EditName(null));
        if (current != null)
        {
            if (!busy && status.Text.Length == 0) status.Text = $"Launch {current.Name} with  --profile {current.Id}";
            var free = !current.Running;
            Make(actions, "Play as this user", async () => await Ask("select", current.Id), !current.Selected && !current.Damaged);
            Make(actions, "Rename", () => EditName(current), free && !current.Damaged);
            Make(actions, "Change picture", () => Picture(current), free && !current.Damaged);
            Make(actions, "Remove picture", async () => await Ask("remove-picture", current.Id), free && current.Picture.Length > 0);
            if (current.Id != "default") Make(actions, "Delete user", () => Delete(current), free);
            picture.Source = Load(current.Picture);
        }
        Make(actions, "Close", Close);
        (focus ?? actions.Children.OfType<Button>().FirstOrDefault(b => b.IsEnabled))?.Focus();
    }

    static BitmapImage? Load(string path)
    {
        if (path.Length == 0 || !File.Exists(path)) return null;
        try
        {
            var image = new BitmapImage();
            image.BeginInit();
            image.CacheOption = BitmapCacheOption.OnLoad;
            image.CreateOptions = BitmapCreateOptions.IgnoreImageCache;
            image.UriSource = new Uri(path);
            image.EndInit();
            return image;
        }
        catch (Exception e) when (e is IOException or NotSupportedException or UnauthorizedAccessException or FileFormatException) { return null; }
    }

    async void EditName(LocalUser? user)
    {
        var title = user == null ? "Name of the new user" : "New name";
        var start = user?.Name ?? "";
        var typed = owner.ByController ? PadKeyboard.Ask(owner, title, start, "Done") : NameBox(title, start);
        if (string.IsNullOrWhiteSpace(typed)) return;
        if (user == null) await Ask("create", typed);
        else await Ask("rename", user.Id, typed);
    }

    string? NameBox(string title, string start)
    {
        string? result = null;
        var box = new TextBox { Text = start, MaxLength = 32, FontSize = 16, Padding = new Thickness(6) };
        var panel = new StackPanel { Margin = new Thickness(20) };
        var row = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 14, 0, 0) };
        panel.Children.Add(box);
        panel.Children.Add(row);
        var dialog = new Window
        {
            Title = title, Owner = this, ShowInTaskbar = false, ResizeMode = ResizeMode.NoResize, Content = panel,
            Background = Background, Width = 380, SizeToContent = SizeToContent.Height,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
        };
        var ok = Make(row, "OK", () => { result = box.Text.Trim(); dialog.Close(); });
        var cancel = Make(row, "Cancel", dialog.Close);
        ok.IsDefault = true;
        cancel.IsCancel = true;
        dialog.Loaded += (_, _) => { box.Focus(); box.SelectAll(); };
        dialog.ShowDialog();
        return result;
    }

    async void Picture(LocalUser user)
    {
        const string title = "Choose a picture";
        string? path;
        if (owner.ByController) path = PadPicker.Choose(owner, title, true, null, "*.png", "*.jpg", "*.jpeg");
        else
        {
            var dialog = new OpenFileDialog { Title = title, Filter = "Pictures (*.png;*.jpg;*.jpeg)|*.png;*.jpg;*.jpeg" };
            path = dialog.ShowDialog(this) == true ? dialog.FileName : null;
        }
        if (path != null) await Ask("picture", user.Id, path);
    }

    async void Delete(LocalUser user)
    {
        if (Prompt.Show(this, $"Delete {user.Name}?\n\nThis user and their progress leave Wondershot. The files are kept in the " +
                "profiles-deleted folder of the user folder until you remove them yourself.", "Delete user",
                MessageBoxButton.YesNo, MessageBoxImage.Warning) == MessageBoxResult.Yes)
            await Ask("delete", user.Id, "--confirm", user.Id);
    }
}
