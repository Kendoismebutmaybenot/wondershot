using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;

namespace WondershotBuilder;

enum PadKey { None, Confirm, Back, Select, Menu, Up, Down, Left, Right }

sealed class PadRepeat
{
    PadKey previous;
    long next;
    bool blocked = true;
    internal void ReleaseFirst() => blocked = true;

    internal bool Accept(PadKey key, long now)
    {
        if (key == PadKey.None) { previous = key; blocked = false; return false; }
        if (blocked) return false;
        if (key is PadKey.Confirm or PadKey.Back or PadKey.Select or PadKey.Menu) blocked = true;
        if (key == previous && now < next) return false;
        next = now + (key == previous ? 95 : 350);
        previous = key;
        return true;
    }

    internal static PadKey Stick(int x, int y) =>
        Math.Max(Math.Abs(x), Math.Abs(y)) < 16500 ? PadKey.None :
        Math.Abs(x) > Math.Abs(y) ? x < 0 ? PadKey.Left : PadKey.Right : y < 0 ? PadKey.Up : PadKey.Down;
}

// SDL's game controller subsystem already ships in the offline package. It handles
// XInput and USB/Bluetooth PS5 HID without a virtual device or keyboard injection.
sealed class Controller : IDisposable
{
    const string Lib = "SDL2.dll";
    [DllImport(Lib)] static extern int SDL_InitSubSystem(uint flags);
    [DllImport(Lib)] static extern void SDL_QuitSubSystem(uint flags);
    [DllImport(Lib)] static extern int SDL_SetHint(string name, string value);
    [DllImport(Lib)] static extern void SDL_PumpEvents();
    [DllImport(Lib)] static extern void SDL_FlushEvents(uint first, uint last);
    [DllImport(Lib)] static extern int SDL_NumJoysticks();
    [DllImport(Lib)] static extern int SDL_JoystickGetDeviceInstanceID(int index);
    [DllImport(Lib)] static extern IntPtr SDL_GameControllerOpen(int index);
    [DllImport(Lib)] static extern int SDL_GameControllerGetAttached(IntPtr pad);
    [DllImport(Lib)] static extern int SDL_GameControllerGetType(IntPtr pad);
    [DllImport(Lib)] static extern byte SDL_GameControllerGetButton(IntPtr pad, int button);
    [DllImport(Lib)] static extern short SDL_GameControllerGetAxis(IntPtr pad, int axis);
    [DllImport(Lib)] static extern void SDL_GameControllerClose(IntPtr pad);
    [DllImport("user32")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out int id);

