using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // 圆角卡片式右键菜单项：文字 + 可选线性图标 + 危险项/禁用/分隔线。
    internal sealed class RoundedMenuItem
    {
        internal string Text = "", Icon = "";
        internal bool Danger, Disabled, Separator;
        internal Action Click;
        internal RoundedMenuItem() { }
        internal RoundedMenuItem(string text, string icon, Action click, bool danger, bool disabled)
        {
            Text = text ?? ""; Icon = icon ?? ""; Click = click; Danger = danger; Disabled = disabled;
        }
        internal static RoundedMenuItem Sep() { return new RoundedMenuItem { Separator = true }; }
    }

    // 菜单项线性图标（GDI+ 自绘，不依赖字体字形，避免缺字方块）。
    internal static class RoundedMenuIcons
    {
        internal static void Draw(Graphics g, string kind, RectangleF box, Color color, float scale)
        {
            if (String.IsNullOrEmpty(kind)) return;
            float s = Math.Max(1f, scale);
            using (var pen = new Pen(color, 1.6f * s))
            {
                pen.StartCap = LineCap.Round; pen.EndCap = LineCap.Round; pen.LineJoin = LineJoin.Round;
                float l = box.Left, t = box.Top, w = box.Width, h = box.Height;
                float cx = l + w / 2f, cy = t + h / 2f;
                switch (kind)
                {
                    case "add":
                        g.DrawLine(pen, cx, t + h * 0.20f, cx, t + h * 0.80f);
                        g.DrawLine(pen, l + w * 0.20f, cy, l + w * 0.80f, cy);
                        break;
                    case "folder":
                    case "folder-plus":
                        using (var path = new GraphicsPath())
                        {
                            path.AddLines(new[] {
                                new PointF(l + w * 0.12f, t + h * 0.78f),
                                new PointF(l + w * 0.12f, t + h * 0.28f),
                                new PointF(l + w * 0.42f, t + h * 0.28f),
                                new PointF(l + w * 0.52f, t + h * 0.40f),
                                new PointF(l + w * 0.88f, t + h * 0.40f),
                                new PointF(l + w * 0.88f, t + h * 0.78f)
                            });
                            path.CloseFigure();
                            g.DrawPath(pen, path);
                        }
                        if (kind == "folder-plus")
                        {
                            g.DrawLine(pen, cx, t + h * 0.50f, cx, t + h * 0.70f);
                            g.DrawLine(pen, cx - w * 0.11f, t + h * 0.60f, cx + w * 0.11f, t + h * 0.60f);
                        }
                        break;
                    case "connect":
                        using (var path = new GraphicsPath())
                        {
                            path.AddPolygon(new[] { new PointF(l + w * 0.30f, t + h * 0.22f), new PointF(l + w * 0.78f, cy), new PointF(l + w * 0.30f, t + h * 0.78f) });
                            path.CloseFigure();
                            g.DrawPath(pen, path);
                        }
                        break;
                    case "edit":
                    case "rename":
                        g.DrawLine(pen, l + w * 0.24f, t + h * 0.76f, l + w * 0.72f, t + h * 0.28f);
                        g.DrawLine(pen, l + w * 0.60f, t + h * 0.20f, l + w * 0.80f, t + h * 0.40f);
                        g.DrawLine(pen, l + w * 0.20f, t + h * 0.82f, l + w * 0.36f, t + h * 0.78f);
                        break;
                    case "delete":
                        g.DrawLine(pen, l + w * 0.20f, t + h * 0.30f, l + w * 0.80f, t + h * 0.30f);
                        g.DrawLine(pen, l + w * 0.40f, t + h * 0.20f, l + w * 0.60f, t + h * 0.20f);
                        g.DrawLine(pen, l + w * 0.28f, t + h * 0.30f, l + w * 0.33f, t + h * 0.80f);
                        g.DrawLine(pen, l + w * 0.72f, t + h * 0.30f, l + w * 0.67f, t + h * 0.80f);
                        g.DrawLine(pen, l + w * 0.33f, t + h * 0.80f, l + w * 0.67f, t + h * 0.80f);
                        break;
                    case "copy":
                        g.DrawRectangle(pen, l + w * 0.20f, t + h * 0.34f, w * 0.46f, h * 0.46f);
                        g.DrawLines(pen, new[] {
                            new PointF(l + w * 0.34f, t + h * 0.34f), new PointF(l + w * 0.34f, t + h * 0.20f),
                            new PointF(l + w * 0.80f, t + h * 0.20f), new PointF(l + w * 0.80f, t + h * 0.66f),
                            new PointF(l + w * 0.66f, t + h * 0.66f)
                        });
                        break;
                    case "paste":
                        g.DrawRectangle(pen, l + w * 0.22f, t + h * 0.28f, w * 0.56f, h * 0.58f);
                        g.DrawLines(pen, new[] {
                            new PointF(l + w * 0.36f, t + h * 0.28f), new PointF(l + w * 0.36f, t + h * 0.18f),
                            new PointF(l + w * 0.64f, t + h * 0.18f), new PointF(l + w * 0.64f, t + h * 0.28f)
                        });
                        g.DrawLine(pen, l + w * 0.36f, t + h * 0.56f, l + w * 0.64f, t + h * 0.56f);
                        break;
                    case "export":
                        g.DrawLine(pen, cx, t + h * 0.18f, cx, t + h * 0.64f);
                        g.DrawLines(pen, new[] { new PointF(cx - w * 0.18f, t + h * 0.46f), new PointF(cx, t + h * 0.66f), new PointF(cx + w * 0.18f, t + h * 0.46f) });
                        g.DrawLines(pen, new[] {
                            new PointF(l + w * 0.20f, t + h * 0.64f), new PointF(l + w * 0.20f, t + h * 0.80f),
                            new PointF(l + w * 0.80f, t + h * 0.80f), new PointF(l + w * 0.80f, t + h * 0.64f)
                        });
                        break;
                    case "clear":
                        g.DrawLine(pen, l + w * 0.20f, t + h * 0.28f, l + w * 0.66f, t + h * 0.28f);
                        g.DrawLine(pen, l + w * 0.20f, t + h * 0.50f, l + w * 0.58f, t + h * 0.50f);
                        g.DrawLine(pen, l + w * 0.20f, t + h * 0.72f, l + w * 0.50f, t + h * 0.72f);
                        g.DrawLine(pen, l + w * 0.68f, t + h * 0.62f, l + w * 0.86f, t + h * 0.84f);
                        g.DrawLine(pen, l + w * 0.86f, t + h * 0.62f, l + w * 0.68f, t + h * 0.84f);
                        break;
                }
            }
        }
    }

    // 自绘圆角右键菜单（白色圆角卡片 + 轻投影 + 悬停浅绿高亮 + 可选图标 + 危险项红色）。
    // 由控件持有并复用同一个实例，隐藏时不清空不释放，避免 ContextMenuStrip 回收过程中的句柄异常。
    internal sealed class RoundedMenuForm : Form
    {
        private const int PadX = 7, PadY = 7, RowH = 36, SepH = 9, IconW = 16, TextGap = 10, RightPad = 18, MinW = 184;
        private readonly List<RoundedMenuItem> items = new List<RoundedMenuItem>();
        private readonly Font itemFont = new Font("Microsoft YaHei UI", 9.5F);
        private int hover = -1;
        private bool hasIcons;

        internal RoundedMenuForm()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            BackColor = Theme.White;
            DoubleBuffered = true;
            KeyPreview = true;
            AutoScaleMode = AutoScaleMode.None;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
            Deactivate += delegate { HideMenu(); };
        }

        protected override CreateParams CreateParams
        {
            get { CreateParams cp = base.CreateParams; cp.ClassStyle |= 0x20000; return cp; }
        }

        internal int ItemCount { get { return items.Count; } }

        internal void ClearItems() { items.Clear(); hover = -1; }

        internal void SetItems(IEnumerable<RoundedMenuItem> values)
        {
            items.Clear(); hover = -1; hasIcons = false;
            if (values != null)
                foreach (RoundedMenuItem value in values)
                    if (value != null) { items.Add(value); if (!value.Separator && !String.IsNullOrEmpty(value.Icon)) hasIcons = true; }
            Prepare();
            Invalidate();
        }

        internal string[] ItemTexts()
        {
            var texts = new List<string>();
            foreach (RoundedMenuItem item in items) if (!item.Separator) texts.Add(item.Text ?? "");
            return texts.ToArray();
        }

        internal string[] ItemIcons()
        {
            var icons = new List<string>();
            foreach (RoundedMenuItem item in items) if (!item.Separator) icons.Add(item.Icon ?? "");
            return icons.ToArray();
        }

        private void Prepare()
        {
            int textW = 0;
            try
            {
                using (Graphics g = CreateGraphics())
                    foreach (RoundedMenuItem item in items)
                        if (!item.Separator)
                        {
                            SizeF size = g.MeasureString(item.Text, itemFont);
                            int tw = (int)Math.Ceiling(size.Width);
                            if (tw > textW) textW = tw;
                        }
            }
            catch { textW = 140; }
            int left = PadX + 10 + (hasIcons ? IconW + TextGap : 0);
            int w = Math.Max(MinW, left + textW + RightPad);
            int h = PadY * 2;
            foreach (RoundedMenuItem item in items) h += item.Separator ? SepH : RowH;
            if (items.Count == 0) h += RowH;
            ClientSize = new Size(w, h);
            Region old = Region;
            Region = null;
            if (old != null) { try { old.Dispose(); } catch { } }
            using (GraphicsPath path = Shapes.Round(new RectangleF(0.5f, 0.5f, w - 1f, h - 1f), 12f)) Region = new Region(path);
        }

        private Rectangle ItemRect(int index)
        {
            int y = PadY;
            for (int i = 0; i < index; i++) y += items[i].Separator ? SepH : RowH;
            int h = items[index].Separator ? SepH : RowH;
            return new Rectangle(PadX, y, Math.Max(10, ClientSize.Width - PadX * 2), h);
        }

        private int IndexAt(Point p)
        {
            for (int i = 0; i < items.Count; i++)
            {
                if (items[i].Separator) continue;
                if (ItemRect(i).Contains(p)) return i;
            }
            return -1;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(Theme.White);
            if (Width < 4 || Height < 4) return;
            using (var pen = new Pen(Theme.Border))
            using (GraphicsPath path = Shapes.Round(new RectangleF(0.5f, 0.5f, Width - 1f, Height - 1f), 12f))
                g.DrawPath(pen, path);
            float s = Math.Max(1f, g.DpiX / 96f);
            for (int i = 0; i < items.Count; i++)
            {
                RoundedMenuItem item = items[i];
                Rectangle r = ItemRect(i);
                if (item.Separator)
                {
                    using (var pen = new Pen(Theme.Border)) g.DrawLine(pen, r.Left + 8, r.Top + r.Height / 2, r.Right - 8, r.Top + r.Height / 2);
                    continue;
                }
                bool hot = i == hover && !item.Disabled;
                if (hot)
                {
                    Color fill = item.Danger ? Theme.Mix(Theme.White, Theme.Red, 0.12f) : Theme.Selected;
                    Color border = item.Danger ? Theme.Mix(Theme.White, Theme.Red, 0.28f) : Theme.Border;
                    Shapes.Card(g, new RectangleF(r.X + 1, r.Y + 1, r.Width - 2, r.Height - 2), 8f, fill, border);
                }
                Color fg = item.Disabled ? Theme.DisabledText : (item.Danger ? Theme.Red : (hot ? Theme.Green : Theme.Ink));
                Color iconColor = item.Disabled ? Theme.DisabledText : (item.Danger ? Theme.Red : (hot ? Theme.Green : Theme.Muted));
                int x = r.Left + 10;
                if (hasIcons)
                {
                    RectangleF ib = new RectangleF(x, r.Top + (r.Height - IconW) / 2f, IconW, IconW);
                    RoundedMenuIcons.Draw(g, item.Icon, ib, iconColor, s);
                    x += IconW + TextGap;
                }
                TextRenderer.DrawText(g, item.Text, itemFont, new Rectangle(x, r.Top, Math.Max(10, r.Right - x - 6), r.Height), fg,
                    TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
            }
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            int idx = IndexAt(e.Location);
            if (idx != hover) { hover = idx; Invalidate(); }
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            base.OnMouseLeave(e);
            if (hover != -1) { hover = -1; Invalidate(); }
        }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if (e.Button != MouseButtons.Left) { HideMenu(); return; }
            int idx = IndexAt(e.Location);
            if (idx < 0) return;
            RoundedMenuItem item = items[idx];
            if (item.Disabled) return;
            HideMenu();
            if (item.Click != null) { try { item.Click(); } catch { } }
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (e.KeyCode == Keys.Escape) { e.Handled = true; HideMenu(); return; }
            if (e.KeyCode == Keys.Down || e.KeyCode == Keys.Up)
            {
                e.Handled = true;
                if (items.Count == 0) return;
                int step = e.KeyCode == Keys.Down ? 1 : -1;
                int start = hover < 0 ? (step > 0 ? -1 : items.Count) : hover;
                for (int n = 0; n < items.Count; n++)
                {
                    start = ((start + step) % items.Count + items.Count) % items.Count;
                    if (!items[start].Separator && !items[start].Disabled) { hover = start; Invalidate(); break; }
                }
                return;
            }
            if (e.KeyCode == Keys.Enter && hover >= 0 && hover < items.Count && !items[hover].Separator && !items[hover].Disabled)
            {
                e.Handled = true;
                RoundedMenuItem item = items[hover];
                HideMenu();
                if (item.Click != null) { try { item.Click(); } catch { } }
            }
        }

        internal void ShowAt(IWin32Window owner, Point screenPoint)
        {
            if (IsDisposed) return;
            Prepare();
            Rectangle wa = Screen.FromPoint(screenPoint).WorkingArea;
            int x = Math.Max(wa.Left + 4, Math.Min(screenPoint.X, wa.Right - Width - 4));
            int y = Math.Max(wa.Top + 4, Math.Min(screenPoint.Y, wa.Bottom - Height - 4));
            Location = new Point(x, y);
            try { if (owner != null) Show(owner); else Show(); }
            catch (ObjectDisposedException) { return; }
            catch (InvalidOperationException) { return; }
            try { Activate(); BringToFront(); Focus(); } catch { }
            Motion.FadeIn(this);
            Invalidate();
        }

        internal void HideMenu()
        {
            hover = -1;
            try { if (Visible) Hide(); } catch { }
        }
    }
}
