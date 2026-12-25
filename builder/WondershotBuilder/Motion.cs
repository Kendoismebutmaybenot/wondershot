using System.Windows.Interop;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Documents;
using System.Windows.Media;
using System.Windows.Media.Animation;

namespace WondershotBuilder;

static class Motion
{
    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);

    internal static bool Enabled => SystemParameters.ClientAreaAnimation;

    // Focus cues follow the last input: keyboard and controller show where focus is, a mouse click hides them again, so a
    // control that got focus back from Back shows its ring only on hover until the keyboard or a controller is used.
    public static readonly DependencyProperty CuesProperty = DependencyProperty.RegisterAttached("Cues", typeof(bool),
        typeof(Motion), new FrameworkPropertyMetadata(false,
            FrameworkPropertyMetadataOptions.Inherits | FrameworkPropertyMetadataOptions.AffectsRender));
    public static bool GetCues(DependencyObject d) => (bool)d.GetValue(CuesProperty);
    public static void SetCues(DependencyObject d, bool value) => d.SetValue(CuesProperty, value);
    static bool cues;

    internal static void ShowCues(bool on)
    {
        if (cues == on) return;
        cues = on;
        foreach (Window w in Application.Current.Windows) SetCues(w, on);
    }

    internal static void Register()
    {
        EventManager.RegisterClassHandler(typeof(Window), FrameworkElement.LoadedEvent,
            new RoutedEventHandler((sender, _) =>
            {
                SetCues((Window)sender, cues);
                // every dialog gets the dark title bar, as the main window has
                var dark = 1;
                DwmSetWindowAttribute(new WindowInteropHelper((Window)sender).Handle, 20, ref dark, sizeof(int));
            }));
        EventManager.RegisterClassHandler(typeof(Window), Keyboard.PreviewKeyDownEvent,
            new KeyEventHandler((_, _) => ShowCues(true)), true);
        EventManager.RegisterClassHandler(typeof(Window), Mouse.PreviewMouseDownEvent,
            new MouseButtonEventHandler((_, _) => ShowCues(false)), true);
        EventManager.RegisterClassHandler(typeof(Control), Keyboard.GotKeyboardFocusEvent,
            new KeyboardFocusChangedEventHandler((sender, e) =>
            {
                if (sender is not Control c || c != e.NewFocus || c.FocusVisualStyle == null ||
                    AdornerLayer.GetAdornerLayer(c) is not { } layer) return;
                var ring = new FocusRing(c) { IsHitTestVisible = false };
                layer.Add(ring);
                // The layer places adorners on layout passes only, so a ring added while the page settles would stay
                // where the control started until the next layout. Follow the control's rendered position instead.
                Rect? placed = null;
                void Follow(object? s, EventArgs args)
                {
                    if (!c.IsVisible || PresentationSource.FromVisual(c) == null) return;
                    var now = c.TransformToVisual(layer).TransformBounds(new Rect(c.RenderSize));
                    if (placed != now) layer.Update(c);
                    placed = now;
                }
                CompositionTarget.Rendering += Follow;
                c.LostKeyboardFocus += Remove;
                void Remove(object s, KeyboardFocusChangedEventArgs args)
                {
                    c.LostKeyboardFocus -= Remove;
                    CompositionTarget.Rendering -= Follow;
                    layer.Remove(ring);
                }
            }), true);
        // Popups live in a separate presentation source, including the text boxes' edit menus.
        foreach (var type in new[] { typeof(ContextMenu), typeof(ToolTip), typeof(Popup) })
            EventManager.RegisterClassHandler(type, FrameworkElement.LoadedEvent, new RoutedEventHandler(Loaded));
        EventManager.RegisterClassHandler(typeof(ComboBox), FrameworkElement.LoadedEvent,
            new RoutedEventHandler((sender, _) =>
            {
                var combo = (ComboBox)sender;
                if (combo.Template.FindName("PART_Popup", combo) is Popup popup)
                {
                    popup.PopupAnimation = PopupAnimation.None;
                    popup.Opened -= Opened;
                    popup.Opened += Opened;
                }
            }));
        EventManager.RegisterClassHandler(typeof(ButtonBase), ButtonBase.ClickEvent,
            new RoutedEventHandler((sender, _) => Press((ButtonBase)sender)), true);
    }

    sealed class FocusRing(Control control) : Adorner(control)
    {
        protected override void OnRender(DrawingContext dc)
        {
            if (!GetCues(this)) return;
            var rect = new Rect(AdornedElement.RenderSize);
            rect.Inflate(2, 2);
            dc.DrawRoundedRectangle(null, new Pen(Brushes.SkyBlue, 2), rect, 6, 6);
        }
    }

    static void Loaded(object sender, RoutedEventArgs e)
    {
        if (sender is Popup popup)
        {
            popup.Opened -= Opened;
            popup.Opened += Opened;
        }
        else Enter((FrameworkElement)sender, true);
    }

    static void Opened(object? sender, EventArgs e)
    {
        if (sender is Popup { Child: FrameworkElement child }) Enter(child, true);
    }

    internal static void Enter(FrameworkElement element, bool small = false) => Enter(element, small, Enabled);

    internal static void Enter(FrameworkElement element, bool small, bool animate)
    {
        element.BeginAnimation(UIElement.OpacityProperty, null);
        var move = new TranslateTransform();
        element.RenderTransform = move;
        if (!animate) return;
        var time = TimeSpan.FromMilliseconds(small ? 145 : 225);
        var ease = new QuadraticEase { EasingMode = EasingMode.EaseOut };
        element.BeginAnimation(UIElement.OpacityProperty,
            new DoubleAnimation(0, 1, time) { FillBehavior = FillBehavior.Stop });
        move.BeginAnimation(TranslateTransform.YProperty,
            new DoubleAnimation(small ? 3 : 7, 0, time) { EasingFunction = ease, FillBehavior = FillBehavior.Stop });
    }

    // Animate the template face only. The layout slot and input surface stay put.
    internal static void Press(ButtonBase button)
    {
        if (!Enabled || VisualTreeHelper.GetChildrenCount(button) == 0 ||
            VisualTreeHelper.GetChild(button, 0) is not FrameworkElement face) return;
        var scale = new ScaleTransform();
        face.RenderTransformOrigin = new Point(.5, .5);
        face.RenderTransform = scale;
        var press = new DoubleAnimation(1, .97, TimeSpan.FromMilliseconds(55))
        {
            AutoReverse = true, FillBehavior = FillBehavior.Stop
        };
        scale.BeginAnimation(ScaleTransform.ScaleXProperty, press);
        scale.BeginAnimation(ScaleTransform.ScaleYProperty, press);
    }
}