    const uint GameController = 0x2000;
    readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromMilliseconds(16) };
    readonly Dictionary<int, (IntPtr Handle, PadRepeat Gate)> pads = new();
    readonly Action<PadKey> dispatch;
    readonly TextBlock prompts;
    long scan;
    bool running;
    (bool PS, bool Build, bool Motion)? lastPrompt;
    internal bool Building { get; set; }
    bool playStation;

    internal Controller(string? tools, TextBlock prompts, Action<PadKey> dispatch)
    {
        this.prompts = prompts;
        this.dispatch = dispatch;
        // SDL2.dll is sdl2-compat, which loads "SDL3.dll" by bare name: the exe's folder, System32 and PATH are searched,
        // never the folder it sits in. Load the bundled SDL3 first by its full path so that lookup finds it, and so a
        // different SDL3 on PATH is not used instead.
        string sdl = tools == null ? "" : Path.Combine(tools, "third_party", "sdl2");
        if (tools == null || !NativeLibrary.TryLoad(Path.Combine(sdl, "SDL3.dll"), out _)
            || !NativeLibrary.TryLoad(Path.Combine(sdl, Lib), out _)) return;
        SDL_SetHint("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1"); // WPF owns the window, not SDL.
        if (SDL_InitSubSystem(GameController) != 0) return;
        running = true;
        timer.Tick += Tick;
        timer.Start();
    }

    internal void ReleaseFirst()
    {
        foreach (var pad in pads.Values) pad.Gate.ReleaseFirst();
    }

    static PadKey Read(IntPtr pad)
    {
        bool Down(int index) => SDL_GameControllerGetButton(pad, index) != 0;
        return Down(1) ? PadKey.Back : Down(0) ? PadKey.Confirm : Down(2) ? PadKey.Select :
            Down(6) ? PadKey.Menu : Down(11) ? PadKey.Up : Down(12) ? PadKey.Down :
            Down(13) ? PadKey.Left : Down(14) ? PadKey.Right :
            PadRepeat.Stick(SDL_GameControllerGetAxis(pad, 0), SDL_GameControllerGetAxis(pad, 1));
    }

    void Tick(object? sender, EventArgs e)
    {
        SDL_PumpEvents();
        SDL_FlushEvents(0, 0xffff);
        long now = Environment.TickCount64;
        if (now >= scan)
        {
            scan = now + 750;
            foreach (var (id, pad) in pads.ToArray())
                if (SDL_GameControllerGetAttached(pad.Handle) == 0)
                {
                    SDL_GameControllerClose(pad.Handle);
                    pads.Remove(id);
                    lastPrompt = null;
                }
            for (int i = 0; i < SDL_NumJoysticks(); i++)
            {
                int id = SDL_JoystickGetDeviceInstanceID(i);
                if (id < 0 || pads.ContainsKey(id)) continue;
                var handle = SDL_GameControllerOpen(i);
                if (handle != IntPtr.Zero) pads.Add(id, (handle, new()));
            }
            if (pads.Count == 0 && prompts.Inlines.Count > 0) ClearPrompts();
        }
        GetWindowThreadProcessId(GetForegroundWindow(), out int pid);
        if (pid != Environment.ProcessId) { ReleaseFirst(); return; }
        foreach (var (handle, gate) in pads.Values)
        {
            var key = Read(handle);
            if (lastPrompt == null || key != PadKey.None)
                playStation = SDL_GameControllerGetType(handle) is 4 or 7;
            var hint = (playStation, Building && Application.Current.MainWindow.IsActive, Motion.Enabled);
            if (lastPrompt != hint)
            {
                lastPrompt = hint;
                ShowPrompts(prompts, hint.playStation, hint.Item2, hint.Enabled);
            }
            if (!gate.Accept(key, now)) continue;
            // Don't block the timer in a nested ShowDialog message loop.
            var window = Application.Current.Windows.OfType<Window>().FirstOrDefault(w => w.IsActive);
            if (window != null) window.Dispatcher.BeginInvoke(DispatcherPriority.Input, () =>
            {
                if (running && window.IsActive) dispatch(key);
            });
            break;
        }
    }

    internal static void ShowPrompts(TextBlock row, bool ps, bool building, bool motion)
    {
        row.Inlines.Clear();
        var labels = new List<string>();
        void Add(string xbox, string shape, string path, string action)
        {
            if (labels.Count != 0) row.Inlines.Add(new Run("     "));
            labels.Add($"{(ps ? shape : xbox)} {action}");
            var icon = new Border
            {
                Width = 21, Height = 21, CornerRadius = new CornerRadius(11),
                Background = Brushes.Black,
                BorderBrush = Brushes.White, BorderThickness = new Thickness(1),
                Child = ps ? new System.Windows.Shapes.Path
                {
                    Data = Geometry.Parse(path), Stroke = Brushes.White, StrokeThickness = 2,
                    StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round,
                    Width = 19, Height = 19
                } : new TextBlock
                {
                    Text = xbox, Foreground = Brushes.White, FontWeight = FontWeights.Bold, FontSize = 13,
                    HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center
                }
            };
            row.Inlines.Add(new InlineUIContainer(icon) { BaselineAlignment = BaselineAlignment.Center });
            row.Inlines.Add(new Run(" " + action));
        }
        if (!building || motion)
            Add("A", "Cross", "M5,5 L14,14 M14,5 L5,14", building ? "Jump" : "Select");
        if (building)
            Add("X", "Square", "M5,5 H14 V14 H5 Z", "Select");
        Add("B", "Circle", "M4,9.5 A5.5,5.5 0 1 0 15,9.5 A5.5,5.5 0 1 0 4,9.5", building ? "Stop" : "Back");
        System.Windows.Automation.AutomationProperties.SetName(row, string.Join(", ", labels));
    }

    public void Dispose()
    {
        timer.Stop();
        if (!running) return;
        running = false;
        foreach (var pad in pads.Values) SDL_GameControllerClose(pad.Handle);
        pads.Clear();
        SDL_QuitSubSystem(GameController);
        ClearPrompts();
    }

    void ClearPrompts()
    {
        lastPrompt = null;
        prompts.Inlines.Clear();
        System.Windows.Automation.AutomationProperties.SetName(prompts, "");
    }
}

