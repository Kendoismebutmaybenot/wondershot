using System.Diagnostics;
using System.IO;
using System.Windows;

namespace WondershotBuilder;

public partial class App : Application
{
    protected override void OnStartup(StartupEventArgs e)
    {
        var cli = e.Args is ["--cli", ..];
        var args = cli ? e.Args[1..] : e.Args;
        // --play is this app's own; --cli --play without --update stays make_wonder.py's, as it always was
        if (PlayRequest.Parse(args) is { } request && (!cli || request.Update))
        {
            StartPlay(e, request, cli, null);
            return;
        }
        if (cli)
        {
            Shutdown(RunCli(args));
            return;
        }
        // The Builder reopened by its own update, in the middle of a --play --update
        if (WondershotBuilder.MainWindow.TakePlayPlan() is { } plan)
        {
            BuilderUpdate.Cleanup(e.Args);
            StartPlay(e, new PlayRequest(false, false, plan.Out, plan.Profile), plan.Cli, plan);
            return;
        }
        Motion.Register();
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

    static int RunCli(string[] args)
    {
        try
        {
            var tools = Tools.Find() ?? throw new IOException("The Wondershot build tools are missing.");
            var info = tools.StartInfo(args);
            info.RedirectStandardOutput = true;
            info.RedirectStandardError = true;
            using var process = Process.Start(info)
                ?? throw new IOException("Python could not be started.");
            var output = process.StandardOutput.BaseStream.CopyToAsync(Console.OpenStandardOutput());
            var error = process.StandardError.BaseStream.CopyToAsync(Console.OpenStandardError());
            process.WaitForExit();
            Task.WhenAll(output, error).GetAwaiter().GetResult();
            return process.ExitCode;
        }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or IOException)
        {
            Console.Error.WriteLine(e.Message);
            return 1;
        }
    }

    async void StartPlay(StartupEventArgs e, PlayRequest request, bool cli, PlayPlan? resume)
    {
        ShutdownMode = ShutdownMode.OnExplicitShutdown;
        Motion.Register();
        base.OnStartup(e);
        Shutdown(await Play(request, cli, resume));
    }

    static async Task<int> Play(PlayRequest request, bool cli, PlayPlan? resume)
    {
        try
        {
            if (request.Error != null) throw new ArgumentException(request.Error);
            using var log = OpenPlayLog();
            var flow = new PlayFlow(request, cli, line =>
            {
                Console.Out.WriteLine(line);
                Console.Out.Flush();
                log?.WriteLine(line);
            }, resume);
            await flow.Recover();
            if (flow.HasWork)
            {
                // Without a desktop the same work runs with its lines alone
                var outcome = Desktop ? await new PlayWindow(flow, Tools.Find()?.Root).Run() : await flow.Update();
                if (outcome != PlayOutcome.Play) return 0;
                if (flow.Problem.Length > 0) Console.Error.WriteLine(flow.Problem);
                // (with no one to ask, a game an update may have left incomplete is not started)
                if (!Desktop && !flow.Intact) return 1;
                if (flow.Cancelled || !flow.Intact) await flow.Recover();
            }
            log?.Flush();
            return await Task.Run(flow.Launch);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException or System.ComponentModel.Win32Exception)
        {
            Console.Error.WriteLine(e.Message);
            if (Desktop) MessageBox.Show(e.Message, "Wondershot", MessageBoxButton.OK, MessageBoxImage.Error);
            return 1;
        }
    }

    static bool Desktop => Environment.UserInteractive && Environment.GetEnvironmentVariable("WONDERSHOT_HEADLESS") != "1";

    static StreamWriter? OpenPlayLog()
    {
        try
        {
            var folder = Path.Combine(AppContext.BaseDirectory, "logs");
            Directory.CreateDirectory(folder);
            return new StreamWriter(Path.Combine(folder, "play-update.log")) { AutoFlush = true };
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return null; }
    }

    async void ShowUpdateProgress()
    {
        var window = new UpdateWindow();
        window.Show();
        while (await Task.Run(Console.ReadLine) is string line) window.Report(line);
        window.Close();
    }
}
