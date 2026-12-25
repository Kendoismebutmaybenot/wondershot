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

enum PadKey { None, Confirm, Back, Select, Menu, Up, Down, Left, Right, PrevTab, NextTab }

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
        if (key is PadKey.Confirm or PadKey.Back or PadKey.Select or PadKey.Menu or PadKey.PrevTab or PadKey.NextTab) blocked = true;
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
    // Above rendering: the focus ring redraws every frame, and at the default Background priority the pad was read so
    // rarely on a busy page that a tapped button went unnoticed.
    readonly DispatcherTimer timer = new(DispatcherPriority.Normal) { Interval = TimeSpan.FromMilliseconds(16) };
    readonly Dictionary<int, (IntPtr Handle, PadRepeat Gate)> pads = new();
    readonly Action<PadKey> dispatch;
    readonly TextBlock prompts;
    long scan;
    bool running;
    (bool PS, bool Build, bool Motion, bool Tabs)? lastPrompt;
    internal bool Building { get; set; }
    internal Func<bool>? Tabs { get; set; }   // (the page shown has tabs: LB and RB switch them)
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
            Down(13) ? PadKey.Left : Down(14) ? PadKey.Right : Down(9) ? PadKey.PrevTab : Down(10) ? PadKey.NextTab :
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
            var main = Application.Current.MainWindow.IsActive;
            var hint = (playStation, Building && main, Motion.Enabled, main && Tabs?.Invoke() == true);
            if (lastPrompt != hint)
            {
                lastPrompt = hint;
                ShowPrompts(prompts, hint.playStation, hint.Item2, hint.Enabled, hint.Item4);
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

    internal static void ShowPrompts(TextBlock row, bool ps, bool building, bool motion, bool tabs = false)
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
        if (tabs)
        {
            foreach (var shoulder in ps ? new[] { "L1", "R1" } : ["LB", "RB"])
            {
                row.Inlines.Add(new Run(shoulder == "LB" || shoulder == "L1" ? "     " : " "));
                row.Inlines.Add(new InlineUIContainer(new Border
                {
                    CornerRadius = new CornerRadius(5), Background = Brushes.Black, BorderBrush = Brushes.White,
                    BorderThickness = new Thickness(1), Padding = new Thickness(4, 1, 4, 2),
                    Child = new TextBlock { Text = shoulder, Foreground = Brushes.White, FontWeight = FontWeights.Bold, FontSize = 11 }
                }) { BaselineAlignment = BaselineAlignment.Center });
            }
            row.Inlines.Add(new Run(" Tab"));
            labels.Add(ps ? "L1 and R1 Tab" : "LB and RB Tab");
        }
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
        controller = new Controller(tools?.Root, PadPrompts, Navigate) { Building = building, Tabs = () => view == "mods" && ModsView.TabsShown };
    }

    // The d-pad follows what is on screen. WPF's own spatial navigation jumps from a row's end to the far corner and can
    // land on a licence link with no cue, so every page and dialog picks its target here, from where the controls are drawn.
    static List<(IInputElement Element, Rect At)> PadTargets(Window root)
    {
        var found = new List<(IInputElement, Rect)>();
        void Inlines(InlineCollection inlines, TextBlock text)
        {
            foreach (var inline in inlines)
                if (inline is Hyperlink { Focusable: true, IsEnabled: true } link)
                {
                    var at = link.ContentStart.GetCharacterRect(LogicalDirection.Forward);
                    at.Union(link.ContentEnd.GetCharacterRect(LogicalDirection.Backward));
                    found.Add((link, text.TransformToAncestor(root).TransformBounds(at)));
                }
                else if (inline is Span span) Inlines(span.Inlines, text);
        }
        void Visit(DependencyObject node)
        {
            if (node is UIElement { IsVisible: false } or UIElement { IsEnabled: false }) return;
            if (node is Control control && node is ButtonBase or ComboBox or TextBox)
            {
                if (control.Focusable && control.IsTabStop)
                    found.Add((control, control.TransformToAncestor(root).TransformBounds(new Rect(control.RenderSize))));
                return;  // template thumbs, toggle buttons and popup items aren't page actions
            }
            if (node is TextBlock text)
            {
                Inlines(text.Inlines, text);
                return;
            }
            for (int i = 0; i < VisualTreeHelper.GetChildrenCount(node); i++) Visit(VisualTreeHelper.GetChild(node, i));
        }
        Visit(root);
        return found;
    }

    // Up and Down follow columns: a control inside a card, or a row of choices, is as wide as the card or the row.
    Rect Column(Window root, IInputElement element, Rect at)
    {
        for (var node = element as DependencyObject; node != null;
             node = node is FrameworkContentElement content ? content.Parent : VisualTreeHelper.GetParent(node))
            if (node is Border panel && panel.Style != null && panel.Style == TryFindResource("Panel")
                || element is RadioButton && node is UniformGrid)
            {
                var border = (FrameworkElement)node;
                var card = border.TransformToAncestor(root).TransformBounds(new Rect(border.RenderSize));
                return new Rect(card.Left, at.Top, card.Width, at.Height);
            }
        return at;
    }

    static double Gap(double from, double to, double otherFrom, double otherTo) =>
        Math.Max(0, Math.Max(otherFrom - to, from - otherTo));

    void MovePadFocus(Window root, IInputElement? focus, PadKey key)
    {
        // Up and Down read a long log before they leave it.
        if (focus is TextBox box && key is PadKey.Up or PadKey.Down &&
            (key == PadKey.Up ? box.VerticalOffset > 0.5 : box.VerticalOffset + box.ViewportHeight < box.ExtentHeight - 0.5))
        {
            for (int i = 0; i < 3; ++i)
                if (key == PadKey.Up) box.LineUp();
                else box.LineDown();
            box.UpdateLayout();
            return;
        }
        var targets = PadTargets(root);
        if (targets.Count == 0) return;
        int index = targets.FindIndex(t => t.Element == focus);
        if (index < 0)
        {
            Keyboard.Focus(targets[0].Element);
            return;
        }
        // Down from Back goes to where the page starts.
        if (focus == HomeButton && key == PadKey.Down && pageEntry != HomeButton &&
            pageEntry != null && targets.Any(t => t.Element == pageEntry))
        {
            Keyboard.Focus(pageEntry);
            return;
        }
        var target = PadTarget(root, targets, index, key);
        // The Mods page has text to read between and below its controls: Up and Down scroll to it first.
        if (root == this && view == "mods" && key is PadKey.Up or PadKey.Down && focus != null &&
            ModsView.ScrollPast(focus, target, key == PadKey.Down)) return;
        if (target != null) Keyboard.Focus(target);
    }

    IInputElement? PadTarget(Window root, List<(IInputElement Element, Rect At)> targets, int index, PadKey key)
    {
        var focus = targets[index].Element;
        var mods = root == this && view == "mods";
        var at = targets[index].At;
        var others = targets.Where(t => t.Element != focus).ToList();
        bool vertical = key is PadKey.Up or PadKey.Down;
        double Across(Rect r) => vertical ? Gap(at.Left, at.Right, r.Left, r.Right) : Gap(at.Top, at.Bottom, r.Top, r.Bottom);
        double Along(Rect r) => Gap(vertical ? at.Top : at.Left, vertical ? at.Bottom : at.Right,
            vertical ? r.Top : r.Left, vertical ? r.Bottom : r.Right);
        double Centres(Rect r) => Math.Abs(vertical ? r.Left + r.Width / 2 - at.Left - at.Width / 2
            : r.Top + r.Height / 2 - at.Top - at.Height / 2);
        var ahead = others.Where(t => key switch
        {
            PadKey.Up => t.At.Bottom <= at.Top + 1, PadKey.Down => t.At.Top >= at.Bottom - 1,
            PadKey.Left => t.At.Right <= at.Left + 1, _ => t.At.Left >= at.Right - 1,
        }).ToList();
        if (!vertical)
        {
            // Left and Right stay in their row. A control alone on its line may step to one nearly level with it.
            bool alone = !mods && others.All(t => Across(t.At) > 0);
            ahead = ahead.Where(t => Across(t.At) <= (alone ? 120 : 0)).ToList();
        }
        else if (ahead.Count == 0 && others.Count != 0)
        {
            // Up and Down wrap to the far end of the page.
            var end = key == PadKey.Down ? others.MinBy(t => t.At.Top).At : others.MaxBy(t => t.At.Bottom).At;
            ahead = others.Where(t => Gap(end.Top, end.Bottom, t.At.Top, t.At.Bottom) == 0).ToList();
            return ahead.OrderBy(t => Across(t.At)).ThenBy(t => Centres(t.At)).First().Element;
        }
        if (ahead.Count == 0) return null;
        if (vertical && mods)
        {
            // The Mods page is rows, not columns: the next row, and in it the control under this one.
            var first = ahead.MinBy(t => Along(t.At)).At;
            return ahead.Where(t => Gap(first.Top, first.Bottom, t.At.Top, t.At.Bottom) == 0)
                .OrderBy(t => Across(t.At)).ThenBy(t => Math.Abs(t.At.Left - at.Left)).First().Element;
        }
        if (vertical)
        {
            var mine = Column(root, targets[index].Element, at);
            var column = ahead.Where(t =>
            {
                var theirs = Column(root, t.Element, t.At);
                return Gap(mine.Left, mine.Right, theirs.Left, theirs.Right) == 0;
            }).ToList();
            if (column.Count != 0)
            {
                return column.OrderBy(t => Along(t.At)).ThenBy(t => Centres(t.At)).First().Element;
            }
            // the top of a column: Up is Back, not the next column over
            if (key == PadKey.Up && ahead.Any(t => t.Element == HomeButton))
            {
                return HomeButton;
            }
        }
        return ahead.OrderBy(t => Along(t.At) + 2 * Across(t.At)).ThenBy(t => Centres(t.At)).First().Element;
    }

    void Navigate(PadKey key)
    {
        if (updatingBuilder || launched is { HasExited: false }) return;
        var active = Application.Current.Windows.OfType<Window>().FirstOrDefault(w => w.IsActive);
        if (active == null || active == this && !IsEnabled) return;
        Motion.ShowCues(true);
        var focus = Keyboard.FocusedElement;
        if (key is PadKey.PrevTab or PadKey.NextTab)
        {
            if (active == this && view == "mods") ModsView.SwitchTab(key == PadKey.NextTab ? 1 : -1);
            return;
        }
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
        if (key == PadKey.Confirm && active == this && view == "mods")
        {
            controllerClick = true;
            try { if (ModsView.TypeByPad(focus)) return; }
            finally { controllerClick = false; }
        }
        if (key == PadKey.Confirm)
        {
            // never press a button that has been scrolled out of sight: show it first
            if (active == this && view == "mods" && focus != null && ModsView.Reveal(focus)) return;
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
        MovePadFocus(active, focus, key);
    }
}
