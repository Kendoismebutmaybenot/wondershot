using System.Windows;
using System.Windows.Input;

namespace WondershotBuilder;

public partial class UpdateWindow : Window
{
    public UpdateWindow()
    {
        InitializeComponent();
        Loaded += (_, _) => Motion.Enter((FrameworkElement)Content);
    }

    // One line of the updater's pipe: a whole percentage, 0 to 100. Anything else changes nothing.
    public void Report(string line)
    {
        if (!int.TryParse(line, out int percent) || percent is < 0 or > 100) return;
        Status.Text = percent < 70 ? "Checking installed files…" : "Installing Builder files…";
        Bar.Value = percent / 100.0;   // the shared ProgressBar style runs from 0 to 1
        Percent.Text = $"{percent}%";
        Percent.Visibility = Visibility.Visible;
    }

    void Window_Drag(object sender, MouseButtonEventArgs e) { if (e.ButtonState == MouseButtonState.Pressed) DragMove(); }
    void Minimize_Click(object sender, RoutedEventArgs e) => WindowState = WindowState.Minimized;
    void Close_Click(object sender, RoutedEventArgs e) => Close();
}