public partial class MainWindow
{
    Controller? controller;
    bool controllerClick;
    Process? launched;

    void StartController()
    {
        foreach (var box in new[] { LogBox, ErrorBox })
        {
            var menu = new ContextMenu();
            menu.Items.Add(new MenuItem { Header = "Copy", Command = ApplicationCommands.Copy, CommandTarget = box });
            menu.Items.Add(new MenuItem { Header = "Select All", Command = ApplicationCommands.SelectAll, CommandTarget = box });
            menu.Closed += (_, _) => { if (box.IsVisible) box.Focus(); };
            box.ContextMenu = menu;
        }
        controller = new Controller(tools?.Root, PadPrompts, Navigate) { Building = building };
    }

    // WPF spatial navigation can put focus on an inline licence link without a cue and then
    // bounce between two controls at the page edge. Use the visible page's own reading order for
    // Up/Down, and keep Left/Right spatial when it finds another real action on the same page.
    bool MoveSetupFocus(IInputElement? focus, PadKey key)
    {
        var actions = new List<IInputElement>();
        void VisitInlines(InlineCollection inlines)
        {
            foreach (var inline in inlines)
                if (inline is Hyperlink link && link.Focusable && link.IsEnabled) actions.Add(link);
                else if (inline is Span span) VisitInlines(span.Inlines);
        }
        void Visit(DependencyObject node)
        {
            if (node is UIElement { IsVisible: false } or UIElement { IsEnabled: false }) return;
            if (node is Control control && node is ButtonBase or ComboBox)
            {
                if (control.Focusable && control.IsTabStop) actions.Add(control);
                return;  // template thumbs, toggle buttons and popup items aren’t page actions
            }
            if (node is TextBlock text)
            {
                VisitInlines(text.Inlines);
                return;
            }
            for (int i = 0; i < VisualTreeHelper.GetChildrenCount(node); i++) Visit(VisualTreeHelper.GetChild(node, i));
        }
        Visit(SetupPage);
        if (HomeButton is { IsVisible: true, IsEnabled: true }) actions.Add(HomeButton);
        if (actions.Count == 0) return false;

        int index = focus == null ? -1 : actions.IndexOf(focus);
        if (index >= 0 && key is PadKey.Left or PadKey.Right && focus is UIElement control &&
            control.PredictFocus(key == PadKey.Left ? FocusNavigationDirection.Left : FocusNavigationDirection.Right)
                is IInputElement target && target != focus && actions.Contains(target) &&
            Keyboard.Focus(target) == target)
            return true;
        int step = key is PadKey.Up or PadKey.Left ? -1 : 1;
        for (int i = 0; i < actions.Count; ++i)
        {
            index = index < 0 ? (step > 0 ? 0 : actions.Count - 1) : (index + step + actions.Count) % actions.Count;
            var next = actions[index];
            if (Keyboard.Focus(next) == next) return true;
        }
        return false;
    }

