using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    internal static class Shapes
    {
        internal static GraphicsPath Round(RectangleF r,float radius)
        {
            radius=Math.Max(1,Math.Min(radius,Math.Min(r.Width,r.Height)/2));float d=radius*2;var p=new GraphicsPath();
            p.AddArc(r.Left,r.Top,d,d,180,90);p.AddArc(r.Right-d,r.Top,d,d,270,90);p.AddArc(r.Right-d,r.Bottom-d,d,d,0,90);p.AddArc(r.Left,r.Bottom-d,d,d,90,90);p.CloseFigure();return p;
        }
        internal static void Card(Graphics g,RectangleF r,float radius,Color fill,Color border)
        {
            using(var path=Round(r,radius))using(var brush=new SolidBrush(fill))using(var pen=new Pen(border)){g.FillPath(brush,path);g.DrawPath(pen,path);}
        }
    }

    // WinForms keeps its native button semantics, focus, keyboard and accessibility.
    internal sealed class RoundedButton : Button
    {
        internal bool Primary, SelectedStyle, Danger, Circle, PlusGlyph, Dark, Chevron; private bool hover,down;
        internal RoundedButton(){SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);FlatStyle=FlatStyle.Flat;UseVisualStyleBackColor=false;}
        protected override void OnMouseEnter(EventArgs e){base.OnMouseEnter(e);hover=true;Invalidate();}
        protected override void OnMouseLeave(EventArgs e){base.OnMouseLeave(e);hover=false;down=false;Invalidate();}
        protected override void OnMouseDown(MouseEventArgs e){base.OnMouseDown(e);down=true;Invalidate();}
        protected override void OnMouseUp(MouseEventArgs e){base.OnMouseUp(e);down=false;Invalidate();}
        protected override void OnGotFocus(EventArgs e){base.OnGotFocus(e);Invalidate();}
        protected override void OnLostFocus(EventArgs e){base.OnLostFocus(e);Invalidate();}
        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g=e.Graphics;g.Clear(Parent==null?Theme.Surface1:Parent.BackColor);g.SmoothingMode=SmoothingMode.AntiAlias;
            if(Width<3||Height<3)return;
            Color fill = Theme.Surface1;
            if (Circle) fill = !Enabled ? Theme.Disabled : down ? Theme.Selected : Theme.Hover;
            else if (Dark) fill = !Enabled ? Color.FromArgb(30, 45, 57) : down ? Color.FromArgb(50, 82, 103) : hover ? Color.FromArgb(46, 74, 92) : BackColor;
            else if (!Enabled) fill = Theme.Disabled;
            else if (Primary && Danger) fill = down ? Theme.Mix(Theme.Danger, Color.Black, .20f) : hover ? Theme.Mix(Theme.Danger, Color.Black, .10f) : Theme.Danger;
            else if (Primary) fill = down ? Theme.BrandActive : hover ? Theme.BrandHover : Theme.Brand;
            else if (SelectedStyle || down) fill = Theme.Selected;
            else if (hover) fill = Theme.Hover;
            Color border = Circle
                ? (!Enabled ? Theme.BorderSubtle : (hover || down || Focused) ? Theme.BorderStrong : Theme.BorderSubtle)
                : (Dark ? (!Enabled ? Color.FromArgb(42, 61, 75) : (hover || down || Focused) ? Color.FromArgb(100, 145, 168) : Color.FromArgb(58, 84, 102))
                : (!Enabled ? Theme.BorderSubtle : Primary ? fill : SelectedStyle ? Theme.BorderStrong : Focused ? Theme.Focus : Theme.BorderSubtle));
            float radius = Circle ? Math.Min(Width - 3, Height - 3) / 2f : Math.Max(5, e.Graphics.DpiX / 96 * DesignTokens.RadiusControl);
            Shapes.Card(g,new RectangleF(1,1,Width-3,Height-3),radius,fill,border);
            if (Focused && !Dark && !Primary && !Circle && Enabled)
            {
                // 统一焦点态：2px 焦点色描边（与 Web :focus-visible / Tk PillButton 一致）
                using (var fp = new Pen(Theme.Focus, DesignTokens.FocusRingWidth)) using (var fpath = Shapes.Round(new RectangleF(1, 1, Width - 3, Height - 3), radius))
                    g.DrawPath(fp, fpath);
            }
            if (Circle && PlusGlyph)
            {
                float s = Math.Max(1f, e.Graphics.DpiX / 96f), cx = Width / 2f, cy = Height / 2f, arm = 5.5f * s;
                using (var pen = new Pen(Enabled ? Theme.Ink : Theme.DisabledText, 1.8f * s))
                {
                    pen.StartCap = pen.EndCap = LineCap.Round;
                    g.DrawLine(pen, cx - arm, cy, cx + arm, cy);
                    g.DrawLine(pen, cx, cy - arm, cx, cy + arm);
                }
                return;
            }
            Color textColor = !Enabled ? (Dark ? Color.FromArgb(116, 137, 149) : Theme.DisabledText) : Primary ? Theme.OnPrimary : SelectedStyle ? Theme.Brand : ForeColor;
            if (Chevron)
            {
                float ls = Math.Max(1f, e.Graphics.DpiX / 96f);
                float cx = Width - 13f * ls, cy = Height / 2f + 0.5f * ls, arm = 3.4f * ls;
                using (var pen = new Pen(textColor, 1.5f * ls))
                {
                    pen.StartCap = pen.EndCap = LineCap.Round;
                    g.DrawLines(pen, new[] { new PointF(cx - arm, cy - arm * 0.55f), new PointF(cx, cy + arm * 0.55f), new PointF(cx + arm, cy - arm * 0.55f) });
                }
                TextRenderer.DrawText(g, Text, Font, new Rectangle(6, 0, Math.Max(1, Width - 24), Height), textColor, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                return;
            }
            TextRenderer.DrawText(g,Text,Font,new Rectangle(6,0,Math.Max(1,Width-12),Height),textColor,TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter|TextFormatFlags.EndEllipsis|TextFormatFlags.NoPrefix|TextFormatFlags.SingleLine);
        }
    }

    internal sealed class ToggleCheckBox : CheckBox
    {
        private bool hover;
        internal ToggleCheckBox()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            FlatStyle = FlatStyle.Flat; AutoSize = false; Cursor = Cursors.Hand; BackColor = Color.White; ForeColor = Theme.Ink; Font = Theme.Normal;
        }
        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); hover = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hover = false; Invalidate(); }
        protected override void OnGotFocus(EventArgs e) { base.OnGotFocus(e); Invalidate(); }
        protected override void OnLostFocus(EventArgs e) { base.OnLostFocus(e); Invalidate(); }
        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias; g.Clear(BackColor);
            if (Width < 20 || Height < 12) return;
            float s = Math.Max(1f, e.Graphics.DpiX / 96f);
            float box = 17f * s, x = 3f * s, y = (Height - box) / 2f;
            var rect = new RectangleF(x, y, box, box);
            Color fill = Checked ? (hover ? Theme.BrandHover : Theme.Brand) : (hover ? Theme.Selected : Theme.Surface1);
            Color border = Checked ? fill : (hover || Focused ? Theme.Focus : Theme.BorderStrong);
            Shapes.Card(g, rect, DesignTokens.RadiusSm * 0.85f * s, fill, border);
            if (Checked)
            {
                using (var pen = new Pen(Theme.OnPrimary, 2f * s))
                {
                    pen.StartCap = pen.EndCap = LineCap.Round; pen.LineJoin = LineJoin.Round;
                    g.DrawLines(pen, new[] { new PointF(x + 4.2f * s, y + 8.6f * s), new PointF(x + 7.4f * s, y + 11.8f * s), new PointF(x + 12.8f * s, y + 5.2f * s) });
                }
            }
            else if (Focused)
            {
                using (var pen = new Pen(Theme.Focus, DesignTokens.FocusRingWidth * s)) g.DrawEllipse(pen, x - 2 * s, y - 2 * s, box + 4 * s, box + 4 * s);
            }
            int textX = (int)Math.Round(x + box + 7f * s);
            TextRenderer.DrawText(g, Text, Font, new Rectangle(textX, 0, Math.Max(1, Width - textX), Height), Enabled ? ForeColor : Theme.DisabledText,
                TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix | TextFormatFlags.EndEllipsis | TextFormatFlags.SingleLine);
        }
    }

    internal sealed class ScrollDownButton : Button
    {
        private bool hover, down;
        internal ScrollDownButton()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.Selectable, true);
            FlatStyle = FlatStyle.Flat; UseVisualStyleBackColor = false; BackColor = Theme.Background; ForeColor = Theme.Ink;
            Text = ""; AccessibleName = "回到最新消息"; Cursor = Cursors.Hand; TabStop = false;
        }
        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); hover = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hover = false; down = false; Invalidate(); }
        protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); down = true; Invalidate(); }
        protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e); down = false; Invalidate(); }
        protected override void OnGotFocus(EventArgs e) { base.OnGotFocus(e); Invalidate(); }
        protected override void OnLostFocus(EventArgs e) { base.OnLostFocus(e); Invalidate(); }
        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias; g.Clear(BackColor);
            if (Width < 12 || Height < 12) return;
            float s = Math.Max(1f, e.Graphics.DpiX / 96f);
            var rect = new RectangleF(2 * s, 1.5f * s, Width - 4 * s, Height - 5 * s);
            float radius = Math.Min(rect.Width, rect.Height) / 2f;
            using (var shadow = Shapes.Round(new RectangleF(rect.X, rect.Y + 2 * s, rect.Width, rect.Height), radius))
            using (var brush = new SolidBrush(Color.FromArgb(22, 18, 46, 34))) g.FillPath(brush, shadow);
            Color fill = down ? Theme.Selected : hover ? Theme.Hover : Theme.Surface1;
            Color border = (hover || down || Focused) ? Theme.Focus : Theme.BorderSubtle;
            using (var path = Shapes.Round(rect, radius))
            using (var brush = new SolidBrush(fill))
            using (var pen = new Pen(border, Focused ? DesignTokens.FocusRingWidth : 1f)) { g.FillPath(brush, path); g.DrawPath(pen, path); }
            float cx = Width / 2f, cy = Height / 2f;
            using (var pen = new Pen(Theme.TextPrimary, DesignTokens.IconStroke * s))
            {
                pen.StartCap = pen.EndCap = LineCap.Round; pen.LineJoin = LineJoin.Round;
                g.DrawLine(pen, cx, cy - 5.5f * s, cx, cy + 5.5f * s);
                g.DrawLines(pen, new[] { new PointF(cx - 4.5f * s, cy + 1f * s), new PointF(cx, cy + 5.5f * s), new PointF(cx + 4.5f * s, cy + 1f * s) });
            }
        }
    }

    // 细条圆角滚动条：深/浅色主题共用，替代系统默认的粗灰 VScrollBar（轨道悬停时显现，滑块为胶囊形）。
    internal sealed class SlimScrollBar : Control
    {
        private int minimum, maximum, largeChange = 1, smallChange = 1, value;
        private bool hover, dragging;
        private int dragStartY, dragStartValue;
        private float scale = 1f;
        internal bool Dark;
        internal Color ThumbColor = Theme.BorderStrong, ThumbHoverColor = Theme.Focus;
        internal event EventHandler ValueChanged;

        internal SlimScrollBar()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            TabStop = false; Width = 12;
            MouseEnter += delegate { hover = true; Invalidate(); };
            MouseLeave += delegate { hover = false; if (!dragging) Invalidate(); };
        }
        internal int Minimum { get { return minimum; } set { minimum = value; ClampValue(); Invalidate(); } }
        internal int Maximum { get { return maximum; } set { maximum = Math.Max(minimum, value); ClampValue(); Invalidate(); } }
        internal int LargeChange { get { return largeChange; } set { largeChange = Math.Max(1, value); ClampValue(); Invalidate(); } }
        internal int SmallChange { get { return smallChange; } set { smallChange = Math.Max(1, value); } }
        internal int Value
        {
            get { return value; }
            set
            {
                int v = Math.Max(minimum, Math.Min(ScrollMax, value));
                if (v == this.value) return;
                this.value = v;
                Invalidate();
                EventHandler h = ValueChanged;
                if (h != null) h(this, EventArgs.Empty);
            }
        }
        private int ScrollMax { get { return Math.Max(minimum, maximum - largeChange + 1); } }
        private void ClampValue()
        {
            if (value > ScrollMax) value = ScrollMax;
            if (value < minimum) value = minimum;
        }
        private RectangleF ThumbRect()
        {
            float s = Math.Max(1f, scale);
            float w = Math.Max(4f * s, 6f * s);
            float x = Math.Max(1f * s, Width - w - 3f * s);
            float top = 3f * s, bottom = Height - 4f * s;
            float trackH = Math.Max(8f, bottom - top);
            int range = Math.Max(0, ScrollMax - minimum);
            float ratio = range <= 0 ? 1f : Math.Min(1f, largeChange / (float)(largeChange + range));
            float thumbH = Math.Max(28f * s, Math.Min(trackH, trackH * ratio));
            float y = top + (range <= 0 ? 0f : (value - minimum) / (float)range * (trackH - thumbH));
            return new RectangleF(x, y, w, thumbH);
        }
        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if (e.Button != MouseButtons.Left) return;
            RectangleF thumb = ThumbRect();
            if (thumb.Contains(e.Location))
            {
                dragging = true; dragStartY = e.Y; dragStartValue = value; Capture = true; Invalidate();
                return;
            }
            int page = Math.Max(1, largeChange - Math.Max(1, largeChange / 10));
            Value = value + (e.Y < thumb.Top ? -page : page);
        }
        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            if (!dragging) return;
            float s = Math.Max(1f, scale);
            float trackH = Math.Max(8f, Height - 7f * s);
            float span = Math.Max(1f, trackH - ThumbRect().Height);
            int range = Math.Max(1, ScrollMax - minimum);
            int delta = (int)Math.Round((e.Y - dragStartY) / span * range);
            Value = dragStartValue + delta;
        }
        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            if (dragging) { dragging = false; Capture = false; Invalidate(); }
        }
        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(BackColor);
            if (Width < 4 || Height < 8) return;
            float s = Math.Max(1f, e.Graphics.DpiX / 96f);
            scale = s;
            float w = 6f * s, x = Math.Max(1f * s, Width - w - 3f * s);
            var track = new RectangleF(x, 3f * s, w, Math.Max(4f, Height - 6f * s));
            Color trackColor = (hover || dragging) ? (Dark ? Color.FromArgb(52, 38, 58, 84) : Color.FromArgb(28, Theme.BorderStrong)) : Color.FromArgb(0, 0, 0, 0);
            if (trackColor.A > 0)
            {
                using (var path = Shapes.Round(track, w / 2f))
                using (var brush = new SolidBrush(trackColor)) g.FillPath(brush, path);
            }
            RectangleF thumb = ThumbRect();
            Color fill = (hover || dragging) ? ThumbHoverColor : ThumbColor;
            using (var path = Shapes.Round(thumb, thumb.Width / 2f))
            using (var brush = new SolidBrush(fill)) g.FillPath(brush, path);
        }
    }

    // 圆角下拉选择控件：替代 InputShell 里的系统 ComboBox（去掉原生灰箭头内框与双描边）。
    internal sealed class RoundedDropDown : Control
    {
        private readonly List<object> items = new List<object>();
        private int selectedIndex = -1;
        private bool hover;
        private ContextMenuStrip menu;
        internal event EventHandler SelectedIndexChanged;

        internal RoundedDropDown()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.Selectable, true);
            TabStop = true; Cursor = Cursors.Hand; BackColor = Theme.Surface1; ForeColor = Theme.TextPrimary; Font = Theme.Normal;
            MouseEnter += delegate { hover = true; Invalidate(); };
            MouseLeave += delegate { hover = false; Invalidate(); };
        }
        internal int Count { get { return items.Count; } }
        internal object SelectedItem { get { return selectedIndex >= 0 && selectedIndex < items.Count ? items[selectedIndex] : null; } }
        internal int SelectedIndex
        {
            get { return selectedIndex; }
            set
            {
                int idx = value >= 0 && value < items.Count ? value : -1;
                if (idx == selectedIndex) return;
                selectedIndex = idx; Invalidate();
                EventHandler h = SelectedIndexChanged;
                if (h != null) h(this, EventArgs.Empty);
            }
        }
        internal void SetItems(IEnumerable<object> values, int select)
        {
            items.Clear();
            if (values != null) foreach (object v in values) items.Add(v);
            selectedIndex = select >= 0 && select < items.Count ? select : -1;
            Invalidate();
        }
        internal void SetItems(IEnumerable<object> values) { SetItems(values, items.Count > 0 ? Math.Min(selectedIndex, items.Count - 1) : -1); }
        internal bool MenuShowing { get { return menu != null && !menu.IsDisposed && menu.Visible; } }
        private ContextMenuStrip EnsureMenu()
        {
            if (menu == null || menu.IsDisposed)
            {
                var strip = new ContextMenuStrip { ShowImageMargin = false, ShowCheckMargin = false, BackColor = Theme.Surface1, Padding = new Padding(4, 4, 4, 4) };
                // 不在 Closed 里释放菜单：ToolStripDropDown 收起过程中仍会访问自身句柄，
                // 此时 Dispose 会触发 ObjectDisposedException（ContextMenuStrip）。菜单由控件统一持有并复用。
                strip.Closed += delegate { if (!IsDisposed && !Disposing && IsHandleCreated && ReferenceEquals(menu, strip)) { try { Invalidate(); } catch { } } };
                menu = strip;
            }
            return menu;
        }
        internal void CloseMenu()
        {
            try { if (menu != null && !menu.IsDisposed && menu.Visible) menu.Close(); } catch { }
        }
        private static void ClearMenuItems(ContextMenuStrip strip)
        {
            while (strip.Items.Count > 0)
            {
                ToolStripItem old = strip.Items[0];
                strip.Items.RemoveAt(0);
                try { old.Dispose(); } catch { }
            }
        }
        internal void OpenMenu()
        {
            if (!Enabled || items.Count == 0 || IsDisposed || Disposing || !IsHandleCreated) return;
            ContextMenuStrip strip = EnsureMenu();
            if (strip.Visible) { CloseMenu(); return; }
            ClearMenuItems(strip);
            strip.SuspendLayout();
            try
            {
                for (int i = 0; i < items.Count; i++)
                {
                    int idx = i;
                    var it = new ToolStripMenuItem(Convert.ToString(items[i])) { Font = Font, ForeColor = Theme.TextPrimary, BackColor = i == selectedIndex ? Theme.Selected : Theme.Surface1, AutoSize = false, Height = 30, Width = Math.Max(160, Width - 8), Padding = new Padding(8, 0, 8, 0) };
                    it.Click += delegate { SelectedIndex = idx; };
                    strip.Items.Add(it);
                }
            }
            finally { strip.ResumeLayout(); }
            try { strip.Show(this, new Point(0, Height + 2)); }
            catch (ObjectDisposedException) { return; }
            catch (InvalidOperationException) { return; }
            Invalidate();
        }
        protected override void Dispose(bool disposing)
        {
            if (disposing && menu != null)
            {
                ContextMenuStrip old = menu;
                menu = null;
                try { if (!old.IsDisposed && old.Visible) old.Close(); } catch { }
                try { old.Dispose(); } catch { }
            }
            base.Dispose(disposing);
        }
        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            Focus();
            if (e.Button == MouseButtons.Left) OpenMenu();
        }
        protected override bool IsInputKey(Keys keyData)
        {
            Keys k = keyData & Keys.KeyCode;
            if (k == Keys.Space || k == Keys.Enter || k == Keys.Down || k == Keys.Up) return true;
            return base.IsInputKey(keyData);
        }
        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (e.KeyCode == Keys.Space || e.KeyCode == Keys.Enter || e.KeyCode == Keys.Down) { e.Handled = true; OpenMenu(); }
            else if (e.KeyCode == Keys.Up) { e.Handled = true; if (items.Count > 0) SelectedIndex = Math.Max(0, selectedIndex - 1); }
        }
        protected override void OnGotFocus(EventArgs e) { base.OnGotFocus(e); Invalidate(); }
        protected override void OnLostFocus(EventArgs e) { base.OnLostFocus(e); Invalidate(); }
        protected override void OnEnabledChanged(EventArgs e) { base.OnEnabledChanged(e); Invalidate(); }
        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(Parent != null ? Parent.BackColor : Theme.Surface1);
            if (Width < 4 || Height < 4) return;
            bool active = Enabled && (hover || Focused || (menu != null && menu.Visible));
            Color border = !Enabled ? Theme.BorderSubtle : active ? Theme.Focus : Theme.BorderStrong;
            Color fill = !Enabled ? Theme.Disabled : Theme.Surface1;
            if (Focused && Enabled)
            {
                using (var ring = new Pen(Theme.FocusRing, DesignTokens.FocusRingWidth)) using (var rp = Shapes.Round(new RectangleF(0, 0, Width - 1, Height - 1), DesignTokens.RadiusControl + 1f))
                    g.DrawPath(ring, rp);
            }
            using (var path = Shapes.Round(new RectangleF(1, 1, Width - 3, Height - 3), DesignTokens.RadiusControl))
            using (var brush = new SolidBrush(fill))
            using (var pen = new Pen(border, Focused ? DesignTokens.FocusRingWidth : 1f)) { g.FillPath(brush, path); g.DrawPath(pen, path); }
            Color fg = Enabled ? Theme.TextPrimary : Theme.DisabledText;
            string text = selectedIndex >= 0 && selectedIndex < items.Count ? Convert.ToString(items[selectedIndex]) : "";
            TextRenderer.DrawText(g, text, Font, new Rectangle(11, 0, Math.Max(1, Width - 36), Height), fg,
                TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
            float s = Math.Max(1f, e.Graphics.DpiX / 96f);
            float cx = Width - 16f * s, cy = Height / 2f, arm = 3.4f * s;
            using (var pen = new Pen(fg, DesignTokens.IconStroke * s))
            {
                pen.StartCap = pen.EndCap = LineCap.Round;
                g.DrawLines(pen, new[] { new PointF(cx - arm, cy - arm * 0.55f), new PointF(cx, cy + arm * 0.55f), new PointF(cx + arm, cy - arm * 0.55f) });
            }
        }
    }

    // Multiline TextBox that paints a quiet placeholder while empty (native WM_PAINT, works in every render mode).
    internal sealed class HintTextBox:TextBox
    {
        internal string Hint="";
        private const int WmPaint=0x000F,WmPrint=0x0317,WmPrintClient=0x0318;
        protected override void WndProc(ref Message m)
        {
            base.WndProc(ref m);
            if((m.Msg!=WmPaint&&m.Msg!=WmPrint&&m.Msg!=WmPrintClient)||String.IsNullOrEmpty(Hint)||TextLength!=0)return;
            using(var g=m.Msg==WmPaint?Graphics.FromHwnd(Handle):Graphics.FromHdc(m.WParam))
            {
                // 单行搜索框提示垂直居中并省略溢出，多行输入框保持顶部换行排版
                bool multi = Multiline;
                var rect = multi ? new Rectangle(2, 2, Math.Max(10, ClientSize.Width - 4), Math.Max(10, ClientSize.Height - 4))
                    : new Rectangle(1, 0, Math.Max(10, ClientSize.Width - 2), Math.Max(10, ClientSize.Height));
                TextFormatFlags flags = multi ? (TextFormatFlags.Top | TextFormatFlags.Left | TextFormatFlags.WordBreak | TextFormatFlags.NoPadding)
                    : (TextFormatFlags.VerticalCenter | TextFormatFlags.Left | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPadding | TextFormatFlags.SingleLine);
                TextRenderer.DrawText(g,Hint,Font,rect,Theme.Placeholder,BackColor,flags);
            }
        }
        protected override void OnTextChanged(EventArgs e){base.OnTextChanged(e);Invalidate();}
        protected override void OnResize(EventArgs e){base.OnResize(e);Invalidate();}
    }

    internal sealed class RoundedFrame:Panel
    {
        internal Color FillColor=Theme.Surface1, BorderColor=Theme.BorderSubtle;
        internal float Radius=DesignTokens.RadiusCard;
        internal bool Shadow;
        internal RoundedFrame(){Padding=new Padding(6);BackColor=Theme.Background;SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);}
        protected override void OnPaintBackground(PaintEventArgs e)
        {
            Graphics g=e.Graphics;g.Clear(BackColor);if(Width<=4||Height<=4)return;
            g.SmoothingMode=SmoothingMode.AntiAlias;
            float radius=Math.Max(2f,Radius*g.DpiX/96f);
            if(Shadow)
            {
                using(var path=Shapes.Round(new RectangleF(2,3,Width-4,Height-4),radius+1))
                using(var brush=new SolidBrush(Color.FromArgb(14,18,46,34)))g.FillPath(brush,path);
            }
            Shapes.Card(g,new RectangleF(1,1,Width-3,Height-3),radius,FillColor,BorderColor);
        }
    }

    internal abstract class NativeVisual : Control
    {
        private readonly DirectCanvas canvas=new DirectCanvas();
        protected float ScaleFactor=1f;
        protected NativeVisual(){SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);BackColor=Theme.Background;}
        protected override void OnPaintBackground(PaintEventArgs e){}
        protected abstract void Draw(DirectCanvas canvas);
        protected abstract void DrawGdi(Graphics graphics);
        protected override void OnPaint(PaintEventArgs e){ScaleFactor=e.Graphics.DpiX/96f;if(!canvas.Render(e.Graphics,ClientSize,Draw)){e.Graphics.Clear(BackColor);e.Graphics.SmoothingMode=SmoothingMode.AntiAlias;DrawGdi(e.Graphics);}}
        protected override void OnVisibleChanged(EventArgs e){base.OnVisibleChanged(e);var form=FindForm();if(!Visible&&form!=null&&form.Visible&&form.WindowState!=FormWindowState.Minimized)canvas.Dispose();else if(Visible)Invalidate();}
        protected override void OnHandleDestroyed(EventArgs e){canvas.Dispose();base.OnHandleDestroyed(e);}
        protected void GdiText(Graphics g,string text,RectangleF r,float size,bool bold,Color color,bool centered=false)
        {
            using(var font=new Font("Microsoft YaHei UI",size*.75f, bold?FontStyle.Bold:FontStyle.Regular))
                TextRenderer.DrawText(g,text,font,Rectangle.Round(r),color,TextFormatFlags.NoPrefix|TextFormatFlags.EndEllipsis|(centered?TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter:TextFormatFlags.Left|TextFormatFlags.Top));
        }
    }

    // Dialog description line: window title already states the dialog name, so popups
    // no longer repeat it in a large green tile + bold heading. Main-window AI brand
    // badges (BrandView / WelcomeView) remain unchanged.
    internal sealed class DialogHeroView:NativeVisual
    {
        private readonly string detail;
        internal DialogHeroView(string glyph,string heading,string detail){BackColor=Theme.Background;AccessibleName=heading??"";AccessibleDescription=detail??"";this.detail=detail??"";}
        private float S{get{return Math.Max(1f,ScaleFactor);}}
        protected override void Draw(DirectCanvas c)
        {
            float s=S;c.Clear(BackColor);
            if(!String.IsNullOrEmpty(detail))c.Text(detail,new RectangleF(2*s,0,Math.Max(10,Width-4*s),Math.Max(18,Height)),11.6f*s,false,Theme.Muted);
        }
        protected override void DrawGdi(Graphics g)
        {
            float s=S;
            if(!String.IsNullOrEmpty(detail))GdiText(g,detail,new RectangleF(2*s,0,Math.Max(10,Width-4*s),Math.Max(18,Height)),11.6f,false,Theme.Muted);
        }
    }

    // Content of a large option row (title + detail, optional icon tile); paired with a button by the owner dialog.
    internal sealed class OptionView:NativeVisual
    {
        private readonly string glyph,heading,detail;
        internal OptionView(string glyph,string heading,string detail){BackColor=Theme.White;AccessibleName=heading??"";this.glyph=glyph??"";this.heading=heading??"";this.detail=detail??"";}
        internal bool HasTile { get { return !String.IsNullOrEmpty(glyph); } }
        private RectangleF Tile{get{float s=Math.Max(1f,ScaleFactor);return new RectangleF(2,(Height-40*s)/2f,40*s,40*s);}}
        protected override void Draw(DirectCanvas c)
        {
            float s=Math.Max(1f,ScaleFactor);c.Clear(BackColor);
            float x=2*s;
            if(HasTile){RectangleF tile=Tile;c.Card(tile,10*s,Theme.Selected,Theme.TileBorder);c.Text(glyph,tile,16*s,true,Theme.Green,true);x=tile.Right+12*s;}
            float mid=Height/2f;
            c.Text(heading,new RectangleF(x,Math.Max(4*s,mid-21*s),Math.Max(10,Width-x-4),22*s),14.5f*s,true,Theme.Ink);
            c.Text(detail,new RectangleF(x,Math.Max(28*s,mid+1*s),Math.Max(10,Width-x-4),19*s),11.2f*s,false,Theme.Muted);
        }
        protected override void DrawGdi(Graphics g)
        {
            float s=Math.Max(1f,ScaleFactor);
            float x=2*s;
            if(HasTile){RectangleF tile=Tile;Shapes.Card(g,tile,9*s,Theme.Selected,Theme.TileBorder);GdiText(g,glyph,tile,16,true,Theme.Green,true);x=tile.Right+12*s;}
            float mid=Height/2f;
            GdiText(g,heading,new RectangleF(x,Math.Max(4*s,mid-21*s),Math.Max(10,Width-x-4),22*s),14.5f,true,Theme.Ink);
            GdiText(g,detail,new RectangleF(x,Math.Max(28*s,mid+1*s),Math.Max(10,Width-x-4),19*s),11.2f,false,Theme.Muted);
        }
    }

    internal sealed class BrandView:NativeVisual
    {
        internal event Action LogoDoubleClick;
        internal BrandView(){BackColor=Theme.White;AccessibleName="Windows AI助手 - AI故障诊断";}
        private RectangleF Logo {get{return new RectangleF(2,7*ScaleFactor,36*ScaleFactor,36*ScaleFactor);}}
        protected override void Draw(DirectCanvas c){c.Clear(BackColor);RectangleF r=Logo;c.Card(r,9*ScaleFactor,Theme.Green,Theme.Green);c.Text("AI",r,16*ScaleFactor,true,Color.White,true);float x=r.Right+9*ScaleFactor;c.Text("Windows AI助手",new RectangleF(x,5*ScaleFactor,Width-x,22*ScaleFactor),16*ScaleFactor,true,Theme.Ink);c.Text("AI 故障诊断 · 本机与远程协助",new RectangleF(x,28*ScaleFactor,Width-x,18*ScaleFactor),11*ScaleFactor,false,Theme.Muted);}
        protected override void DrawGdi(Graphics g){RectangleF r=Logo;Shapes.Card(g,r,8,Theme.Green,Theme.Green);GdiText(g,"AI",r,16,true,Color.White,true);float x=r.Right+9;GdiText(g,"Windows AI助手",new RectangleF(x,5,Width-x,22),16,true,Theme.Ink);GdiText(g,"AI 故障诊断 · 本机与远程协助",new RectangleF(x,28,Width-x,18),11,false,Theme.Muted);}
        protected override void OnMouseMove(MouseEventArgs e){base.OnMouseMove(e);Cursor=Logo.Contains(e.Location)?Cursors.Hand:Cursors.Default;}
        protected override void OnMouseLeave(EventArgs e){base.OnMouseLeave(e);Cursor=Cursors.Default;}
        protected override void OnMouseDoubleClick(MouseEventArgs e){base.OnMouseDoubleClick(e);if(e.Button==MouseButtons.Left&&Logo.Contains(e.Location)&&LogoDoubleClick!=null)LogoDoubleClick();}
        internal void TriggerLogoDoubleClickForTest(){if(LogoDoubleClick!=null)LogoDoubleClick();}
    }

    internal sealed class WelcomeView:NativeVisual
    {
        private readonly string[] suggestions={"电脑突然没声音了","触摸板突然用不了","连不上网 / 打不开网页","C 盘快满了怎么清理","电脑最近很卡"};
        private readonly List<RectangleF> hits=new List<RectangleF>();private int hover=-1;internal event Action<string> Chosen;internal event Action DeveloperInfoRequested;
        internal WelcomeView(){AccessibleName="欢迎使用 Windows AI助手，选择一个常见问题";TabStop=true;SetStyle(ControlStyles.Selectable,true);}
        private float F(float n){return n*ScaleFactor;}
        private float TopOffset {get{return Math.Max(F(20),Math.Min(F(85),(Height-F(330))/3));}}
        private RectangleF LogoRect {get{return Center(TopOffset,F(58),F(58));}}
        private RectangleF Center(float y,float w,float h){return new RectangleF((Width-w)/2,y,w,h);}
        private void LayoutHits(float y)
        {
            hits.Clear();float gap=F(8),max=Math.Max(F(120),Width-F(25));
            var rows=new List<List<float>>();var widths=new List<float>();float total=0;
            foreach(var s in suggestions){float width=Math.Min(max, F(Math.Max(118,s.Length*11+23)));if(widths.Count>0&&total+gap+width>max){rows.Add(widths);widths=new List<float>();total=0;}if(widths.Count>0)total+=gap;widths.Add(width);total+=width;}
            if(widths.Count>0)rows.Add(widths);
            foreach(var row in rows){float sum=0;foreach(float width in row)sum+=width;float left=(Width-sum-gap*(row.Count-1))/2;foreach(float width in row){hits.Add(new RectangleF(left,y,width,F(35)));left+=width+gap;}y+=F(43);}
        }
        protected override void Draw(DirectCanvas c)
        {
            c.Clear(BackColor);float y=TopOffset;var logo=Center(y,F(58),F(58));c.Card(logo,F(14),Theme.Green,Theme.Green);c.Text("AI",logo,F(25),true,Theme.White,true);
            c.Text("有什么电脑问题，直接告诉我",Center(y+F(75),Width-F(18),F(43)),F(25),true,Theme.Ink,true);
            c.Text("先用只读探测采集真实证据，再给出结论和可审批的修复方案。",Center(y+F(124),Width-F(8),F(22)),F(13),false,Theme.Muted,true);
            c.Text("任何修改都需要你点击「批准并执行」。",Center(y+F(147),Width-F(8),F(22)),F(13),false,Theme.Muted,true);
            LayoutHits(y+F(191));for(int i=0;i<hits.Count;i++){var r=hits[i];c.Card(r,F(17),i==hover?Theme.Selected:Theme.White,i==hover?Theme.Green:Theme.Border);c.Text(suggestions[i],r,F(12.5f),false,Theme.Ink,true);}
            float bottom=hits.Count==0?y+F(235):hits[hits.Count-1].Bottom;
            c.Text("只读检查  ·  支持图片和文档  ·  执行前保存快照",Center(bottom+F(28),Width-F(10),F(22)),F(11.5f),false,Theme.Muted,true);
            c.Text("支持连接其他电脑远程排障",Center(bottom+F(52),Width-F(10),F(22)),F(11.5f),false,Theme.Muted,true);
        }
        protected override void DrawGdi(Graphics g)
        {
            float y=TopOffset;var logo=Center(y,F(58),F(58));Shapes.Card(g,logo,F(14),Theme.Green,Theme.Green);GdiText(g,"AI",logo,25,true,Theme.White,true);GdiText(g,"有什么电脑问题，直接告诉我",Center(y+F(75),Width-F(18),F(43)),25,true,Theme.Ink,true);
            GdiText(g,"先用只读探测采集真实证据，再给出结论和可审批的修复方案。",Center(y+F(124),Width-F(8),F(22)),13,false,Theme.Muted,true);GdiText(g,"任何修改都需要你点击「批准并执行」。",Center(y+F(147),Width-F(8),F(22)),13,false,Theme.Muted,true);
            LayoutHits(y+F(191));for(int i=0;i<hits.Count;i++){Shapes.Card(g,hits[i],F(17),i==hover?Theme.Selected:Theme.White,i==hover?Theme.Green:Theme.Border);GdiText(g,suggestions[i],hits[i],12.5f,false,Theme.Ink,true);}float bottom=hits.Count>0?hits[hits.Count-1].Bottom:y+F(235);GdiText(g,"只读检查  ·  支持图片和文档  ·  修改前自动备份",Center(bottom+F(28),Width-F(10),F(22)),11.5f,false,Theme.Muted,true);GdiText(g,"支持连接其他电脑远程排障",Center(bottom+F(52),Width-F(10),F(22)),11.5f,false,Theme.Muted,true);
        }
        protected override void OnMouseMove(MouseEventArgs e){base.OnMouseMove(e);int hit=hits.FindIndex(r=>r.Contains(e.Location));bool onLogo=LogoRect.Contains(e.Location);if(hit!=hover){hover=hit;Invalidate();}Cursor=(hit>=0||onLogo)?Cursors.Hand:Cursors.Default;}
        protected override void OnMouseLeave(EventArgs e){base.OnMouseLeave(e);hover=-1;Cursor=Cursors.Default;Invalidate();}
        protected override void OnMouseUp(MouseEventArgs e){base.OnMouseUp(e);int hit=hits.FindIndex(r=>r.Contains(e.Location));if(e.Button==MouseButtons.Left&&hit>=0&&Chosen!=null)Chosen(suggestions[hit]);}
        protected override void OnMouseDoubleClick(MouseEventArgs e){base.OnMouseDoubleClick(e);if(e.Button==MouseButtons.Left&&LogoRect.Contains(e.Location)&&DeveloperInfoRequested!=null)DeveloperInfoRequested();}
        internal void TriggerDeveloperInfoForTest(){if(DeveloperInfoRequested!=null)DeveloperInfoRequested();}
        protected override bool IsInputKey(Keys key){return key==Keys.Left||key==Keys.Right||base.IsInputKey(key);}
        protected override void OnKeyDown(KeyEventArgs e){base.OnKeyDown(e);if(e.KeyCode==Keys.Left||e.KeyCode==Keys.Right){hover=Math.Max(0,Math.Min(suggestions.Length-1,hover+(e.KeyCode==Keys.Right?1:-1)));Invalidate();}if(e.KeyCode==Keys.Enter&&hover>=0&&Chosen!=null)Chosen(suggestions[hover]);}
    }

    internal sealed class EmptyFixView:NativeVisual
    {
        internal bool ShowingOps;
        internal EmptyFixView(){BackColor=Theme.White;AccessibleName="暂无修改方案";}
        private RectangleF Box{get{float s=Math.Max(1f,ScaleFactor);return new RectangleF(2,5,Math.Max(5,Width-5),(ShowingOps?92f:114f)*s);}}
        protected override void Draw(DirectCanvas c)
        {
            float s=Math.Max(1f,ScaleFactor);c.Clear(BackColor);RectangleF r=Box;
            c.Card(r,11*s,Theme.Subtle,Theme.Border);
            if(ShowingOps)
            {
                c.Text("暂无操作记录",new RectangleF(r.X,r.Y+24*s,r.Width,26*s),13.5f*s,true,Theme.Muted,true);
                c.Text("批准、跳过、还原的记录会显示在这里。",new RectangleF(r.X,r.Y+55*s,r.Width,20*s),12*s,false,Theme.Muted,true);
            }
            else
            {
                c.Text("暂无待确认的修改方案",new RectangleF(r.X,r.Y+20*s,r.Width,26*s),13.5f*s,true,Theme.Muted,true);
                c.Text("AI 生成修改方案时会显示在这里。",new RectangleF(r.X,r.Y+52*s,r.Width,20*s),12*s,false,Theme.Muted,true);
                c.Text("由你决定批准执行或跳过。",new RectangleF(r.X,r.Y+73*s,r.Width,20*s),12*s,false,Theme.Muted,true);
            }
        }
        protected override void DrawGdi(Graphics g)
        {
            float s=Math.Max(1f,ScaleFactor);var r=Box;
            Shapes.Card(g,r,10*s,Theme.Subtle,Theme.Border);
            if(ShowingOps)
            {
                GdiText(g,"暂无操作记录",new RectangleF(r.X,r.Y+24*s,r.Width,26*s),13.5f,true,Theme.Muted,true);
                GdiText(g,"批准、跳过、还原的记录会显示在这里。",new RectangleF(r.X,r.Y+55*s,r.Width,20*s),12,false,Theme.Muted,true);
            }
            else
            {
                GdiText(g,"暂无待确认的修改方案",new RectangleF(r.X,r.Y+20*s,r.Width,26*s),13.5f,true,Theme.Muted,true);
                GdiText(g,"AI 生成修改方案时会显示在这里。",new RectangleF(r.X,r.Y+52*s,r.Width,20*s),12,false,Theme.Muted,true);
                GdiText(g,"由你决定批准执行或跳过。",new RectangleF(r.X,r.Y+73*s,r.Width,20*s),12,false,Theme.Muted,true);
            }
        }
    }
}
