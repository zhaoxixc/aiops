using System;
using System.Collections.Generic;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // v3.0.58：视觉回归探针在 1024x768 等小屏 Runner 上需要把维护弹窗真实放大到 150% / 175% 检查布局；
    // 默认 Windows 最大跟踪尺寸会按屏幕限制窗口大小，AllowOversize 时放开 WM_GETMINMAXINFO 上限。
    internal sealed class DialogForm : Form
    {
        internal bool AllowOversize;
        [StructLayout(LayoutKind.Sequential)]
        private struct NativePoint { public int X; public int Y; }
        [StructLayout(LayoutKind.Sequential)]
        private struct MinMaxInfo { public NativePoint Reserved, MaxSize, MaxPosition, MinTrackSize, MaxTrackSize; }
        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool SetWindowPos(IntPtr hWnd, IntPtr insertAfter, int x, int y, int cx, int cy, uint flags);

        protected override void WndProc(ref Message m)
        {
            if (AllowOversize && m.Msg == 0x0024 && m.LParam != IntPtr.Zero)
            {
                MinMaxInfo info = (MinMaxInfo)Marshal.PtrToStructure(m.LParam, typeof(MinMaxInfo));
                info.MaxTrackSize.X = 8000;
                info.MaxTrackSize.Y = 8000;
                Marshal.StructureToPtr(info, m.LParam, false);
                m.Result = IntPtr.Zero;
                return;
            }
            base.WndProc(ref m);
        }

        internal void ExpandToClientSize(int width, int height)
        {
            if (width <= 0 || height <= 0) return;
            int chromeW = Math.Max(0, Width - ClientSize.Width);
            int chromeH = Math.Max(0, Height - ClientSize.Height);
            SetWindowPos(Handle, IntPtr.Zero, Left, Top, width + chromeW, height + chromeH, 0x0004u | 0x0010u);
            Application.DoEvents();
        }
    }

    internal sealed partial class MainWindow
    {
        private static Icon dialogIcon;
        private static readonly Color FieldAccent = Color.FromArgb(119, 182, 140);

        private static Icon SharedDialogIcon()
        {
            if (dialogIcon == null)
            {
                try { dialogIcon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
            }
            return dialogIcon;
        }

        // v3.0.58 第 7 项：按指定显示器工作区计算弹窗客户区边界（125% / 150% 缩放或多显示器时收缩并居中于该显示器）。
        internal static Rectangle FitDialogBounds(Rectangle workingArea, int width, int height, int minHeight)
        {
            int maxW = Math.Max(120, workingArea.Width - 40);
            int maxH = Math.Max(100, workingArea.Height - 40);
            int w = Math.Max(Math.Min(380, Math.Max(120, workingArea.Width)), Math.Min(width, maxW));
            int h = Math.Max(Math.Min(minHeight, Math.Max(80, workingArea.Height)), Math.Min(height, maxH));
            w = Math.Min(w, Math.Max(1, workingArea.Width));
            h = Math.Min(h, Math.Max(1, workingArea.Height));
            int x = workingArea.Left + Math.Max(0, (workingArea.Width - w) / 2);
            int y = workingArea.Top + Math.Max(0, (workingArea.Height - h) / 2);
            return new Rectangle(x, y, w, h);
        }

        // v3.0.58：弹窗布局自适应——测量单个控件的最小所需高度（按钮 / 输入 / 文本 / 列表 / 不可见图元 / 嵌套容器）。
        internal static int RequiredDialogRowHeight(Control c, int width)
        {
            if (c == null || !c.Visible) return 0;
            int minH = c.MinimumSize.Height;
            int w = Math.Max(24, width);
            if (c is Button)
            {
                return Math.Max(Math.Max(36, c.Height), minH);
            }
            if (c is TextBox || c is ComboBox || c is CheckBox)
            {
                return Math.Max(Math.Max(26, c.PreferredSize.Height), minH);
            }
            if (c is ListBox)
            {
                return Math.Max(96, minH);
            }
            if (c is Label)
            {
                Label label = (Label)c;
                string text = c.Text ?? "";
                if (text.Length == 0) return Math.Max(18, minH);
                TextFormatFlags flags = TextFormatFlags.NoPrefix;
                if (label.AutoEllipsis) flags |= TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis;
                else flags |= TextFormatFlags.WordBreak | TextFormatFlags.TextBoxControl;
                Size measured = TextRenderer.MeasureText(text, c.Font, new Size(Math.Max(20, w - 4), Int32.MaxValue), flags);
                return Math.Max(Math.Max(measured.Height + 2, 18), minH);
            }
            if (c is FlowLayoutPanel)
            {
                FlowLayoutPanel flow = (FlowLayoutPanel)c;
                int max = 0;
                foreach (Control child in flow.Controls)
                {
                    if (!child.Visible) continue;
                    int childW = Math.Max(20, w - child.Margin.Horizontal);
                    max = Math.Max(max, RequiredDialogRowHeight(child, childW) + child.Margin.Vertical);
                }
                return Math.Max(flow.Padding.Vertical + max, minH);
            }
            if (c is TableLayoutPanel)
            {
                TableLayoutPanel grid = (TableLayoutPanel)c;
                int[] colWidths = grid.GetColumnWidths();
                int total = grid.Padding.Vertical;
                int percentMax = 0;
                int percentRows = 0;
                for (int row = 0; row < grid.RowCount; row++)
                {
                    int req = 0;
                    for (int col = 0; col < grid.ColumnCount; col++)
                    {
                        Control child = grid.GetControlFromPosition(col, row);
                        if (child == null || !child.Visible) continue;
                        int colW = col < colWidths.Length && colWidths[col] > 8
                            ? colWidths[col]
                            : Math.Max(30, (w - grid.Padding.Horizontal) / Math.Max(1, grid.ColumnCount));
                        int childW = Math.Max(20, colW - child.Margin.Horizontal);
                        req = Math.Max(req, RequiredDialogRowHeight(child, childW) + child.Margin.Vertical);
                    }
                    RowStyle style = row < grid.RowStyles.Count ? grid.RowStyles[row] : null;
                    if (style != null && style.SizeType == SizeType.Absolute)
                        total += Math.Max((int)Math.Ceiling(style.Height), req);
                    else if (style != null && style.SizeType == SizeType.Percent)
                    {
                        // 多行按百分比等分的网格：不按行累加最小高度（否则卡片网格会被放大），只要求能容纳最高一行
                        percentRows++;
                        percentMax = Math.Max(percentMax, Math.Min(req, 240));
                    }
                    else
                        total += Math.Min(req, 240);
                }
                if (percentRows > 0) total += percentMax;
                return Math.Max(total + grid.Margin.Vertical, minH);
            }
            if (c is RoundedFrame || c is Panel)
            {
                int childMax = 0;
                int innerW = Math.Max(20, w - c.Padding.Horizontal);
                foreach (Control child in c.Controls)
                {
                    if (!child.Visible) continue;
                    int childW = Math.Max(20, innerW - child.Margin.Horizontal);
                    childMax = Math.Max(childMax, RequiredDialogRowHeight(child, childW) + child.Margin.Vertical);
                }
                return Math.Max(c.Padding.Vertical + childMax, minH);
            }
            if (c is DialogHeroView) return Math.Max(24, minH);
            if (c is OptionView) return Math.Max(54, minH);
            if (c is NativeVisual) return Math.Max(24, minH);
            return Math.Max(Math.Max(24, c.Height), minH);
        }

        // v3.0.58：弹窗布局自适应——修正过小的固定行高，并在固定行合计（含可拉伸行最小需求）超出客户区时自动增高窗口；
        // 无拉伸行的弹窗若高度明显大于内容所需则自动收紧，统一消除底部大片空白。
        internal static bool AutoFitDialog(Form dialog)
        {
            if (dialog == null || dialog.IsDisposed) return false;
            TableLayoutPanel root = null;
            foreach (Control c in dialog.Controls)
            {
                root = c as TableLayoutPanel;
                if (root != null) break;
            }
            if (root == null || root.RowCount <= 0) return false;
            int contentW = Math.Max(120, dialog.ClientSize.Width - dialog.Padding.Horizontal);
            int fixedNeed = dialog.Padding.Vertical;
            int percentNeed = 0;
            int percentCount = 0;
            bool changedRow = false;
            for (int row = 0; row < root.RowCount; row++)
            {
                RowStyle style = row < root.RowStyles.Count ? root.RowStyles[row] : null;
                int req = 0;
                for (int col = 0; col < root.ColumnCount; col++)
                {
                    Control child = root.GetControlFromPosition(col, row);
                    if (child == null || !child.Visible) continue;
                    int colW = root.ColumnCount <= 1 ? contentW : Math.Max(40, contentW / root.ColumnCount);
                    req = Math.Max(req, RequiredDialogRowHeight(child, Math.Max(20, colW - child.Margin.Horizontal)) + child.Margin.Vertical);
                }
                if (style == null)
                {
                    fixedNeed += req;
                    continue;
                }
                if (style.SizeType == SizeType.Absolute)
                {
                    int cur = (int)Math.Ceiling(style.Height);
                    if (req > cur && req - cur <= 240)
                    {
                        style.Height = req;
                        cur = req;
                        changedRow = true;
                    }
                    fixedNeed += cur;
                }
                else if (style.SizeType == SizeType.Percent)
                {
                    percentCount++;
                    percentNeed += Math.Min(req, 240);
                }
                else
                {
                    fixedNeed += Math.Max(req, (int)Math.Ceiling(style.Height));
                }
            }
            int need = fixedNeed + percentNeed;
            int current = dialog.ClientSize.Height;
            Rectangle area = Screen.FromControl(dialog).WorkingArea;
            int chrome = Math.Max(0, dialog.Height - dialog.ClientSize.Height);
            int maxClient = Math.Max(180, area.Height - 40 - chrome);
            int target = current;
            if (need > current)
            {
                target = Math.Min(Math.Max(need + 2, current), maxClient);
            }
            else if (percentCount == 0 && need < current - 6)
            {
                target = Math.Max(Math.Max(need + 2, 120), Math.Min(current, maxClient));
            }
            bool changed = changedRow || target != current;
            if (target != current)
            {
                dialog.ClientSize = new Size(dialog.ClientSize.Width, target);
            }
            if (changed)
            {
                if (dialog.ClientSize.Height > current && dialog.Top + dialog.Height > area.Bottom)
                    dialog.Top = Math.Max(area.Top, area.Bottom - dialog.Height);
                dialog.PerformLayout();
            }
            return changed;
        }

        // Every secondary window uses the same palette, rounded cards, typography and buttons as the main window.
        private Form SurfaceDialog(string title, int width, int height, int minHeight = 180, bool resizable = false)
        {
            var area = Screen.FromControl(this).WorkingArea;
            Rectangle bounds = FitDialogBounds(area, width, height, minHeight);
            int w = bounds.Width;
            int h = bounds.Height;
            var dialog = new DialogForm
            {
                Text = title, StartPosition = FormStartPosition.Manual, Font = Theme.Normal,
                ForeColor = Theme.Ink, BackColor = Theme.Background, FormBorderStyle = resizable ? FormBorderStyle.Sizable : FormBorderStyle.FixedDialog,
                MinimizeBox = false, MaximizeBox = resizable, ShowInTaskbar = false, ShowIcon = true,
                Padding = new Padding(20, 14, 20, 16), Icon = SharedDialogIcon(),
                AutoScaleDimensions = new SizeF(96, 96), AutoScaleMode = AutoScaleMode.Dpi,
                ClientSize = new Size(w, h)
            };
            if (resizable) dialog.MinimumSize = new Size(Math.Min(900, w) + 16, Math.Min(600, h) + 39);
            // 多显示器场景：按所属主窗口所在显示器工作区居中，且整个窗口（含标题栏 / 边框）不超出工作区
            int sx = bounds.X + (bounds.Width - dialog.Width) / 2;
            int sy = bounds.Y + (bounds.Height - dialog.Height) / 2;
            sx = Math.Max(area.Left, Math.Min(sx, Math.Max(area.Left, area.Right - dialog.Width)));
            sy = Math.Max(area.Top, Math.Min(sy, Math.Max(area.Top, area.Bottom - dialog.Height)));
            dialog.Location = new Point(sx, sy);
            dialog.HandleCreated += delegate { Theme.ApplyTitleBar(dialog, Theme.Current == "night"); };
            dialog.Load += delegate { AutoFitDialog(dialog); };
            dialog.Shown += delegate { Motion.FadeIn(dialog); };
            return dialog;
        }

        private static Label DialogText(string text, bool bold = false)
        {
            return new Label
            {
                Text = text, Dock = DockStyle.Fill, Font = bold ? Theme.Bold : Theme.Normal,
                ForeColor = bold ? Theme.Ink : Theme.Muted, TextAlign = ContentAlignment.MiddleLeft,
                AutoEllipsis = true, UseMnemonic = false
            };
        }

        private static Label DialogCaption(string text)
        {
            return new Label
            {
                Text = text, Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted,
                TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false,
                BackColor = Theme.White
            };
        }

        private static Label CardTitle(string text)
        {
            return new Label
            {
                Text = text, Dock = DockStyle.Fill, Font = Theme.Bold, ForeColor = Theme.Ink,
                TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false,
                BackColor = Theme.White
            };
        }

        private static DialogHeroView DialogHero(string glyph, string title, string detail)
        {
            return new DialogHeroView(glyph, title, detail) { Dock = DockStyle.Fill, Margin = new Padding(0) };
        }

        private static RoundedFrame DialogCard(Control content, int padding = 16)
        {
            var panel = new RoundedFrame
            {
                Dock = DockStyle.Fill, Padding = new Padding(padding, Math.Max(10, padding - 2), padding, Math.Max(10, padding - 2)),
                BackColor = Theme.Background, FillColor = Theme.White, BorderColor = Theme.Border, Radius = 14f
            };
            content.Dock = DockStyle.Fill;
            content.BackColor = Theme.White;
            panel.Controls.Add(content);
            return panel;
        }

        private static FlowLayoutPanel DialogActionGroup(bool rightAligned, params Button[] buttons)
        {
            var bar = new FlowLayoutPanel
            {
                Dock = DockStyle.Fill, FlowDirection = rightAligned ? FlowDirection.RightToLeft : FlowDirection.LeftToRight,
                WrapContents = false, BackColor = Theme.Background, Padding = new Padding(0, 4, 0, 0),
                Margin = new Padding(0)
            };
            // 按钮统一高度 36、最小宽 96；右对齐组按视觉从左到右顺序传入、内部倒序加入。
            if (rightAligned)
            {
                for (int i = buttons.Length - 1; i >= 0; i--)
                {
                    var button = buttons[i];
                    button.Width = Math.Max(96, button.Width + 14);
                    button.Height = 36;
                    button.Margin = new Padding(8, 0, 0, 0);
                    bar.Controls.Add(button);
                }
            }
            else
            {
                for (int i = 0; i < buttons.Length; i++)
                {
                    var button = buttons[i];
                    button.Width = Math.Max(96, button.Width + 14);
                    button.Height = 36;
                    button.Margin = new Padding(0, 0, 8, 0);
                    bar.Controls.Add(button);
                }
            }
            return bar;
        }

        private static FlowLayoutPanel DialogActions(params Button[] buttons)
        {
            return DialogActionGroup(true, buttons);
        }

        // 等宽按钮行：用于同一类别的批量操作（例如数据维护弹窗的 5 个分类清理按钮），
        // 每个按钮平分整行宽度并保持一致间距，视觉上整齐对齐。
        private static Panel DialogActionBar(params Button[] buttons)
        {
            var bar = new Panel
            {
                Dock = DockStyle.Fill, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0)
            };
            for (int i = 0; i < buttons.Length; i++)
            {
                buttons[i].Height = 40;
                buttons[i].Margin = new Padding(0);
                bar.Controls.Add(buttons[i]);
            }
            // 手动均分：每个按钮宽度完全一致，余数像素摊到间距里，整行两端与内容边缘对齐
            Action arrange = delegate
            {
                int count = buttons.Length;
                if (count <= 0 || bar.ClientSize.Width <= 0) return;
                const int minGap = 8;
                int width = bar.ClientSize.Width;
                int baseW = count == 1 ? width : Math.Max(1, (width - minGap * (count - 1)) / count);
                int extra = count == 1 ? 0 : Math.Max(0, width - baseW * count - minGap * (count - 1));
                int x = 0;
                for (int i = 0; i < count; i++)
                {
                    int gap = i < extra ? minGap + 1 : minGap;
                    buttons[i].SetBounds(x, 0, baseW, bar.ClientSize.Height);
                    x += baseW + gap;
                }
            };
            bar.Resize += delegate { arrange(); };
            bar.Layout += delegate { arrange(); };
            return bar;
        }

        // 底部左右分组栏：左侧放辅助入口（打开数据目录 / 远程审计…），右侧放保存与关闭等主操作。
        private static TableLayoutPanel DialogFooter(Button[] leftButtons, Button[] rightButtons)
        {
            var grid = new TableLayoutPanel
            {
                Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.Background,
                Margin = new Padding(0), Padding = new Padding(0)
            };
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
            grid.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            grid.Controls.Add(DialogActionGroup(false, leftButtons), 0, 0);
            grid.Controls.Add(DialogActionGroup(true, rightButtons), 1, 0);
            return grid;
        }

        private static Button DialogResultButton(string title, DialogResult result, bool primary = false, bool danger = false)
        {
            var button = (RoundedButton)Btn(title, null, primary);
            button.DialogResult = result;
            if (danger) { button.Danger = true; button.ForeColor = Theme.Red; }
            return button;
        }

        // Wraps a native input in a rounded, focus-highlighted shell so all dialogs share one form language.
        private RoundedFrame InputShell(Control control, int height = 38)
        {
            var frame = new RoundedFrame
            {
                BackColor = Theme.White, FillColor = Theme.White, BorderColor = Theme.Border, Radius = 10f,
                Padding = new Padding(11, 0, 9, 0), Dock = DockStyle.Fill, MinimumSize = new Size(40, height), Height = height,
                Margin = new Padding(0)
            };
            if (control is TextBoxBase)
            {
                var box = (TextBoxBase)control;
                box.BorderStyle = BorderStyle.None; box.BackColor = Theme.White; box.ForeColor = Theme.Ink; box.Font = Theme.Normal;
            }
            else if (control is ComboBox)
            {
                var combo = (ComboBox)control;
                combo.FlatStyle = FlatStyle.Flat; combo.BackColor = Theme.White; combo.ForeColor = Theme.Ink; combo.Font = Theme.Normal;
                combo.DrawMode = DrawMode.OwnerDrawFixed; combo.ItemHeight = 21;
                combo.DrawItem += delegate(object s, DrawItemEventArgs args)
                {
                    if (args.Index < 0) return;
                    bool hover = (args.State & DrawItemState.Selected) != 0 && (args.State & DrawItemState.ComboBoxEdit) == 0;
                    using (var brush = new SolidBrush(hover ? Theme.Selected : Theme.White)) args.Graphics.FillRectangle(brush, args.Bounds);
                    string text = Convert.ToString(combo.Items[args.Index]);
                    TextRenderer.DrawText(args.Graphics, text, Theme.Normal,
                        new Rectangle(args.Bounds.X + 2, args.Bounds.Y, args.Bounds.Width - 4, args.Bounds.Height), Theme.Ink,
                        TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPadding | TextFormatFlags.EndEllipsis);
                };
            }
            else if (control is NumericUpDown)
            {
                var number = (NumericUpDown)control;
                number.BorderStyle = BorderStyle.None; number.BackColor = Theme.White; number.ForeColor = Theme.Ink; number.Font = Theme.Normal;
            }
            // 统一取消内部控件的 Dock：否则 Dock=Fill 的单行 TextBox 会被拉伸到整壳高度，导致占位文字顶到边框
            control.Dock = DockStyle.None;
            frame.Controls.Add(control);
            Action layout = delegate
            {
                int innerWidth = Math.Max(10, frame.ClientSize.Width - frame.Padding.Horizontal);
                control.Width = innerWidth;
                control.Left = frame.Padding.Left;
                int top = Math.Max(0, (frame.ClientSize.Height - control.Height) / 2);
                if (control is TextBoxBase && !((TextBoxBase)control).Multiline) top = Math.Max(0, top + 1);
                control.Top = top;
            };
            frame.Resize += delegate { layout(); };
            frame.Layout += delegate { layout(); };
            frame.HandleCreated += delegate { layout(); };
            control.Enter += delegate { frame.BorderColor = FieldAccent; frame.Invalidate(); };
            control.Leave += delegate { frame.BorderColor = Theme.Border; frame.Invalidate(); };
            layout();
            return frame;
        }

        private static Control FieldBlock(string label, Control input, string hint = null)
        {
            int rows = hint == null ? 2 : 3;
            var block = new TableLayoutPanel
            {
                Dock = DockStyle.Fill, ColumnCount = 1, RowCount = rows, Margin = new Padding(0, 0, 0, 4),
                Padding = new Padding(0), BackColor = Theme.White
            };
            block.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            block.RowStyles.Add(new RowStyle(SizeType.Absolute, 20));
            block.RowStyles.Add(new RowStyle(SizeType.Absolute, 40));
            if (hint != null) block.RowStyles.Add(new RowStyle(SizeType.Absolute, 18));
            block.Controls.Add(DialogCaption(label), 0, 0);
            input.Dock = DockStyle.Fill;
            input.Margin = new Padding(0, 0, 0, 0);
            block.Controls.Add(input, 0, 1);
            if (hint != null)
            {
                var line = DialogCaption(hint);
                line.AutoEllipsis = true;
                block.Controls.Add(line, 0, 2);
            }
            return block;
        }

        // Large option row: icon tile + heading/detail on the left, action button on the right.
        private RoundedFrame OptionCard(string glyph, string title, string detail, Button action)
        {
            var card = new RoundedFrame
            {
                Dock = DockStyle.Fill, BackColor = Theme.Background, FillColor = Theme.White, BorderColor = Theme.Border,
                Radius = 14f, Padding = new Padding(14, 10, 14, 10), Margin = new Padding(0)
            };
            var grid = new TableLayoutPanel
            {
                Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0)
            };
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 152));
            grid.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            var view = new OptionView(glyph, title, detail) { Dock = DockStyle.Fill, Margin = new Padding(0) };
            action.Dock = DockStyle.Fill;
            action.Height = 36;
            action.Margin = new Padding(12, 18, 0, 18);
            grid.Controls.Add(view, 0, 0);
            grid.Controls.Add(action, 1, 0);
            card.Controls.Add(grid);
            return card;
        }

        private DialogResult ShowNotice(IWin32Window owner, string title, string message, string action = "确定", bool confirm = false, bool danger = false)
        {
            bool ignored = false;
            return ShowNotice(owner, title, message, action, confirm, danger, null, out ignored);
        }

        // 可选底部复选框（例如「本次连接不再提示」）；checkboxChecked 返回用户是否勾选。
        private DialogResult ShowNotice(IWin32Window owner, string title, string message, string action, bool confirm, bool danger, string checkboxText, out bool checkboxChecked)
        {
            checkboxChecked = false;
            string normalized = (message ?? "").Replace("\r\n", "\n").Replace('\r', '\n').Trim();
            int split = normalized.IndexOf('\n');
            string primary = split >= 0 ? normalized.Substring(0, split).Trim() : normalized;
            string detail = split >= 0 ? normalized.Substring(split + 1).Trim() : "";
            if (primary.Length == 0) { primary = detail; detail = ""; }
            primary = primary.Replace("\n", "\r\n");
            detail = detail.Replace("\n", "\r\n");
            int textWidth = 500 - 40 - 26; // 对话框左右内边距 + 卡片内边距（13px）
            Size primarySize = TextRenderer.MeasureText(primary.Length == 0 ? " " : primary, Theme.Normal,
                new Size(Math.Max(120, textWidth - 2), Int32.MaxValue), TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix);
            Size detailSize = detail.Length == 0 ? Size.Empty : TextRenderer.MeasureText(detail, Theme.Small,
                new Size(Math.Max(120, textWidth - 2), Int32.MaxValue), TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix);
            int primaryHeight = Math.Max(20, primarySize.Height + 2);
            int detailHeight = detail.Length == 0 ? 0 : Math.Max(18, detailSize.Height + 2);
            int contentHeight = primaryHeight + (detail.Length == 0 ? 0 : 5 + detailHeight);
            bool longMessage = contentHeight > 180 || normalized.Length > 320;
            int cardRow = longMessage ? 196 : contentHeight + 24; // 卡片上下内边距 11 + 11 + 留白
            const int topPad = 14, bottomPad = 8, actionGap = 8, actionRow = 36;
            bool hasCheck = !String.IsNullOrEmpty(checkboxText);
            int checkGap = hasCheck ? 6 : 0, checkRow = hasCheck ? 32 : 0;
            int dialogHeight = topPad + cardRow + checkGap + checkRow + actionGap + actionRow + bottomPad;
            using (var dialog = SurfaceDialog(title, 500, dialogHeight, 110))
            {
                // 底部按钮下只保留紧凑留白，避免窗口底部出现大片空白。
                dialog.Padding = new Padding(20, topPad, 20, bottomPad);
                var layout = Stack(cardRow, checkGap, checkRow, actionGap, actionRow);
                Control content;
                TextBox longBox = null;
                if (longMessage)
                {
                    longBox = new TextBox
                    {
                        Text = normalized.Replace("\n", "\r\n"), Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical,
                        BorderStyle = BorderStyle.None, Font = Theme.Normal, ForeColor = Theme.Ink, BackColor = Theme.White,
                        AccessibleName = title, TabStop = false, HideSelection = true
                    };
                    content = longBox;
                }
                else
                {
                    var view = new TableLayoutPanel
                    {
                        Dock = DockStyle.Fill, ColumnCount = 1, RowCount = detail.Length > 0 ? 3 : 1,
                        BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0)
                    };
                    view.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                    view.RowStyles.Add(new RowStyle(SizeType.Absolute, primaryHeight));
                    if (detail.Length > 0)
                    {
                        view.RowStyles.Add(new RowStyle(SizeType.Absolute, 5));
                        view.RowStyles.Add(new RowStyle(SizeType.Absolute, detailHeight));
                    }
                    var primaryLabel = new Label
                    {
                        Text = primary, Dock = DockStyle.Fill, Font = Theme.Normal, ForeColor = Theme.Ink,
                        TextAlign = ContentAlignment.TopLeft, AutoEllipsis = false, UseMnemonic = false, BackColor = Theme.White
                    };
                    view.Controls.Add(primaryLabel, 0, 0);
                    if (detail.Length > 0)
                    {
                        view.Controls.Add(new Panel { Dock = DockStyle.Fill, BackColor = Theme.White, Margin = new Padding(0) }, 0, 1);
                        var detailLabel = new Label
                        {
                            Text = detail, Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted,
                            TextAlign = ContentAlignment.TopLeft, AutoEllipsis = false, UseMnemonic = false, BackColor = Theme.White
                        };
                        view.Controls.Add(detailLabel, 0, 2);
                    }
                    content = view;
                }
                var card = DialogCard(content, longMessage ? 16 : 13);
                card.Margin = new Padding(0);
                Place(layout, 0, card);
                ToggleCheckBox option = null;
                if (hasCheck)
                {
                    option = new ToggleCheckBox { Text = checkboxText, Checked = false, AccessibleName = checkboxText, Dock = DockStyle.Fill, Margin = new Padding(0), BackColor = Theme.Background, ForeColor = Theme.Ink, Font = Theme.Normal };
                    Place(layout, 2, option);
                }
                var ok = DialogResultButton(action, confirm ? DialogResult.Yes : DialogResult.OK, true, danger);
                var cancel = DialogResultButton("取消", DialogResult.Cancel);
                var actions = confirm ? DialogActions(cancel, ok) : DialogActions(ok);
                actions.Padding = new Padding(0);
                Place(layout, 4, actions);
                dialog.AcceptButton = confirm ? cancel : ok;
                dialog.CancelButton = confirm ? cancel : ok;
                dialog.Controls.Add(layout);
                if (longBox != null)
                {
                    var focusTarget = confirm ? cancel : ok;
                    dialog.Shown += delegate { longBox.Select(0, 0); focusTarget.Focus(); };
                }
                DialogResult result = dialog.ShowDialog(owner);
                if (option != null) checkboxChecked = option.Checked;
                return result;
            }
        }

        private void ShowTrayMenu()
        {
            string action = NativeTrayMenu.Show(Handle, Cursor.Position);
            if (action == "open") RestoreWindow();
            else if (action == "help") ShowHelp();
            else if (action == "about") ShowAbout();
            else if (action == "exit") RequestExit();
        }

        private void OpenTrayDialog()
        {
            RestoreWindow();
            PresentRestoredFrame();
        }

        private static void PlaceHelpSection(TableLayoutPanel layout, int row, string title, string detail, int bodyHeight)
        {
            var section = new TableLayoutPanel
            {
                Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0)
            };
            section.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            section.RowStyles.Add(new RowStyle(SizeType.Absolute, 22));
            section.RowStyles.Add(new RowStyle(SizeType.Absolute, bodyHeight));
            section.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            var label = DialogText(title, true);
            label.ForeColor = Theme.Green;
            label.BackColor = Theme.White;
            section.Controls.Add(label, 0, 0);
            var body = DialogText(detail);
            body.BackColor = Theme.White;
            body.AutoEllipsis = false;
            body.TextAlign = ContentAlignment.TopLeft;
            section.Controls.Add(body, 0, 1);
            Place(layout, row, section);
        }

        private void ShowHelp()
        {
            if (!ready || closing) return;
            OpenTrayDialog();
            int width = 620, textWidth = width - 40 - 32;
            string[][] items = new string[][]
            {
                new[] { "选择排查设备", "在左侧选择本机或「连接其他电脑」。一键体检的 10 项只读检查位于左栏，点击即可运行。" },
                new[] { "对话与附件", "在底部输入框描述问题，Enter 发送、Shift+Enter 换行；可添加或 Ctrl+V 粘贴图片和文档，支持 PDF（扫描版自动 OCR）、Office 现代格式、RTF 及文本/代码/配置文件。" },
                new[] { "确认修改方案", "AI 需要改动系统时会生成待确认方案，请在右栏核对后点击「批准并执行」或「跳过」；批准前会保存执行前快照（方案、机器信息与设备状态清单，不含注册表/文件本体），可按方案一键还原。操作记录自动保留最近 200 条且不超过 90 天，也可在「操作记录」中点击「清空记录」手动清理（待确认方案与执行前快照保留）。" },
                new[] { "托盘与退出", "关闭主窗口后继续在托盘运行。点击托盘图标恢复，右键菜单可打开帮助、关于或退出。" }
            };
            int[] bodyHeights = new int[items.Length];
            int contentHeight = 0;
            for (int i = 0; i < items.Length; i++)
            {
                Size measured = TextRenderer.MeasureText(items[i][1], Theme.Normal, new Size(textWidth, Int32.MaxValue),
                    TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix);
                bodyHeights[i] = Math.Max(18, measured.Height + 2);
                contentHeight += 22 + bodyHeights[i] + 6;
            }
            int cardHeight = contentHeight + 28;
            int dialogHeight = 24 + cardHeight + 44 + 30;
            using (var dialog = SurfaceDialog("使用帮助", width, dialogHeight))
            {
                var layout = Stack(24, cardHeight, 44);
                var hero = DialogHero("帮", "使用帮助", "了解常用操作、远程协助与安全退出方式");
                Place(layout, 0, hero);
                var sections = new TableLayoutPanel
                {
                    Dock = DockStyle.Fill, ColumnCount = 1, RowCount = items.Length, BackColor = Theme.White,
                    Margin = new Padding(0), Padding = new Padding(0)
                };
                sections.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                for (int i = 0; i < items.Length; i++)
                {
                    sections.RowStyles.Add(new RowStyle(SizeType.Absolute, 22 + bodyHeights[i] + 6));
                    PlaceHelpSection(sections, i, items[i][0], items[i][1], bodyHeights[i]);
                }
                var card = DialogCard(sections);
                Place(layout, 1, card);
                var close = DialogResultButton("我知道了", DialogResult.OK, true);
                Place(layout, 2, DialogActions(close));
                dialog.AcceptButton = dialog.CancelButton = close;
                dialog.Controls.Add(layout);
                dialog.ShowDialog(this);
            }
        }

        private void ShowAbout()
        {
            if (!ready || closing) return;
            using (var dialog = SurfaceDialog("关于 Windows AI助手-管理端", 500, 274))
            {
                var layout = Stack(22, 178, 44);
                var hero = DialogHero("AI", "Windows AI助手", "原生 WinForms · Direct2D / DirectWrite · Python 后端");
                Place(layout, 0, hero);
                var info = new TableLayoutPanel
                {
                    Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 4, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0)
                };
                info.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 96));
                info.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                for (int i = 0; i < 4; i++) info.RowStyles.Add(new RowStyle(SizeType.Absolute, 26));
                string[,] rows = new string[,]
                {
                    { "版本信息", "v" + Program.Version },
                    { "运行模式", "纯原生桌面 · 本地只读探测" },
                    { "开发者", "一颗种子" },
                    { "联系方式", "fudanwuxi@126.com" }
                };
                for (int i = 0; i < 4; i++)
                {
                    var key = DialogCaption(rows[i, 0]);
                    var value = DialogText(rows[i, 1], i == 0);
                    value.BackColor = Theme.White;
                    if (i == 3) value.ForeColor = Theme.Green;
                    info.Controls.Add(key, 0, i);
                    info.Controls.Add(value, 1, i);
                }
                var wrap = Stack(104, 6, 40);
                Place(wrap, 0, info);
                var note = DialogText("数据保存在 data 目录；关闭窗口后继续在托盘运行，可在托盘菜单退出。");
                note.BackColor = Theme.White;
                note.AutoEllipsis = false;
                note.TextAlign = ContentAlignment.TopLeft;
                Place(wrap, 2, note);
                var card = DialogCard(wrap);
                Place(layout, 1, card);
                var close = DialogResultButton("关闭", DialogResult.OK, true);
                Place(layout, 2, DialogActions(close));
                dialog.AcceptButton = dialog.CancelButton = close;
                dialog.Controls.Add(layout);
                dialog.ShowDialog(this);
            }
        }

        private void RequestExit()
        {
            if (!ready || closing) return;
            OpenTrayDialog();
            string detail = chatBusy || activeWork > 0 ? "当前正在执行任务，退出可能中断任务。确定退出管理端吗？" : "确定退出管理端吗？";
            if (ShowNotice(this, "退出程序", detail, "确定退出", true, true) == DialogResult.Yes) ExitWindow();
        }
    }
}
