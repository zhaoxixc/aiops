using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    internal sealed class ModelPickerItem
    {
        internal string Id = "", Title = "", Sub = "";
        internal bool Active, Manage;
    }

    // 圆角卡片式模型选择弹窗（替代系统 ContextMenuStrip）：显示模型名称 / 附加信息 / 当前勾选，底部可进入模型管理。
    internal sealed class ModelPickerForm : Form
    {
        internal readonly List<ModelPickerItem> Items = new List<ModelPickerItem>();
        internal Action<ModelPickerItem> Chosen;
        private int hover = -1;
        private const int Pad = 8, HeaderH = 28, RowH = 48, Gap = 2, SepH = 9, ManageH = 40;
        private readonly Font headerFont = new Font("Microsoft YaHei UI", 8F, FontStyle.Bold);
        private readonly Font titleFont = new Font("Microsoft YaHei UI", 9.5F, FontStyle.Bold);
        private readonly Font subFont = new Font("Microsoft YaHei UI", 8F);
        private readonly Font manageFont = new Font("Microsoft YaHei UI", 9F);

        internal ModelPickerForm()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            BackColor = Theme.White;
            DoubleBuffered = true;
            KeyPreview = true;
            AutoScaleMode = AutoScaleMode.None;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
        }

        internal void Build(int width)
        {
            int w = Math.Max(240, width);
            int h = Pad + HeaderH;
            for (int i = 0; i < Items.Count; i++)
            {
                if (Items[i].Manage) { h += SepH + ManageH; continue; }
                h += RowH + Gap;
            }
            h += Pad;
            ClientSize = new Size(w, h);
            using (var path = Shapes.Round(new RectangleF(0.5f, 0.5f, w - 1f, h - 1f), 14f)) Region = new Region(path);
        }

        private Rectangle ItemRect(int index)
        {
            int y = Pad + HeaderH;
            for (int i = 0; i < index; i++)
            {
                y += Items[i].Manage ? (SepH + ManageH) : (RowH + Gap);
            }
            if (Items[index].Manage) y += SepH;
            int h = Items[index].Manage ? ManageH : RowH;
            return new Rectangle(Pad, y, Math.Max(10, ClientSize.Width - Pad * 2), h);
        }

        private int IndexAt(Point p)
        {
            for (int i = 0; i < Items.Count; i++) if (ItemRect(i).Contains(p)) return i;
            return -1;
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(Theme.White);
            using (var pen = new Pen(Theme.Border))
            using (var path = Shapes.Round(new RectangleF(0.5f, 0.5f, Width - 1f, Height - 1f), 14f)) g.DrawPath(pen, path);
            TextRenderer.DrawText(g, "切换模型", headerFont, new Rectangle(Pad + 8, 6, Math.Max(10, Width - Pad * 2 - 16), HeaderH - 8), Theme.Muted,
                TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix);
            float sc = Math.Max(1f, g.DpiX / 96f);
            for (int i = 0; i < Items.Count; i++)
            {
                ModelPickerItem item = Items[i];
                Rectangle r = ItemRect(i);
                if (item.Manage)
                {
                    using (var pen = new Pen(Theme.Border)) g.DrawLine(pen, r.Left + 2, r.Top, r.Right - 2, r.Top);
                    if (i == hover)
                    {
                        using (var path = Shapes.Round(new RectangleF(r.X + 1, r.Y + 2, r.Width - 2, r.Height - 3), 10f))
                        using (var brush = new SolidBrush(Color.FromArgb(243, 247, 244))) g.FillPath(brush, path);
                    }
                    TextRenderer.DrawText(g, item.Title, manageFont, new Rectangle(r.Left + 11, r.Top + 2, r.Width - 40, r.Height - 3), Theme.Muted,
                        TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                    float ax = r.Right - 18f * sc, ay = r.Top + r.Height / 2f, arm = 3.4f * sc;
                    using (var pen = new Pen(Color.FromArgb(156, 163, 175), 1.5f * sc))
                    {
                        pen.StartCap = pen.EndCap = LineCap.Round;
                        g.DrawLines(pen, new[] { new PointF(ax - arm * 0.5f, ay - arm), new PointF(ax + arm * 0.7f, ay), new PointF(ax - arm * 0.5f, ay + arm) });
                    }
                    continue;
                }
                if (item.Active || i == hover)
                {
                    Color fill = item.Active ? Color.FromArgb(232, 246, 237) : Color.FromArgb(243, 247, 244);
                    Color border = item.Active ? Color.FromArgb(203, 229, 214) : fill;
                    Shapes.Card(g, new RectangleF(r.X + 1, r.Y + 1, r.Width - 2, r.Height - 2), 11f, fill, border);
                }
                float cx = r.Left + 19f * sc, cy = r.Top + r.Height / 2f, rad = 7f * sc;
                if (item.Active)
                {
                    using (var brush = new SolidBrush(Theme.Green)) g.FillEllipse(brush, cx - rad, cy - rad, rad * 2, rad * 2);
                    using (var pen = new Pen(Color.White, 1.6f * sc))
                    {
                        pen.StartCap = pen.EndCap = LineCap.Round;
                        g.DrawLines(pen, new[] { new PointF(cx - rad * 0.42f, cy + 0.1f * sc), new PointF(cx - rad * 0.08f, cy + rad * 0.4f), new PointF(cx + rad * 0.5f, cy - rad * 0.35f) });
                    }
                }
                else
                {
                    using (var pen = new Pen(Color.FromArgb(203, 216, 208), 1.4f * sc)) g.DrawEllipse(pen, cx - rad, cy - rad, rad * 2, rad * 2);
                }
                int tx = r.Left + (int)(34f * sc);
                int tw = Math.Max(20, r.Right - tx - 10);
                if (!String.IsNullOrEmpty(item.Sub))
                {
                    TextRenderer.DrawText(g, item.Title, titleFont, new Rectangle(tx, r.Top + 5, tw, 21), item.Active ? Theme.Green : Theme.Ink,
                        TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                    TextRenderer.DrawText(g, item.Sub, subFont, new Rectangle(tx, r.Top + 25, tw, 17), Theme.Muted,
                        TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                }
                else
                {
                    TextRenderer.DrawText(g, item.Title, titleFont, new Rectangle(tx, r.Top + 2, tw, r.Height - 4), item.Active ? Theme.Green : Theme.Ink,
                        TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                }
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

        protected override void OnMouseClick(MouseEventArgs e)
        {
            base.OnMouseClick(e);
            if (e.Button != MouseButtons.Left) { Close(); return; }
            int idx = IndexAt(e.Location);
            if (idx >= 0) Select(idx);
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (e.KeyCode == Keys.Escape) { e.Handled = true; Close(); return; }
            if (e.KeyCode == Keys.Down || e.KeyCode == Keys.Up)
            {
                e.Handled = true;
                int step = e.KeyCode == Keys.Down ? 1 : -1;
                int start = hover < 0 ? (step > 0 ? -1 : 0) : hover;
                int idx = ((start + step) % Items.Count + Items.Count) % Items.Count;
                hover = idx;
                Invalidate();
                return;
            }
            if (e.KeyCode == Keys.Enter && hover >= 0 && hover < Items.Count) { e.Handled = true; Select(hover); }
        }

        internal void Activate(int index) { Select(index); }

        private void Select(int index)
        {
            if (index < 0 || index >= Items.Count) return;
            ModelPickerItem item = Items[index];
            Close();
            Action<ModelPickerItem> handler = Chosen;
            if (handler != null) handler(item);
        }
    }
}
