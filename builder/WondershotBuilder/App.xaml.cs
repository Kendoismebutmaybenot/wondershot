using System.Windows;
using System.Windows.Controls;

namespace WondershotBuilder;

public partial class App : Application
{
    protected override void OnStartup(StartupEventArgs e)
    {
        if (e.Args is ["--update-progress"])
        {
            base.OnStartup(e);
            ShowUpdateProgress();
            return;
        }
        BuilderUpdate.Cleanup(e.Args);
        StartupUri = new Uri("MainWindow.xaml", UriKind.Relative);
        base.OnStartup(e);
    }

    async void ShowUpdateProgress()
    {
        var label = new TextBlock { Text = "Preparing the Builder update…", Foreground = System.Windows.Media.Brushes.Black };
        var bar = new ProgressBar { Height = 16, Margin = new Thickness(0, 12, 0, 0), IsIndeterminate = true };
        var panel = new StackPanel { Margin = new Thickness(20) };
        panel.Children.Add(label);
        panel.Children.Add(bar);
        var window = new Window { Title = "Updating Wondershot Builder", Content = panel, Width = 400,
            SizeToContent = SizeToContent.Height, ResizeMode = ResizeMode.NoResize,
            WindowStartupLocation = WindowStartupLocation.CenterScreen };
        window.Show();
        while (await Task.Run(Console.ReadLine) is string line)
        {
            if (!int.TryParse(line, out int percent)) continue;
            bar.IsIndeterminate = false;
            bar.Value = percent;
            label.Text = $"Checking and installing Builder files… {percent}%";
        }
        window.Close();
    }
}
