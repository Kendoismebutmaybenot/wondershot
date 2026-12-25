using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace WondershotBuilder;

sealed class PadPicker : Window
{
    readonly ListBox list = new() { FontSize = 16, DisplayMemberPath = "Label" };
    readonly TextBlock path = new() { Margin = new Thickness(2,0,0,12), FontSize = 13 };
    readonly bool files;
    readonly string[] patterns;
    string? current, selection;
    record Entry(string Label, string? Full);

    /// Choosing a file lists the folders and the files that match one of the patterns (the game's .nup when none is given)
    internal static string? Choose(Window owner, string title, bool files, string? start, params string[] patterns)
    {
        var picker = new PadPicker(owner, title, files, patterns.Length > 0 ? patterns : ["*.nup"]);
        var opener = Keyboard.FocusedElement;
        picker.Browse(Directory.Exists(start) ? start : File.Exists(start) ? Path.GetDirectoryName(start) : null);
        picker.ShowDialog();
        opener?.Focus();
        return picker.selection;
    }

    PadPicker(Window owner, string title, bool files, string[] patterns)
    {
        this.files = files;
        this.patterns = patterns;
        Owner = owner;
        Title = title;
        ShowInTaskbar = false;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        Width = Math.Min(owner.ActualWidth, 680);
        Height = Math.Min(owner.ActualHeight, 510);
        Background = Brushes.Black;
        path.Foreground = (Brush)owner.FindResource("DimBrush");
        list.Style = (Style)owner.FindResource("PickerList");
        list.ItemContainerStyle = (Style)owner.FindResource("PickerRow");
        var panel = new DockPanel { Margin = new Thickness(20) };
        DockPanel.SetDock(path, Dock.Top);
        panel.Children.Add(path);
        Content = panel;
        panel.Children.Add(list);
        list.MouseDoubleClick += (_, _) => ChooseEntry();
        PreviewKeyDown += (_, e) =>
        {
            if (e.Key == Key.Escape) Close();
            else if (e.Key == Key.Enter) ChooseEntry();
            else return;
            e.Handled = true;
        };
        Loaded += (_, _) => { Motion.Enter(panel, true); list.Focus(); };
    }

    void Browse(string? folder)
    {
        var rows = new List<Entry>();
        try
        {
            if (folder == null)
                rows.AddRange(Directory.GetLogicalDrives().Select(d => new Entry(d,d)));
            else
            {
                rows.Add(new Entry("\u2191  Parent folder", Directory.GetParent(folder)?.FullName));
                if (!files) rows.Add(new Entry("Select this folder", folder));
                rows.AddRange(Directory.EnumerateDirectories(folder).Order().Select(d => new Entry(Path.GetFileName(d) + "  \u203a", d)));
                if (files) rows.AddRange(patterns.SelectMany(p => Directory.EnumerateFiles(folder, p)).Order().Select(f => new Entry(Path.GetFileName(f), f)));
            }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            if (IsLoaded) Prompt.Show(this, e.Message);
            else Browse(null);
            return;
        }
        var from = current;
        current = folder;
        path.Text = folder ?? "Drives";
        list.ItemsSource = rows;
        // Going up lands on the folder just left. Otherwise the first thing inside, so A never steps straight back out.
        // (below the drive list, row 0 is Parent folder: it names the folder just left when going down)
        int back = from == null ? -1 : rows.FindIndex(folder == null ? 0 : 1, r => r.Full == from && r.Full != folder);
        int inside = folder == null ? 0 : files ? 1 : 2;
        list.SelectedIndex = back >= 0 ? back : inside < rows.Count ? inside : rows.Count - 1;
        list.ScrollIntoView(list.SelectedItem);
        Motion.Enter(list, true);
    }

    void ChooseEntry()
    {
        if (list.SelectedItem is not Entry entry) return;
        if (entry.Full != null && (entry.Full == current || files && File.Exists(entry.Full)))
        {
            selection = entry.Full;
            Close();
        }
        else Browse(entry.Full);
    }

    internal bool Handle(PadKey key)
    {
        if (key == PadKey.Confirm) ChooseEntry();
        else if (list.Items.Count > 0)
        {
            int step = key switch { PadKey.Up => -1, PadKey.Down => 1, PadKey.Left => -10, _ => 10 };
            list.SelectedIndex = Math.Clamp(list.SelectedIndex + step, 0, list.Items.Count - 1);
            list.ScrollIntoView(list.SelectedItem);
        }
        return true;
    }
}
