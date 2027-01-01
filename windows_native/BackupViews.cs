using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // v3.0.58 视觉精细度：数据备份列表行（两行文本 + 标签 / 校验状态胶囊，自绘圆角选中与悬停底色）。
    internal sealed class DataBackupListItem
    {
        internal string Name = "";
        internal string Meta = "";
        internal string Chip = "";
        internal int Kind;   // 0 无标签 / 1 手动 / 2 自动 / 3 导入 / 4 其它自定义标签
        internal bool Valid = true;

        public override string ToString()
        {
            return Name ?? "";
        }
    }

    internal sealed class DataBackupList : ListBox
    {
        private int hoverIndex = -1;
        private bool compact = false;

        internal DataBackupList()
        {
            DrawMode = DrawMode.OwnerDrawFixed;
            ItemHeight = 52;
            BorderStyle = BorderStyle.None;
            IntegralHeight = false;
            BackColor = Theme.White;
            ForeColor = Theme.Ink;
            Font = Theme.Normal;
            SelectionMode = SelectionMode.One;
            SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.AllPaintingInWmPaint, true);
        }

        internal int HoverIndex { get { return hoverIndex; } }

        // v3.0.58 第 13 项：紧凑密度（行高 44）与舒适密度（行高 52）切换
        internal bool Compact
        {
            get { return compact; }
            set { compact = value; ItemHeight = value ? 44 : 52; Invalidate(); }
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            int idx = IndexFromPoint(e.Location);
            if (idx != hoverIndex)
            {
                hoverIndex = idx;
                Invalidate();
            }
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            base.OnMouseLeave(e);
            if (hoverIndex != -1)
            {
                hoverIndex = -1;
                Invalidate();
            }
        }

        protected override void OnDrawItem(DrawItemEventArgs e)
        {
            if (e.Index < 0 || e.Index >= Items.Count) return;
            DataBackupListItem it = Items[e.Index] as DataBackupListItem;
            if (it == null) return;
            Graphics g = e.Graphics;
            bool selected = (e.State & DrawItemState.Selected) == DrawItemState.Selected;
            Rectangle r = e.Bounds;
            Color bg = selected ? Theme.Selected : (e.Index == hoverIndex ? Theme.Hover : Theme.White);
            using (var brush = new SolidBrush(bg)) g.FillRectangle(brush, r);
            if (selected)
            {
                using (var brush = new SolidBrush(Theme.Brand)) g.FillRectangle(brush, r.X + 2, r.Y + 10, 3, Math.Max(4, r.Height - 20));
            }
            int right = r.Right - 12;
            int centerY = r.Y + r.Height / 2;
            if (!it.Valid) right = DrawChip(g, "校验失败", Theme.DangerBg, Theme.DangerText, right, centerY);
            if (!String.IsNullOrEmpty(it.Chip))
            {
                Color chipBg = Theme.NeutralBg, chipFg = Theme.NeutralText;
                if (it.Kind == 1) { chipBg = Theme.SuccessBg; chipFg = Theme.SuccessText; }
                else if (it.Kind == 2) { chipBg = Theme.InfoBg; chipFg = Theme.InfoText; }
                else if (it.Kind == 3) { chipBg = Theme.WarningBg; chipFg = Theme.WarningText; }
                right = DrawChip(g, it.Chip, chipBg, chipFg, right, centerY);
            }
            int textLeft = r.X + 16;
            int textRight = Math.Max(textLeft + 40, right - 8);
            int top = r.Y + Math.Max(2, (r.Height - 40) / 2);
            Rectangle nameRect = new Rectangle(textLeft, top, textRight - textLeft, 22);
            TextRenderer.DrawText(g, it.Name ?? "", Theme.Bold, nameRect, Theme.Ink,
                TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
            Rectangle metaRect = new Rectangle(textLeft, top + 21, textRight - textLeft, 18);
            TextRenderer.DrawText(g, it.Meta ?? "", Theme.Small, metaRect, Theme.Muted,
                TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
        }

        private static int DrawChip(Graphics g, string text, Color bg, Color fg, int right, int centerY)
        {
            Size size = TextRenderer.MeasureText(g, text, Theme.Small, new Size(220, 22), TextFormatFlags.NoPrefix);
            int w = Math.Max(34, size.Width + 16), h = 22;
            Rectangle rect = new Rectangle(right - w, centerY - h / 2, w, h);
            using (GraphicsPath path = RoundPath(rect, 11f))
            {
                using (var brush = new SolidBrush(bg)) g.FillPath(brush, path);
                using (var pen = new Pen(bg)) g.DrawPath(pen, path);
            }
            TextRenderer.DrawText(g, text, Theme.Small, rect, fg,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
            return rect.X - 6;
        }

        internal static GraphicsPath RoundPath(Rectangle rect, float radius)
        {
            GraphicsPath path = new GraphicsPath();
            if (rect.Width <= 0 || rect.Height <= 0) return path;
            float d = Math.Min(radius * 2f, Math.Min(rect.Width, rect.Height));
            if (d < 1f) d = 1f;
            path.AddArc(rect.X, rect.Y, d, d, 180, 90);
            path.AddArc(rect.Right - d, rect.Y, d, d, 270, 90);
            path.AddArc(rect.Right - d, rect.Bottom - d, d, d, 0, 90);
            path.AddArc(rect.X, rect.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }
    }

    // v3.0.58 视觉精细度：列表容器，无备份时绘制空状态插画与引导文案（有数据时显示自绘列表）。
    internal sealed class DataBackupPanel : Panel
    {
        internal readonly DataBackupList List;
        internal string EmptyTitle = "暂无数据备份";
        internal string EmptyHint = "点击「立即备份」创建第一份数据备份";

        internal DataBackupPanel()
        {
            BackColor = Theme.White;
            List = new DataBackupList { Dock = DockStyle.Fill };
            List.SelectedIndexChanged += delegate { Invalidate(); };
            Controls.Add(List);
        }

        internal void SetEntries(List<DataBackupListItem> entries)
        {
            int keep = List.SelectedIndex;
            List.BeginUpdate();
            List.Items.Clear();
            if (entries != null)
            {
                foreach (DataBackupListItem item in entries) List.Items.Add(item);
            }
            List.EndUpdate();
            if (entries != null && entries.Count > 0)
            {
                List.Visible = true;
                List.SelectedIndex = keep >= 0 && keep < entries.Count ? keep : 0;
            }
            else
            {
                List.Visible = false;
            }
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            if (List.Items.Count > 0) return;
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            int w = Math.Max(60, ClientSize.Width), h = Math.Max(60, ClientSize.Height);
            int cx = w / 2;
            int cy = Math.Max(46, h / 2 - 24);
            Rectangle glyph = new Rectangle(cx - 22, cy - 24, 44, 44);
            using (GraphicsPath path = DataBackupList.RoundPath(glyph, 14f))
            {
                using (var brush = new SolidBrush(Theme.Selected)) g.FillPath(brush, path);
                using (var pen = new Pen(Theme.TileBorder)) g.DrawPath(pen, path);
            }
            TextRenderer.DrawText(g, "备", Theme.Bold, glyph, Theme.Green,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
            Rectangle title = new Rectangle(10, cy + 30, Math.Max(20, w - 20), 24);
            TextRenderer.DrawText(g, EmptyTitle, Theme.Bold, title, Theme.Ink,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
            Rectangle hint = new Rectangle(10, cy + 54, Math.Max(20, w - 20), 22);
            TextRenderer.DrawText(g, EmptyHint, Theme.Small, hint, Theme.Muted,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
        }
    }
}
