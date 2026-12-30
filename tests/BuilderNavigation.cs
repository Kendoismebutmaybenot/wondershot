// Compiled only in the disposable WPF test project by builder_navigation.py.
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Interop;
using System.Runtime.InteropServices;

namespace WondershotBuilder;

public partial class MainWindow
{
    [DllImport("user32")] static extern bool SetCursorPos(int x, int y);
    [DllImport("user32")] static extern IntPtr WindowFromPoint(long point);
    [DllImport("user32")] static extern void mouse_event(int flags, int x, int y, int data, UIntPtr extra);
    static IEnumerable<T> Descendants<T>(DependencyObject parent) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
        {
            var child = VisualTreeHelper.GetChild(parent, i);
            if (child is T match) yield return match;
            foreach (var sub in Descendants<T>(child)) yield return sub;
        }
    }

    // Public menu behavior under the same direction/confirm/back handler as the SDL controller.
    void ExerciseSetupDirections()
    {
        static void Check(bool pass, string label)
        {
            if (!pass) throw new Exception(label + " (focus: " + Keyboard.FocusedElement + ")");
        }
        bool FocusedLicense(string name) => Keyboard.FocusedElement is System.Windows.Documents.Hyperlink link &&
            new System.Windows.Documents.TextRange(link.ContentStart, link.ContentEnd).Text.Contains(name) &&
            link.Background is SolidColorBrush { Color.A: > 0 };
        Page("home");
        Check(ToolsTile.Focus(), "Build Tools tile");
        Navigate(PadKey.Confirm);
        Check(Dlss.IsKeyboardFocused, "Build Tools starts at DLSS");
        for (int cycle = 0; cycle < 3; ++cycle)
        {
            Navigate(PadKey.Down);
            Check(FocusedLicense("NVIDIA"), "NVIDIA link has a visible focus cue");
            Navigate(PadKey.Down);
            Check(Dlssd.IsKeyboardFocused, "Ray Reconstruction checkbox reachable under DLSS's");
            bool dlss = Dlss.IsChecked == true;
            Navigate(PadKey.Confirm);
            Check(Dlssd.IsChecked == true && Dlss.IsChecked == true, "checking Ray Reconstruction checks DLSS");
            Check(Dlss.Focus(), "DLSS again");
            Navigate(PadKey.Confirm);
            Check(Dlss.IsChecked == false && Dlssd.IsChecked == false, "unchecking DLSS clears Ray Reconstruction");
            if (dlss) Navigate(PadKey.Confirm);
            Check(Dlssd.Focus(), "back to Ray Reconstruction");
            Navigate(PadKey.Down);
            Check(Dlssg.IsKeyboardFocused, "DLSS Frame Generation checkbox reachable");
            Navigate(PadKey.Confirm);
            Check(Dlssg.IsChecked == true && Dlss.IsChecked == true, "checking Frame Generation checks DLSS");
            Check(Dlss.Focus(), "DLSS once more");
            Navigate(PadKey.Confirm);
            Check(Dlss.IsChecked == false && Dlssg.IsChecked == false, "unchecking DLSS clears Frame Generation");
            if (dlss) Navigate(PadKey.Confirm);
            Check(Dlssg.Focus(), "back to Frame Generation");
            Navigate(PadKey.Down);
            Check(FocusedLicense("Streamline"), "Streamline licence reachable");
            Navigate(PadKey.Down);
            Check(Fsr4.IsKeyboardFocused, "FSR checkbox reachable");
            Navigate(PadKey.Down);
            Check(FocusedLicense("AMD"), "AMD link has a visible focus cue");
            Navigate(PadKey.Down);
            Check(FsrFg.IsKeyboardFocused, "AMD Frame Generation checkbox reachable");
            bool fsr = Fsr4.IsChecked == true;
            Navigate(PadKey.Confirm);
            Check(FsrFg.IsChecked == true && Fsr4.IsChecked == true, "checking AMD Frame Generation checks FSR 4");
            Check(Fsr4.Focus(), "FSR again");
            Navigate(PadKey.Confirm);
            Check(Fsr4.IsChecked == false && FsrFg.IsChecked == false, "unchecking FSR 4 clears it");
            if (fsr) Navigate(PadKey.Confirm);
            Check(FsrFg.Focus(), "back to AMD Frame Generation");
            Navigate(PadKey.Down);
            Check(Xess.IsKeyboardFocused, "XeSS checkbox reachable");
            bool original = Xess.IsChecked == true;
            Navigate(PadKey.Confirm);
            Check(Xess.IsChecked != original, "controller toggles XeSS without leaving Build Tools");
            Navigate(PadKey.Confirm);
            Check(Xess.IsChecked == original, "second press restores the XeSS selection");
            Navigate(PadKey.Down);
            Check(FocusedLicense("Intel"), "Intel licence reachable");
            Navigate(PadKey.Down);
            Check(Keyboard.FocusedElement is Button { Tag: "prepare" }, "Build reachable");
            Navigate(PadKey.Up);
            Check(PortableWorkspace.IsKeyboardFocused, "Up from Build stays in the right column");
            Navigate(PadKey.Left);
            Check(Dlss.IsKeyboardFocused || Dlssd.IsKeyboardFocused || Dlssg.IsKeyboardFocused || FocusedLicense("NVIDIA")
                  || FocusedLicense("Streamline"), "Left crosses to the tools column");
            Check(PortableWorkspace.Focus(), "workspace");
            Navigate(PadKey.Down);
            Check(Keyboard.FocusedElement is Button { Tag: "prepare" }, "Down from the workspace is Build");
            Navigate(PadKey.Down);
            Check(HomeButton.IsKeyboardFocused, "Back reachable");
            Navigate(PadKey.Down);
            Check(Dlss.IsKeyboardFocused, "Down wraps instead of bouncing between Build and Back");
        }
        Navigate(PadKey.Up);
        Check(HomeButton.IsKeyboardFocused, "Up wraps in reverse");
        Navigate(PadKey.Down);
        Check(Dlss.IsKeyboardFocused, "Down from Back returns to the page's start");
        Navigate(PadKey.Back);
        Check(view == "home" && ToolsTile.IsKeyboardFocused, "controller Back restores Build Tools tile");

        Page("settings");
        Check(WorkspaceChoice.IsKeyboardFocused, "Settings focuses workspace");
        Navigate(PadKey.Confirm);
        Check(WorkspaceChoice.IsDropDownOpen, "workspace picker opens");
        Navigate(PadKey.Down);
        Navigate(PadKey.Back);
        Check(!WorkspaceChoice.IsDropDownOpen && WorkspaceChoice.IsKeyboardFocused, "Back closes only the picker");
        Navigate(PadKey.Back);
        Check(view == "home", "second Back returns to home");
    }


    async void Exercise()
    {
        void Check(bool condition, string label)
        {
            if (!condition) throw new Exception(label + " on " + view + " focus " + Keyboard.FocusedElement);
        }
        try
        {
            Topmost = true;
            Activate();
            await Task.Delay(600);
            var gate = new PadRepeat();
            Check(!gate.Accept(PadKey.Confirm, 0), "held at connect");
            gate.Accept(PadKey.None, 1);
            Check(gate.Accept(PadKey.Confirm, 2) && !gate.Accept(PadKey.Confirm, 900), "held");
            gate.Accept(PadKey.None, 901);
            Check(gate.Accept(PadKey.Up, 902) && !gate.Accept(PadKey.Up, 1100) && gate.Accept(PadKey.Up, 1300), "repeat");
            Check(PadRepeat.Stick(5000, -4000) == PadKey.None && PadRepeat.Stick(-32768, 0) == PadKey.Left, "axes");
            ExerciseSetupDirections();
            if (Environment.GetEnvironmentVariable("BUILDER_TEST_BUILD_TOOLS_ONLY") == "1")
            {
                File.WriteAllText("passed.txt", "Build Tools: controller focus, XeSS selection, licences and return paths OK.");
                Application.Current.Shutdown();
                return;
            }
            var log = new List<string> { System.Windows.Automation.AutomationProperties.GetName(PadPrompts) };
            log.Add("Build Tools direction, links, wrap, and Settings popup");
            foreach (bool ps in new[] { true, false })
            {
                var hint = new TextBlock();
                Controller.ShowPrompts(hint, ps, true, true);
                var icons = hint.Inlines.OfType<System.Windows.Documents.InlineUIContainer>().ToArray();
                Check(icons.Length == 3 && icons.All(icon => (((Border)icon.Child).Child is System.Windows.Shapes.Path) == ps),
                    "prompt icons");
                Check(!hint.Text.Contains("Cross") && !hint.Text.Contains("Square"), "visible prompt names");
                Controller.ShowPrompts(hint, ps, true, false);
                Check(!hint.Text.Contains("Jump"), "reduced prompts");
            }
            foreach (var mode in new[] { "pad", "keyboard", "mouse" })
            {
                DeleteCacheButton.ApplyTemplate();
                var ring = (Border)DeleteCacheButton.Template.FindName("focus", DeleteCacheButton);
                var label = Descendants<TextBlock>(DeleteCacheButton).Single(t => t.Text == "Delete Build Cache");
                Check(ring.TranslatePoint(new Point(0, ring.ActualHeight), label).Y <= 0, "focus overlaps cache label");
                void KeyPress(Key key)
                {
                    var element = (UIElement)Keyboard.FocusedElement;
                    var args = new KeyEventArgs(Keyboard.PrimaryDevice, PresentationSource.FromVisual(element), 1, key);
                    foreach (var evt in new[] { Keyboard.PreviewKeyDownEvent, Keyboard.KeyDownEvent, Keyboard.KeyUpEvent })
                    {
                        if (evt == Keyboard.KeyUpEvent) args.Handled = false;
                        args.RoutedEvent = evt;
                        element.RaiseEvent(args);
                    }
                }
                void Click(Control c)
                {
                    Check(c.IsVisible && c.IsEnabled && c.Focus(), "unavailable " + c.Name);
                    var hwnd = new WindowInteropHelper(Window.GetWindow(c)).Handle;
                    if (mode == "pad") Navigate(PadKey.Confirm);
                    if (mode == "keyboard")
                    {
                        KeyPress(Key.Space);
                    }
                    if (mode == "mouse")
                    {
                        var screen = c.PointToScreen(new Point(c.ActualWidth / 2, c.ActualHeight / 2));
                        Check(WindowFromPoint(((long)(int)screen.Y << 32) | (uint)(int)screen.X) == hwnd, "not over test window");
                        SetCursorPos((int)screen.X, (int)screen.Y);
                        mouse_event(2, 0, 0, 0, UIntPtr.Zero);
                        mouse_event(4, 0, 0, 0, UIntPtr.Zero);
                        var frame = new System.Windows.Threading.DispatcherFrame();
                        var timer = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromMilliseconds(85) };
                        timer.Tick += (_, _) => { timer.Stop(); frame.Continue = false; };
                        timer.Start();
                        System.Windows.Threading.Dispatcher.PushFrame(frame);
                    }
                }
                void Return()
                {
                    if (mode == "pad") Navigate(PadKey.Back);
                    else if (mode == "keyboard") KeyPress(Key.Escape);
                    else Click(HomeButton);
                }
                foreach (var tile in new[] { GameTile, ToolsTile, InstallTile, PrepareTile, DockUpdate, SettingsButton })
                {
                    Click(tile);
                    await Task.Delay(35);
                    Check(view == (string)tile.Tag, mode + " " + tile.Name);
                    log.Add(mode + " " + view);
                    if (tile == DockUpdate)
                    {
                        Click(AdvancedButton);
                        Check(view == "advanced", "advanced");
                        Return();
                        Check(view == "update" && AdvancedButton.IsKeyboardFocused, "advanced return");
                    }
                    if (tile == InstallTile || tile == PrepareTile || tile == ToolsTile)
                    {
                        var link = Descendants<Button>(SetupPage).First(b => b.IsVisible && b.Tag is "prepare" or "game");
                        Click(link);
                        Check(view == (string)link.Tag, "setup link");
                        Return();
                        Check(link.IsKeyboardFocused, "setup link return");
                    }
                    Return();
                    await Task.Delay(35);
                    Check(view == "home" && tile.IsKeyboardFocused, mode + " return " + tile.Name);
                }
                Width = 700;
                Height = 480;
                await Task.Delay(150);
                Click(GameTile);
                Click(ModesNextButton);
                Check(view == "files", "compact");
                Click(ToolsNextButton);
                Return();
                Check(view == "files" && ToolsNextButton.IsKeyboardFocused, "nested return");
                Click(SourceBackButton);
                Check(view == "game" && ModesNextButton.IsKeyboardFocused, "files return");
                Return();
                Click(SettingsButton);
                if (mode == "keyboard") KeyPress(Key.Enter);
                else Click(WorkspaceChoice);
                await Task.Delay(100);
                Check(WorkspaceChoice.IsDropDownOpen, mode + " dropdown");
                if (mode == "pad") Navigate(PadKey.Back);
                else WorkspaceChoice.IsDropDownOpen = false;
                await Task.Delay(120);
                WorkspaceChoice.SelectedIndex = 1;
                Return();
                Check(PortableWorkspace.IsChecked == false, "workspace choice");
                Motion.Enter(Body, false, false);
                Check(!Body.HasAnimatedProperties, "reduce motion");
                Check(view == "home", "dropdown back");
                WorkspaceChoice.SelectedIndex = 0;
                Page("error");
                await Task.Delay(150);
                if (mode == "pad")
                {
                    ErrorBox.Text = "Fixture error";
                    ErrorBox.Focus();
                    Navigate(PadKey.Menu);
                    await Task.Delay(120);
                    Check(ErrorBox.ContextMenu.IsOpen, "context open");
                    Navigate(PadKey.Back);
                    await Task.Delay(120);
                    Check(!ErrorBox.ContextMenu.IsOpen && ErrorBox.IsKeyboardFocused, "context return");
                }
                Return();
                Check(view == "home", "error");
                Page("build");
                await Task.Delay(150);
                Return();
                Check(view == "home", "build");
                log.Add(mode + " compact, dropdown, reduced, error, build");
            }
            foreach (var button in Descendants<Button>(GameFields).Where(b => b.Content is string t && t.EndsWith("…")))
            {
                Page("game");
                button.Focus();
                _ = Dispatcher.BeginInvoke(async () =>
                {
                    await Task.Delay(120);
                    Navigate(PadKey.Down);
                    Navigate(PadKey.Back);
                });
                Navigate(PadKey.Confirm);
                Check(button.IsKeyboardFocused && IsActive, "picker");
                Back();
                log.Add("picker " + button.Content);
            }
            // Controller folder picker: into a folder lands inside it, back up lands on the folder just left.
            var tree = Path.Combine(AppContext.BaseDirectory, "pick");
            Directory.CreateDirectory(Path.Combine(tree, "a"));
            Directory.CreateDirectory(Path.Combine(tree, "b", "inner"));
            Page("game");
            var was = game;
            game = tree;
            ChooseGameFolder.Focus();
            var rows = new List<int>();
            _ = Dispatcher.BeginInvoke(async () =>
            {
                await Task.Delay(120);
                var box = Descendants<ListBox>(Application.Current.Windows.OfType<PadPicker>().Single()).Single();
                rows.Add(box.SelectedIndex);                             // a, the first folder inside
                foreach (var key in new[] { PadKey.Down, PadKey.Confirm })
                {
                    Navigate(key);
                    await Task.Delay(60);
                }
                rows.Add(box.SelectedIndex);                             // b opened: on inner
                foreach (var key in new[] { PadKey.Up, PadKey.Up, PadKey.Confirm })
                {
                    Navigate(key);
                    await Task.Delay(60);
                }
                rows.Add(box.SelectedIndex);                             // back up: on b again
                Navigate(PadKey.Back);
            });
            Navigate(PadKey.Confirm);
            Check(rows.SequenceEqual(new[] { 2, 2, 3 }), "picker rows " + string.Join(",", rows));
            game = was;
            Back();
            log.Add("picker into a folder and back up");
            building = true;
            Bar.Begin();
            Bar.Report(.75);
            Page("build");
            CancelButton.Focus();
            Navigate(PadKey.Confirm);
            Check(CancelButton.IsEnabled && building && Bar.Jumping == Motion.Enabled, "jump cancelled build");
            await Task.Delay(500);
            Check(!Bar.Jumping, "jump landing");
            Activate();
            await Task.Delay(40);
            Check(IsActive, "fixture lost focus");
            Navigate(PadKey.Confirm);
            Check(Bar.Jumping == Motion.Enabled, "second jump");
            await Task.Delay(500);
            // A click on the lead runner jumps too; a click on the track beside him falls through to what is below.
            var lead = Bar.Lead;
            Check(!lead.IsEmpty, "lead runner drawn");
            Check(Bar.InputHitTest(new Point(lead.Left - 30, lead.Top + lead.Height / 2)) == null, "track blocks clicks");
            var runner = Bar.PointToScreen(new Point(lead.Left + lead.Width / 2, lead.Top + lead.Height / 2));
            SetCursorPos((int)runner.X, (int)runner.Y);
            mouse_event(2, 0, 0, 0, UIntPtr.Zero);
            mouse_event(4, 0, 0, 0, UIntPtr.Zero);
            await Task.Delay(60);
            Check(Bar.Jumping == Motion.Enabled && CancelButton.IsEnabled && building, "click jump");
            await Task.Delay(500);
            building = false;
            Bar.Stop();
            Back();
            log.Add("jump, landing, second jump, click jump");
            DeleteCacheButton.Focus();
            bool trapped = false;
            _ = Dispatcher.BeginInvoke(async () =>
            {
                await Task.Delay(100);
                trapped = !IsActive && Keyboard.FocusedElement is Button { Content: "No" };
                Navigate(PadKey.Back);
            });
            Navigate(PadKey.Confirm);
            Check(trapped && DeleteCacheButton.IsKeyboardFocused, "modal");
            // A focus ring added while the page settles must end on its control, with no mouse move to relayout it.
            Page("game");
            Check(ChooseGameFolder.Focus(), "folder focus");
            await Task.Delay(450);
            var adorners = System.Windows.Documents.AdornerLayer.GetAdornerLayer(ChooseGameFolder)?.GetAdorners(ChooseGameFolder);
            Check(adorners is { Length: 1 }, "focus ring");
            var size = new Rect(ChooseGameFolder.RenderSize);
            var drawn = adorners![0].TransformToVisual(this).TransformBounds(size);
            var placed = ChooseGameFolder.TransformToVisual(this).TransformBounds(size);
            Check(Math.Abs(drawn.Top - placed.Top) < .5 && Math.Abs(drawn.Left - placed.Left) < .5,
                $"focus ring at {drawn} for button at {placed}");
            log.Add("focus ring follows settle");
            // After a mouse click, a control that got focus back from Back shows its ring only on hover.
            Page("home");
            var dockRing = (Border)DeleteCacheButton.Template.FindName("focus", DeleteCacheButton);
            Motion.ShowCues(false);
            Check(DeleteCacheButton.Focus(), "dock focus");
            await Task.Delay(50);
            Check(DeleteCacheButton.IsMouseOver || ((SolidColorBrush)dockRing.BorderBrush).Color.A == 0, "ring after mouse");
            Navigate(PadKey.Left);
            Check(Motion.GetCues(this), "controller cues");
            Check(DeleteCacheButton.Focus(), "dock focus again");
            await Task.Delay(50);
            Check(((SolidColorBrush)dockRing.BorderBrush).Color.A != 0, "ring after controller");
            log.Add("focus cues follow input");
            File.WriteAllLines("passed.txt", log);
        }
        catch (Exception ex) { File.WriteAllText("failed.txt", ex.ToString()); }
        Application.Current.Shutdown();
    }
}