    void Navigate(PadKey key)
    {
        if (updatingBuilder || launched is { HasExited: false }) return;
        var active = Application.Current.Windows.OfType<Window>().FirstOrDefault(w => w.IsActive);
        if (active == null || active == this && !IsEnabled) return;
        Motion.ShowCues(true);
        var focus = Keyboard.FocusedElement;
        if (key == PadKey.Menu)
        {
            if (focus is TextBox { ContextMenu: { } context } box)
            {
                context.PlacementTarget = box;
                context.Placement = PlacementMode.Center;
                context.IsOpen = true;
                context.MoveFocus(new TraversalRequest(FocusNavigationDirection.First));
            }
            return;
        }
        if (focus is MenuItem item && ItemsControl.ItemsControlFromItemContainer(item) is ContextMenu menu)
        {
            if (key == PadKey.Back) menu.IsOpen = false;
            else if (key == PadKey.Confirm)
            {
                var peer = new System.Windows.Automation.Peers.MenuItemAutomationPeer(item);
                if (peer.GetPattern(System.Windows.Automation.Peers.PatternInterface.Invoke)
                    is System.Windows.Automation.Provider.IInvokeProvider invoke) invoke.Invoke();
            }
            else item.MoveFocus(new TraversalRequest(key == PadKey.Up ? FocusNavigationDirection.Up : FocusNavigationDirection.Down));
            return;
        }
        if (active == this && WorkspaceChoice.IsVisible && WorkspaceChoice.IsDropDownOpen)
        {
            int i = focus is ComboBoxItem option ? WorkspaceChoice.Items.IndexOf(option) : WorkspaceChoice.SelectedIndex;
            if (key is PadKey.Back or PadKey.Confirm)
            {
                if (key == PadKey.Confirm) WorkspaceChoice.SelectedIndex = i;
                WorkspaceChoice.IsDropDownOpen = false;
                WorkspaceChoice.Focus();
            }
            else ((ComboBoxItem)WorkspaceChoice.Items[Math.Clamp(i + (key is PadKey.Up or PadKey.Left ? -1 : 1), 0, WorkspaceChoice.Items.Count - 1)]).Focus();
            return;
        }
        if (key == PadKey.Back)
        {
            if (active != this) active.Close();
            else if (building)
            {
                if (CancelButton.IsEnabled && Prompt.Show(this, "Stop the current build?", "Wondershot Builder",
                    MessageBoxButton.YesNo) == MessageBoxResult.Yes && building) Cancel_Click(this, new());
            }
            else Back();
            return;
        }
        if (active == this && building && key == PadKey.Confirm)
        {
            // Jump never activates the focused Cancel button, including in reduced motion.
            Bar.Jump();
            return;
        }
        if (key == PadKey.Select)
        {
            if (!building || active != this) return;
            key = PadKey.Confirm;
        }
        if (active is PadPicker picker && picker.Handle(key)) return;
        if (key == PadKey.Confirm)
        {
            if (focus is ComboBox combo) combo.IsDropDownOpen = true;
            else if (focus is Hyperlink link) link.DoClick();
            else if (focus is ButtonBase { IsEnabled: true, IsVisible: true } button && Window.GetWindow(button) == active)
            {
                if (button is ToggleButton toggle) toggle.IsChecked = button is RadioButton || toggle.IsChecked != true;
                controllerClick = true;
                try { button.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent, button)); }
                finally { controllerClick = false; }
            }
            return;
        }
        if (active == this && SetupPage.IsVisible && MoveSetupFocus(focus, key)) return;
        var direction = key switch
        {
            PadKey.Left => FocusNavigationDirection.Left, PadKey.Right => FocusNavigationDirection.Right,
            PadKey.Up => FocusNavigationDirection.Up, _ => FocusNavigationDirection.Down
        };
        var request = new TraversalRequest(direction);
        var moved = focus switch
        {
            UIElement control => control.MoveFocus(request),
            ContentElement content => content.MoveFocus(request),
            _ => false
        };
        if (!moved) active.MoveFocus(new TraversalRequest(key is PadKey.Up or PadKey.Left ?
            FocusNavigationDirection.Previous : FocusNavigationDirection.Next));
    }
}
