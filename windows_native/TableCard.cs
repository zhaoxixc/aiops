using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    internal sealed class MarkdownTable
    {
        internal string[] Headers = new string[0];
        internal List<string[]> Rows = new List<string[]>();
        internal int[] Align = new int[0];
    }

    internal sealed class MarkdownBlock
    {
        internal string Text;
        internal MarkdownTable Table;
        internal string Code;
        internal string Language;
    }

    internal interface IFeedOverlayCard
    {
        Control View { get; }
        int PlaceholderTwips(float dpiValue);
        void SetViewportWidth(int width);
        void SetZoom(float zoom);
        bool Scrollable { get; }
        void NudgeHorizontal(int wheelDelta);
        void DrawTo(Graphics g, Rectangle bounds);
    }

    // Native custom-drawn markdown table used inside the RichEdit chat feed.
    // It measures natural column widths (never wraps unless a single cell is
    // extremely long), tightens the gaps between columns when the viewport is
    // narrow, and finally shows a Codex-style horizontal scrollbar below the
    // table when the columns still do not fit. The RichEdit document only
    // reserves an exact-height placeholder paragraph; this control is laid over
    // that paragraph and repositioned when the feed scrolls or resizes.
    internal sealed class TableCard : Control, IFeedOverlayCard
    {
        private const int WM_MOUSEWHEEL = 0x020A, WM_MOUSEHWHEEL = 0x020E;
        [DllImport("user32.dll")] private static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);

        // v3.0.57：表格叠加卡片颜色跟随当前主题（修复黑夜等主题下深色底 + 深色字看不清）
        private static Color HeaderLineColor { get { return Theme.Border; } }
        private static Color RowLineColor { get { return Theme.Border; } }
        private static Color BodyTextColor { get { return Theme.Ink; } }
        private static Color TrackColor { get { return Theme.Hover; } }
        private static Color ThumbColor { get { return Theme.Border; } }
        private static Color ThumbHoverColor { get { return Theme.Muted; } }

        private const float GapNormal = 24f, GapTight = 13f, GapCompact = 6f;
        private const float MaxColumnTextWidth = 420f, MinColumnTextWidth = 14f;
        private const float PadY = 8.5f, ScrollArea = 15f;

        private readonly MarkdownTable table;
        private readonly int columns;
        private readonly float dpi, s0;
        private float zoom;
        private readonly Font baseBodyFont, baseHeaderFont;
        private readonly Bitmap measureBitmap;
        private readonly Graphics measureGraphics;
        private Font bodyFont, headerFont;
        private readonly string[][] headerLines;
        private readonly List<string[][]> rowLines = new List<string[][]>();
        private readonly float[] colTextWidths;
        private readonly float[] dataRowHeights;
        private readonly float headerHeight, rowsBottomBase, baseHeight;
        private readonly float bodyLineHeight, headerLineHeight, padY;
        private readonly float textTotalBase;
        private readonly Control wheelTarget;
        private readonly ContextMenuStrip contextMenu;

        private int wrappedCells, gapMode;
        private float gapBase, contentWidth, offset;
        private RectangleF trackRect, thumbRect;
        private bool thumbHover, dragging;
        private float dragStartX, dragStartOffset;

        internal TableCard(MarkdownTable data, Color background, int viewportWidth, float dpiX, float zoomFactor, Control wheelTarget)
        {
            table = data ?? new MarkdownTable();
            columns = Math.Max(1, table.Headers == null ? 1 : table.Headers.Length);
            this.wheelTarget = wheelTarget;
            dpi = dpiX <= 0 ? 96f : dpiX; s0 = dpi / 96f;
            zoom = zoomFactor <= 0 ? 1f : zoomFactor;
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            SetStyle(ControlStyles.Selectable, false);
            BackColor = background; TabStop = false; Cursor = Cursors.Default; AccessibleName = "表格";
            baseBodyFont = new Font(Theme.Normal.FontFamily, Theme.Normal.SizeInPoints, FontStyle.Regular);
            baseHeaderFont = new Font(Theme.Bold.FontFamily, Theme.Bold.SizeInPoints, FontStyle.Bold);
            measureBitmap = new Bitmap(1, 1);
            measureGraphics = Graphics.FromImage(measureBitmap);
            measureGraphics.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            padY = PadY * s0;

            string[] headers = new string[columns];
            for (int c = 0; c < columns; c++) headers[c] = PlainCell(table.Headers != null && c < table.Headers.Length ? table.Headers[c] : "");
            colTextWidths = new float[columns];
            var headerWrapped = new List<string>[columns];
            for (int c = 0; c < columns; c++) headerWrapped[c] = new List<string>();
            bool[] wrapHeader = new bool[columns];
            for (int c = 0; c < columns; c++)
            {
                float maxW = Measure(headers[c], baseHeaderFont);
                for (int r = 0; r < table.Rows.Count; r++)
                {
                    string cell = CellText(r, c);
                    float w = Measure(cell, baseBodyFont);
                    if (w > maxW) maxW = w;
                }
                maxW = Math.Max(maxW, MinColumnTextWidth * s0);
                float cap = MaxColumnTextWidth * s0;
                if (maxW > cap) { colTextWidths[c] = cap; wrapHeader[c] = true; } else colTextWidths[c] = maxW;
                if (wrapHeader[c]) headerWrapped[c] = WrapCell(headers[c], baseHeaderFont, cap); else headerWrapped[c].Add(headers[c]);
                if (headerWrapped[c].Count > 1) wrappedCells++;
            }
            headerLines = new string[columns][];
            for (int c = 0; c < columns; c++) headerLines[c] = headerWrapped[c].ToArray();

            for (int r = 0; r < table.Rows.Count; r++)
            {
                string[][] cells = new string[columns][];
                for (int c = 0; c < columns; c++)
                {
                    string cell = CellText(r, c);
                    List<string> lines = colTextWidths[c] >= MaxColumnTextWidth * s0 - 0.5f
                        ? WrapCell(cell, baseBodyFont, MaxColumnTextWidth * s0)
                        : new List<string>(new[] { cell });
                    if (lines.Count > 1) wrappedCells++;
                    cells[c] = lines.ToArray();
                }
                rowLines.Add(cells);
            }

            bodyLineHeight = LineHeight(baseBodyFont);
            headerLineHeight = LineHeight(baseHeaderFont);
            int maxHeaderLines = 1;
            for (int c = 0; c < columns; c++) if (headerLines[c].Length > maxHeaderLines) maxHeaderLines = headerLines[c].Length;
            headerHeight = maxHeaderLines * headerLineHeight + 2f * padY;
            dataRowHeights = new float[table.Rows.Count];
            float rowsTotal = headerHeight;
            for (int r = 0; r < table.Rows.Count; r++)
            {
                int maxLines = 1;
                for (int c = 0; c < columns; c++) if (rowLines[r][c].Length > maxLines) maxLines = rowLines[r][c].Length;
                dataRowHeights[r] = maxLines * bodyLineHeight + 2f * padY;
                rowsTotal += dataRowHeights[r];
            }
            rowsBottomBase = rowsTotal;
            baseHeight = (float)Math.Ceiling(rowsBottomBase + ScrollArea * s0);
            float textTotal = 0; for (int c = 0; c < columns; c++) textTotal += colTextWidths[c];
            textTotalBase = textTotal;
            CreateFonts();
            UpdateAccessibleDescription();
            contextMenu = new ContextMenuStrip();
            contextMenu.Items.Add("复制表格", null, delegate { CopyTable(); });
            ContextMenuStrip = contextMenu;
            Width = Math.Max(60, viewportWidth);
            Height = (int)Math.Ceiling(baseHeight * zoom);
            RecalcGap();
        }

        private string CellText(int row, int column)
        {
            if (row < 0 || row >= table.Rows.Count) return "";
            string[] cells = table.Rows[row];
            return PlainCell(cells != null && column < cells.Length ? cells[column] : "");
        }
        private static string PlainCell(string value)
        {
            if (String.IsNullOrEmpty(value)) return "";
            string s = value;
            s = Regex.Replace(s, @"\[([^\]]+)\]\((https?://[^\s)]+)\)", "$1 ($2)");
            s = s.Replace("**", "").Replace("__", "").Replace("`", "");
            s = Regex.Replace(s, @"(?<!\*)\*([^*\n]+)\*(?!\*)", "$1");
            return s.Trim();
        }
        private int Measure(string text, Font font)
        {
            if (String.IsNullOrEmpty(text)) return 0;
            using (var format = new StringFormat(StringFormat.GenericTypographic))
            {
                format.FormatFlags |= StringFormatFlags.NoWrap | StringFormatFlags.MeasureTrailingSpaces | StringFormatFlags.NoClip;
                float width = measureGraphics.MeasureString(text, font, 100000, format).Width;
                return (int)Math.Ceiling(width * s0);
            }
        }
        private int LineHeight(Font font)
        {
            int h = (int)Math.Ceiling((font.GetHeight(96f) + 2.6f) * s0);
            return Math.Max(14, h);
        }
        private List<string> WrapCell(string text, Font font, float maxWidth)
        {
            var result = new List<string>();
            string normalized = (text ?? "").Replace("\r\n", "\n").Replace('\r', '\n');
            string[] paragraphs = normalized.Split('\n');
            foreach (string paragraph in paragraphs)
            {
                if (paragraph.Length == 0) { result.Add(""); continue; }
                if (Measure(paragraph, font) <= maxWidth) { result.Add(paragraph); continue; }
                int start = 0, len = paragraph.Length;
                while (start < len)
                {
                    int end = start, lastBreak = -1, cut = -1;
                    while (end < len)
                    {
                        int candidateEnd = end + 1;
                        string candidate = paragraph.Substring(start, candidateEnd - start);
                        bool overflow = Measure(candidate, font) > maxWidth;
                        if (overflow && end > start)
                        {
                            char ch = paragraph[end];
                            if (ch == ' ') cut = end;
                            else if (lastBreak > start) cut = lastBreak;
                            else cut = end;
                            break;
                        }
                        char current = paragraph[end];
                        if (current == ' ' || current == '-' || current == '/' || current == '\\' || current == ',' || current == ';'
                            || current == '，' || current == '。' || current == '、' || current == '；' || current == '：')
                            lastBreak = candidateEnd;
                        end = candidateEnd;
                    }
                    if (cut <= start) cut = Math.Min(len, Math.Max(start + 1, end));
                    string line = paragraph.Substring(start, cut - start).TrimEnd();
                    result.Add(line);
                    start = cut;
                    while (start < len && paragraph[start] == ' ') start++;
                }
            }
            if (result.Count == 0) result.Add("");
            return result;
        }
        private void CreateFonts()
        {
            if (bodyFont != null) bodyFont.Dispose();
            if (headerFont != null) headerFont.Dispose();
            bodyFont = new Font(baseBodyFont.FontFamily, (float)(baseBodyFont.SizeInPoints * zoom), FontStyle.Regular);
            headerFont = new Font(baseHeaderFont.FontFamily, (float)(baseHeaderFont.SizeInPoints * zoom), FontStyle.Bold);
        }
        private void UpdateAccessibleDescription()
        {
            var sb = new StringBuilder();
            if (table.Headers != null) sb.Append(String.Join("\t", table.Headers));
            foreach (string[] row in table.Rows)
            {
                if (sb.Length > 0) sb.Append("\r\n");
                sb.Append(String.Join("\t", row ?? new string[0]));
            }
            AccessibleDescription = sb.Length > 600 ? sb.ToString(0, 600) : sb.ToString();
        }

        internal int ColumnCount { get { return columns; } }
        internal int WrappedCellCount { get { return wrappedCells; } }
        internal int GapMode { get { return gapMode; } }
        internal float GapWidth { get { return gapBase * zoom; } }
        internal float NormalGapWidth { get { return GapNormal * s0 * zoom; } }
        internal float TightGapWidth { get { return GapTight * s0 * zoom; } }
        internal float CompactGapWidth { get { return GapCompact * s0 * zoom; } }
        internal float TextWidthTotal { get { return textTotalBase * zoom; } }
        internal float ContentWidth { get { return contentWidth; } }
        internal float ScrollOffset { get { return offset; } }
        internal float MaxScroll { get { return Math.Max(0f, contentWidth - Width); } }
        public Control View { get { return this; } }
        public bool Scrollable { get { return contentWidth > Width + 0.5f; } }
        internal int BaseHeight { get { return (int)Math.Round(baseHeight); } }
        public int PlaceholderTwips(float dpiValue) { return (int)Math.Round(baseHeight * 1440.0 / (dpiValue <= 0 ? 96f : dpiValue)); }

        public void SetViewportWidth(int width) { Width = Math.Max(40, width); }
        internal void ScrollToOffset(float value)
        {
            float max = MaxScroll;
            float next = value < 0 ? 0 : value > max ? max : value;
            if (Math.Abs(next - offset) < 0.01f) return;
            offset = next; UpdateHitRects(); Invalidate();
        }
        public void NudgeHorizontal(int wheelDelta)
        {
            if (!Scrollable || wheelDelta == 0) return;
            ScrollToOffset(offset - 54f * s0 * zoom * (wheelDelta / 120f));
        }
        public void SetZoom(float value)
        {
            if (value <= 0) value = 1f;
            if (Math.Abs(value - zoom) < 0.001f) return;
            zoom = value;
            CreateFonts();
            int h = (int)Math.Ceiling(baseHeight * zoom);
            if (Height != h) Height = h;
            RecalcGap();
        }
        private void RecalcGap()
        {
            if (colTextWidths == null || Width <= 0) return;
            float z = zoom;
            float total = textTotalBase * z;
            float n = Math.Max(0, columns - 1);
            float gN = GapNormal * s0 * z * n, gT = GapTight * s0 * z * n, gC = GapCompact * s0 * z * n;
            if (total + gN <= Width) { gapMode = 0; gapBase = GapNormal * s0; }
            else if (total + gT <= Width) { gapMode = 1; gapBase = GapTight * s0; }
            else { gapMode = 2; gapBase = GapCompact * s0; }
            contentWidth = total + gapBase * z * n;
            float max = Math.Max(0f, contentWidth - Width);
            if (offset > max) offset = max; if (offset < 0) offset = 0;
            UpdateHitRects();
            Invalidate();
        }
        private void UpdateHitRects()
        {
            float z = zoom;
            float rowsBottom = rowsBottomBase * z;
            float trackY = rowsBottom + 4f * s0 * z;
            float trackH = 6f * s0 * z;
            trackRect = new RectangleF(0, trackY, Width, trackH);
            if (Scrollable)
            {
                float thumbW = Math.Max(36f * s0 * z, Width * (Width / contentWidth));
                if (thumbW > Width) thumbW = Width;
                float range = Math.Max(1f, Width - thumbW);
                float max = Math.Max(1f, contentWidth - Width);
                float tx = (offset / max) * range;
                thumbRect = new RectangleF(tx, trackY, thumbW, trackH);
            }
            else thumbRect = RectangleF.Empty;
        }

        protected override void OnResize(EventArgs e) { base.OnResize(e); if (colTextWidths != null) RecalcGap(); }
        protected override void OnPaint(PaintEventArgs e) { DrawContent(e.Graphics); }

        // TextRenderer uses GDI DrawText and ignores Graphics world transforms, so previews
        // render the card into an off-screen bitmap at origin then blit it at the target offset.
        public void DrawTo(Graphics g, Rectangle bounds)
        {
            using (var bitmap = new Bitmap(Math.Max(1, Width), Math.Max(1, Height)))
            {
                using (var local = Graphics.FromImage(bitmap)) DrawContent(local);
                g.DrawImage(bitmap, bounds.X, bounds.Y, bitmap.Width, bitmap.Height);
            }
        }
        private void DrawContent(Graphics g)
        {
            TextRenderingHint hint = g.TextRenderingHint;
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using (var brush = new SolidBrush(BackColor)) g.FillRectangle(brush, 0, 0, Width, Height);
            float z = zoom;
            float[] xs = new float[columns];
            float cur = 0;
            for (int c = 0; c < columns; c++) { xs[c] = cur; cur += colTextWidths[c] * z + gapBase * z; }
            float rowsBottom = rowsBottomBase * z;
            GraphicsState rowClip = g.Save();
            g.SetClip(new RectangleF(0, 0, Width, rowsBottom), CombineMode.Intersect);
            float y = 0;
            DrawRow(g, headerLines, headerHeight * z, y, xs, true);
            y += headerHeight * z;
            DrawRule(g, y, HeaderLineColor, z);
            for (int r = 0; r < rowLines.Count; r++)
            {
                DrawRow(g, rowLines[r], dataRowHeights[r] * z, y, xs, false);
                y += dataRowHeights[r] * z;
                DrawRule(g, y, RowLineColor, z);
            }
            g.Restore(rowClip);
            if (Scrollable)
            {
                using (GraphicsPath path = Shapes.Round(trackRect, trackRect.Height / 2f))
                using (var brush = new SolidBrush(TrackColor)) g.FillPath(brush, path);
                using (GraphicsPath path = Shapes.Round(thumbRect, thumbRect.Height / 2f))
                using (var brush = new SolidBrush((dragging || thumbHover) ? ThumbHoverColor : ThumbColor)) g.FillPath(brush, path);
            }
            g.TextRenderingHint = hint;
        }
        private void DrawRule(Graphics g, float y, Color color, float z)
        {
            float x0 = Math.Max(0f, -offset);
            float x1 = Math.Min((float)Width, contentWidth - offset);
            if (x1 <= x0) return;
            using (var pen = new Pen(color, 1f)) g.DrawLine(pen, x0, y, x1, y);
        }
        private void DrawRow(Graphics g, string[][] lines, float height, float top, float[] xs, bool header)
        {
            float z = zoom;
            float lineH = (header ? headerLineHeight : bodyLineHeight) * z;
            Font font = header ? headerFont : bodyFont;
            Color color = header ? Theme.Ink : BodyTextColor;
            for (int c = 0; c < columns; c++)
            {
                float colW = colTextWidths[c] * z;
                float x = xs[c] - offset;
                if (x + colW < -2 || x > Width + 2) continue;
                string[] cellLines = lines != null && c < lines.Length ? lines[c] : null;
                if (cellLines == null) continue;
                int align = table.Align != null && c < table.Align.Length ? table.Align[c] : 0;
                for (int li = 0; li < cellLines.Length; li++)
                {
                    string line = cellLines[li] ?? "";
                    if (line.Length == 0) continue;
                    float ty = top + padY * z + li * lineH;
                    float tx = x;
                    float boxW = colW + 2f;
                    if (align == 1 || align == 2)
                    {
                        float lw = Measure(line, font);
                        if (align == 1) tx = x + (colW - lw) / 2f; else tx = x + colW - lw;
                        boxW = Math.Max(4f, lw + 2f);
                    }
                    using (var brush = new SolidBrush(color))
                    using (var format = new StringFormat(StringFormat.GenericTypographic))
                    {
                        format.FormatFlags |= StringFormatFlags.NoWrap | StringFormatFlags.MeasureTrailingSpaces | StringFormatFlags.NoClip;
                        format.Alignment = StringAlignment.Near;
                        format.LineAlignment = StringAlignment.Center;
                        format.Trimming = StringTrimming.None;
                        g.DrawString(line, font, brush, new RectangleF(tx, ty, boxW, lineH), format);
                    }
                }
            }
        }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if (e.Button != MouseButtons.Left) return;
            UpdateHitRects();
            if (!Scrollable) return;
            if (thumbRect.Contains(e.Location))
            {
                dragging = true; dragStartX = e.X; dragStartOffset = offset; Capture = true; Invalidate(); return;
            }
            if (trackRect.Contains(e.Location))
            {
                float range = Math.Max(1f, Width - thumbRect.Width);
                float targetX = Math.Max(0f, Math.Min(range, e.X - thumbRect.Width / 2f));
                float max = MaxScroll;
                offset = max <= 0 ? 0 : max * (targetX / range);
                UpdateHitRects();
                dragging = true; dragStartX = e.X; dragStartOffset = offset; Capture = true; Invalidate();
            }
        }
        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            if (dragging && Scrollable)
            {
                float range = Math.Max(1f, Width - thumbRect.Width);
                float max = MaxScroll;
                float delta = range <= 0 ? 0 : (e.X - dragStartX) / range * max;
                ScrollToOffset(dragStartOffset + delta);
            }
            else if (Scrollable)
            {
                bool hover = thumbRect.Contains(e.Location);
                if (hover != thumbHover) { thumbHover = hover; Invalidate(); }
            }
        }
        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            if (dragging) { dragging = false; Capture = false; Invalidate(); }
        }
        protected override void OnMouseLeave(EventArgs e)
        {
            base.OnMouseLeave(e);
            if (thumbHover) { thumbHover = false; Invalidate(); }
        }
        protected override void WndProc(ref Message m)
        {
            if (m.Msg == WM_MOUSEWHEEL || m.Msg == WM_MOUSEHWHEEL)
            {
                bool shift = (ModifierKeys & Keys.Shift) != 0;
                if (m.Msg == WM_MOUSEHWHEEL || shift)
                {
                    int w = unchecked((int)m.WParam.ToInt64());
                    int delta = (short)(w >> 16);
                    if (m.Msg == WM_MOUSEHWHEEL)
                    {
                        if (Scrollable) ScrollToOffset(offset + 54f * s0 * zoom * (delta / 120f));
                    }
                    else NudgeHorizontal(delta);
                    m.Result = IntPtr.Zero; return;
                }
                if (wheelTarget != null && wheelTarget.IsHandleCreated)
                {
                    SendMessage(wheelTarget.Handle, m.Msg, m.WParam, m.LParam);
                    m.Result = IntPtr.Zero; return;
                }
            }
            base.WndProc(ref m);
        }
        private void CopyTable()
        {
            var sb = new StringBuilder();
            for (int c = 0; c < columns; c++)
            {
                if (c > 0) sb.Append('\t');
                sb.Append(PlainCell(table.Headers != null && c < table.Headers.Length ? table.Headers[c] : ""));
            }
            for (int r = 0; r < table.Rows.Count; r++)
            {
                sb.Append("\r\n");
                for (int c = 0; c < columns; c++)
                {
                    if (c > 0) sb.Append('\t');
                    sb.Append(CellText(r, c));
                }
            }
            try { Clipboard.SetText(sb.ToString()); } catch { }
        }
        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                if (bodyFont != null) bodyFont.Dispose();
                if (headerFont != null) headerFont.Dispose();
                if (baseBodyFont != null) baseBodyFont.Dispose();
                if (baseHeaderFont != null) baseHeaderFont.Dispose();
                if (measureGraphics != null) measureGraphics.Dispose();
                if (measureBitmap != null) measureBitmap.Dispose();
                ContextMenuStrip = null;
                if (contextMenu != null) contextMenu.Dispose();
            }
            base.Dispose(disposing);
        }
    }

    // Codex / OpenCode style fenced code block rendered as a native rounded dark card
    // inside the RichEdit chat feed. Long lines wrap with a hanging continuation, the
    // language is shown in the header and a one-click Copy button copies the whole block.
    internal sealed class CodeCard : Control, IFeedOverlayCard
    {
        private const int WM_MOUSEWHEEL = 0x020A;
        [DllImport("user32.dll")] private static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);

        // v3.0.36：代码块为简洁卡片；v3.0.57 起颜色跟随主题（默认浅灰 / 黑夜深色代码底 / 护眼暖色 / 墨水黑白）
        private static Color CardBg { get { return Theme.CodeBg; } }
        private static Color CardBorder { get { return Theme.Border; } }
        private static Color HeaderLine { get { return Theme.Border; } }
        private static Color HeaderText { get { return Theme.Muted; } }
        private static Color BodyText { get { return Theme.Ink; } }
        private static Color ButtonBg { get { return Theme.White; } }
        private static Color ButtonHover { get { return Theme.Hover; } }
        private static Color ButtonBorder { get { return Theme.Border; } }

        private readonly string code, languageLabel;
        private readonly float dpi, s0;
        private float zoom;
        private readonly Font baseCodeFont, baseHeaderFont, baseButtonFont;
        private readonly Bitmap measureBitmap;
        private readonly Graphics measureGraphics;
        private readonly Control wheelTarget;
        private readonly ContextMenuStrip contextMenu;
        private readonly System.Windows.Forms.Timer resetTimer;
        private Font codeFont, headerFont, buttonFont;
        private List<string> lines = new List<string>();
        private float lineHeight, headerHeight, padX, padTop, padBottom;
        private RectangleF copyRect;
        private bool hoverCopy, downCopy, copied, inRelayout;
        private int layoutWidth;

        internal CodeCard(string codeText, string language, Color background, int viewportWidth, float dpiX, float zoomFactor, Control wheelTarget)
        {
            code = (codeText ?? "").Replace("\r\n", "\n").Replace('\r', '\n');
            languageLabel = LanguageLabel(language);
            this.wheelTarget = wheelTarget;
            dpi = dpiX <= 0 ? 96f : dpiX; s0 = dpi / 96f;
            zoom = zoomFactor <= 0 ? 1f : zoomFactor;
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            SetStyle(ControlStyles.Selectable, false);
            BackColor = background; TabStop = false; Cursor = Cursors.Default;
            AccessibleName = "代码块 · " + languageLabel;
            AccessibleDescription = code.Length > 600 ? code.Substring(0, 600) : code;
            baseCodeFont = new Font("Consolas", 9.5F, FontStyle.Regular);
            baseHeaderFont = new Font(Theme.Small.FontFamily, Theme.Small.SizeInPoints, FontStyle.Regular);
            baseButtonFont = new Font(Theme.Small.FontFamily, Theme.Small.SizeInPoints, FontStyle.Bold);
            measureBitmap = new Bitmap(1, 1);
            measureGraphics = Graphics.FromImage(measureBitmap);
            measureGraphics.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            contextMenu = new ContextMenuStrip();
            contextMenu.Items.Add("复制代码", null, delegate { CopyCode(); });
            ContextMenuStrip = contextMenu;
            resetTimer = new System.Windows.Forms.Timer { Interval = 1400 };
            resetTimer.Tick += delegate { resetTimer.Stop(); copied = false; Relayout(); };
            Width = Math.Max(60, viewportWidth);
            Relayout();
        }

        public Control View { get { return this; } }
        public bool Scrollable { get { return false; } }
        public void NudgeHorizontal(int wheelDelta) { }
        // v3.0.52：Height 已包含大字缩放，占位段落会由 RichEdit 再按 ZoomFactor 放大，这里先还原为未缩放高度，避免大字模式下代码块占位过高。
        public int PlaceholderTwips(float dpiValue) { float baseHeight = zoom > 0.001f ? Height / zoom : Height; return (int)Math.Round(baseHeight * 1440.0 / (dpiValue <= 0 ? 96f : dpiValue)); }
        public void SetViewportWidth(int width) { width = Math.Max(40, width); if (Width == width) return; Width = width; Relayout(); }
        public void SetZoom(float value)
        {
            if (value <= 0) value = 1f;
            if (Math.Abs(value - zoom) < 0.001f) return;
            zoom = value; Relayout();
        }
        public void DrawTo(Graphics g, Rectangle bounds)
        {
            using (var bitmap = new Bitmap(Math.Max(1, Width), Math.Max(1, Height)))
            {
                using (var local = Graphics.FromImage(bitmap)) DrawContent(local);
                g.DrawImage(bitmap, bounds.X, bounds.Y, bitmap.Width, bitmap.Height);
            }
        }

        internal string LanguageLabelText { get { return languageLabel; } }
        internal string CodeText { get { return code; } }

        private static string LanguageLabel(string language)
        {
            string s = (language ?? "").Trim().TrimStart('.').ToLowerInvariant();
            if (s.Length == 0) return "代码";
            switch (s)
            {
                case "ps1": case "powershell": case "pwsh": return "PowerShell";
                case "cmd": case "bat": case "batch": return "CMD";
                case "sh": case "bash": case "shell": case "zsh": return "Shell";
                case "json": return "JSON";
                case "jsonc": return "JSONC";
                case "js": case "javascript": case "jsx": return "JavaScript";
                case "ts": case "typescript": case "tsx": return "TypeScript";
                case "py": case "python": return "Python";
                case "cs": case "csharp": return "C#";
                case "cpp": case "c++": case "cc": case "cxx": return "C++";
                case "c": return "C";
                case "xml": case "xaml": return "XML";
                case "html": case "htm": return "HTML";
                case "css": case "scss": case "less": return "CSS";
                case "yaml": case "yml": return "YAML";
                case "toml": return "TOML";
                case "ini": case "cfg": case "conf": case "properties": return "配置";
                case "sql": return "SQL";
                case "md": case "markdown": return "Markdown";
                case "text": case "txt": case "plaintext": return "文本";
                case "log": return "日志";
                case "diff": case "patch": return "Diff";
                case "reg": return "注册表";
                default: return s.Length > 14 ? s.Substring(0, 14) : s;
            }
        }
        private void CreateFonts()
        {
            if (codeFont != null) codeFont.Dispose();
            if (headerFont != null) headerFont.Dispose();
            if (buttonFont != null) buttonFont.Dispose();
            codeFont = new Font(baseCodeFont.FontFamily, (float)(baseCodeFont.SizeInPoints * zoom), FontStyle.Regular);
            headerFont = new Font(baseHeaderFont.FontFamily, (float)(baseHeaderFont.SizeInPoints * zoom), FontStyle.Regular);
            buttonFont = new Font(baseButtonFont.FontFamily, (float)(baseButtonFont.SizeInPoints * zoom), FontStyle.Bold);
        }
        private float Measure(string text, Font font)
        {
            if (String.IsNullOrEmpty(text)) return 0;
            using (var format = new StringFormat(StringFormat.GenericTypographic))
            {
                format.FormatFlags |= StringFormatFlags.NoWrap | StringFormatFlags.MeasureTrailingSpaces | StringFormatFlags.NoClip;
                return measureGraphics.MeasureString(text, font, 100000, format).Width * s0;
            }
        }
        private List<string> WrapCode(string raw, Font font, float maxWidth)
        {
            var result = new List<string>();
            string normalized = (raw ?? "").Replace("\r\n", "\n").Replace('\r', '\n');
            string[] paragraphs = normalized.Split('\n');
            foreach (string paragraph in paragraphs)
            {
                if (paragraph.Length == 0) { result.Add(" "); continue; }
                if (Measure(paragraph, font) <= maxWidth || maxWidth <= 4) { result.Add(paragraph); continue; }
                int start = 0, len = paragraph.Length;
                while (start < len)
                {
                    int end = start, cut = -1;
                    while (end < len)
                    {
                        int candidateEnd = end + 1;
                        string candidate = paragraph.Substring(start, candidateEnd - start);
                        if (Measure(candidate, font) > maxWidth && end > start)
                        {
                            char prev = paragraph[end - 1];
                            if (prev == ' ' || prev == ',' || prev == ';' || prev == '(' || prev == ')' || prev == '{' || prev == '}' || prev == '[' || prev == ']' || prev == '|')
                                cut = end;
                            else cut = end;
                            break;
                        }
                        end = candidateEnd;
                    }
                    if (cut <= start) cut = Math.Min(len, Math.Max(start + 1, end));
                    result.Add(paragraph.Substring(start, cut - start).TrimEnd());
                    start = cut;
                }
            }
            if (result.Count == 0) result.Add(" ");
            return result;
        }
        protected override void OnResize(EventArgs e)
        {
            base.OnResize(e);
            if (!inRelayout && Width > 0 && Width != layoutWidth && baseCodeFont != null) Relayout();
        }
        private void Relayout()
        {
            if (baseCodeFont == null) return;
            inRelayout = true;
            try
            {
                CreateFonts();
                padX = 14f * zoom * s0;
                padTop = 10f * zoom * s0;
                padBottom = 12f * zoom * s0;
                lineHeight = (float)Math.Ceiling((baseCodeFont.GetHeight(96f) * zoom + 3.0f) * s0);
                headerHeight = (float)Math.Ceiling(Math.Max(22f, baseHeaderFont.GetHeight(96f) + 7f) * zoom * s0);
                float maxTextWidth = Math.Max(20f, Width - padX * 2f - 2f);
                lines = WrapCode(code, codeFont, maxTextWidth);
                int newHeight = (int)Math.Ceiling(headerHeight + padTop + lines.Count * lineHeight + padBottom);
                if (newHeight < (int)Math.Ceiling(headerHeight + padTop + lineHeight + padBottom)) newHeight = (int)Math.Ceiling(headerHeight + padTop + lineHeight + padBottom);
                layoutWidth = Width;
                if (Height != newHeight) Height = newHeight;
                string caption = copied ? "已复制" : "复制";
                float copyW = Math.Max(46f * s0 * zoom, Measure(caption, buttonFont) + 20f * s0 * zoom);
                float copyH = (float)Math.Ceiling(18f * s0 * zoom);
                copyRect = new RectangleF(Width - padX - copyW, Math.Max(3f * s0 * zoom, (headerHeight - copyH) / 2f), copyW, copyH);
            }
            finally { inRelayout = false; }
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e) { DrawContent(e.Graphics); }
        private void DrawContent(Graphics g)
        {
            TextRenderingHint hint = g.TextRenderingHint;
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using (var bg = new SolidBrush(BackColor)) g.FillRectangle(bg, 0, 0, Width, Height);
            float radius = 10f * s0 * zoom;
            Shapes.Card(g, new RectangleF(0.5f, 0.5f, Math.Max(1f, Width - 1f), Math.Max(1f, Height - 1f)), radius, CardBg, CardBorder);
            using (var linePen = new Pen(HeaderLine, 1f)) g.DrawLine(linePen, padX * 0.6f, headerHeight, Width - padX * 0.6f, headerHeight);
            using (var brush = new SolidBrush(HeaderText))
            using (var format = new StringFormat(StringFormat.GenericTypographic))
            {
                format.FormatFlags |= StringFormatFlags.NoWrap | StringFormatFlags.NoClip;
                format.LineAlignment = StringAlignment.Center;
                format.Alignment = StringAlignment.Near;
                float textWidth = Math.Max(20f, Width - padX * 2f - copyRect.Width - 12f * s0 * zoom);
                g.DrawString(languageLabel, headerFont, brush, new RectangleF(padX, 0, textWidth, headerHeight), format);
            }
            bool active = copied || hoverCopy || downCopy;
            Color fillColor = copied ? Theme.Selected : (active ? ButtonHover : ButtonBg);
            Color borderColor = copied ? Theme.Green : ButtonBorder;
            using (var path = Shapes.Round(copyRect, copyRect.Height / 2f))
            using (var fill = new SolidBrush(fillColor))
            using (var pen = new Pen(borderColor, 1f))
            { g.FillPath(fill, path); g.DrawPath(pen, path); }
            using (var brush = new SolidBrush(copied ? Theme.Green : Theme.Ink))
            using (var format = new StringFormat(StringFormat.GenericTypographic))
            {
                format.FormatFlags |= StringFormatFlags.NoWrap | StringFormatFlags.NoClip;
                format.LineAlignment = StringAlignment.Center;
                format.Alignment = StringAlignment.Center;
                g.DrawString(copied ? "已复制" : "复制", buttonFont, brush, copyRect, format);
            }
            var clip = g.Save();
            g.SetClip(new RectangleF(0, headerHeight, Width, Math.Max(0, Height - headerHeight)), CombineMode.Intersect);
            using (var brush = new SolidBrush(BodyText))
            using (var format = new StringFormat(StringFormat.GenericTypographic))
            {
                format.FormatFlags |= StringFormatFlags.NoWrap | StringFormatFlags.NoClip | StringFormatFlags.MeasureTrailingSpaces;
                format.LineAlignment = StringAlignment.Near;
                format.Alignment = StringAlignment.Near;
                float y = headerHeight + padTop;
                foreach (string line in lines)
                {
                    g.DrawString(line, codeFont, brush, new RectangleF(padX, y, Math.Max(10f, Width - padX * 2f), lineHeight), format);
                    y += lineHeight;
                }
            }
            g.Restore(clip);
            g.TextRenderingHint = hint;
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            bool over = copyRect.Contains(e.Location);
            if (over != hoverCopy) { hoverCopy = over; Cursor = over ? Cursors.Hand : Cursors.Default; Invalidate(); }
        }
        protected override void OnMouseLeave(EventArgs e)
        {
            base.OnMouseLeave(e);
            if (hoverCopy || downCopy) { hoverCopy = false; downCopy = false; Cursor = Cursors.Default; Invalidate(); }
        }
        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if (e.Button == MouseButtons.Left && copyRect.Contains(e.Location)) { downCopy = true; Invalidate(); }
        }
        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            if (e.Button != MouseButtons.Left) return;
            bool hit = downCopy && copyRect.Contains(e.Location);
            downCopy = false;
            if (hit) CopyCode(); else Invalidate();
        }
        internal void CopyCode()
        {
            try { Clipboard.SetText(code); copied = true; resetTimer.Stop(); resetTimer.Start(); }
            catch { copied = false; }
            Relayout();
        }
        protected override void WndProc(ref Message m)
        {
            if (m.Msg == WM_MOUSEWHEEL && wheelTarget != null && wheelTarget.IsHandleCreated)
            {
                SendMessage(wheelTarget.Handle, m.Msg, m.WParam, m.LParam);
                m.Result = IntPtr.Zero; return;
            }
            base.WndProc(ref m);
        }
        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                if (resetTimer != null) { resetTimer.Stop(); resetTimer.Dispose(); }
                if (codeFont != null) codeFont.Dispose();
                if (headerFont != null) headerFont.Dispose();
                if (buttonFont != null) buttonFont.Dispose();
                if (baseCodeFont != null) baseCodeFont.Dispose();
                if (baseHeaderFont != null) baseHeaderFont.Dispose();
                if (baseButtonFont != null) baseButtonFont.Dispose();
                if (measureGraphics != null) measureGraphics.Dispose();
                if (measureBitmap != null) measureBitmap.Dispose();
                ContextMenuStrip = null;
                if (contextMenu != null) contextMenu.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}