static class Prompt
{
    internal static MessageBoxResult Show(Window owner, string text, string title = "Wondershot Builder",
        MessageBoxButton buttons = MessageBoxButton.OK, MessageBoxImage image = MessageBoxImage.None,
        MessageBoxResult defaultResult = MessageBoxResult.No)
    {
        var question = buttons == MessageBoxButton.YesNo;
        var result = question ? MessageBoxResult.No : MessageBoxResult.OK;
        var panel = new StackPanel { Margin = new Thickness(24) };
        panel.Children.Add(new ScrollViewer
        {
            MaxHeight = Math.Min(320, owner.ActualHeight * .55), VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            Content = new TextBlock { Text = text, FontSize = 15, TextWrapping = TextWrapping.Wrap }
        });
        var row = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
        panel.Children.Add(row);
        var dialog = new Window
        {
            Title = title, Owner = owner, ShowInTaskbar = false, ResizeMode = ResizeMode.NoResize,
            Background = new SolidColorBrush(Color.FromRgb(45,45,48)), Content = panel, Width = Math.Min(500, owner.ActualWidth),
            SizeToContent = SizeToContent.Height, WindowStartupLocation = WindowStartupLocation.CenterOwner
        };
        Button Add(string label, MessageBoxResult value)
        {
            var button = new Button { Content = label, Style = (Style)owner.FindResource("GlassButton"),
                Margin = new Thickness(10,20,0,0), MinWidth = 90 };
            row.Children.Add(button);
            button.Click += (_, _) => { result = value; dialog.Close(); };
            return button;
        }
        if (question) Add("Yes", MessageBoxResult.Yes);
        var cancel = Add(question ? "No" : "OK", result);
        cancel.IsCancel = true;
        var opener = Keyboard.FocusedElement;
        dialog.Loaded += (_, _) => { Motion.Enter(panel, true); cancel.Focus(); };
        dialog.ShowDialog();
        if (opener is UIElement { IsVisible: true, IsEnabled: true } control) control.Focus();
        return result;
    }
}
