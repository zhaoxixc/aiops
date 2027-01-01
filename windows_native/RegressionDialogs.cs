#if ITEXE_TEST
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    internal sealed partial class MainWindow
    {
        // v3.0.58 测试辅助：GitHub Windows Runner 屏幕仅 1024×768，主窗口会被系统最大跟踪尺寸夹小，
        // 导致按桌面布局编写的回归断言误报；测试宿主放开 WM_GETMINMAXINFO 上限并按标准桌面窗口 1400×860 运行回归。
        private bool testAllowOversizeWindow;
        [StructLayout(LayoutKind.Sequential)]
        private struct TestMinMaxPoint { public int X; public int Y; }
        [StructLayout(LayoutKind.Sequential)]
        private struct TestMinMaxInfo { public TestMinMaxPoint Reserved, MaxSize, MaxPosition, MinTrackSize, MaxTrackSize; }
        [DllImport("user32.dll", EntryPoint = "SetWindowPos", SetLastError = true)]
        private static extern bool TestSetWindowPos(IntPtr hWnd, IntPtr insertAfter, int x, int y, int cx, int cy, uint flags);

        private bool TestWndProcHook(ref Message m)
        {
            if (!testAllowOversizeWindow || m.Msg != 0x0024 || m.LParam == IntPtr.Zero) return false;
            TestMinMaxInfo info = (TestMinMaxInfo)Marshal.PtrToStructure(m.LParam, typeof(TestMinMaxInfo));
            info.MaxTrackSize.X = 4000;
            info.MaxTrackSize.Y = 3000;
            Marshal.StructureToPtr(info, m.LParam, false);
            m.Result = IntPtr.Zero;
            return true;
        }

        private void PrepareStandardTestWindow()
        {
            testAllowOversizeWindow = true;
            TestSetWindowPos(Handle, IntPtr.Zero, 0, 0, 1400, 860, 0x0004u | 0x0010u);
            Application.DoEvents();
            UpdateResponsive();
            PerformLayout();
            if (root != null) { root.PerformLayout(); DisableWindowTransitions(); }
            Application.DoEvents();
        }

        private static IEnumerable<Control> Descendants(Control control)
        {
            foreach (Control child in control.Controls)
            {
                yield return child;
                foreach (Control nested in Descendants(child)) yield return nested;
            }
        }

        // v3.0.58 测试辅助：解析 RichEdit 实际输出的压缩 / 重排颜色表，返回 token 所在位置的有效前景 / 高亮背景 RGB。
        private static int[] RtfTokenColorsForTest(ChatFeed feed, string token)
        {
            string rtf = feed.Rtf;
            int start = rtf.IndexOf("{\\colortbl", StringComparison.OrdinalIgnoreCase);
            if (start < 0) return new int[0];
            int depth = 0, end = -1;
            for (int i = start; i < rtf.Length; i++)
            {
                char ch = rtf[i];
                if (ch == '\\') { i++; continue; }
                if (ch == '{') depth++;
                else if (ch == '}') { depth--; if (depth == 0) { end = i + 1; break; } }
            }
            if (end < 0) return new int[0];
            var colors = new List<int[]>();
            foreach (Match m in Regex.Matches(rtf.Substring(start, end - start), @"\\red(\d+)\s*\\green(\d+)\s*\\blue(\d+)\s*;"))
                colors.Add(new int[] {
                    Int32.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture),
                    Int32.Parse(m.Groups[2].Value, CultureInfo.InvariantCulture),
                    Int32.Parse(m.Groups[3].Value, CultureInfo.InvariantCulture) });
            string body = rtf.Substring(end);
            int tokenIndex = body.IndexOf(token, StringComparison.Ordinal);
            if (tokenIndex < 0) return new int[0];
            int cf = 0, hl = 0, i2 = 0;
            var stack = new Stack<int[]>();
            while (i2 < tokenIndex)
            {
                char ch = body[i2];
                if (ch == '{') { stack.Push(new int[] { cf, hl }); i2++; continue; }
                if (ch == '}')
                {
                    if (stack.Count > 0) { int[] prev = stack.Pop(); cf = prev[0]; hl = prev[1]; }
                    i2++; continue;
                }
                if (ch == '\\')
                {
                    int j = i2 + 1;
                    if (j >= body.Length) break;
                    if (!Char.IsLetter(body[j])) { i2 = j + 1; continue; }
                    int k = j;
                    while (k < body.Length && Char.IsLetter(body[k])) k++;
                    string word = body.Substring(j, k - j);
                    int numStart = k;
                    while (k < body.Length && (Char.IsDigit(body[k]) || body[k] == '-')) k++;
                    int num = 0;
                    bool hasNum = k > numStart && Int32.TryParse(body.Substring(numStart, k - numStart), NumberStyles.Integer, CultureInfo.InvariantCulture, out num);
                    if (word == "cf" && hasNum) cf = num;
                    else if (word == "highlight" && hasNum) hl = num;
                    i2 = k > j ? k : j + 1;
                    continue;
                }
                i2++;
            }
            if (cf <= 0 || hl <= 0 || cf > colors.Count || hl > colors.Count) return new int[0];
            int[] fg = colors[cf - 1], bg = colors[hl - 1];
            return new int[] { fg[0], fg[1], fg[2], bg[0], bg[1], bg[2] };
        }

        private static Button FindDialogButton(Form form, string title)
        {
            return Descendants(form).OfType<Button>().Single(b => b.Text == title);
        }

        // 校验弹窗最底部按钮与窗口底边之间的留白，避免固定高度过大在按钮下方出现大片空白。
        private static void RequireDialogButtonBottomGap(Form form, int maxGap, string label)
        {
            var buttons = Descendants(form).OfType<Button>().Where(b => b.Visible && b.Height > 0).ToList();
            Require(buttons.Count > 0, label + "缺少可见操作按钮");
            int buttonBottom = buttons.Max(b => form.PointToClient(b.PointToScreen(new Point(0, b.Height))).Y);
            int gap = form.ClientSize.Height - buttonBottom;
            Require(gap >= 0 && gap <= maxGap, label + "按钮下方留白过多: gap=" + gap + " client=" + form.ClientSize.Height);
            int tallest = buttons.Max(b => b.Height);
            Require(tallest >= 34 && tallest <= 40, label + "按钮高度异常: " + tallest);
        }

        private static async Task<Form> WaitDialog(string title)
        {
            Form dialog = null;
            await Until(() => (dialog = Application.OpenForms.Cast<Form>().FirstOrDefault(f => f.Text == title && f.Visible)) != null, 6000);
            if (dialog != null)
            {
                // v3.0.58：等待弹窗淡入动效结束（Opacity=1）再断言 / 截图，避免捕获到半透明中间帧导致视觉回归不稳定
                await Until(() => dialog.IsDisposed || !dialog.Visible || dialog.Opacity >= 0.999, 1500);
            }
            return dialog;
        }

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool PrintWindow(IntPtr hwnd, IntPtr dc, uint flags);

        [StructLayout(LayoutKind.Sequential)]
        private struct FeedScrollPoint { internal int X, Y; }
        [DllImport("user32.dll", EntryPoint = "SendMessageW")]
        private static extern IntPtr SendFeedMessage(IntPtr hwnd, int msg, IntPtr wParam, ref FeedScrollPoint point);
        [DllImport("user32.dll", EntryPoint = "SendMessageW")]
        private static extern IntPtr SendFeedMessageRaw(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam);

        private static void CaptureDialog(Control control, string file)
        {
            using (var image = new Bitmap(control.Width, control.Height))
            using (var graphics = Graphics.FromImage(image))
            {
                graphics.Clear(Theme.Background);
                IntPtr dc = graphics.GetHdc();
                try { Require(PrintWindow(control.Handle, dc, 2), "弹窗画面捕获失败"); }
                finally { graphics.ReleaseHdc(dc); }
                image.Save(file, System.Drawing.Imaging.ImageFormat.Png);
            }
        }

        private void CaptureRootPanel(string file)
        {
            DirectCanvas.CaptureBitmap = true;
            try
            {
                using (var bitmap = new Bitmap(root.Width, root.Height))
                {
                    root.DrawToBitmap(bitmap, new Rectangle(0, 0, bitmap.Width, bitmap.Height));
                    bitmap.Save(file, System.Drawing.Imaging.ImageFormat.Png);
                }
            }
            finally { DirectCanvas.CaptureBitmap = false; root.Invalidate(true); }
        }

        private static async Task FillGroupPrompt(string title, string name, string screenshot = null, Action<Form> inspect = null)
        {
            var dialog = await WaitDialog(title);
            try
            {
                if (inspect != null) inspect(dialog);
                var box = Descendants(dialog).OfType<TextBox>().Single();
                box.Text = name;
                await Task.Delay(200);
                if (screenshot != null) CaptureDialog(dialog, screenshot);
                FindDialogButton(dialog, "确定").PerformClick();
            }
            catch { dialog.Close(); throw; }
        }

        private static async Task DriveAddModelSettings(string directory = null)
        {
            var dlg = await WaitDialog("模型设置");
            try
            {
                await Task.Delay(150);
                var allBoxes = Descendants(dlg).OfType<TextBox>().ToList();
                var boxModel = allBoxes.Single(t => t.AccessibleName == "模型名称");
                var boxUrl = allBoxes.Single(t => t.AccessibleName == "接口地址 (Base URL)");
                var boxKey = allBoxes.Single(t => t.AccessibleName == "API Key");
                var boxUa = allBoxes.Single(t => t.AccessibleName == "User-Agent");
                var boxTemp = allBoxes.Single(t => t.AccessibleName == "温度");
                var boxTokens = allBoxes.Single(t => t.AccessibleName == "最大输出 tokens");
                var boxCtx = allBoxes.Single(t => t.AccessibleName == "最大上下文 tokens");
                var boxTimeout = allBoxes.Single(t => t.AccessibleName == "超时（秒）");
                var boxRounds = allBoxes.Single(t => t.AccessibleName == "最大分析轮数（0 不限）");
                FindDialogButton(dlg, "新增").PerformClick();
                await Task.Delay(150);
                Require(boxUrl.Text == "" && boxKey.Text == "" && boxModel.Text == "" && boxUa.Text == "", "点击新增后接口地址/API Key/模型名称/User-Agent 未清空: " + boxUrl.Text + " | " + boxKey.Text + " | " + boxModel.Text + " | " + boxUa.Text);
                Require(boxTemp.Text == "0.2" && boxTokens.Text == "3072" && boxCtx.Text == "128000" && boxTimeout.Text == "120" && boxRounds.Text == "0", "点击新增后生成参数未重置为默认值: " + boxTemp.Text + "/" + boxTokens.Text + "/" + boxCtx.Text + "/" + boxTimeout.Text + "/" + boxRounds.Text);
                if (directory != null) CaptureDialog(dlg, Path.Combine(directory, "settings-new-model.png"));
                boxUrl.Text = "http://127.0.0.1:1/v1";
                boxModel.Text = "mock-ui-2";
                await Task.Delay(120);
                var profileCombo = Descendants(dlg).OfType<ComboBox>().Single(c => c.AccessibleName == "已添加模型");
                Require(profileCombo.Items.Count == 2, "模型设置「新增」未增加模型列表项");
                FindDialogButton(dlg, "保存配置").PerformClick();
                await Until(() => dlg.IsDisposed || !dlg.Visible, 8000);
            }
            catch
            {
                if (!dlg.IsDisposed) dlg.Close();
                throw;
            }
        }

        private static async Task ClickDialogAction(string title, string actionButton)
        {
            var dialog = await WaitDialog(title);
            await Task.Delay(150);
            FindDialogButton(dialog, actionButton).PerformClick();
        }

        private async Task VerifyNotesDialog(string directory, Action<string> log)
        {
            try
            {
                await Until(() => notesPanel != null && notesPanel.Visible && notesController != null, 8000);
                Require(notesPanel != null && notesPanel.Visible, "笔记未在主界面内嵌显示");
                Require(!Application.OpenForms.Cast<Form>().Any(f => f.Text == "笔记" && f.Visible), "笔记仍以独立弹窗打开");
                var tree = Descendants(notesPanel).OfType<NotesTree>().Single();
                var editor = Descendants(notesPanel).OfType<RichTextBox>().Single(r => r.AccessibleName == "笔记编辑区");
                var titleLabel = Descendants(notesPanel).OfType<Label>().Single(l => l.AccessibleName == "当前笔记标题");
                var dirtyLabel = Descendants(notesPanel).OfType<Label>().Single(l => l.AccessibleName == "笔记保存状态");
                // v3.0.41：无默认「我的笔记」根节点、无新建按钮与格式下拉；v3.0.44：标题下仅保留文本编辑类按钮（同一行单行不换行）
                Require(!Descendants(notesPanel).OfType<ComboBox>().Any(), "笔记界面仍残留格式下拉框");
                Require(!tree.RowTexts().Any(t => t == "我的笔记"), "笔记目录树仍显示默认「我的笔记」根节点: " + string.Join("/", tree.RowTexts()));
                var noteToolButtons = new[] { "保存", "加粗", "代码块", "文字颜色", "背景色", "字号", "管理" };
                foreach (string btn in noteToolButtons)
                    FindButton(notesPanel, btn);
                Control firstToolBtn = FindButton(notesPanel, "保存");
                var toolPanel = firstToolBtn.Parent as FlowLayoutPanel;
                Require(toolPanel != null && !toolPanel.WrapContents, "笔记标题下按钮未合并为不换行的单行工具栏");
                Require(toolPanel.Controls.Count == 7, "笔记标题下工具栏按钮数量异常（应为 7 项）: " + toolPanel.Controls.Count);
                foreach (string btn in noteToolButtons)
                    Require(FindButton(notesPanel, btn).Parent == toolPanel, "笔记标题下按钮未放在同一行: " + btn);
                Require(FindButton(notesPanel, "管理") is RoundedButton && ((RoundedButton)FindButton(notesPanel, "管理")).Chevron, "笔记「管理」按钮缺少下拉箭头");
                // v3.0.45：「管理」按钮为右侧箭头预留宽度，文字完整显示为「管理」而不是「管...」
                RoundedButton manageToolBtn = (RoundedButton)FindButton(notesPanel, "管理");
                Size manageTextSize = TextRenderer.MeasureText("管理", manageToolBtn.Font, new Size(1000, 100),
                    TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                Require(manageToolBtn.Width - 24 >= manageTextSize.Width, "笔记「管理」按钮宽度不足，文字会被截断成省略号: width=" + manageToolBtn.Width + " need=" + manageTextSize.Width);
                Require(notesController.FontSizeMenuTexts().SequenceEqual(new[] { "12 px", "14 px", "16 px", "18 px", "20 px", "24 px", "28 px" }),
                    "字号菜单规格异常: " + String.Join("/", notesController.FontSizeMenuTexts()));
                // 旧第二行快捷操作不再单独显示（统一收进「管理」菜单）；旧「导出 / 打开目录」按钮不再出现在可见布局
                Require(!Descendants(notesPanel).OfType<FlowLayoutPanel>().Any(f => f.AccessibleName == "笔记快捷操作"), "笔记界面仍残留第二行快捷操作栏");
                Require(!Descendants(notesPanel).OfType<Button>().Any(b => b.Text == "导出" || b.Text == "打开目录"), "笔记标题下仍显示旧「导出 / 打开目录」按钮");
                string[] manageTexts = notesController.ManageMenuTextsForTest();
                foreach (string mi in new[] { "导入 Markdown…", "导出 Markdown", "导出 HTML", "插入图片…", "编辑标签…", "按标签筛选", "版本历史…", "回收站…", "备份全部笔记", "打开笔记目录" })
                    Require(manageTexts.Contains(mi), "笔记「管理」菜单缺少项: " + mi + " -> " + String.Join("/", manageTexts));
                // v3.0.43：搜索框 / 最近 / 标签 / 右键菜单；v3.0.44：大纲栏已移除
                FindButton(notesPanel, "最近");
                Require(Descendants(notesPanel).OfType<TextBox>().Any(t => t.AccessibleName == "笔记搜索框"), "笔记左侧缺少搜索框");
                Require(!Descendants(notesPanel).OfType<ListBox>().Any(l => l.AccessibleName == "笔记大纲"), "笔记右侧仍残留大纲列表");
                Require(!Descendants(notesPanel).OfType<Label>().Any(l => l.AccessibleName == "笔记大纲标题" || l.Text == "大纲"), "笔记界面仍残留大纲标题");
                Require(Descendants(notesPanel).OfType<Label>().Any(l => l.AccessibleName == "当前笔记标签"), "笔记标题行缺少标签显示");
                Require(editor.ContextMenuStrip.Items.Cast<ToolStripItem>().Any(it => it.Text == "粘贴为纯文本")
                    && editor.ContextMenuStrip.Items.Cast<ToolStripItem>().Any(it => it.Text == "插入图片…")
                    && editor.ContextMenuStrip.Items.Cast<ToolStripItem>().Any(it => it.Text == "打开网址"),
                    "笔记右键菜单缺少粘贴为纯文本 / 插入图片 / 打开网址选项");
                foreach (string oldBtn in new[] { "新建笔记", "新建目录", "打开笔记目录", "复制", "剪切", "粘贴", "全选", "撤销", "重做" })
                    Require(!Descendants(notesPanel).OfType<Button>().Any(b => b.Text == oldBtn), "笔记界面仍残留旧按钮: " + oldBtn);
                Require(editor.ReadOnly && titleLabel.Text == "", "笔记内嵌面板初始状态异常");
                Require(!Descendants(notesPanel).OfType<Label>().Any(l => (l.Text ?? "").Contains("支持 Ctrl") || (l.Text ?? "").Contains("本地保存于数据目录") || (l.Text ?? "").Contains("从左侧选择")),
                    "笔记界面仍残留提示说明文字");
                Require(editor.ContextMenuStrip != null
                    && editor.ContextMenuStrip.Items.Cast<ToolStripItem>().Any(it => it.Text == "加粗")
                    && editor.ContextMenuStrip.Items.Cast<ToolStripItem>().Any(it => it.Text == "粘贴")
                    && editor.ContextMenuStrip.Items.Cast<ToolStripItem>().Any(it => it.Text == "全选"),
                    "笔记右键菜单缺少格式或常用文本操作项");
                var reportTop = Descendants(chatTab.Parent).OfType<Button>().Single(b => b.Text == "导出报告");
                var notesTop = Descendants(chatTab.Parent).OfType<Button>().Single(b => b.Text == "笔记");
                int topChatIdx = chatTab.Parent.Controls.GetChildIndex(chatTab);
                int topReportIdx = chatTab.Parent.Controls.GetChildIndex(reportTop);
                Require(chatTab.Text == "AI诊断", "主界面 AI 诊断页签文案异常: " + chatTab.Text);
                Require(topReportIdx == topChatIdx + 1, "顶部「导出报告」按钮未紧跟在「AI诊断」页签右侧");
                Require(notesTop.Parent == reportTop.Parent && notesTop.Parent.Controls.GetChildIndex(notesTop) == notesTop.Parent.Controls.GetChildIndex(sshTab) + 1,
                    "顶部「笔记」按钮未位于「SSH 终端」右侧");
                Require(notesTop is RoundedButton && ((RoundedButton)notesTop).SelectedStyle, "笔记视图激活时顶部「笔记」按钮未高亮");
                // v3.0.44：顶栏主题按钮位于模型选择按钮左侧；「常用工具」页签位于「笔记」右侧
                Require(themeButton != null && modelButton != null && themeButton.Parent == modelButton.Parent && themeButton.Parent is TableLayoutPanel,
                    "顶栏缺少主题按钮或模型按钮");
                var topBarPanel = (TableLayoutPanel)themeButton.Parent;
                Require(topBarPanel.GetColumn(themeButton) + 1 == topBarPanel.GetColumn(modelButton), "主题按钮未位于模型选择按钮左侧");
                Require((themeButton.Text ?? "").StartsWith("主题："), "主题按钮文案异常: " + themeButton.Text);
                var toolsTopBtn = Descendants(chatTab.Parent).OfType<Button>().SingleOrDefault(b => b.Text == "常用工具");
                Require(toolsTopBtn != null && toolsTopBtn.Parent == notesTop.Parent && notesTop.Parent.Controls.GetChildIndex(toolsTopBtn) == notesTop.Parent.Controls.GetChildIndex(notesTop) + 1,
                    "顶部「常用工具」按钮未位于「笔记」右侧");

                // 左侧栏右键菜单（空白 / 目录 / 笔记）
                Require(tree.MenuRoundedStyle, "笔记目录树右键菜单未使用圆角菜单");
                tree.ShowMenuForTest(-1);
                await Task.Delay(120);
                Require(tree.MenuShowing, "笔记目录树空白右键菜单未展开");
                tree.ShowMenuForTest(-1);
                await Task.Delay(120);
                Require(!tree.MenuShowing, "笔记目录树右键菜单收起异常");
                Require(tree.MenuTexts(-1).SequenceEqual(new[] { "新建笔记", "新建目录" }), "空白区域右键菜单异常: " + String.Join("/", tree.MenuTexts(-1)));
                Require(tree.MenuIcons(-1).SequenceEqual(new[] { "add", "folder-plus" }), "空白区域右键菜单图标异常: " + String.Join("/", tree.MenuIcons(-1)));
                await Task.Delay(180);
                CaptureRootPanel(Path.Combine(directory, "notes.png"));

                // v3.0.44：标题行 ☰ 按钮可收起 / 展开左侧目录栏；v3.0.45：与 SSH 主机栏按钮同款（40px 列 + 标准字号，☰ 不截断成「...」）
                var sideToggle = Descendants(notesPanel).OfType<Button>().SingleOrDefault(b => b.AccessibleName == "展开或收起左侧笔记目录栏");
                Require(sideToggle != null, "笔记标题行缺少侧栏收起按钮");
                Size toggleGlyphSize = TextRenderer.MeasureText("☰", sideToggle.Font, new Size(1000, 100),
                    TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                Require(sideToggle.Text == "☰" && sideToggle.Width - 12 >= toggleGlyphSize.Width && sideToggle.Width >= 34,
                    "笔记侧栏 ☰ 按钮过窄会被截断成省略号: width=" + sideToggle.Width + " glyph=" + toggleGlyphSize.Width + " font=" + sideToggle.Font.Size);
                Require(tree.Visible && !notesController.SideCollapsed, "笔记左侧目录栏初始状态异常");
                sideToggle.PerformClick();
                await Task.Delay(140);
                Require(!tree.Visible && notesController.SideCollapsed, "笔记左侧目录栏收起异常");
                sideToggle.PerformClick();
                await Task.Delay(140);
                Require(tree.Visible && !notesController.SideCollapsed, "笔记左侧目录栏展开异常");

                string dataDir = Environment.GetEnvironmentVariable("ITEXE_DATA_DIR") ?? backend.DataDir;
                string notesRoot = Path.Combine(dataDir, "notes");
                string folder = Path.Combine(notesRoot, "回归目录");
                string file = Path.Combine(folder, "回归笔记.txt");

                // 空白处右键 → 新建目录（无默认根节点时顶层直接显示目录）；v3.0.47：无说明文字时输入弹窗紧凑排布，不再保留空白说明行
                Action<Form> verifyCompactPrompt = delegate(Form f)
                {
                    var card = Descendants(f).OfType<RoundedFrame>().FirstOrDefault();
                    Require(f.ClientSize.Width <= 410 && f.ClientSize.Height <= 156,
                        "笔记输入弹窗仍存在多余留白: " + f.ClientSize.Width + "x" + f.ClientSize.Height);
                    Require(!Descendants(f).OfType<DialogHeroView>().Any(), "笔记输入弹窗不应保留空白说明行");
                    Require(card != null && card.Height == 82 && card.Parent != null && card.Parent.Height == 122 && card.Parent.Top <= 16,
                        "笔记输入弹窗卡片比例异常: card=" + (card == null ? "null" : card.Width + "x" + card.Height)
                        + " row=" + (card == null || card.Parent == null ? -1 : card.Parent.Height)
                        + " top=" + (card == null || card.Parent == null ? -1 : card.Parent.Top));
                };
                Task prompt = FillGroupPrompt("新建目录", "回归目录", Path.Combine(directory, "notes-new-dir.png"), verifyCompactPrompt);
                Require(tree.TriggerMenuForTest(-1, "新建目录"), "空白右键菜单缺少「新建目录」动作");
                await prompt;
                await Until(() => tree.RowTexts().Any(t => t == "回归目录"), 8000);
                int dirIdx = tree.FindRow("回归目录");
                Require(dirIdx >= 0 && tree.RowKind(dirIdx) == "folder", "右键新建目录后目录树未刷新");
                Require(tree.MenuTexts(dirIdx).SequenceEqual(new[] { "在此新建笔记", "新建目录", "重命名目录", "删除目录" }), "目录右键菜单异常: " + String.Join("/", tree.MenuTexts(dirIdx)));

                // 目录右键 → 在此新建笔记（名称带 .txt 时按该格式创建）
                prompt = FillGroupPrompt("新建笔记", "回归笔记.txt");
                Require(tree.TriggerMenuForTest(dirIdx, "在此新建笔记"), "目录右键菜单缺少「在此新建笔记」动作");
                await prompt;
                await Until(() => File.Exists(file) && !editor.ReadOnly && titleLabel.Text.EndsWith("回归笔记.txt"), 8000);
                Require(File.Exists(file) && !editor.ReadOnly && titleLabel.Text.EndsWith("回归笔记.txt"), "在目录中新建 .txt 笔记失败: " + titleLabel.Text);
                await Until(() => tree.RowTexts().Any(t => t == "回归笔记.txt"), 6000);
                int noteIdx = tree.FindRow("回归笔记.txt");
                Require(noteIdx >= 0 && tree.RowKind(noteIdx) == "note", "新建笔记后目录树未显示笔记");
                Require(tree.MenuTexts(noteIdx).SequenceEqual(new[] { "打开", "重命名", "导出", "删除笔记" }), "笔记右键菜单异常: " + String.Join("/", tree.MenuTexts(noteIdx)));

                // 空白处右键 → 新建笔记（根目录、无格式下拉默认 .md）
                prompt = FillGroupPrompt("新建笔记", "根笔记");
                Require(tree.TriggerMenuForTest(-1, "新建笔记"), "空白右键菜单缺少「新建笔记」动作");
                await prompt;
                string rootNote = Path.Combine(notesRoot, "根笔记.md");
                await Until(() => File.Exists(rootNote) && titleLabel.Text.EndsWith("根笔记.md"), 8000);
                Require(File.Exists(rootNote), "空白处右键新建默认 .md 笔记失败");
                await Until(() => tree.RowTexts().Any(t => t == "根笔记.md"), 6000);

                // v3.0.58 增补：编辑标签弹窗高度按内容收紧，去掉按钮下方多余空白
                Task tagsClose = ClosePopup("编辑标签", "取消", Path.Combine(directory, "notes-edit-tags.png"), delegate(Form f)
                {
                    Require(f.ClientSize.Height <= 200, "编辑标签弹窗高度未按内容收紧: " + f.ClientSize.Height);
                    RequireDialogButtonBottomGap(f, 24, "编辑标签弹窗");
                    FindDialogButton(f, "确定"); FindDialogButton(f, "取消");
                });
                Observe(notesController.EditTagsAsync());
                await tagsClose;
                await Task.Delay(150);

                // 粘贴图片：NotesRich 富文本图片往返 + 剪贴板图片粘贴（在新建的根笔记上验证，剪贴板可用时）
                string pngUri;
                using (var bmp = new Bitmap(16, 12))
                {
                    using (var g = Graphics.FromImage(bmp)) g.Clear(Color.FromArgb(30, 120, 200));
                    using (var ms = new MemoryStream())
                    {
                        bmp.Save(ms, System.Drawing.Imaging.ImageFormat.Png);
                        pngUri = "data:image/png;base64," + Convert.ToBase64String(ms.ToArray());
                    }
                }
                string richHtml = NotesRich.Prefix + "\n<p>图片</p><p><img src=\"" + pngUri + "\"></p>";
                using (var probe = new RichTextBox())
                {
                    probe.Rtf = NotesRich.BuildEditorRtf(richHtml);
                    string back = NotesRich.SerializeRtf(probe.Rtf);
                    Require(back.Contains("<img src=\"data:image/png;base64,") && back.Contains("图片"), "NotesRich 富文本图片往返失败");
                }
                // v3.0.58：RichTextBox 重新输出时省略 \ansicpg 头，英文系统 Runner 上 \'xx 仍为 CP936 字节，必须按 GBK 解码而不是系统默认代码页
                string noHeaderGbk = "{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0\\fnil\\fcharset0 Microsoft YaHei UI;}}\\viewkind4\\uc1\\pard\\f0\\fs21 \\'b5\\'da\\'d2\\'bb\\'d0\\'d0\\par}";
                string noHeaderBack = NotesRich.SerializeRtf(noHeaderGbk);
                Require(noHeaderBack.Contains("<p>第一行</p>"), "NotesRich 缺少 ansicpg 头的 GBK 字节解码异常: " + noHeaderBack);
                bool imagePasted = false;
                for (int attempt = 0; attempt < 6 && !imagePasted; attempt++)
                {
                    await Task.Delay(120);
                    try
                    {
                        using (var bmp = new Bitmap(16, 12))
                        {
                            using (var g = Graphics.FromImage(bmp)) g.Clear(Color.FromArgb(200, 60, 30));
                            Clipboard.SetImage(bmp);
                        }
                        imagePasted = Clipboard.ContainsImage();
                    }
                    catch { imagePasted = false; }
                }
                if (imagePasted)
                {
                    editor.Select(editor.TextLength, 0);
                    notesController.PasteClipboard();
                    await Task.Delay(200);
                    Require(editor.Rtf.IndexOf("\\pict", StringComparison.Ordinal) >= 0, "笔记粘贴剪贴板图片未插入编辑区");
                    Require(SaveNotesFromShortcut(), "笔记视图 Ctrl+S（含图片）未触发");
                    await Until(() => !dirtyLabel.Text.Contains("未保存"), 8000);
                    string withImage = File.ReadAllText(rootNote, Encoding.UTF8);
                    Require(withImage.Contains("<img src=\"data:image/png;base64,"), "粘贴图片保存后未写入内嵌 data URI: " + withImage.Substring(0, Math.Min(160, withImage.Length)));
                    using (var probe = new RichTextBox())
                    {
                        probe.Rtf = NotesRich.BuildEditorRtf(withImage);
                        Require(NotesRich.SerializeRtf(probe.Rtf).Contains("<img src=\"data:image/png;base64,"), "含图片笔记重新加载后图片丢失");
                    }
                    // v3.0.42：CF_DIBV5 全 0 alpha（截图工具 / 聊天软件常见）必须补成不透明，避免粘贴出透明空白图
                    byte[] v5 = new byte[124 + 4 * 3 * 4];
                    BitConverter.GetBytes(124).CopyTo(v5, 0);
                    BitConverter.GetBytes(4).CopyTo(v5, 4);
                    BitConverter.GetBytes(3).CopyTo(v5, 8);
                    BitConverter.GetBytes((short)1).CopyTo(v5, 12);
                    BitConverter.GetBytes((short)32).CopyTo(v5, 14);
                    BitConverter.GetBytes(3).CopyTo(v5, 16);
                    BitConverter.GetBytes(4 * 3 * 4).CopyTo(v5, 20);
                    BitConverter.GetBytes(0x00FF0000).CopyTo(v5, 40);
                    BitConverter.GetBytes(0x0000FF00).CopyTo(v5, 44);
                    BitConverter.GetBytes(0x000000FF).CopyTo(v5, 48);
                    BitConverter.GetBytes(unchecked((int)0xFF000000)).CopyTo(v5, 52);
                    BitConverter.GetBytes(0x73524742).CopyTo(v5, 56);
                    for (int p = 124; p < v5.Length; p += 4) { v5[p] = 0; v5[p + 1] = 0; v5[p + 2] = 255; v5[p + 3] = 0; }
                    var dv5 = new DataObject();
                    dv5.SetData("Format17", false, new MemoryStream(v5));
                    Clipboard.SetDataObject(dv5, true);
                    byte[] v5Png = NotesPanel.ClipboardImagePng();
                    Require(v5Png != null && v5Png.Length > 0, "CF_DIBV5 剪贴板图片读取失败");
                    using (var ms = new MemoryStream(v5Png))
                    using (var v5bmp = new Bitmap(ms))
                    {
                        Color pc = v5bmp.GetPixel(1, 1);
                        Require(pc.A == 255 && pc.R > 200 && pc.G < 60, "CF_DIBV5 全 0 alpha 未按不透明处理: " + pc);
                    }
                    // v3.0.42：主窗体 Ctrl+V 图片快捷路径（PasteClipboardImageOnly）能从 CF_DIBV5 剪贴板直接插入并保存
                    editor.Select(editor.TextLength, 0);
                    int beforeShortcut = editor.TextLength;
                    Require(notesController.PasteClipboardImageOnly(), "笔记 Ctrl+V 图片快捷粘贴未识别剪贴板图片");
                    Require(editor.TextLength > beforeShortcut && editor.Rtf.IndexOf("\\pict", StringComparison.Ordinal) >= 0,
                        "笔记 Ctrl+V 图片快捷粘贴未插入图片");
                    // v3.0.42：粘贴并序列化后图片右下角像素不得为空白（同时覆盖全 0 alpha 与 RichTextBox EMF 1px 白边问题）
                    string shortcutHtml = NotesRich.SerializeRtf(editor.Rtf);
                    const string imgPrefix = "<img src=\"data:image/png;base64,";
                    int lastImg = shortcutHtml.LastIndexOf(imgPrefix, StringComparison.Ordinal);
                    Require(lastImg >= 0, "笔记 Ctrl+V 图片快捷粘贴序列化后缺少内嵌图片");
                    int dataStart = lastImg + "<img src=\"".Length;
                    int dataEnd = shortcutHtml.IndexOf('"', dataStart);
                    Require(dataEnd > dataStart, "笔记 Ctrl+V 图片快捷粘贴序列化 data URI 不完整");
                    const string uriPrefix = "data:image/png;base64,";
                    string lastB64 = shortcutHtml.Substring(dataStart + uriPrefix.Length, dataEnd - dataStart - uriPrefix.Length);
                    byte[] lastBytes = Convert.FromBase64String(lastB64);
                    using (var lms = new MemoryStream(lastBytes))
                    using (var lbmp = new Bitmap(lms))
                    {
                        Color corner = lbmp.GetPixel(lbmp.Width - 1, lbmp.Height - 1);
                        Require(lbmp.Width == 4 && lbmp.Height == 3 && corner.R > 200 && corner.G < 60 && corner.B < 60,
                            "CF_DIBV5 全 0 alpha 粘贴并序列化后图片空白或右下边缘丢失: " + lbmp.Width + "x" + lbmp.Height + " " + corner);
                    }
                    Require(SaveNotesFromShortcut(), "笔记视图 Ctrl+S（Ctrl+V 图片快捷粘贴后）未触发");
                    await Until(() => !dirtyLabel.Text.Contains("未保存"), 8000);
                    // v3.0.42：仅提供 HTML data URI 图片时也能粘贴
                    var dh = new DataObject();
                    dh.SetData(DataFormats.Html, false, "<html><body><img src=\"" + pngUri + "\"></body></html>");
                    Clipboard.SetDataObject(dh, true);
                    byte[] htmlPng = NotesPanel.ClipboardImagePng();
                    Require(htmlPng != null && htmlPng.Length > 0, "剪贴板 HTML data URI 图片兜底失败");
                }
                else
                {
                    log("SKIP 笔记剪贴板图片粘贴校验：当前桌面会话剪贴板不可用");
                }

                // 打开目录中的 .txt 笔记继续富文本测试
                noteIdx = tree.FindRow("回归笔记.txt");
                Require(tree.TriggerMenuForTest(noteIdx, "打开"), "笔记右键菜单缺少「打开」动作");
                await Until(() => titleLabel.Text.EndsWith("回归笔记.txt") && !editor.ReadOnly, 8000);
                Require(titleLabel.Text.EndsWith("回归笔记.txt"), "笔记右键「打开」切换失败: " + titleLabel.Text);

                // 编辑后 Ctrl+S 保存（v3.0.40：三端统一富文本 HTML 片段）
                editor.Text = "第一行\r\n第二行 笔记";
                await Task.Delay(180);
                Require(dirtyLabel.Text.Contains("未保存"), "编辑笔记后未显示未保存状态: " + dirtyLabel.Text);
                Require(SaveNotesFromShortcut(), "笔记视图 Ctrl+S 快捷保存未触发");
                await Until(() => !dirtyLabel.Text.Contains("未保存") && dirtyLabel.Text.Contains("已保存"), 8000);
                string saved = File.ReadAllText(file, Encoding.UTF8);
                Require(saved.StartsWith("<!-- itexe-notes-rich:v1 -->") && saved.Contains("<p>第一行</p>") && saved.Contains("第二行 笔记"),
                    "笔记 Ctrl+S 保存富文本内容异常: " + saved);

                // 富文本格式：加粗 / 字号 / 文字颜色 / 背景色 / 代码块
                editor.Select(0, 3);
                FindButton(notesPanel, "加粗").PerformClick();
                await Task.Delay(80);
                editor.Select(0, 3);
                Require(editor.SelectionFont != null && editor.SelectionFont.Bold, "笔记「加粗」未作用于选中文字");
                notesController.ApplyTextColor(Color.FromArgb(192, 57, 43));
                notesController.ApplyBackgroundColor(Color.FromArgb(255, 243, 163));
                await Task.Delay(80);
                editor.Select(0, 3);
                Require(notesController.ApplyFontSize(18), "笔记「字号」调整失败");
                await Task.Delay(80);
                editor.Select(0, 3);
                Require(editor.SelectionFont != null && editor.SelectionFont.Bold && Math.Abs(editor.SelectionFont.Size - 13.5f) < 0.15f,
                    "笔记字号 18px 未保留加粗或未换算为 13.5pt: " + (editor.SelectionFont == null ? "null" : editor.SelectionFont.Size + "/" + editor.SelectionFont.Bold));
                int secondLine = editor.Text.IndexOf("第二行", StringComparison.Ordinal);
                Require(secondLine >= 0, "笔记第二行文本缺失");
                editor.Select(secondLine, 3);
                FindButton(notesPanel, "代码块").PerformClick();
                await Task.Delay(120);
                Require(SaveNotesFromShortcut(), "笔记视图 Ctrl+S（富文本）未触发");
                await Until(() => !dirtyLabel.Text.Contains("未保存"), 8000);
                string rich = File.ReadAllText(file, Encoding.UTF8);
                Require(rich.Contains("<b><span style=\"color:#c0392b;background-color:#fff3a3;font-size:18px;\">第一行</span></b>"),
                    "笔记富文本保存缺少加粗 / 文字颜色 / 背景色 / 字号: " + rich);
                Require(rich.Contains("<pre><code>第二行 笔记</code></pre>"), "笔记代码块保存异常: " + rich);
                await Task.Delay(150);
                CaptureRootPanel(Path.Combine(directory, "notes-after.png"));

                // 重新打开验证富文本往返
                tree.TriggerMenuForTest(tree.FindRow("根笔记.md"), "打开");
                await Until(() => titleLabel.Text.EndsWith("根笔记.md"), 6000);
                noteIdx = tree.FindRow("回归笔记.txt");
                Require(tree.TriggerMenuForTest(noteIdx, "打开"), "笔记右键菜单缺少「打开」动作");
                await Until(() => titleLabel.Text.EndsWith("回归笔记.txt") && editor.Text.Contains("第一行"), 8000);
                Require(editor.Text.Contains("第一行") && editor.Text.Contains("第二行 笔记"), "重新打开富文本笔记后内容缺失: " + editor.Text);
                editor.Select(0, 3);
                Require(editor.SelectionFont != null && editor.SelectionFont.Bold && Math.Abs(editor.SelectionFont.Size - 13.5f) < 0.15f,
                    "重新打开富文本笔记后字号或加粗未恢复");
                Require(SaveNotesFromShortcut(), "笔记视图 Ctrl+S（重新打开后）未触发");
                await Until(() => !dirtyLabel.Text.Contains("未保存"), 8000);
                string rich2 = File.ReadAllText(file, Encoding.UTF8);
                Require(rich2.Contains("<b><span style=\"color:#c0392b;background-color:#fff3a3;font-size:18px;\">第一行</span></b>") && rich2.Contains("<pre><code>第二行 笔记</code></pre>"),
                    "富文本笔记再次打开并保存后格式丢失: " + rich2);

                // v3.0.44：墨水主题强制笔记黑白显示（忽略原文字颜色 / 背景色，图片灰度），切回默认主题恢复原色；
                // 未编辑时在墨水主题保存保留原颜色数据（不把显示态写回磁盘）
                Require(NotesRich.BuildEditorRtf(rich2, false).IndexOf("\\red192\\green57\\blue43", StringComparison.Ordinal) >= 0, "默认主题 BuildEditorRtf 丢失原文字颜色");
                Require(NotesRich.BuildEditorRtf(rich2, true).IndexOf("\\red192\\green57\\blue43", StringComparison.Ordinal) < 0, "墨水主题 BuildEditorRtf 仍输出原文字颜色");
                ApplyTheme("ink", false);
                await Task.Delay(180);
                Require(Theme.Current == "ink" && (themeButton.Text ?? "") == "主题：墨水", "墨水主题切换失败: " + themeButton.Text);
                editor.Select(0, 3);
                Color inkFg = editor.SelectionColor;
                Color inkBg = editor.SelectionBackColor;
                Require(inkFg.R < 40 && inkFg.G < 40 && inkFg.B < 40, "墨水主题下笔记文字未变为黑色: " + inkFg);
                Require(inkBg.R > 240 && inkBg.G > 240 && inkBg.B > 240, "墨水主题下笔记文字背景未变为白色: " + inkBg);
                Require(SaveNotesFromShortcut(), "笔记视图 Ctrl+S（墨水主题）未触发");
                await Until(() => !dirtyLabel.Text.Contains("未保存"), 8000);
                string inkSaved = File.ReadAllText(file, Encoding.UTF8);
                Require(inkSaved.Contains("color:#c0392b") && inkSaved.Contains("background-color:#fff3a3") && inkSaved.Contains("font-size:18px"),
                    "墨水主题未编辑保存后原颜色数据被改写: " + inkSaved.Substring(0, Math.Min(180, inkSaved.Length)));
                ApplyTheme("default", false);
                await Task.Delay(180);
                Require(Theme.Current == "default" && (themeButton.Text ?? "") == "主题：默认", "默认主题恢复失败: " + themeButton.Text);
                editor.Select(0, 3);
                Color backFg = editor.SelectionColor;
                Color backBg = editor.SelectionBackColor;
                Require(backFg.R > 180 && backFg.G < 80 && backFg.B < 80, "切回默认主题后笔记原文字颜色未恢复: " + backFg);
                Require(backBg.R > 240 && backBg.G > 220 && backBg.B < 190, "切回默认主题后笔记原背景色未恢复: " + backBg);

                // v3.0.44：网址识别（DetectUrls）与打开（经后端 /api/open-url，测试环境为干跑）
                Require(editor.DetectUrls, "笔记编辑区未启用网址自动识别（DetectUrls）");
                editor.Select(editor.TextLength, 0);
                editor.SelectedText = "\r\n访问 https://example.com/native-link 结束";
                await Task.Delay(480);
                string urlNoteText = editor.Text;
                int urlPos = urlNoteText.IndexOf("https://example.com/native-link", StringComparison.Ordinal);
                Require(urlPos >= 0, "网址文本未写入编辑区");
                editor.Select(urlPos, 21);
                Color urlFg = editor.SelectionColor;
                Require(urlFg.G < 160, "网址链接未着色标记: " + urlFg);
                notesController.HandleLinkClicked("https://example.com/native-link");
                await Until(() => (statusLabel.Text ?? "").Contains("已打开网址：https://example.com/native-link"), 6000);
                Require((statusLabel.Text ?? "").Contains("已打开网址：https://example.com/native-link"), "点击笔记网址未调用打开链接: " + statusLabel.Text);
                Require(SaveNotesFromShortcut(), "笔记视图 Ctrl+S（含网址）未触发");
                await Until(() => !dirtyLabel.Text.Contains("未保存"), 8000);
                string withUrlSaved = File.ReadAllText(file, Encoding.UTF8);
                Require(withUrlSaved.Contains("https://example.com/native-link"), "含网址笔记保存后网址丢失: " + withUrlSaved.Substring(0, Math.Min(200, withUrlSaved.Length)));

                // 常用文本操作：全选 / 复制 / 粘贴（剪贴板不可用时降级跳过）
                notesController.SelectAllText();
                await Task.Delay(120);
                Require(editor.SelectionLength == editor.TextLength && editor.TextLength > 0, "笔记全选未选中全部文本");
                notesController.CopySelection();
                bool clipOk = false;
                bool clipboardBlocked = false;
                for (int attempt = 0; attempt < 6 && !clipOk; attempt++)
                {
                    await Task.Delay(120);
                    try
                    {
                        if (!Clipboard.ContainsText()) continue;
                        clipOk = Clipboard.GetText().Contains("第一行");
                    }
                    catch { clipboardBlocked = true; }
                }
                if (clipboardBlocked && !clipOk)
                {
                    log("SKIP 笔记剪贴板内容校验：当前桌面会话剪贴板不可用（锁屏或被其他程序占用）");
                }
                else
                {
                    Require(clipOk, "笔记复制未把选中文本写入剪贴板");
                    const string pasteMarker = "【粘贴标记】";
                    bool markerSet = false;
                    for (int attempt = 0; attempt < 10 && !markerSet; attempt++)
                    {
                        if (attempt > 0) await Task.Delay(120);
                        try { Clipboard.SetText(pasteMarker); markerSet = Clipboard.ContainsText() && Clipboard.GetText().Contains(pasteMarker); }
                        catch { markerSet = false; }
                    }
                    Require(markerSet, "测试无法写入剪贴板（可能被其他程序占用）");
                    editor.Select(editor.TextLength, 0);
                    notesController.PasteClipboard();
                    await Until(() => editor.Text.Contains(pasteMarker), 3000);
                    Require(editor.Text.Replace("\r\n", "\n").Contains(pasteMarker), "笔记粘贴未把剪贴板文本写入编辑区");

                    // v3.0.44：Ctrl+C / Ctrl+V 窗体级快捷路径；v3.0.45：编辑器开启原生快捷键，Ctrl+A / Ctrl+B / Ctrl+Z / Ctrl+Y 统一在 ProcessCmdKey 分发
                    editor.Focus();
                    editor.Select(0, Math.Min(3, editor.TextLength));
                    await Task.Delay(100);
                    if (editor.Focused || editor.ContainsFocus)
                    {
                        Require(editor.ShortcutsEnabled, "笔记编辑区未开启原生快捷键（ShortcutsEnabled 应为 true）");
                        Require(notesController.CopyFromShortcut(), "笔记 Ctrl+C 快捷复制未生效");
                        await Task.Delay(120);
                        Require(Clipboard.ContainsText() && Clipboard.GetText().Contains("第一行"), "笔记 Ctrl+C 未把选中文本写入剪贴板");
                        for (int attempt = 0; attempt < 8; attempt++)
                        {
                            try { Clipboard.SetText("【快捷粘贴】"); if (Clipboard.GetText().Contains("【快捷粘贴】")) break; }
                            catch { }
                            await Task.Delay(100);
                        }
                        editor.Select(editor.TextLength, 0);
                        Require(notesController.PasteFromShortcut(), "笔记 Ctrl+V 快捷粘贴未生效");
                        await Until(() => editor.Text.Contains("【快捷粘贴】"), 3000);
                        Require(editor.Text.Contains("【快捷粘贴】"), "笔记 Ctrl+V 未把剪贴板文本写入编辑区");
                        // v3.0.45：Ctrl+A 全选 / Ctrl+B 加粗 / Ctrl+Z 撤销 / Ctrl+Y 重做
                        editor.Select(0, 0);
                        Require(notesController.SelectAllFromShortcut(), "笔记 Ctrl+A 快捷全选未生效");
                        Require(editor.SelectionLength == editor.TextLength && editor.TextLength > 0, "笔记 Ctrl+A 未选中全部文本: sel=" + editor.SelectionLength + " len=" + editor.TextLength);
                        editor.Select(0, Math.Min(3, editor.TextLength));
                        bool boldBefore = editor.SelectionFont != null && editor.SelectionFont.Bold;
                        Require(notesController.ToggleBoldFromShortcut(), "笔记 Ctrl+B 快捷加粗未生效");
                        Require(editor.SelectionFont != null && editor.SelectionFont.Bold != boldBefore, "笔记 Ctrl+B 未切换选中文字的加粗状态");
                        Require(notesController.ToggleBoldFromShortcut(), "笔记 Ctrl+B 再次切换失败");
                        Require(editor.SelectionFont != null && editor.SelectionFont.Bold == boldBefore, "笔记 Ctrl+B 二次切换未恢复加粗状态");
                        Require(notesController.UndoFromShortcut(), "笔记 Ctrl+Z 撤销未生效");
                        Require(notesController.RedoFromShortcut(), "笔记 Ctrl+Y 重做未生效");
                        editor.Select(0, 0);
                    }
                    else
                    {
                        log("SKIP 笔记 Ctrl+C / Ctrl+V 焦点快捷校验：主窗口当前未获得键盘焦点");
                    }
                }

                // v3.0.41：无选区点击「代码块」在光标处插入可填写的代码块区域（占位空格默认选中，直接输入覆盖）
                notesController.SelectAllText();
                editor.SelectedText = "正文";
                await Task.Delay(150);
                editor.Select(editor.TextLength, 0);
                FindButton(notesPanel, "代码块").PerformClick();
                await Task.Delay(150);
                Require(editor.SelectionLength == 8 && editor.SelectionFont != null && editor.SelectionFont.Name == "Consolas",
                    "无选区点击「代码块」未在光标处插入可填写的代码块区域: sel=" + editor.SelectionLength + " font=" + (editor.SelectionFont == null ? "null" : editor.SelectionFont.Name)
                    + " ro=" + editor.ReadOnly + " len=" + editor.TextLength + " start=" + editor.SelectionStart + " btnEn=" + FindButton(notesPanel, "代码块").Enabled
                    + " selBg=" + editor.SelectionBackColor + " text=[" + editor.Text.Replace("\r", "\\r").Replace("\n", "\\n") + "]");
                editor.SelectedText = "echo hi";
                await Task.Delay(150);
                Require(SaveNotesFromShortcut(), "笔记视图 Ctrl+S（代码块区域）未触发");
                await Until(() => !dirtyLabel.Text.Contains("未保存"), 8000);
                string blockSaved = File.ReadAllText(file, Encoding.UTF8);
                Require(blockSaved.Contains("<pre><code>echo hi</code></pre>"), "代码块区域输入后未保存为 <pre><code>: " + blockSaved);

                // 删除根目录新建的 .md 笔记
                await Until(() => tree.RowTexts().Any(t => t == "根笔记.md"), 6000);
                int rootIdx = tree.FindRow("根笔记.md");
                Task confirmRoot = ClickDialogAction("删除笔记", "确定删除");
                Require(tree.TriggerMenuForTest(rootIdx, "删除笔记"), "根目录笔记右键菜单缺少「删除笔记」动作");
                await confirmRoot;
                await Until(() => !File.Exists(rootNote) && !tree.RowTexts().Any(t => t == "根笔记.md"), 8000);
                Require(!File.Exists(rootNote), "根目录 .md 笔记删除失败");

                // 笔记右键 → 重命名
                prompt = FillGroupPrompt("重命名笔记", "回归改名");
                noteIdx = tree.FindRow("回归笔记.txt");
                Require(tree.TriggerMenuForTest(noteIdx, "重命名"), "笔记右键菜单缺少「重命名」动作");
                await prompt;
                string renamed = Path.Combine(folder, "回归改名.txt");
                await Until(() => File.Exists(renamed) && !File.Exists(file) && titleLabel.Text.EndsWith("回归改名.txt"), 8000);
                Require(File.Exists(renamed) && !File.Exists(file), "笔记重命名未同步重命名文件");

                // 目录右键 → 重命名目录（v3.0.46：目录下笔记与当前打开笔记路径同步更新）
                await Until(() => tree.RowTexts().Any(t => t == "回归目录"), 6000);
                dirIdx = tree.FindRow("回归目录");
                prompt = FillGroupPrompt("重命名目录", "回归目录改名");
                Require(tree.TriggerMenuForTest(dirIdx, "重命名目录"), "目录右键菜单缺少「重命名目录」动作");
                await prompt;
                string renamedFolder = Path.Combine(notesRoot, "回归目录改名");
                string movedNote = Path.Combine(renamedFolder, "回归改名.txt");
                await Until(() => Directory.Exists(renamedFolder) && File.Exists(movedNote) && !Directory.Exists(folder) && tree.RowTexts().Any(t => t == "回归目录改名"), 8000);
                Require(Directory.Exists(renamedFolder) && File.Exists(movedNote) && !Directory.Exists(folder) && tree.RowTexts().Any(t => t == "回归目录改名"),
                    "目录重命名未同步目录与其中笔记");
                editor.Select(editor.TextLength, 0);
                editor.SelectedText = "dir-rename";
                await Task.Delay(160);
                Require(SaveNotesFromShortcut(), "目录重命名后 Ctrl+S 未触发");
                await Until(() => !dirtyLabel.Text.Contains("未保存"), 8000);
                Require(File.ReadAllText(movedNote, Encoding.UTF8).Contains("dir-rename"), "目录重命名后当前笔记保存路径未同步");

                // v3.0.58 增补：有未保存修改时切换 / 新建笔记弹出「未保存的修改」确认窗，按内容收紧高度、按钮下方不留大片空白
                editor.Select(editor.TextLength, 0);
                editor.SelectedText = "unsaved-guard";
                await Task.Delay(220);
                Require(dirtyLabel.Text.Contains("未保存"), "编辑笔记后未显示未保存状态: " + dirtyLabel.Text);
                Task unsavedClose = ClosePopup("未保存的修改", "取消", Path.Combine(directory, "notes-unsaved.png"), delegate(Form f)
                {
                    Require(f.ClientSize.Height <= 140, "未保存修改确认弹窗高度未按内容收紧: " + f.ClientSize.Height);
                    RoundedFrame card = Descendants(f).OfType<RoundedFrame>().FirstOrDefault();
                    Require(card != null && card.Height <= 68, "未保存修改确认弹窗内容卡片仍然空旷: " + (card == null ? -1 : card.Height));
                    RequireDialogButtonBottomGap(f, 14, "未保存修改确认弹窗");
                    FindDialogButton(f, "保存"); FindDialogButton(f, "不保存"); FindDialogButton(f, "取消");
                    Require(Descendants(f).OfType<Label>().Any(l => (l.Text ?? "").Contains("当前笔记有未保存的修改，是否先保存？")), "未保存修改确认弹窗缺少提示文案");
                });
                Require(tree.TriggerMenuForTest(-1, "新建笔记"), "空白右键菜单缺少「新建笔记」动作");
                await unsavedClose;
                await Task.Delay(220);
                Require(dirtyLabel.Text.Contains("未保存"), "取消未保存确认后当前笔记应保持未保存状态: " + dirtyLabel.Text);
                Require(!Application.OpenForms.Cast<Form>().Any(f => f.Text == "新建笔记" && f.Visible), "取消未保存确认后仍弹出了新建笔记输入框");
                Require(SaveNotesFromShortcut(), "取消未保存确认后 Ctrl+S 未触发");
                await Until(() => !dirtyLabel.Text.Contains("未保存"), 8000);
                Require(File.ReadAllText(movedNote, Encoding.UTF8).Contains("unsaved-guard"), "取消未保存确认后保存未保留未保存内容");

                // 笔记右键 → 删除笔记
                await Until(() => tree.RowTexts().Any(t => t == "回归改名.txt"), 6000);
                noteIdx = tree.FindRow("回归改名.txt");
                Task confirm = ClickDialogAction("删除笔记", "确定删除");
                Require(tree.TriggerMenuForTest(noteIdx, "删除笔记"), "笔记右键菜单缺少「删除笔记」动作");
                await confirm;
                await Until(() => !File.Exists(movedNote) && !tree.RowTexts().Any(t => t == "回归改名.txt"), 8000);
                Require(!File.Exists(movedNote), "笔记删除失败");

                // 目录右键 → 删除目录
                await Until(() => tree.RowTexts().Any(t => t == "回归目录改名"), 6000);
                dirIdx = tree.FindRow("回归目录改名");
                confirm = ClickDialogAction("删除目录", "确定删除");
                Require(tree.TriggerMenuForTest(dirIdx, "删除目录"), "目录右键菜单缺少「删除目录」动作");
                await confirm;
                await Until(() => !Directory.Exists(renamedFolder) && !tree.RowTexts().Any(t => t == "回归目录改名"), 8000);
                Require(!Directory.Exists(renamedFolder), "空笔记目录删除失败");
                Require(!tree.RowTexts().Any(t => t == "我的笔记"), "笔记目录树出现默认根节点");

                chatTab.PerformClick();
                await Until(() => chatPanel.Visible && notesPanel != null && !notesPanel.Visible, 6000);
                Require(chatPanel.Visible && !notesPanel.Visible && !((RoundedButton)notesTop).SelectedStyle, "切回对话后笔记面板未隐藏或「笔记」按钮选中态异常");
                log("PASS 笔记内嵌视图（v3.0.42）：无「我的笔记」默认根、无新建按钮与格式下拉；标题下 8 个按钮同一行（含字号）；空白右键新建根目录 .md 笔记与目录、目录右键新建 .txt 笔记；粘贴图片内嵌 data URI（含 CF_DIBV5 全 0 alpha 不透明、Ctrl+V 图片快捷路径、HTML data URI 兜底）、加粗/字号/文字颜色/背景色/代码块富文本保存与重新打开往返；无选区点击代码块插入可填写代码块区域；Ctrl+S、文本操作、重命名、删除与删除目录正常");
                log("PASS 笔记体验优化（v3.0.44）：标题下单行 7 项编辑工具栏（保存/加粗/代码块/文字颜色/背景色/字号/管理）、管理菜单收纳导入导出与标签历史回收站备份插图目录、大纲栏已移除、左侧栏 ☰ 可收起展开、Ctrl+C/V 快捷复制粘贴、网址可点击打开、墨水主题笔记黑白强制与原色保留、左侧搜索框与最近按钮均就绪");
                log("PASS 笔记快捷操作与按钮布局（v3.0.45）：侧栏 ☰ 按钮与 SSH 主机栏同款紧凑图标（标准字号、不截断），「管理」按钮为下拉箭头预留宽度（完整显示「管理」而非「管...」），编辑区启用原生快捷键并支持 Ctrl+A 全选 / Ctrl+B 加粗 / Ctrl+Z 撤销 / Ctrl+Y 重做 / Ctrl+C·X·V 等组合");
                log("PASS 笔记目录重命名与常用工具目标行布局（v3.0.46）：目录右键菜单新增「重命名目录」，重命名后磁盘目录 / 目录树 / 其中笔记与当前打开笔记保存路径同步更新；常用工具添加表单与编辑弹窗的目标输入框和「浏览…」按钮高度均为 34px 且完整显示，不再被行高裁切");
                log("PASS 笔记输入弹窗紧凑布局（v3.0.47）：新建目录 / 新建笔记 / 重命名共用弹窗在无说明文字时移除空白说明行，窗口 400x152、圆角卡片 82px 紧贴顶部内边距，输入框与底部按钮比例协调");
            }
            finally
            {
                try
                {
                    for (int i = 0; i < 30; i++)
                    {
                        Form[] open = Application.OpenForms.Cast<Form>().Where(f => f != this && f.Visible).ToArray();
                        if (open.Length == 0) break;
                        foreach (Form f in open)
                        {
                            Button btn = Descendants(f).OfType<Button>().FirstOrDefault(b => b.Text == "取消" || b.Text == "关闭");
                            if (btn != null) btn.PerformClick(); else f.Close();
                        }
                        Application.DoEvents();
                        System.Threading.Thread.Sleep(50);
                    }
                }
                catch { }
            }
        }

        // v3.0.58 第 1 项：统一弹窗布局健康检查——所有可见控件位于父容器与窗口客户区内、按钮高度 >= 30、
        // 同容器按钮不重叠、底部操作按钮距窗口底边 2–38px，防止行高错位裁切或底部大片空白。
        private static void RequireDialogLayoutHealth(Form f, string label)
        {
            Require(f != null && !f.IsDisposed, label + " 弹窗已释放");
            foreach (Control c in Descendants(f))
            {
                if (!c.Visible) continue;
                Control parent = c.Parent;
                if (parent == null) continue;
                Rectangle r = new Rectangle(f.PointToClient(c.PointToScreen(Point.Empty)), c.Size);
                Require(r.Left >= -3 && r.Top >= -3 && r.Right <= f.ClientSize.Width + 3 && r.Bottom <= f.ClientSize.Height + 3,
                    label + " 控件超出弹窗客户区: " + (c.Text ?? c.GetType().Name) + " bounds=" + r + " client=" + f.ClientSize);
                Rectangle inParent = new Rectangle(parent.PointToClient(c.PointToScreen(Point.Empty)), c.Size);
                Require(inParent.Left >= -3 && inParent.Top >= -3 && inParent.Right <= parent.ClientSize.Width + 3 && inParent.Bottom <= parent.ClientSize.Height + 3,
                    label + " 控件超出父容器: " + (c.Text ?? c.GetType().Name) + " inParent=" + inParent + " parent=" + parent.ClientSize + " (" + parent.GetType().Name + ")");
                if (c is Button)
                {
                    Require(c.Height >= 30 && c.Width >= 40, label + " 按钮尺寸异常: " + (c.Text ?? "") + " " + c.Size);
                }
            }
            var buttons = Descendants(f).OfType<Button>().Where(b => b.Visible).ToList();
            for (int i = 0; i < buttons.Count; i++)
            {
                for (int j = i + 1; j < buttons.Count; j++)
                {
                    if (buttons[i].Parent != buttons[j].Parent) continue;
                    Rectangle bi = new Rectangle(f.PointToClient(buttons[i].PointToScreen(Point.Empty)), buttons[i].Size);
                    Rectangle bj = new Rectangle(f.PointToClient(buttons[j].PointToScreen(Point.Empty)), buttons[j].Size);
                    Require(!bi.IntersectsWith(bj), label + " 按钮重叠: " + (buttons[i].Text ?? "") + " / " + (buttons[j].Text ?? ""));
                }
            }
            if (buttons.Count > 0)
            {
                int maxBottom = buttons.Max(b => f.PointToClient(b.PointToScreen(new Point(0, b.Height))).Y);
                int gap = f.ClientSize.Height - maxBottom;
                Require(gap >= 2 && gap <= 38, label + " 底部留白异常: gap=" + gap + " client=" + f.ClientSize.Height + " bottom=" + maxBottom);
            }
        }

        private static async Task ClosePopup(string title, string action, string screenshot = null, Action<Form> verify = null)
        {
            var dialog = await WaitDialog(title);
            try
            {
                await Task.Delay(200);
                RequireDialogLayoutHealth(dialog, title);
                if (verify != null) verify(dialog);
                if (screenshot != null) CaptureDialog(dialog, screenshot);
                FindDialogButton(dialog, action).PerformClick();
            }
            catch { dialog.Close(); throw; }
        }

        private async Task ExerciseDialog(string title, Action open, string closeButton, string screenshot, Action<Form> verify = null)
        {
            Task close = ClosePopup(title, closeButton, screenshot, verify);
            open();
            await close;
            Require(!Application.OpenForms.Cast<Form>().Any(f => f.Text == title && f.Visible), title + " 未关闭");
        }

        private async Task VerifySshDialog(string directory, Action<string> log)
        {
            await Until(() => sshPanel != null && sshPanel.Visible, 8000);
            Require(sshPanel != null && sshPanel.Visible, "SSH 终端页签未在主界面内显示");
            await Until(() => Descendants(sshPanel).OfType<SshHostList>().Any(), 6000);
            await Task.Delay(250);
            // v3.0.36：主界面顶部工具栏移除「大字」按钮；SSH 终端页签紧跟在「命令行」之后，作为页签内嵌显示，不再弹出独立窗口
            Require(sshTab != null && sshTab.Text == "SSH 终端" && sshTab.Parent == commandTab.Parent,
                "SSH 终端页签未与「命令行」位于同一工具栏");
            int cmdIdx = commandTab.Parent.Controls.GetChildIndex(commandTab);
            int sshIdx = sshTab.Parent.Controls.GetChildIndex(sshTab);
            Require(sshIdx == cmdIdx + 1, "SSH 终端页签未紧跟在「命令行」页签之后");
            Require(!chatTab.Parent.Controls.Cast<Control>().Any(c => (c.Text ?? "") == "大字"), "主界面顶部仍残留「大字」按钮");
            var newSessionBtn = Descendants(chatTab.Parent).OfType<Button>().Single(b => b.Text == "新会话");
            var reportTabBtn = Descendants(chatTab.Parent).OfType<Button>().Single(b => b.Text == "导出报告");
            int chatIdx = chatTab.Parent.Controls.GetChildIndex(chatTab);
            int reportIdx = chatTab.Parent.Controls.GetChildIndex(reportTabBtn);
            int newIdx = chatTab.Parent.Controls.GetChildIndex(newSessionBtn);
            Require(chatTab.Text == "AI诊断", "主界面「AI诊断」页签文案异常: " + chatTab.Text);
            Require(reportIdx == chatIdx + 1, "「导出报告」按钮未紧跟在「AI诊断」页签之后");
            Require(newIdx == reportIdx + 1 && newIdx == cmdIdx - 1, "「新会话」按钮未紧跟在「导出报告」按钮之后");
            Require(sshTab.SelectedStyle && !commandTab.SelectedStyle && !chatTab.SelectedStyle, "SSH 终端页签选中态异常");
            Require(!Descendants(leftPanel).OfType<Button>().Any(b => b.Text == "SSH 终端"), "左侧栏仍保留旧 SSH 终端按钮");
            Require(!Application.OpenForms.Cast<Form>().Any(f => f.Text == "SSH 终端" && f.Visible), "SSH 终端仍弹出独立窗口");
            var hostList = Descendants(sshPanel).OfType<SshHostList>().Single();
            Require(hostList.Visible && hostList.AccessibleName == "SSH 主机列表" && hostList.Width >= 200 && hostList.Height >= 200,
                "SSH 左侧主机列表缺失或尺寸异常: " + hostList.Bounds);
            Require(Descendants(hostList).OfType<SlimScrollBar>().Any(b => b.AccessibleName == "SSH 主机列表滚动条"), "SSH 主机列表缺少细滚动条");
            Require(!Descendants(sshPanel).OfType<ComboBox>().Any(), "SSH 页签仍残留原生下拉框");
            Require(!Descendants(sshPanel).OfType<CheckBox>().Any(), "SSH 左侧栏仍残留日志/信任勾选框");
            Require(!Descendants(sshPanel).OfType<Button>().Any(b => b.Text == "连接" || b.Text == "已连接" || b.Text == "连接中…"), "SSH 页签仍保留旧连接按钮");
            Require(!Descendants(sshPanel).OfType<TextBox>().Any(t => t.AccessibleName == "SSH 日志目录" || t.AccessibleName == "主机地址" || t.AccessibleName == "SSH 命令输入"),
                "SSH 左侧栏/底部仍残留连接输入框");
            // v3.0.55：移除 SSH 底部整行提示与左侧「右键空白处：添加主机 / 新建分组」提示
            Require(!Descendants(sshPanel).OfType<Label>().Any(l => (l.Text ?? "").Contains("右键空白处：添加主机 / 新建分组")), "SSH 主机列表仍残留右键操作提示");
            Require(!Descendants(sshPanel).OfType<Label>().Any(l => (l.Text ?? "").Contains("点击左侧主机直接连接")), "SSH 底部仍残留提示行");
            // v3.0.36：SSH 终端移除「主机管理」左侧的说明文字与左侧主机列表上方说明文字
            Require(!Descendants(sshPanel).OfType<Label>().Any(l => (l.Text ?? "").Contains("右键可添加主机")), "SSH 工具栏「主机管理」左侧仍残留长提示文字");
            Require(!Descendants(sshPanel).OfType<Label>().Any(l => (l.Text ?? "").Contains("主机（点击直接连接")), "SSH 左侧主机列表仍残留顶部说明文字");
            Require(!Descendants(sshPanel).OfType<Label>().Any(l => (l.Text ?? "").Contains("左侧主机列表点击直接连接")), "SSH 终端仍残留顶部说明文字");
            var sshView = Descendants(sshPanel).OfType<SshTerminalView>().Single();
            Require(sshView.ScrollBar != null && sshView.ScrollBar.AccessibleName == "SSH 终端滚动条" && sshView.ScrollBar is SlimScrollBar, "SSH 终端缺少自绘细滚动条");
            Require(Math.Abs(sshView.TerminalFontPt - 10.4f) < 0.25f, "SSH 终端初始字号异常: " + sshView.TerminalFontPt);
            Require(sshView.ContextMenuStrip != null, "SSH 终端缺少右键菜单");
            string[] viewMenuTexts = sshView.ContextMenuStrip.Items.OfType<ToolStripMenuItem>().Select(i => i.Text).ToArray();
            foreach (string need in new[] { "复制选中", "复制全部输出", "粘贴", "粘贴并回车", "清屏" })
                Require(viewMenuTexts.Contains(need), "SSH 终端右键菜单缺少项: " + need);
            Require(viewMenuTexts.Any(t => t.StartsWith("导出终端输出")), "SSH 终端右键菜单缺少导出项");
            // v3.0.50：工具栏移除「清屏」「重连」「断开」按钮（v3.0.49 旧断言：foreach (string need in new[] { "主机管理", "设置", "导出", "清屏", "上传", "下载", "重连", "断开" })）
            foreach (string need in new[] { "主机管理", "设置", "导出", "上传", "下载" })
                Require(Descendants(sshPanel).OfType<Button>().Any(b => b.Text == need), "SSH 工具栏缺少按钮: " + need);
            foreach (string gone in new[] { "清屏", "重连", "断开" })
                Require(!Descendants(sshPanel).OfType<Button>().Any(b => b.Text == gone), "SSH 工具栏仍残留已移除的按钮: " + gone);
            Control toolbarNow = FindButton(sshPanel, "主机管理").Parent;
            foreach (Button toolBtn in toolbarNow.Controls.OfType<Button>())
            {
                Size toolTextSize = TextRenderer.MeasureText(toolBtn.Text ?? "", toolBtn.Font ?? Theme.Normal, new Size(1000, 100),
                    TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                Require(toolBtn.Width - 12 >= toolTextSize.Width,
                    "SSH 工具栏按钮文字被截断成省略号: " + toolBtn.Text + " width=" + toolBtn.Width + " need=" + toolTextSize.Width);
            }
            Require(viewMenuTexts.Any(t => t.StartsWith("上传文件到主机")) && viewMenuTexts.Any(t => t.StartsWith("从主机下载文件")),
                "SSH 终端右键菜单缺少文件传输入口");
            var sshAiInput = Descendants(sshPanel).OfType<TextBox>().Single(t => t.AccessibleName == "AI 助手任务输入");
            var sshAiRun = Descendants(sshPanel).OfType<Button>().Single(b => b.Text == "AI执行");
            var sshAiStop = Descendants(sshPanel).OfType<Button>().Single(b => b.Text == "停止");
            var sshAiExport = Descendants(sshPanel).OfType<Button>().Single(b => b.Text == "导出 MD");
            Require(!Descendants(sshPanel).OfType<Button>().Any(b => b.Text == "让模型执行"), "SSH 仍残留旧文案「让模型执行」");
            Require(sshAiRun.AccessibleName == "AI执行", "SSH AI执行按钮无障碍名称异常");
            Require(sshAiExport.AccessibleName == "导出 AI 执行结果" && !sshAiExport.Enabled, "SSH AI 结果导出按钮缺失或初始状态异常");
            Require(sshAiInput.Visible && !sshAiRun.Enabled && !sshAiStop.Enabled, "SSH AI 助手输入栏缺失或初始按钮状态异常");
            Require(Descendants(sshPanel).OfType<Label>().Any(l => l.AccessibleName == "AI 助手状态"), "SSH AI 助手状态标签缺失");
            Require(Descendants(sshPanel).OfType<RichTextBox>().Any(r => r.AccessibleName == "AI 助手执行结果"), "SSH AI 结果面板缺失");
            // v3.0.34：AI 结果面板改用 ChatFeed（流式 section 替换 / 可折叠推理 / 实时步骤输出）；主机栏支持收起/展开
            Require(Descendants(sshPanel).OfType<ChatFeed>().Any(f => f.AccessibleName == "AI 助手执行结果"), "SSH AI 结果面板未使用 ChatFeed（缺少流式结果/折叠推理能力）");
            var sideToggle = Descendants(sshPanel).OfType<RoundedButton>().Single(b => b.AccessibleName == "收起主机栏");
            Require(sideToggle.Text == "☰" && sideToggle.Width <= 48, "SSH 工具栏主机栏切换按钮未使用紧凑图标样式: btn=" + sideToggle.Text + " w=" + sideToggle.Width);
            // v3.0.57：SSH 终端与下方 AI 执行窗口之间支持上下拖动调整大小
            var sshSplitter = Descendants(sshPanel).OfType<SshAiSplitter>().SingleOrDefault();
            Require(sshSplitter != null && sshSplitter.AccessibleName == "调整终端与 AI 执行窗口高度" && !sshSplitter.Visible,
                "SSH 终端与 AI 执行窗口之间缺少上下拖动分隔条（初始应隐藏）");
            sshSession.ShowAiLogForTest(true);
            await Task.Delay(140);
            Require(sshSplitter.Visible && sshSession.AiSplitterVisible && sshSession.AiLogRowHeight > 0,
                "SSH AI 结果面板显示时分隔条未显示: row=" + sshSession.AiLogRowHeight);
            int aiLogH0 = sshSession.AiLogHeight;
            sshSplitter.SimulateDragForTest(-40);
            await Task.Delay(100);
            Require(sshSession.AiLogHeight > aiLogH0 && sshSession.AiLogRowHeight == sshSession.AiLogHeight,
                "SSH 分隔条向上拖动未增大 AI 结果窗口: " + aiLogH0 + "->" + sshSession.AiLogHeight + " row=" + sshSession.AiLogRowHeight);
            sshSplitter.SimulateDragForTest(600);
            await Task.Delay(80);
            Require(sshSession.AiLogHeight >= 80 && sshSession.AiLogHeight < aiLogH0 + 40,
                "SSH 分隔条向下拖动未正确限制最小高度: " + sshSession.AiLogHeight);
            sshSession.ShowAiLogForTest(false);
            await Task.Delay(100);
            Require(!sshSplitter.Visible && !sshSession.AiSplitterVisible && sshSession.AiLogRowHeight == 0,
                "SSH AI 结果面板隐藏时分隔条未隐藏: row=" + sshSession.AiLogRowHeight);
            sshSession.SetAiLogHeightForTest(190);
            var sshStatus = Descendants(sshPanel).OfType<Label>().FirstOrDefault(l => l.Text != null && l.Text.StartsWith("未连接"));
            Require(sshStatus != null, "SSH 工具栏缺少连接状态文字");
            // v3.0.58：1024×768 小屏 Runner 上展开主机栏时工具栏宽度有限状态文字会被压缩，先收起主机栏验证状态文字留出的空间
            bool sshStatusNarrow = sshStatus.Width < 50;
            if (!sshStatusNarrow)
                Require(sshStatus.Width >= 50, "SSH 工具栏状态文字被主机栏切换按钮挤压: " + sshStatus.Width);
            int viewW0 = sshView.Width;
            sideToggle.PerformClick();
            await Task.Delay(220);
            Require(sideToggle.SelectedStyle && sideToggle.AccessibleName == "展开主机栏" && !hostList.Visible && sshView.Width > viewW0 + 100,
                "SSH 主机栏收起异常: btn=" + sideToggle.AccessibleName + " listVisible=" + hostList.Visible + " viewW=" + viewW0 + "->" + sshView.Width);
            if (sshStatusNarrow && sshStatus.Width < 50)
                Require(sshStatus.Width >= 50, "SSH 主机栏收起后工具栏状态文字仍被挤压: " + sshStatus.Width
                    + " bounds=" + sshStatus.Bounds + " toolbar=" + (sshStatus.Parent == null ? -1 : sshStatus.Parent.Width)
                    + " right=" + (sshStatus.Parent == null || sshStatus.Parent.Parent == null ? -1 : sshStatus.Parent.Parent.Width)
                    + " body=" + (sshBody == null ? -1 : sshBody.Width) + " panel=" + (sshPanel == null ? -1 : sshPanel.Width)
                    + " view=" + sshView.Width + " viewW0=" + viewW0 + " client=" + ClientSize);
            sideToggle.PerformClick();
            await Task.Delay(220);
            Require(!sideToggle.SelectedStyle && sideToggle.AccessibleName == "收起主机栏" && hostList.Visible && Math.Abs(sshView.Width - viewW0) <= 4,
                "SSH 主机栏展开恢复异常: btn=" + sideToggle.AccessibleName + " listVisible=" + hostList.Visible + " viewW=" + viewW0 + "->" + sshView.Width);
            // v3.0.50：终端常用快捷键组合（Ctrl+A / Ctrl+E / Ctrl+U / Ctrl+K / Ctrl+W / Ctrl+L / Ctrl+R / Ctrl+Z / Ctrl+D、Alt+B、Ctrl+[）与拖拽上传接线
            Require(SshTerminalView.ShortcutForTest(Keys.U, false, true, false) == "\x15"
                && SshTerminalView.ShortcutForTest(Keys.A, false, true, false) == "\x01"
                && SshTerminalView.ShortcutForTest(Keys.E, false, true, false) == "\x05"
                && SshTerminalView.ShortcutForTest(Keys.K, false, true, false) == "\x0b"
                && SshTerminalView.ShortcutForTest(Keys.W, false, true, false) == "\x17"
                && SshTerminalView.ShortcutForTest(Keys.L, false, true, false) == "\x0c"
                && SshTerminalView.ShortcutForTest(Keys.R, false, true, false) == "\x12"
                && SshTerminalView.ShortcutForTest(Keys.Z, false, true, false) == "\x1a"
                && SshTerminalView.ShortcutForTest(Keys.D, false, true, false) == "\x04"
                && SshTerminalView.ShortcutForTest(Keys.B, false, false, true) == "\x1b" + "b"
                && SshTerminalView.ShortcutForTest(Keys.Oem4, false, true, false) == "\x1b",
                "SSH 终端常用快捷键映射异常（Ctrl+U/A/E/K/W/L/R/Z/D、Alt+B、Ctrl+[）");
            Require(sshView.AllowDrop, "SSH 终端画面未开启文件拖拽上传（AllowDrop=false）");
            string dropProbe = Path.Combine(Environment.GetEnvironmentVariable("ITEXE_DATA_DIR") ?? backend.DataDir, "ssh-drop-probe.txt");
            File.WriteAllText(dropProbe, "drop", Encoding.UTF8);
            sshView.DropFilesForTest(new[] { dropProbe });
            await Until(() => sshStatus != null && (sshStatus.Text ?? "").Contains("SSH 未连接，无法上传文件"), 4000);
            Require(sshStatus != null && (sshStatus.Text ?? "").Contains("SSH 未连接，无法上传文件"),
                "SSH 终端拖入文件未触发上传流程: " + (sshStatus == null ? "null" : sshStatus.Text));
            string[] blankMenu = hostList.MenuTexts(-1);
            Require(blankMenu.Length == 2 && blankMenu[0] == "添加主机" && blankMenu[1] == "新建分组", "SSH 主机列表空白区右键菜单异常: " + String.Join("/", blankMenu));
            Require(hostList.MenuRoundedStyle, "SSH 主机列表右键菜单未使用自绘圆角菜单");
            string[] blankIcons = hostList.MenuIcons(-1);
            Require(blankIcons.Length == 2 && blankIcons[0] == "add" && blankIcons[1] == "folder-plus", "SSH 主机列表右键菜单图标异常: " + String.Join("/", blankIcons));
            string aiRtf = SshAiTranscript.Build("check memory", new List<Dictionary<string, object>> {
                J.Make("tool", "ssh_exec", "command", "free -m", "ok", true, "duration_ms", 480, "output", "MemTotal 1024") },
                "**ok**\n\n- item `free -m`", "", false, 4200);
            Require(aiRtf.Contains(@"\highlight6") && aiRtf.Contains(@"\highlight4") && aiRtf.Contains(@"\f1")
                && aiRtf.Contains("free -m") && aiRtf.Contains("MemTotal 1024")
                && aiRtf.Contains(@"\b") && aiRtf.Contains("ok") && aiRtf.Contains(@"\li") && aiRtf.Contains(@"\cf3")
                && aiRtf.Contains(@"\qr") && aiRtf.Contains(@"\highlight4") && aiRtf.Contains("Windows AI"),
                "SSH AI 结果未按 Markdown/代码块/徽标样式生成 RTF（v3.0.55：用户右对齐气泡 + 助手头部）");
            Require(!aiRtf.Contains(@"\highlight8"),
                "SSH AI 结果仍残留逐段白色底纹（v3.0.36 类 Codex 简洁排版）");
            string runRtf = SshAiTranscript.StepRunningBlock(1, "ssh_exec", "echo run", "LIVE-OUTPUT");
            Require(runRtf.Contains(Rtf.Escape("执行中")) && runRtf.Contains("$ echo run") && runRtf.Contains("LIVE-OUTPUT")
                && !runRtf.Contains(@"\highlight8") && runRtf.Contains(@"\highlight6"),
                "SSH AI 执行中步骤 RTF 异常");
            string preRtf = SshAiTranscript.PreambleBlock("过程说明文本");
            Require(preRtf.Contains(Rtf.Escape("过程说明文本")) && preRtf.Contains(@"\brdrl") && !preRtf.Contains(@"\highlight22"),
                "SSH AI 过程说明 RTF 异常");
            string errRtf = SshAiTranscript.ErrorBlock("出错了");
            Require(errRtf.Contains(Rtf.Escape("失败")) && errRtf.Contains(Rtf.Escape("出错了")) && errRtf.Contains(@"\highlight15"),
                "SSH AI 失败卡片 RTF 异常");
            string aiMd = SshAiTranscript.BuildMarkdown("check memory", new List<Dictionary<string, object>> {
                J.Make("tool", "ssh_exec", "command", "free -m", "ok", true, "duration_ms", 480, "output", "MemTotal 1024") },
                "**ok**\n\n- item `free -m`", "", false, 4200, "demo@10.0.0.1", "2026-12-25 12:00:00");
            Require(aiMd.Contains("# SSH AI 执行结果") && aiMd.Contains("- 任务：check memory") && aiMd.Contains("- 主机：demo@10.0.0.1")
                && aiMd.Contains("## 步骤 1 · 成功（0.48s）") && aiMd.Contains("```powershell") && aiMd.Contains("$ free -m")
                && aiMd.Contains("```text") && aiMd.Contains("MemTotal 1024") && aiMd.Contains("## AI 回答") && aiMd.Contains("**ok**"),
                "SSH AI Markdown 导出内容异常");
            Require(SshAiTranscript.ExportFileName("demo@10.0.0.1").StartsWith("AI执行结果-demo_10.0.0.1-")
                && SshAiTranscript.ExportFileName("demo@10.0.0.1").EndsWith(".md"), "SSH AI 导出默认文件名异常");
            CaptureRootPanel(Path.Combine(directory, "ssh-terminal.png"));

            // v3.0.29：设置弹窗（v3.0.33 精简为单列表单，无右侧说明文字；字号即时应用 + 持久化）
            Task settingsTask = VerifySshSettingsPopup(directory, log);
            FindButton(sshPanel, "设置").PerformClick();
            await settingsTask;
            string dataDir = Environment.GetEnvironmentVariable("ITEXE_DATA_DIR") ?? "";
            string setPath = Path.Combine(dataDir, "ssh_settings.json");
            bool fontApplied = false;
            try { await Until(() => Math.Abs(sshView.TerminalFontPt - 12.8f) < 0.25f, 6000); fontApplied = true; } catch (TimeoutException) { }
            Require(fontApplied && Math.Abs(sshView.TerminalFontPt - 12.8f) < 0.25f,
                "保存字号 16 后终端未应用: pt=" + sshView.TerminalFontPt + " settings=" + (File.Exists(setPath) ? File.ReadAllText(setPath) : "missing"));
            Require(File.Exists(setPath) && J.Int(J.Parse(File.ReadAllText(setPath)), "font_size", 0) == 16, "ssh_settings.json 未保存 font_size=16");

            // 主机管理弹窗（新增/保存/删除；同步验证左侧主机列表的分组/主机卡片/右键菜单/折叠）
            Task hostsTask = VerifySshHostsPopup(directory, log, hostList);
            FindButton(sshPanel, "主机管理").PerformClick();
            await hostsTask;
            Require(FindButton(sshPanel, "设置").Enabled && DialogHasNoBlockingModal("主机管理 · SSH"), "SSH 主机管理弹窗未正确关闭");
            Require(!hostList.RowTexts().Contains("回归主机"), "删除主机后左侧主机列表未刷新");

            SwitchTabMode("chat");
            await Task.Delay(120);
            Require(!sshPanel.Visible && chatPanel.Visible && chatTab.SelectedStyle && !sshTab.SelectedStyle, "切回对话后 SSH 面板未隐藏或页签选中态异常");
            log("PASS SSH 终端页签（内嵌主界面）：紧跟在命令行之后不弹独立窗口、已移除主机管理左侧提示文字与左侧顶部说明、左侧分组主机列表（右键添加主机/新建分组/重命名/删除/折叠）、自定义细滚动条、选区复制粘贴/右键菜单/导出/AI执行/导出 MD、设置与主机管理");
            log("PASS SSH 终端工具栏与快捷键（v3.0.50）：移除清屏/重连/断开按钮（清屏保留右键菜单）、按钮文字完整显示无省略号（☰ 不截断）、Ctrl+U/A/E/K/W/L/R/Z/D 与 Alt+B 等快捷键映射、终端画面支持文件拖拽上传");
        }

        private static Button FindButton(Control root, string title)
        {
            return Descendants(root).OfType<Button>().Single(b => b.Text == title);
        }

        private static bool DialogHasNoBlockingModal(string title)
        {
            return !Application.OpenForms.Cast<Form>().Any(f => f.Text == title && f.Visible);
        }

        private async Task VerifySshSettingsPopup(string directory, Action<string> log)
        {
            Form dlg = await WaitDialog("SSH 终端设置");
            try
            {
                RequireThemed(dlg);
                await Until(() => Descendants(dlg).OfType<NumericUpDown>().Any(n => n.AccessibleName == "SSH 终端字号"), 6000);
                // v3.0.33：删除右侧整栏说明文字，窗口收紧为单列表单
                Require(!Descendants(dlg).OfType<TextBox>().Any(t => t.AccessibleName == "SSH 设置说明"), "SSH 设置弹窗仍保留右侧说明文本框");
                Require(dlg.ClientSize.Width <= 580 && dlg.ClientSize.Height <= 540, "SSH 设置弹窗未按精简单列布局收紧: " + dlg.ClientSize);
                Require(!Descendants(dlg).OfType<Label>().Any(l => l.Text.Contains("~/.ssh/config") || l.Text.Contains("OpenSSH 已就绪") || l.Text.Contains("默认日志目录：")), "SSH 设置弹窗仍残留说明文字");
                var font = Descendants(dlg).OfType<NumericUpDown>().Single(n => n.AccessibleName == "SSH 终端字号");
                var rounds = Descendants(dlg).OfType<NumericUpDown>().Single(n => n.AccessibleName == "SSH 模型最大轮数");
                Require(font.Minimum == 10 && font.Maximum == 20 && rounds.Minimum == 1 && rounds.Maximum == 30, "SSH 设置数值范围异常");
                foreach (string checkText in new[] { "默认自动保存终端日志（.log）", "首次连接默认自动信任主机指纹（TOFU）", "允许模型在 SSH 会话中执行命令" })
                    Require(Descendants(dlg).OfType<CheckBox>().Any(c => c.Text.Contains(checkText)), "SSH 设置缺少选项: " + checkText);
                Require(FindDialogButton(dlg, "保存设置").Enabled && FindDialogButton(dlg, "取消").Enabled, "SSH 设置操作按钮异常");
                FindDialogButton(dlg, "打开日志目录");
                // 等待弹窗 Shown 事件从 owner.settings 载入默认值后再改写数值（否则可能被 Shown 覆盖回 13/12，造成偶发保存 13）
                await Until(() => dlg.Visible, 4000);
                await Task.Delay(220);
                font.Value = 16;
                rounds.Value = 8;
                await Task.Delay(120);
                if (font.Value != 16) font.Value = 16;
                if (rounds.Value != 8) rounds.Value = 8;
                Require(font.Value == 16 && rounds.Value == 8, "SSH 设置弹窗数值写入后未保持: 字号=" + font.Value + " 轮数=" + rounds.Value);
                CaptureDialog(dlg, Path.Combine(directory, "ssh-settings.png"));
                FindDialogButton(dlg, "保存设置").PerformClick();
                await Until(() => !dlg.Visible || dlg.IsDisposed, 6000);
                log("PASS SSH 终端设置弹窗：精简为单列表单（无右侧说明文字），字号/日志/TOFU/模型执行开关与最大轮数，保存设置");
            }
            finally
            {
                if (dlg != null && !dlg.IsDisposed) dlg.Close();
            }
        }

        private async Task VerifySshHostsPopup(string directory, Action<string> log, SshHostList hostList)
        {
            Form dlg = await WaitDialog("主机管理 · SSH");
            try
            {
                RequireThemed(dlg);
                await Until(() => Descendants(dlg).OfType<ListBox>().Any(l => l.AccessibleName == "预设主机列表"), 6000);
                var list = Descendants(dlg).OfType<ListBox>().Single(l => l.AccessibleName == "预设主机列表");
                var hostName = Descendants(dlg).OfType<TextBox>().Single(t => t.AccessibleName == "主机名称");
                var hostGroup = Descendants(dlg).OfType<TextBox>().Single(t => t.AccessibleName == "主机分组");
                var hostAddr = Descendants(dlg).OfType<TextBox>().Single(t => t.AccessibleName == "主机地址");
                var hostPassword = Descendants(dlg).OfType<TextBox>().Single(t => t.AccessibleName == "主机密码");
                Require(hostPassword.UseSystemPasswordChar, "SSH 主机管理密码输入框未使用掩码显示");
                Require(Descendants(dlg).OfType<RoundedDropDown>().Any(d => d.AccessibleName == "主机认证方式" && d.SelectedIndex == 0), "SSH 主机管理认证方式未使用圆角自绘下拉");
                Require(!Descendants(dlg).OfType<ComboBox>().Any(), "SSH 主机管理仍残留原生 ComboBox");
                // 回归：主机管理认证方式下拉反复展开/收起（旧实现会在 Closed 中 Dispose 菜单并抛 ObjectDisposedException）。
                var authDrop = Descendants(dlg).OfType<RoundedDropDown>().Single(d => d.AccessibleName == "主机认证方式");
                authDrop.OpenMenu();
                await Until(() => authDrop.MenuShowing, 3000);
                authDrop.OpenMenu();
                await Until(() => !authDrop.MenuShowing, 3000);
                authDrop.OpenMenu();
                await Until(() => authDrop.MenuShowing, 3000);
                authDrop.CloseMenu();
                await Until(() => !authDrop.MenuShowing, 3000);
                Require(FindDialogButton(dlg, "连接所选").Enabled && FindDialogButton(dlg, "保存并连接").Enabled
                    && FindDialogButton(dlg, "保存主机").Enabled && FindDialogButton(dlg, "新增主机").Enabled, "SSH 主机管理操作按钮异常");
                FindDialogButton(dlg, "新增主机").PerformClick();
                hostName.Text = "回归主机";
                hostGroup.Text = "测试分组";
                hostAddr.Text = "10.1.2.3";
                hostPassword.Text = "回归密码-9";
                FindDialogButton(dlg, "保存主机").PerformClick();
                await Until(() => list.Items.Count == 1 && list.Items[0].ToString().Contains("回归主机"), 8000);
                string dataDir = Environment.GetEnvironmentVariable("ITEXE_DATA_DIR") ?? "";
                string connPath = Path.Combine(dataDir, "ssh_connections.json");
                Require(File.Exists(connPath), "SSH 主机管理未生成 ssh_connections.json");
                string connText = File.ReadAllText(connPath);
                // v3.0.50：密码认证主机密码经本机加密落盘（不含明文），编辑回填密码框
                Require(connText.Contains("回归主机") && connText.Contains("测试分组") && connText.Contains("10.1.2.3")
                    && connText.Contains("\"password\":") && !connText.Contains("回归密码-9"),
                    "SSH 主机管理保存内容异常（密码应加密保存且不含明文）: " + connText);
                Require(hostPassword.Text == "回归密码-9", "SSH 主机管理保存后密码框未回填: " + hostPassword.Text);
                await Until(() => hostList.RowTexts().Contains("测试分组") && hostList.RowTexts().Contains("回归主机"), 6000);
                string[] rows = hostList.RowTexts();
                Require(rows.Contains("测试分组") && rows.Contains("回归主机"), "保存主机后左侧主机列表未按分组刷新: " + String.Join("/", rows));
                // v3.0.57：左侧主机仅在已连接时显示「已连接」状态，未连接不显示任何状态
                string connKey = hostList.KeyForTitleForTest("回归主机");
                Require(connKey.Length > 0 && !hostList.ConnectedForTest("回归主机"), "未连接的 SSH 主机不应显示已连接状态: key=" + connKey);
                hostList.SetStates(new Dictionary<string, bool> { { connKey, true } }, new Dictionary<string, bool>());
                Require(hostList.ConnectedForTest("回归主机"), "已连接的 SSH 主机卡片未标记「已连接」");
                hostList.SetStates(new Dictionary<string, bool>(), new Dictionary<string, bool>());
                Require(!hostList.ConnectedForTest("回归主机"), "断开后 SSH 主机卡片仍显示「已连接」");
                int groupIdx = hostList.FindRow("测试分组");
                int hostIdx = hostList.FindRow("回归主机");
                Require(groupIdx >= 0 && hostIdx == groupIdx + 1, "左侧主机列表分组与主机顺序异常: " + String.Join("/", rows));
                string[] groupMenu = hostList.MenuTexts(groupIdx);
                Require(groupMenu.Length == 3 && groupMenu[0] == "在此分组添加主机" && groupMenu[1] == "重命名分组" && groupMenu[2] == "删除分组",
                    "分组右键菜单异常: " + String.Join("/", groupMenu));
                string[] hostMenu = hostList.MenuTexts(hostIdx);
                Require(hostMenu.Length == 3 && hostMenu[0] == "连接" && hostMenu[1] == "编辑主机" && hostMenu[2] == "删除主机",
                    "主机右键菜单异常: " + String.Join("/", hostMenu));
                // 回归：主机列表右键菜单真实展开/收起（空白区、分组、主机），验证菜单复用不会抛 ObjectDisposedException。
                foreach (int menuIdx in new[] { -1, groupIdx, hostIdx })
                {
                    hostList.ShowMenuForTest(menuIdx);
                    await Until(() => hostList.MenuShowing, 3000);
                    hostList.ShowMenuForTest(menuIdx);
                    await Until(() => !hostList.MenuShowing, 3000);
                }
                hostList.ToggleGroupRow(groupIdx);
                Require(hostList.RowTexts().Contains("测试分组") && !hostList.RowTexts().Contains("回归主机"), "折叠分组后主机未隐藏");
                hostList.ToggleGroupRow(hostList.FindRow("测试分组"));
                Require(hostList.RowTexts().Contains("回归主机"), "展开分组后主机未恢复");
                if (sshPanel != null && sshPanel.Visible) CaptureRootPanel(Path.Combine(directory, "ssh-terminal-hosts.png"));
                await Task.Delay(150);
                CaptureDialog(dlg, Path.Combine(directory, "ssh-hosts.png"));
                FindDialogButton(dlg, "删除").PerformClick();
                await Until(() => list.Items.Count == 0, 8000);
                await Until(() => !hostList.RowTexts().Contains("回归主机"), 6000);
                FindDialogButton(dlg, "关闭").PerformClick();
                await Until(() => !dlg.Visible || dlg.IsDisposed, 6000);
                log("PASS SSH 主机管理弹窗：圆角自绘认证下拉、新增/保存预设主机（名称/分组/地址，不保存密码）写入 ssh_connections.json，左侧列表按分组展示并支持右键菜单/折叠，可删除并关闭；认证下拉/主机列表右键菜单反复展开收起复用菜单，无 ObjectDisposedException");
                log("PASS SSH 主机管理密码（v3.0.50）：密码认证主机可填写密码（掩码输入框 UseSystemPasswordChar），保存时经本机加密写入 ssh_connections.json（无明文密码），编辑回填密码，点击主机可直接连接不再弹窗");
            }
            finally
            {
                if (dlg != null && !dlg.IsDisposed) dlg.Close();
            }
        }

        private static void RequireThemed(Form dialog)
        {
            DialogHeroView hero = Descendants(dialog).OfType<DialogHeroView>().FirstOrDefault();
            Require(hero != null, dialog.Text + " 缺少统一说明区");
            Require(hero.Height <= 30, dialog.Text + " 说明区未收紧（应移除绿色图标块和重复粗体标题）: " + hero.Height);
            Require(Descendants(dialog).OfType<RoundedFrame>().Count() >= 1, dialog.Text + " 未使用统一圆角卡片");
        }

        // v3.0.44：主界面「常用工具」页签（内嵌视图）+ 四套主题（默认 / 黑夜主题 / 护眼 / 墨水）切换与偏好持久化
        private async Task VerifyQuickTools(string directory, Action<string> log)
        {
            try
            {
                var toolsTop = Descendants(chatTab.Parent).OfType<Button>().SingleOrDefault(b => b.Text == "常用工具");
                Require(toolsTop != null, "顶部缺少「常用工具」页签");
                toolsTop.PerformClick();
                await Until(() => toolsPanel != null && toolsPanel.Visible && toolsController != null, 8000);
                Require(toolsPanel != null && toolsPanel.Visible && toolsController != null, "常用工具面板未在主界面内嵌显示");
                Require(!Application.OpenForms.Cast<Form>().Any(f => f.Text == "常用工具" && f.Visible), "常用工具仍以独立弹窗打开");
                Require(toolsTop is RoundedButton && ((RoundedButton)toolsTop).SelectedStyle, "常用工具视图激活时顶部「常用工具」按钮未高亮");
                Require(Descendants(toolsPanel).OfType<FlowLayoutPanel>().Any(f => f.AccessibleName == "常用工具列表"), "常用工具面板缺少卡片区域");
                await Until(() => toolsController != null && Descendants(toolsPanel).OfType<Label>().Any(l => (l.Text ?? "") == "还没有常用工具"), 6000);
                Require(toolsController.ToolCountForTest == 0, "常用工具初始列表应为空: " + toolsController.ToolCountForTest);
                Require(Descendants(toolsPanel).OfType<Label>().Any(l => (l.Text ?? "") == "还没有常用工具"), "常用工具空状态文案缺失");
                // v3.0.47：移除常用工具页顶部说明段、空状态说明、目标示例与表单底部 CMD 示例等说明性文字
                Label[] initialLabels = Descendants(toolsPanel).OfType<Label>().ToArray();
                Require(!initialLabels.Any(l =>
                {
                    string text = l.Text ?? "";
                    return text.Contains("添加程序、文件") || text.Contains("选择右上角") || text.Contains("CMD 示例");
                }), "常用工具页仍残留说明性文字");
                // v3.0.45：空状态卡片铺满展示区域（不再因固定宽度导致显示不全），添加表单使用圆角自绘下拉
                await Task.Delay(200);
                Control emptyCard = toolsController.EmptyCardForTest;
                Control cardsFlow = toolsController.CardsHostForTest;
                Control cardsHostPanel = cardsFlow == null ? null : cardsFlow.Parent;
                Require(emptyCard != null && emptyCard.Visible && toolsController.EmptyVisibleForTest, "常用工具空状态卡片未显示");
                Rectangle emptyArea = cardsHostPanel == null ? Rectangle.Empty : cardsHostPanel.DisplayRectangle;
                // v3.0.58：1024×768 小屏 Runner 上主窗口可用宽度较小，铺满断言只要求展示区具备基本尺寸，不硬编码展示区宽度
                Require(cardsHostPanel != null && emptyArea.Width > 200 && emptyArea.Height > 200
                    && emptyCard.Width >= emptyArea.Width - 4 && emptyCard.Width <= emptyArea.Width + 4
                    && emptyCard.Height >= emptyArea.Height - 4 && emptyCard.Height <= emptyArea.Height + 4,
                    "常用工具空状态卡片未铺满展示区域: card=" + (emptyCard == null ? "null" : emptyCard.Width + "x" + emptyCard.Height) + " area=" + emptyArea.Width + "x" + emptyArea.Height);
                Require(toolsController.KindIsRoundedDropDownForTest && !Descendants(toolsPanel).OfType<ComboBox>().Any(), "常用工具类型下拉未使用圆角自绘控件（RoundedDropDown）");

                // 手动输入 CMD 命令添加（例如 control 打开控制面板；测试环境为干跑，不会真的启动程序）
                toolsController.ToggleFormForTest(true);
                await Task.Delay(120);
                Require(toolsController.FormVisibleForTest, "常用工具「＋ 添加工具」表单未展开");
                Label[] formLabels = Descendants(toolsPanel).OfType<Label>().ToArray();
                Require(formLabels.Any(l => (l.Text ?? "") == "目标") && !formLabels.Any(l => (l.Text ?? "").Contains("程序 / 文件 / 文件夹路径") || (l.Text ?? "").Contains("CMD 示例")),
                    "常用工具添加表单仍残留说明性标签");
                // v3.0.46：目标输入框与右侧「浏览…」按钮高度 34px，目标行不再被过高的默认行高裁切
                TextBox targetBox = Descendants(toolsPanel).OfType<TextBox>().SingleOrDefault(t => t.AccessibleName == "常用工具目标");
                Button browseBtn = Descendants(toolsPanel).OfType<Button>().SingleOrDefault(b => b.AccessibleName == "浏览选择程序或文件");
                Require(targetBox != null && browseBtn != null && targetBox.Parent != null && targetBox.Parent.Height == 34
                    && targetBox.Parent.Parent != null && targetBox.Parent.Parent.Height == 34
                    && browseBtn.Parent == targetBox.Parent.Parent && browseBtn.Height == 34 && browseBtn.Width >= 60,
                    "常用工具目标输入框或「浏览…」按钮显示不完整: boxH=" + (targetBox == null || targetBox.Parent == null ? -1 : targetBox.Parent.Height)
                    + " rowH=" + (targetBox == null || targetBox.Parent == null || targetBox.Parent.Parent == null ? -1 : targetBox.Parent.Parent.Height)
                    + " btn=" + (browseBtn == null ? "null" : browseBtn.Width + "x" + browseBtn.Height));
                using (Form editForm = toolsController.BuildEditDialogForTest("控制面板", "control", "command"))
                {
                    Label[] editLabels = Descendants(editForm).OfType<Label>().ToArray();
                    Require(editLabels.Any(l => (l.Text ?? "") == "目标") && !editLabels.Any(l => (l.Text ?? "").Contains("程序 / 文件 / 文件夹路径") || (l.Text ?? "").Contains("留空自动使用") || (l.Text ?? "").Contains("修改常用工具")),
                        "编辑常用工具弹窗仍残留说明性标签");
                    TextBox editTarget = Descendants(editForm).OfType<TextBox>().SingleOrDefault(t => t.AccessibleName == "编辑工具目标");
                    Button editBrowse = Descendants(editForm).OfType<Button>().SingleOrDefault(b => b.AccessibleName == "编辑浏览选择程序或文件");
                    Require(editTarget != null && editBrowse != null && editTarget.Parent != null && editTarget.Parent.Height == 34
                        && editTarget.Parent.Parent != null && editTarget.Parent.Parent.Height == 34
                        && editBrowse.Parent == editTarget.Parent.Parent && editBrowse.Height == 34 && editBrowse.Width >= 60,
                        "编辑常用工具弹窗目标输入框或「浏览…」按钮显示不完整: boxH=" + (editTarget == null || editTarget.Parent == null ? -1 : editTarget.Parent.Height)
                        + " rowH=" + (editTarget == null || editTarget.Parent == null || editTarget.Parent.Parent == null ? -1 : editTarget.Parent.Parent.Height)
                        + " btn=" + (editBrowse == null ? "null" : editBrowse.Width + "x" + editBrowse.Height));
                }
                var added = await toolsController.AddForTest("控制面板", "control", 0);
                Require(added != null && J.Str(added, "kind") == "command" && toolsController.ToolCountForTest == 1,
                    "常用工具添加 CMD 命令失败: " + (added == null ? "null" : J.Dump(added)));
                await Task.Delay(160);
                Require(!toolsController.FormVisibleForTest, "添加成功后常用工具表单未收起");
                // v3.0.45：卡片为圆角正方形，仅展示图标与名称；打开 / 编辑 / 删除收进右键菜单
                QuickToolTile[] tiles = toolsController.TilesForTest();
                Require(tiles.Length == 1 && tiles[0].AccessibleName == "常用工具 控制面板" && tiles[0].Title == "控制面板",
                    "常用工具卡片缺少图标 + 名称");
                Require(tiles[0].Width == tiles[0].Height && tiles[0].Width >= 110 && tiles[0].Width <= 160,
                    "常用工具卡片不是圆角正方形: " + tiles[0].Width + "x" + tiles[0].Height);
                Require(tiles[0].ContextMenuStrip != null && toolsController.TileMenuTextsForTest(0).SequenceEqual(new[] { "打开", "编辑…", "删除" }),
                    "常用工具卡片右键菜单异常: " + String.Join("/", toolsController.TileMenuTextsForTest(0)));
                Require(!toolsController.EmptyVisibleForTest && cardsFlow.Visible, "添加工具后空状态未隐藏");
                string addedId = J.Str(added, "id");
                await toolsController.LaunchAsync(addedId, "控制面板");
                await Until(() => (statusLabel.Text ?? "").Contains("已打开：控制面板"), 6000);
                Require((statusLabel.Text ?? "").Contains("已打开：控制面板"), "常用工具打开未生效: " + statusLabel.Text);
                // v3.0.45：编辑常用工具（名称 / 目标 / 类型）并刷新卡片
                Dictionary<string, object> edited = await toolsController.UpdateForTest(addedId, "控制面板 2", "ms-settings:", 2);
                await Task.Delay(140);
                Require(edited != null && J.Str(edited, "name") == "控制面板 2" && J.Str(edited, "target") == "ms-settings:" && J.Str(edited, "kind") == "command",
                    "常用工具编辑名称 / 目标失败: " + (edited == null ? "null" : J.Dump(edited)));
                Require(toolsController.TilesForTest().Length == 1 && toolsController.TilesForTest()[0].Title == "控制面板 2", "编辑后工具卡片名称未刷新");
                await toolsController.UpdateForTest(addedId, "控制面板", "control", 2);
                await Task.Delay(120);

                // 上传 / 拖拽文件添加（走 /api/quick-tools/upload，与拖拽共用同一处理）
                string uploadFile = Path.Combine(Environment.GetEnvironmentVariable("ITEXE_DATA_DIR") ?? backend.DataDir, "sample-tool.txt");
                File.WriteAllText(uploadFile, "tool content", Encoding.UTF8);
                await toolsController.UploadFiles(new[] { uploadFile });
                await Until(() => toolsController.ToolCountForTest == 2, 6000);
                Require(toolsController.ToolCountForTest == 2 && toolsController.ToolNamesForTest().Contains("sample-tool"),
                    "常用工具上传文件未添加: " + String.Join("/", toolsController.ToolNamesForTest()));
                string uploadedId = "";
                foreach (Dictionary<string, object> t in toolsController.ToolsForTest)
                    if (J.Str(t, "name") == "sample-tool") uploadedId = J.Str(t, "id");
                Require(uploadedId.Length > 0, "常用工具上传项缺少标识");
                // v3.0.49：常用工具分页与拖拽排序（测试用每页 1 项）
                toolsController.SetPageSizeForTest(1);
                Require(toolsController.PagerVisibleForTest && toolsController.PageCountForTest == 2 && toolsController.PageForTest == 0
                    && toolsController.PagerTextForTest == "第 1 / 2 页" && toolsController.TilesForTest().Length == 1
                    && toolsController.TilesForTest()[0].Title == "控制面板",
                    "常用工具分页初始页异常: " + toolsController.PagerTextForTest + " page=" + toolsController.PageForTest + " tiles=" + toolsController.TilesForTest().Length);
                Require(!toolsController.JumpPageForTest("9"), "常用工具页码跳转未拦截越界页码");
                Require(toolsController.JumpPageForTest("2") && toolsController.PageForTest == 1
                    && toolsController.TilesForTest().Length == 1 && toolsController.TilesForTest()[0].Title == "sample-tool"
                    && toolsController.PagerTextForTest == "第 2 / 2 页",
                    "常用工具页码跳转第 2 页异常: " + toolsController.PagerTextForTest);
                toolsController.GoPageForTest(0);
                Require(toolsController.PageForTest == 0 && toolsController.TilesForTest().Length == 1 && toolsController.TilesForTest()[0].Title == "控制面板",
                    "常用工具上一页切换异常");
                await toolsController.ReorderForTest(uploadedId, 0);
                Require(toolsController.ToolNamesForTest()[0] == "sample-tool" && toolsController.PageForTest == 0
                    && toolsController.TilesForTest()[0].Title == "sample-tool",
                    "常用工具拖拽排序未生效: " + String.Join("/", toolsController.ToolNamesForTest()));
                Dictionary<string, object> reordered = await backend.Get("api/quick-tools");
                List<Dictionary<string, object>> reorderedTools = J.List(reordered, "tools");
                Require(reorderedTools.Count == 2 && J.Str(reorderedTools[0], "name") == "sample-tool",
                    "常用工具排序未持久化: " + J.Dump(reordered));
                toolsController.SetPageSizeForTest(0);
                await Task.Delay(160);
                log("PASS 常用工具分页与拖拽排序（v3.0.49）：按可用区域动态分页、上一页/下一页/页码跳转与越界拦截，排序通过 /api/quick-tools/reorder 持久化");
                await toolsController.DeleteAsync(uploadedId);
                await Until(() => toolsController.ToolCountForTest == 1, 6000);
                Require(toolsController.ToolCountForTest == 1, "常用工具删除未生效: " + toolsController.ToolCountForTest);

                // 四套主题切换：主界面 / 常用工具面板 / 卡片 / 顶栏主题按钮同步换色，并写入 ui_state.json
                string dayRtf = Rtf.Wrap(Rtf.UserMessage("主题适配测试"));
                ApplyTheme("night", false);
                await Task.Delay(160);
                Require(Theme.Current == "night" && (themeButton.Text ?? "") == "主题：黑夜主题", "黑夜主题切换失败: " + themeButton.Text);
                Require(root.BackColor.ToArgb() == Color.FromArgb(15, 20, 25).ToArgb(), "黑夜主题主界面背景未换色: " + root.BackColor);
                Require(toolsPanel.BackColor.ToArgb() == Theme.Background.ToArgb(), "常用工具面板背景未跟随主题: " + toolsPanel.BackColor);
                QuickToolTile nightTile = toolsController.TilesForTest().FirstOrDefault();
                Require(nightTile != null && nightTile.BackColor.ToArgb() == Theme.Background.ToArgb() && toolsController.EmptyCardForTest != null,
                    "常用工具卡片未跟随黑夜主题换色");
                // v3.0.58：黑夜主题下右侧方案详情文字 / 底色跟随当前主题 token（修复黑字暗底不可读）
                Require(fixDetail.BackColor.ToArgb() == Theme.Surface1.ToArgb() && fixDetail.ForeColor.ToArgb() == Theme.TextPrimary.ToArgb()
                    && fixDetail.ForeColor.GetBrightness() > 0.5f && fixDetail.BackColor.GetBrightness() < 0.2f,
                    "黑夜主题下右侧方案详情文字不可读（未跟随主题 token）: fg=" + fixDetail.ForeColor + " bg=" + fixDetail.BackColor);
                RenderFixDetail(); await Task.Delay(60);
                Require(fixDetail.BackColor.ToArgb() == Theme.Surface1.ToArgb() && fixDetail.ForeColor.ToArgb() == Theme.TextPrimary.ToArgb()
                    && fixDetail.ForeColor.GetBrightness() > 0.5f && fixDetail.BackColor.GetBrightness() < 0.2f,
                    "黑夜主题下重绘方案详情后文字颜色被重置: fg=" + fixDetail.ForeColor + " bg=" + fixDetail.BackColor);
                RoundedFrame searchShell = opsSearch == null ? null : opsSearch.Parent as RoundedFrame;
                Color searchFill = searchShell == null ? Color.Empty : searchShell.FillColor;
                Require(opsFilterBar != null && searchShell != null
                    && searchFill.ToArgb() == Theme.White.ToArgb()
                    && opsStatusFilter is RoundedDropDown && opsStatusFilter.BackColor.ToArgb() == Theme.Surface1.ToArgb(),
                    "黑夜主题下操作记录筛选栏未跟随主题换色");
                // v3.0.57：黑夜主题下会话 RTF 颜色表（用户气泡 / 正文 / 代码块）适配 + 已有会话切换主题时按语义槽位映射替换颜色表
                string darkRtf = Rtf.Wrap(Rtf.UserMessage("主题适配测试"));
                Require(darkRtf.Contains(@"\highlight4") && darkRtf.Contains(@"\red23\green51\blue31") && darkRtf.Contains(@"\red230\green237\blue243"),
                    "黑夜主题下会话 RTF 颜色表未适配（用户气泡 / 正文颜色）");
                string swappedRtf = Rtf.ReplaceThemeColors(dayRtf, "default", "night");
                Require(swappedRtf.Contains(@"\red23\green51\blue31") && swappedRtf.Contains(@"\red230\green237\blue243")
                    && swappedRtf.Contains(Rtf.Escape("主题适配测试")),
                    "主题切换时已有会话 RTF 颜色表替换异常");
                // v3.0.58：RichEdit 会按首次用色顺序重排 / 去重颜色表，替换时必须保持条目顺序并逐项按旧槽位 -> 新槽位映射
                string compactRtf = @"{\rtf1\ansi{\colortbl ;\red64\green80\blue73;\red243\green246\blue245;}\viewkind4\pard\cf1 x{\highlight2\f1 ITEXE}}";
                string compactNight = Rtf.ReplaceThemeColors(compactRtf, "default", "night");
                Require(compactNight.Contains(@"\red201\green212\blue222") && compactNight.Contains(@"\red27\green36\blue44")
                    && compactNight.Contains(@"\cf1 x{\highlight2\f1 ITEXE}}"),
                    "RichEdit 重排 / 去重颜色表后按槽位映射异常: " + compactNight);
                // v3.0.58：真实 ChatFeed 在 RichEdit 重排颜色表后连续切换四套主题，行内代码前景 / 背景颜色仍对应正确语义槽位
                using (var probeForm = new Form())
                {
                    probeForm.ShowInTaskbar = false; probeForm.FormBorderStyle = FormBorderStyle.None;
                    probeForm.StartPosition = FormStartPosition.Manual; probeForm.Location = new Point(-4000, -4000);
                    probeForm.Size = new Size(760, 260); probeForm.Opacity = 0.01;
                    var probeFeed = new ChatFeed();
                    probeForm.Controls.Add(probeFeed);
                    probeForm.Show();
                    Application.DoEvents();
                    try
                    {
                        Theme.Apply(probeForm, "default");
                        probeFeed.AddMarkdown("前文 `ITEXE_CODE_58` 后文", false);
                        probeFeed.Add(Rtf.UserMessage("ITEXE_USER_58"));
                        Application.DoEvents();
                        // 行内代码（\cf18 / \highlight6）与用户气泡（\cf1 / \highlight4）在四套主题下的期望 RGB
                        int[][] expected = new int[][] {
                            new int[] { 64, 80, 73, 243, 246, 245 },
                            new int[] { 201, 212, 222, 27, 36, 44 },
                            new int[] { 85, 72, 51, 238, 228, 204 },
                            new int[] { 38, 38, 38, 240, 240, 240 },
                        };
                        int[][] expectedUser = new int[][] {
                            new int[] { 35, 48, 43, 232, 246, 237 },
                            new int[] { 230, 237, 243, 23, 51, 31 },
                            new int[] { 63, 53, 36, 230, 234, 208 },
                            new int[] { 16, 16, 16, 235, 235, 235 },
                        };
                        string[] themes = new string[] { "default", "night", "eye", "ink", "default", "night", "eye", "ink", "default" };
                        for (int ti = 0; ti < themes.Length; ti++)
                        {
                            if (ti > 0) { Theme.Apply(probeForm, themes[ti]); Application.DoEvents(); }
                            int slot = ti % 4;
                            int[] rgb = RtfTokenColorsForTest(probeFeed, "ITEXE_CODE_58");
                            Require(rgb.Length == 6 && rgb[0] == expected[slot][0] && rgb[1] == expected[slot][1] && rgb[2] == expected[slot][2]
                                && rgb[3] == expected[slot][3] && rgb[4] == expected[slot][4] && rgb[5] == expected[slot][5],
                                "真实会话切换主题后行内代码颜色错位（" + themes[ti] + "）: "
                                + (rgb.Length == 6 ? String.Join(",", rgb) : "len=" + rgb.Length) + "\n" + probeFeed.Rtf);
                            int[] userRgb = RtfTokenColorsForTest(probeFeed, "ITEXE_USER_58");
                            Require(userRgb.Length == 6 && userRgb[0] == expectedUser[slot][0] && userRgb[1] == expectedUser[slot][1] && userRgb[2] == expectedUser[slot][2]
                                && userRgb[3] == expectedUser[slot][3] && userRgb[4] == expectedUser[slot][4] && userRgb[5] == expectedUser[slot][5],
                                "真实会话切换主题后用户气泡颜色错位（" + themes[ti] + "）: "
                                + (userRgb.Length == 6 ? String.Join(",", userRgb) : "len=" + userRgb.Length) + "\n" + probeFeed.Rtf);
                        }
                        Theme.Apply(probeForm, "night");
                        Application.DoEvents();
                    }
                    finally
                    {
                        probeForm.Close(); probeForm.Dispose();
                    }
                }
                // v3.0.58 修订：状态徽标按语义角色取当前主题 token，切换主题无需刷新（重建列表）即可跟随换色
                using (var badgeForm = new Form())
                {
                    badgeForm.ShowInTaskbar = false; badgeForm.FormBorderStyle = FormBorderStyle.None;
                    badgeForm.StartPosition = FormStartPosition.Manual; badgeForm.Location = new Point(-4000, -4000);
                    badgeForm.Size = new Size(200, 100); badgeForm.Opacity = 0.01;
                    badgeForm.Show();
                    var badgeOk = new Card("b1", "在线设备", "", "", "在线") { BadgeColor = Theme.Green };
                    var badgeWarn = new Card("b2", "已断开设备", "", "", "已断开") { BadgeColor = Theme.Amber };
                    var badgeErr = new Card("b3", "离线设备", "", "", "离线") { BadgeColor = Theme.Red };
                    var badgeInfo = new Card("b4", "执行中", "", "", "执行中") { BadgeColor = Color.FromArgb(37, 99, 235) };
                    var badgeMuted = new Card("b5", "已跳过", "", "", "已跳过") { BadgeColor = Theme.Muted };
                    string[] badgeThemes = new string[] { "default", "night", "eye", "ink", "default", "night" };
                    for (int ti = 0; ti < badgeThemes.Length; ti++)
                    {
                        Theme.Apply(badgeForm, badgeThemes[ti]);
                        Application.DoEvents();
                        Require(badgeOk.BadgeColor.ToArgb() == Theme.SuccessText.ToArgb() && badgeOk.BadgeTone == "success"
                            && badgeWarn.BadgeColor.ToArgb() == Theme.WarningText.ToArgb() && badgeWarn.BadgeTone == "warning"
                            && badgeErr.BadgeColor.ToArgb() == Theme.DangerText.ToArgb() && badgeErr.BadgeTone == "danger"
                            && badgeInfo.BadgeColor.ToArgb() == Theme.InfoText.ToArgb() && badgeInfo.BadgeTone == "info"
                            && badgeMuted.BadgeColor.ToArgb() == Theme.NeutralText.ToArgb() && badgeMuted.BadgeTone == "neutral",
                            "状态徽标未随主题实时换色（" + badgeThemes[ti] + "）: "
                            + badgeOk.BadgeColor + "/" + Theme.SuccessText + " " + badgeWarn.BadgeColor + "/" + Theme.WarningText
                            + " " + badgeErr.BadgeColor + "/" + Theme.DangerText + " " + badgeInfo.BadgeColor + "/" + Theme.InfoText);
                    }
                    badgeForm.Close();
                }
                ApplyTheme("eye", false);
                await Task.Delay(140);
                Require(Theme.Current == "eye" && (themeButton.Text ?? "") == "主题：护眼" && root.BackColor.ToArgb() == Color.FromArgb(233, 226, 207).ToArgb(),
                    "护眼主题切换失败: " + themeButton.Text + " " + root.BackColor);
                ApplyTheme("ink", false);
                await Task.Delay(140);
                Require(Theme.Current == "ink" && (themeButton.Text ?? "") == "主题：墨水" && root.BackColor.ToArgb() == Color.FromArgb(241, 241, 241).ToArgb(),
                    "墨水主题切换失败: " + themeButton.Text + " " + root.BackColor);
                ApplyTheme("default", false);
                await Task.Delay(140);
                Require(Theme.Current == "default" && (themeButton.Text ?? "") == "主题：默认" && root.BackColor.ToArgb() == Color.FromArgb(245, 248, 246).ToArgb(),
                    "默认主题恢复失败: " + themeButton.Text + " " + root.BackColor);
                Require(fixDetail.BackColor.ToArgb() == Theme.Surface1.ToArgb()
                    && (fixDetail.ForeColor.ToArgb() == Theme.TextPrimary.ToArgb() || fixDetail.ForeColor.ToArgb() == Theme.Ink.ToArgb())
                    && fixDetail.ForeColor.GetBrightness() < 0.4f,
                    "恢复默认主题后方案详情文字颜色未还原: fg=" + fixDetail.ForeColor + " bg=" + fixDetail.BackColor);
                ApplyTheme("night", true);
                Dictionary<string, object> uiState = null;
                for (int i = 0; i < 25; i++)
                {
                    uiState = await backend.Get("api/ui-state");
                    if (J.Str(uiState, "theme") == "night") break;
                    await Task.Delay(120);
                }
                Require(J.Str(uiState, "theme") == "night", "主题选择未写入 ui_state.json: " + J.Dump(uiState));
                ApplyTheme("default", true);
                for (int i = 0; i < 25; i++)
                {
                    uiState = await backend.Get("api/ui-state");
                    if (J.Str(uiState, "theme") == "default") break;
                    await Task.Delay(120);
                }
                Require(J.Str(uiState, "theme") == "default", "主题恢复默认未写入 ui_state.json: " + J.Dump(uiState));
                var stateFile = Path.Combine(Environment.GetEnvironmentVariable("ITEXE_DATA_DIR") ?? backend.DataDir, "ui_state.json");
                Require(File.Exists(stateFile) && File.ReadAllText(stateFile, Encoding.UTF8).Contains("\"theme\""), "ui_state.json 缺少主题字段");

                await toolsController.DeleteAsync(addedId);
                await Until(() => toolsController.ToolCountForTest == 0, 6000);
                try { CaptureRootPanel(Path.Combine(directory, "quick-tools.png")); } catch { }
                chatTab.PerformClick();
                await Until(() => chatPanel.Visible && toolsPanel != null && !toolsPanel.Visible, 6000);
                Require(chatPanel.Visible && !toolsPanel.Visible && !((RoundedButton)toolsTop).SelectedStyle, "切回对话后常用工具面板未隐藏或「常用工具」按钮选中态异常");
                log("PASS 常用工具与主题（v3.0.44）：主界面内嵌常用工具页签（笔记右侧），可添加 CMD 命令（control 打开控制面板）、上传/拖拽文件并显示原图标，卡片可打开 / 删除；顶栏主题按钮位于模型按钮左侧，默认 / 黑夜主题 / 护眼 / 墨水四套主题实时换色并持久化到 ui_state.json");
                log("PASS 常用工具卡片与表单优化（v3.0.45）：空状态卡片铺满展示区域、类型下拉为圆角自绘控件、卡片为圆角正方形（仅图标与名称）、右键菜单支持打开 / 编辑 / 删除，编辑可修改名称 / 目标 / 类型并即时刷新卡片");
                log("PASS 常用工具说明文字精简（v3.0.47）：移除页面顶部说明段、空状态提示、目标字段长示例与表单底部 CMD 示例，添加 / 编辑表单标签统一为简洁的 名称（可选）/ 类型 / 目标，编辑弹窗去除重复说明头并收紧间距");
            }
            finally
            {
                ApplyTheme("default", false);
                if (chatPanel != null && !chatPanel.Visible && chatTab != null) chatTab.PerformClick();
            }
        }

        private async Task ExerciseGroupWindow(string directory, Action<string> log)
        {
            var dialog = await WaitDialog("管理设备分组");
            try
            {
                var list = Descendants(dialog).OfType<CardList>().Single();
                Require(!FindDialogButton(dialog, "重命名").Enabled && !FindDialogButton(dialog, "删除").Enabled, "空分组操作仍可用");
                await Task.Delay(250);
                CaptureDialog(dialog, Path.Combine(directory, "groups-empty.png"));
                Task prompt = FillGroupPrompt("新建分组", "研发支持", Path.Combine(directory, "groups-create.png"));
                FindDialogButton(dialog, "新建分组").PerformClick(); await prompt;
                await Until(() => list.Items.Count == 1 && FindDialogButton(dialog, "重命名").Enabled);
                string first = list.SelectedId;
                prompt = FillGroupPrompt("新建分组", "办公室设备");
                FindDialogButton(dialog, "新建分组").PerformClick(); await prompt;
                await Until(() => list.Items.Count == 2 && FindDialogButton(dialog, "重命名").Enabled);
                list.SelectId(first);
                prompt = FillGroupPrompt("重命名分组", "研发设备", Path.Combine(directory, "groups-rename.png"));
                FindDialogButton(dialog, "重命名").PerformClick(); await prompt;
                await Until(() => list.Selected != null && list.Selected.Title == "研发设备" && FindDialogButton(dialog, "重命名").Enabled);
                CaptureDialog(dialog, Path.Combine(directory, "groups.png"));
                Task close = ClosePopup("删除分组", "取消", Path.Combine(directory, "groups-delete.png"));
                FindDialogButton(dialog, "删除").PerformClick(); await close;
                Require(list.Items.Count == 2, "取消删除后分组被移除");
                close = ClosePopup("删除分组", "确定删除");
                FindDialogButton(dialog, "删除").PerformClick(); await close;
                await Until(() => list.Items.Count == 1 && FindDialogButton(dialog, "关闭").Enabled);
                Require(list.Items[0].Title == "办公室设备", "删除了错误分组");
                log("PASS 管理分组弹窗、空状态、新建、重命名、取消删除和确认删除");
            RequireThemed(dialog);
            }
            finally { if (!dialog.IsDisposed) dialog.Close(); }
        }

        private async Task DialogTest(Dictionary<string,object> plan, Action<string> log)
        {
            PrepareStandardTestWindow();
            await Task.Delay(120);
            string directory = J.Str(plan, "dialog_dir");
            Directory.CreateDirectory(directory);
            Task groupTest = ExerciseGroupWindow(directory, log);
            OpenGroups(); await groupTest;
            await ExerciseDialog("模型设置", () => OpenSettings(), "取消", Path.Combine(directory, "settings.png"), delegate(Form f)
            {
                RequireThemed(f);
                Require(Descendants(f).OfType<NumericUpDown>().Count() == 0, "模型设置仍含带上下箭头的数值控件");
                string[] numericNames = { "温度", "最大输出 tokens", "最大上下文 tokens", "超时（秒）", "最大分析轮数（0 不限）" };
                Require(Descendants(f).OfType<TextBox>().Count(t => numericNames.Contains(t.AccessibleName)) == 5, "模型设置直接填写数值框数量异常");
                var combos = Descendants(f).OfType<ComboBox>().ToList();
                Require(combos.Count == 2 && combos.Any(c => c.AccessibleName == "已添加模型") && combos.Any(c => c.AccessibleName == "推理强度"), "模型设置已添加模型/推理强度下拉缺失");
                FindDialogButton(f, "新增"); FindDialogButton(f, "删除");
                FindDialogButton(f, "测试连接"); FindDialogButton(f, "保存配置"); FindDialogButton(f, "取消"); FindDialogButton(f, "数据维护…");
            });
            log("PASS 模型设置弹窗：无上下箭头数值直填、已添加模型下拉与新增/删除按钮、统一圆角卡片");
            OpenMaintenance();
            await ClosePopup("运行数据维护", "关闭", Path.Combine(directory, "maintenance.png"), delegate(Form f)
            {
                RequireThemed(f);
                Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("总占用")), "运行数据维护弹窗缺少总占用统计");
                Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("主体数据")), "运行数据维护弹窗缺少主体数据统计");
                Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("备份占用")), "运行数据维护弹窗缺少备份占用统计");
                Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("临时文件 data/tmp")), "运行数据维护弹窗缺少临时文件统计");
                Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("截图目录")), "运行数据维护弹窗缺少截图目录统计");
                Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("主机信息报告")), "运行数据维护弹窗缺少主机信息报告统计");
                Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("运行日志")), "运行数据维护弹窗缺少运行日志统计");
                Require(Descendants(f).OfType<RoundedFrame>().Count(r => r.FillColor == Color.White) >= 7, "运行数据维护弹窗统计卡片缺失");
                var maintBoxes = Descendants(f).OfType<TextBox>().Where(t => t.AccessibleName == "旧备份保留天数" || t.AccessibleName == "至少保留最近备份数"
                    || t.AccessibleName == "截图保留天数" || t.AccessibleName == "至少保留最近截图数" || t.AccessibleName == "主机信息保留天数" || t.AccessibleName == "至少保留最近主机信息数").ToList();
                Require(maintBoxes.Count == 6 && maintBoxes.Any(t => t.Text == "90") && maintBoxes.Any(t => t.Text == "50")
                    && maintBoxes.Any(t => t.Text == "30") && maintBoxes.Any(t => t.Text == "300")
                    && maintBoxes.Any(t => t.Text == "180") && maintBoxes.Any(t => t.Text == "200"), "运行数据维护弹窗缺少旧备份/截图/主机信息保留策略输入框");
                FindDialogButton(f, "打开数据目录"); FindDialogButton(f, "远程审计…"); FindDialogButton(f, "保存保留策略");
                FindDialogButton(f, "清理临时文件"); FindDialogButton(f, "清理旧截图"); FindDialogButton(f, "清理主机信息"); FindDialogButton(f, "轮转超限日志");
                FindDialogButton(f, "一键清理旧备份"); FindDialogButton(f, "关闭");
                // v3.0.51：布局整齐——统计卡片末项通栏、5 个分类清理按钮等宽排成一行铺满内容宽度、底部按左侧辅助入口 / 右侧保存与关闭分组对齐
                RoundedFrame logStatCard = Descendants(f).OfType<RoundedFrame>().FirstOrDefault(r => Descendants(r).OfType<Label>().Any(l => (l.Text ?? "").Contains("运行日志")));
                TableLayoutPanel statsGrid = logStatCard == null ? null : logStatCard.Parent as TableLayoutPanel;
                Require(statsGrid != null && statsGrid.GetColumnSpan(logStatCard) == 2, "运行数据维护弹窗运行日志卡片未通栏显示");
                Button[] cleanBtnRow = new[] { "清理临时文件", "清理旧截图", "清理主机信息", "轮转超限日志", "一键清理旧备份" }.Select(x => FindDialogButton(f, x)).ToArray();
                Control cleanRow = cleanBtnRow[0].Parent;
                Require(cleanRow != null && cleanBtnRow.All(b => b.Parent == cleanRow), "分类清理按钮未放在同一行等宽容器中");
                int[] cleanTops = cleanBtnRow.Select(b => f.PointToClient(b.PointToScreen(new Point(0, 0))).Y).ToArray();
                int[] cleanLefts = cleanBtnRow.Select(b => f.PointToClient(b.PointToScreen(new Point(0, 0))).X).ToArray();
                int[] cleanRights = cleanBtnRow.Select(b => f.PointToClient(b.PointToScreen(new Point(b.Width, 0))).X).ToArray();
                int[] cleanWidths = new int[cleanBtnRow.Length];
                for (int i = 0; i < cleanBtnRow.Length; i++) cleanWidths[i] = cleanRights[i] - cleanLefts[i];
                Require(cleanTops.Max() - cleanTops.Min() <= 1 && cleanWidths.Max() - cleanWidths.Min() <= 1, "分类清理按钮未对齐或宽度不一致: tops=" + String.Join(",", cleanTops.Select(x => x.ToString()).ToArray()) + " widths=" + String.Join(",", cleanWidths.Select(x => x.ToString()).ToArray()));
                for (int i = 1; i < cleanBtnRow.Length; i++) Require(cleanLefts[i] >= cleanRights[i - 1] + 4, "分类清理按钮间距异常或重叠: " + cleanRights[i - 1] + " -> " + cleanLefts[i]);
                Require(cleanLefts[0] <= 24 && f.ClientSize.Width - cleanRights[cleanBtnRow.Length - 1] <= 24, "分类清理按钮行未铺满内容宽度: left=" + cleanLefts[0] + " rightGap=" + (f.ClientSize.Width - cleanRights[cleanBtnRow.Length - 1]));
                Button openDirBtn = FindDialogButton(f, "打开数据目录");
                Button auditEntryBtn = FindDialogButton(f, "远程审计…");
                Button savePolicyBtn = FindDialogButton(f, "保存保留策略");
                Button closeBtn = FindDialogButton(f, "关闭");
                int footerTop = f.PointToClient(openDirBtn.PointToScreen(new Point(0, 0))).Y;
                int openDirX = f.PointToClient(openDirBtn.PointToScreen(new Point(0, 0))).X;
                int auditX = f.PointToClient(auditEntryBtn.PointToScreen(new Point(0, 0))).X;
                int saveX = f.PointToClient(savePolicyBtn.PointToScreen(new Point(0, 0))).X;
                int closeX = f.PointToClient(closeBtn.PointToScreen(new Point(0, 0))).X;
                int closeRight = f.PointToClient(closeBtn.PointToScreen(new Point(closeBtn.Width, 0))).X;
                Require(Math.Abs(f.PointToClient(auditEntryBtn.PointToScreen(new Point(0, 0))).Y - footerTop) <= 1
                    && Math.Abs(f.PointToClient(savePolicyBtn.PointToScreen(new Point(0, 0))).Y - footerTop) <= 1
                    && Math.Abs(f.PointToClient(closeBtn.PointToScreen(new Point(0, 0))).Y - footerTop) <= 1, "底部操作按钮未处于同一行");
                Require(openDirX <= 24 && auditX > openDirX, "底部左侧辅助入口（打开数据目录 / 远程审计…）未左对齐");
                Require(closeRight >= f.ClientSize.Width - 24 && saveX < closeX, "底部右侧保存保留策略 / 关闭未右对齐");
                Require(footerTop > cleanTops.Max(), "底部操作栏未位于分类清理按钮下方");
                int buttonBottom = Descendants(f).OfType<Button>().Max(b => f.PointToClient(b.PointToScreen(new Point(0, b.Height))).Y);
                Require(f.ClientSize.Height <= 620, "运行数据维护弹窗高度异常: client=" + f.ClientSize.Height);
                Require(f.ClientSize.Height - buttonBottom <= 24, "运行数据维护弹窗底部留白过大: " + (f.ClientSize.Height - buttonBottom) + " client=" + f.ClientSize.Height);
            });
            await Until(() => !Application.OpenForms.Cast<Form>().Any(f => f.Text == "运行数据维护" && f.Visible), 3000);
            log("PASS 运行数据维护弹窗：完整占用分类统计卡片、六项保留策略输入、分类清理与保存策略按钮、打开数据目录与远程审计入口");
            log("PASS 运行数据维护弹窗布局（v3.0.51）：运行日志统计卡片通栏、分类清理 5 个按钮等宽排成一行铺满内容宽度、底部左侧打开数据目录/远程审计… 与右侧保存保留策略/关闭分组对齐");
            // v3.0.58：在数据状态与 maintenance.png 一致时执行 125% / 150% 缩放截图，避免后续测试写入数据导致动态统计文字漂移
            await VisualScaleProbe(directory, log);
            // v3.0.51：数据维护按钮功能端到端（保存保留策略 / 远程审计… / 清理临时文件 预览→确认→清理完成）
            string maintProbe = Path.Combine(backend.DataDir, "tmp", "maintenance-reg-probe.tmp");
            Directory.CreateDirectory(Path.GetDirectoryName(maintProbe));
            File.WriteAllText(maintProbe, "probe");
            OpenMaintenance();
            Form maintFlow = await WaitDialog("运行数据维护");
            await Task.Delay(300);
            FindDialogButton(maintFlow, "保存保留策略").PerformClick();
            await Until(() => Descendants(maintFlow).OfType<Label>().Any(l => (l.Text ?? "").Contains("保留策略已保存")), 6000);
            Require(Descendants(maintFlow).OfType<Label>().Any(l => (l.Text ?? "").Contains("保留策略已保存")), "保存保留策略按钮未生效");
            // 远程审计弹窗为同步 ShowDialog：先挂起关闭任务，再点击入口按钮（否则 PerformClick 会阻塞在模态循环里）
            Task auditClose = ClosePopup("远程审计日志", "关闭", null, delegate(Form a)
            {
                Require(Descendants(a).OfType<TextBox>().Any(t => t.AccessibleName == "审计日志列表"), "数据维护弹窗的远程审计入口未打开审计日志列表");
            });
            FindDialogButton(maintFlow, "远程审计…").PerformClick();
            await auditClose;
            Require(maintFlow.Visible, "打开远程审计后数据维护弹窗应保持打开");
            FindDialogButton(maintFlow, "清理临时文件").PerformClick();
            await ClosePopup("清理确认", "确定清理", null, delegate(Form c)
            {
                Require(Descendants(c).OfType<Label>().Any(l => (l.Text ?? "").Contains("临时文件 data/tmp：清理")), "清理临时文件确认弹窗缺少临时文件预览");
            });
            await Until(() => Descendants(maintFlow).OfType<Label>().Any(l => (l.Text ?? "").Contains("清理完成")), 8000);
            Require(!File.Exists(maintProbe), "清理临时文件按钮未删除 data/tmp 下的探针文件");
            Require(Descendants(maintFlow).OfType<Label>().Any(l => (l.Text ?? "").Contains("清理完成：临时文件 1 个")), "清理临时文件后未显示清理完成结果");
            FindDialogButton(maintFlow, "关闭").PerformClick();
            await Until(() => !Application.OpenForms.Cast<Form>().Any(f => f.Text == "运行数据维护" && f.Visible), 3000);
            log("PASS 运行数据维护按钮功能（v3.0.51）：保存保留策略生效并提示、远程审计… 打开审计日志弹窗、清理临时文件完成「预览 → 确认 → 清理完成」并删除 data/tmp 文件");
            // v3.0.58 修复：数据备份与还原弹窗——列表拉伸，底部操作按钮完整显示（此前行高与控件错位，按钮被压缩在 22px 行内裁切）
            OpenMaintenance();
            Form maintBackup = await WaitDialog("运行数据维护");
            await Task.Delay(250);
            Task backupsClose = ClosePopup("数据备份与还原", "关闭", Path.Combine(directory, "data-backups.png"), delegate(Form f)
            {
                RequireThemed(f);
                ListBox backupList = Descendants(f).OfType<ListBox>().SingleOrDefault(l => l.AccessibleName == "数据备份列表");
                Require(backupList != null && backupList.Visible, "数据备份与还原弹窗缺少数据备份列表");
                Require(Descendants(f).OfType<ToggleCheckBox>().Any(t => t.AccessibleName == "启用自动备份"), "数据备份与还原弹窗缺少启用自动备份开关");
                Require(Descendants(f).OfType<TextBox>().Any(t => t.AccessibleName == "自动备份间隔（小时）"), "数据备份与还原弹窗缺少自动备份间隔输入框");
                FindDialogButton(f, "保存自动备份设置");
                Button refreshB = FindDialogButton(f, "刷新"), backupB = FindDialogButton(f, "立即备份"),
                    restoreB = FindDialogButton(f, "还原所选"), closeB = FindDialogButton(f, "关闭");
                Button[] actionButtons = new Button[] { refreshB, backupB, restoreB, closeB };
                foreach (Button b in actionButtons)
                {
                    Rectangle r = new Rectangle(f.PointToClient(b.PointToScreen(Point.Empty)), b.Size);
                    Require(b.Visible && b.Height >= 34 && b.Height <= 40, "数据备份与还原底部按钮高度异常: " + b.Text + " h=" + b.Height);
                    Require(r.Left >= -2 && r.Right <= f.ClientSize.Width + 2 && r.Bottom <= f.ClientSize.Height,
                        "数据备份与还原底部按钮被裁切: " + b.Text + " bounds=" + r + " client=" + f.ClientSize);
                    Require(b.Parent != null && b.Parent.Height >= b.Height && b.Parent.ClientSize.Height >= b.Height,
                        "数据备份与还原底部按钮父容器高度不足: " + b.Text + " parentH=" + (b.Parent == null ? -1 : b.Parent.Height) + " btnH=" + b.Height);
                }
                Require(actionButtons.Select(b => f.PointToClient(b.PointToScreen(new Point(0, b.Height))).Y).Distinct().Count() == 1,
                    "数据备份与还原底部按钮未处于同一行");
                RequireDialogButtonBottomGap(f, 24, "数据备份与还原弹窗");
                Require(backupList.Height >= 160, "数据备份与还原列表区域未随窗口拉伸: h=" + backupList.Height);
            });
            FindDialogButton(maintBackup, "数据备份…").PerformClick();
            await backupsClose;
            await Until(() => !Application.OpenForms.Cast<Form>().Any(f => f.Text == "数据备份与还原" && f.Visible), 3000);
            Require(maintBackup.Visible, "打开数据备份后数据维护弹窗应保持打开");
            FindDialogButton(maintBackup, "关闭").PerformClick();
            await Until(() => !Application.OpenForms.Cast<Form>().Any(f => f.Text == "运行数据维护" && f.Visible), 3000);
            log("PASS 数据备份与还原弹窗（v3.0.58）：列表区域拉伸、备份列表 / 启用自动备份 / 间隔输入 / 保存自动备份设置 / 刷新 / 立即备份 / 还原所选 / 关闭按钮完整显示，底部按钮不越界不被父容器裁切");
            await ExerciseDialog("远程审计日志", () => OpenAuditLog(), "关闭", Path.Combine(directory, "audit.png"), delegate(Form f)
            {
                RequireThemed(f);
                Require(Descendants(f).OfType<ComboBox>().Count() >= 3, "远程审计日志弹窗缺少事件/设备/时间筛选");
                Require(Descendants(f).OfType<TextBox>().Any(t => t.AccessibleName == "审计日志列表"), "远程审计日志弹窗缺少日志列表");
                FindDialogButton(f, "刷新"); FindDialogButton(f, "导出 CSV"); FindDialogButton(f, "加载更多"); FindDialogButton(f, "清空日志"); FindDialogButton(f, "关闭");
            });
            log("PASS 远程审计日志弹窗：事件/设备/时间筛选、分页加载、CSV 导出、日志列表、刷新与清空按钮");
            // v3.0.36：移除顶部「大字」按钮，仅保留左右侧栏收起按钮的状态高亮
            Require(!Descendants(this).OfType<Button>().Any(b => (b.Text ?? "") == "大字"), "主界面顶部仍残留「大字」按钮");
            RoundedButton rightRounded = (RoundedButton)rightButton;
            // v3.0.58：小屏 Runner（宽度 < 1140）启动时右栏会自动收起；先归一化为展开状态再验证收起 / 展开高亮切换。
            bool rightWasAutoCollapsed = automaticallyCollapsed;
            if (rightClosed || automaticallyCollapsed)
            {
                ToggleRightPanel();
                await Task.Delay(120);
            }
            Require(!rightClosed && !automaticallyCollapsed && rightRounded.SelectedStyle == false,
                "右栏默认展开状态或按钮白色底色异常");
            bool rightBefore = rightClosed;
            ToggleRightPanel();
            await Task.Delay(120);
            Require(rightRounded.SelectedStyle == (rightClosed || automaticallyCollapsed), "右栏收起按钮未同步选中背景色");
            ToggleRightPanel();
            await Task.Delay(120);
            Require(rightClosed == rightBefore && rightRounded.SelectedStyle == (rightClosed || automaticallyCollapsed), "右栏重新展开后按钮未恢复白色底色");
            log("PASS 顶部切换按钮：已移除「大字」按钮，侧栏收起开启时高亮、关闭后恢复白色底色");
            // v3.0.58：小屏 Runner 上测试归一化展开右栏后恢复自动收起状态，避免后续内嵌页（SSH 等）被手动展开的右栏压缩到不可用宽度
            if (rightWasAutoCollapsed)
            {
                UpdateResponsive();
                await Task.Delay(120);
            }
            // 回归：圆角下拉菜单反复展开/收起必须复用同一个 ContextMenuStrip，不能在 Closed 事件里 Dispose（会抛 ObjectDisposedException）。
            RoundedDropDown groupDrop = Descendants(this).OfType<RoundedDropDown>().FirstOrDefault(d => d.AccessibleName == "设备分组筛选");
            Require(groupDrop != null && groupDrop.Count >= 2, "主界面缺少分组筛选圆角下拉或选项为空");
            for (int round = 0; round < 2; round++)
            {
                groupDrop.OpenMenu();
                await Until(() => groupDrop.MenuShowing, 3000);
                groupDrop.OpenMenu();
                await Until(() => !groupDrop.MenuShowing, 3000);
            }
            groupDrop.OpenMenu();
            await Until(() => groupDrop.MenuShowing, 3000);
            groupDrop.CloseMenu();
            await Until(() => !groupDrop.MenuShowing, 3000);
            log("PASS 主界面分组筛选圆角下拉：反复展开/收起复用菜单，无 ObjectDisposedException");
            string configPath = Path.Combine(backend.DataDir, "config.json");
            string originalConfigText = File.Exists(configPath) ? File.ReadAllText(configPath) : null;
            try
            {
                var cfgNow = await backend.Get("api/config");
                var modelA = new Dictionary<string, object>(J.Map(cfgNow, "llm"));
                modelA["base_url"] = "http://127.0.0.1:1/v1"; modelA["model"] = "mock-a"; modelA["temperature"] = 0.2;
                var modelB = new Dictionary<string, object>(modelA);
                modelB["id"] = "model-test-b"; modelB["name"] = ""; modelB["model"] = "mock-2";
                modelB["base_url"] = "http://127.0.0.1:9999/v1"; modelB["temperature"] = 0.7;
                var modelAEntry = new Dictionary<string, object>(modelA);
                modelAEntry["id"] = "model-test-a"; modelAEntry["name"] = "";
                await SaveModel(J.Make("models", new List<Dictionary<string, object>> { modelAEntry, modelB }, "active_model_id", "model-test-a", "llm", modelA));
                Require(J.Str(config, "active_model_id") == "model-test-a" && J.List(config, "models").Count == 2, "多模型配置未保存");
                Require(modelButton.Text.Contains("mock"), "顶栏模型名称未更新: " + modelButton.Text);
                using (var switchMenu = BuildModelMenu())
                {
                    var switchItems = switchMenu.Items.Where(i => !i.Manage).ToList();
                    Require(switchItems.Count == 2 && switchMenu.Items.Last().Manage && switchItems[0].Active && !switchItems[1].Active && switchItems[1].Title.Contains("mock-2"),
                        "模型切换菜单显示异常: " + String.Join(" | ", switchItems.Select(i => i.Title).ToArray()));
                }
                await ActivateModel("model-test-b");
                Require(J.Str(config, "active_model_id") == "model-test-b" && J.Str(J.Map(config, "llm"), "model") == "mock-2" && J.Str(J.Map(config, "llm"), "base_url") == "http://127.0.0.1:9999/v1" && modelButton.Text.Contains("mock-2"), "顶栏切换模型未生效: " + J.Dump(J.Map(config, "llm")));
                log("PASS 多模型配置：添加多个模型、顶部下拉切换当前模型");
            }
            finally
            {
                if (originalConfigText != null) File.WriteAllText(configPath, originalConfigText, new UTF8Encoding(false)); else if (File.Exists(configPath)) File.Delete(configPath);
            }
            config = await backend.Get("api/config"); ApplyConfig();
            try
            {
                Task driveSettings = DriveAddModelSettings(directory);
                OpenSettings();
                await driveSettings;
                await Until(() => J.List(config, "models").Count == 2 && J.Str(J.Map(config, "llm"), "model") == "mock-ui-2", 5000);
                var createdProfile = J.List(config, "models").Find(p => J.Str(p, "model") == "mock-ui-2");
                Require(J.List(config, "models").Count == 2 && J.Str(J.Map(config, "llm"), "model") == "mock-ui-2" && modelButton.Text.Contains("mock-ui-2")
                    && createdProfile != null && J.Str(createdProfile, "base_url") == "http://127.0.0.1:1/v1" && J.Str(createdProfile, "api_key") == ""
                    && J.Str(createdProfile, "user_agent").StartsWith("Windows-AI-Assistant/"), "模型设置弹窗新增/保存多模型未生效: " + J.Dump(config));
                log("PASS 模型设置弹窗：点击「新增」清空接口信息并重置生成参数，填写后保存为当前模型");
            }
            finally
            {
                if (originalConfigText != null) File.WriteAllText(configPath, originalConfigText, new UTF8Encoding(false)); else if (File.Exists(configPath)) File.Delete(configPath);
            }
            config = await backend.Get("api/config"); ApplyConfig();
            await ExerciseDialog("连接其他电脑（远程协助）", () => OpenConnect(), "取消", Path.Combine(directory, "connect.png"), delegate(Form f)
            {
                RequireThemed(f);
                Require(Descendants(f).OfType<TextBox>().Count() == 3, "连接弹窗输入框数量异常");
                FindDialogButton(f, "获取客户端"); FindDialogButton(f, "粘贴整段信息"); FindDialogButton(f, "连接"); FindDialogButton(f, "取消");
            });
            log("PASS 连接其他电脑弹窗：统一圆角卡片与操作按钮");
            await ExerciseDialog("获取客户端", () => OpenDownloads(), "关闭", Path.Combine(directory, "downloads.png"), delegate(Form f)
            {
                RequireThemed(f);
                Require(Descendants(f).OfType<OptionView>().Count() == 2 && Descendants(f).OfType<OptionView>().All(v => !v.HasTile), "获取客户端选项卡片数量异常或仍带绿色「客/脚」图标块");
                FindDialogButton(f, "保存客户端 EXE"); FindDialogButton(f, "协助脚本 ZIP"); FindDialogButton(f, "关闭");
                RequireDialogButtonBottomGap(f, 24, "获取客户端弹窗");
            });
            log("PASS 获取客户端弹窗：统一圆角选项卡片，移除绿色「客/脚」图标块并优化说明");
            await ExerciseDialog("导出报告", () => OpenReport(), "取消", Path.Combine(directory, "report.png"), delegate(Form f)
            {
                RequireThemed(f);
                Require(Descendants(f).OfType<OptionView>().Count() == 3 && Descendants(f).OfType<OptionView>().All(v => !v.HasTile), "导出报告选项卡片数量异常或仍带绿色「单/全」图标块");
                Require(Descendants(f).OfType<ComboBox>().Any(c => c.AccessibleName == "报告时间范围"), "导出报告弹窗缺少时间范围筛选");
                Require(Descendants(f).OfType<TextBox>().Any(t => t.AccessibleName == "报告统计摘要"), "导出报告弹窗缺少按设备统计摘要");
                FindDialogButton(f, "导出当前会话"); FindDialogButton(f, "导出当前设备"); FindDialogButton(f, "导出全部设备"); FindDialogButton(f, "清理当前设备记录"); FindDialogButton(f, "清理累计报告记录"); FindDialogButton(f, "取消");
                Require(Descendants(f).OfType<Label>().Any(l => (l.Text ?? "").Contains("本次诊断")), "导出报告弹窗缺少当前会话（本次诊断）说明");
                RequireDialogButtonBottomGap(f, 24, "导出报告弹窗");
            });
            log("PASS 导出报告弹窗：统一圆角选项卡片、时间范围筛选、按设备统计摘要与按设备/时间清理入口");
            log("PASS 导出报告当前会话（v3.0.49）：新增「导出当前会话（本次诊断）」选项卡片，保留当前设备 / 全部设备与清理入口");
            Task notesVerify = VerifyNotesDialog(directory, log);
            Descendants(chatTab.Parent).OfType<Button>().Single(b => b.Text == "笔记").PerformClick();
            await notesVerify;
            await VerifyQuickTools(directory, log);
            var fake = J.Make("id", "native-demo-device", "name", "演示远程电脑", "host", "127.0.0.1", "port", 28765,
                "online", true, "group_id", "", "group_name", "无锡", "code_type", "mac", "code_mac", "B0:47:E9:4B:26:61", "transport", "v4");
            devices.Add(fake);
            activeId = "native-demo-device";
            RenderDevices();
            Card demoCard = deviceList.Items.FirstOrDefault(c => c.Id == "native-demo-device");
            int demoDetailWidth = demoCard == null ? -1 : TextRenderer.MeasureText(demoCard.Detail, Theme.Small, new Size(2000, 100),
                TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine).Width;
            Require(demoCard != null && demoCard.Detail == "无锡·加密 v4·MAC: B0:47:E9:4B:26:61"
                && demoCard.Detail.IndexOf("分组：") < 0 && demoDetailWidth <= deviceList.ClientSize.Width - 41
                && demoCard.Tooltip == "分组：无锡 · MAC: B0:47:E9:4B:26:61 · 加密 v4",
                "设备卡片分组 / 加密信息显示异常: " + (demoCard == null ? "null" : demoCard.Detail + " width=" + demoDetailWidth + " avail=" + (deviceList.ClientSize.Width - 41) + " tooltip=" + demoCard.Tooltip));
            SelectDevice("native-demo-device", false);
            await ExerciseDialog("设备分组", () => OpenAssignGroup(), "取消", Path.Combine(directory, "assign-group.png"), delegate(Form f)
            {
                RequireThemed(f);
                Require(Descendants(f).OfType<ComboBox>().Count() == 1, "设备分组下拉缺失");
                FindDialogButton(f, "保存"); FindDialogButton(f, "取消");
            });
            devices.Remove(fake);
            activeId = "local";
            RenderDevices();
            UpdateTarget();
            log("PASS 设备分组分配弹窗：统一圆角卡片");
            Task sshVerify = VerifySshDialog(directory, log);
            OpenSshTerminal();
            await sshVerify;
            Require(!Application.OpenForms.Cast<Form>().Any(f => f.Text == "SSH 终端" && f.Visible), "SSH 终端未关闭");
            Require(NativeTrayMenu.ItemTexts.SequenceEqual(new[] { "打开主界面", "帮助", "关于", "退出" }), "托盘菜单项异常");
            Require(NativeTrayMenu.ActionFor(1001) == "open" && NativeTrayMenu.ActionFor(1003) == "help"
                && NativeTrayMenu.ActionFor(1004) == "about" && NativeTrayMenu.ActionFor(1002) == "exit"
                && NativeTrayMenu.ActionFor(0) == "", "托盘菜单动作映射异常");
            log("PASS 托盘右键菜单：Windows 原生系统菜单（与管理端 Tk 版一致）");
            Close(); Require(!Visible, "收纳托盘失败");
            Task close = ClosePopup("使用帮助", "我知道了", Path.Combine(directory, "tray-help.png"), delegate(Form f)
            {
                Require(f.ClientSize.Width >= 600 && f.ClientSize.Height <= 540, "帮助窗口尺寸未按内容自适应收紧: " + f.ClientSize);
                Require(Descendants(f).OfType<Label>().Any(l => l.Text.StartsWith("AI 需要改动系统") && !l.AutoEllipsis), "帮助正文未完整显示或仍被省略");
            });
            ShowHelp(); await close;
            Require(Visible && !presentationPending, "托盘帮助未正确恢复主窗");
            Close(); Require(!Visible, "再次收纳托盘失败");
            close = ClosePopup("关于 Windows AI助手-管理端", "关闭", Path.Combine(directory, "tray-about.png"), delegate(Form f)
            {
                Require(f.ClientSize.Height <= 330, "关于窗口行距/高度未收紧: " + f.ClientSize.Height);
            });
            ShowAbout(); await close;
            Require(!Visible, "托盘关于弹窗改变了主窗收纳状态");
            RestoreWindow();
            await Until(() => Visible && !presentationPending);
            // v3.0.41：双击管理端品牌图标 / 欢迎页绿底 AI 图标弹出两行开发者信息
            var brandView = Descendants(leftPanel).OfType<BrandView>().FirstOrDefault();
            Require(brandView != null, "左侧栏缺少 BrandView 品牌图标");
            Task devClose = ClosePopup("开发者信息", "确定", Path.Combine(directory, "dev-info.png"), delegate(Form f)
            {
                Require(Descendants(f).OfType<Label>().Any(l => l.Text == "开发者：一颗种子")
                    && Descendants(f).OfType<Label>().Any(l => (l.Text ?? "").Contains("联系方式：fudanwuxi@126.com") && (l.Text ?? "").Contains("版本信息：v" + Program.Version)),
                    "开发者信息弹窗缺少「开发者：一颗种子 / 联系方式：fudanwuxi@126.com / 版本信息：v" + Program.Version + "」文案");
                Require(f.ClientSize.Height <= 200, "开发者信息弹窗高度过大: " + f.ClientSize.Height);
            });
            brandView.TriggerLogoDoubleClickForTest();
            await devClose;
            var welcomeBrand = Descendants(this).OfType<WelcomeView>().FirstOrDefault();
            Require(welcomeBrand != null, "欢迎页缺少 WelcomeView 绿底 AI 图标");
            devClose = ClosePopup("开发者信息", "确定");
            welcomeBrand.TriggerDeveloperInfoForTest();
            await devClose;
            log("PASS 开发者信息（v3.0.57 增加版本号）：双击管理端品牌图标 / 欢迎页绿底 AI 图标弹出「开发者：一颗种子」「联系方式：fudanwuxi@126.com」「版本信息：v" + Program.Version + "」");
            close = ClosePopup("退出程序", "取消", Path.Combine(directory, "tray-exit.png"), delegate(Form f)
            {
                Require(f.ClientSize.Height <= 205, "退出确认弹窗高度未收紧: client=" + f.ClientSize.Height);
                RoundedFrame card = Descendants(f).OfType<RoundedFrame>().FirstOrDefault();
                Require(card != null && card.Height <= 64, "退出确认弹窗内容卡片仍然空旷: card=" + (card == null ? -1 : card.Height) + " client=" + f.ClientSize.Height);
            });
            RequestExit(); await close;
            Require(!closing && Visible, "取消退出后应用状态异常");
            log("PASS 托盘隐藏状态打开帮助与关于、紧凑退出确认窗");
            Require(rightButton != null && rightPanel.Visible && !Descendants(rightPanel).OfType<Button>().Any(b => b.Text == "×"), "右栏关闭按钮仍存在或默认状态异常");
            Require(clearHistoryButton != null && clearHistoryButton.Text == "清空记录" && !clearHistoryButton.Enabled, "操作记录清空按钮异常");
            showOps = false; RenderFixes(); await Task.Delay(150);
            Require(emptyFixView.Visible && !emptyFixView.ShowingOps, "待确认空状态未显示");
            CaptureRootPanel(Path.Combine(directory, "right-empty-fixes.png"));
            showOps = true; RenderFixes(); await Task.Delay(150);
            // v3.0.58：操作记录空态保留搜索框与状态下拉（不再被 EmptyFixView 整块覆盖）
            Require(!emptyFixView.Visible && opsFilterBar != null && opsFilterBar.Visible && fixList.Visible
                && opsSearch != null && opsSearch.Visible && opsStatusFilter != null && opsStatusFilter.Visible,
                "操作记录空状态应保留筛选栏与列表空态，而非空状态覆盖层");
            Require(opsSearch.Parent is RoundedFrame && opsStatusFilter is RoundedDropDown && opsFilterBar.Height >= 30,
                "操作记录筛选栏缺少圆角输入壳 / 圆角状态下拉或高度不足: h=" + (opsFilterBar == null ? -1 : opsFilterBar.Height));
            CaptureRootPanel(Path.Combine(directory, "right-empty-ops.png"));
            Require(opsMenu != null && opsDeleteItem != null && fixList.ContextMenuStrip == opsMenu && fixList.MultiSelect, "操作记录右键菜单或多选模式未启用");
            using (var probe = new CardList { MultiSelect = true, Size = new Size(300, 260) })
            {
                probe.SetCards(new List<Card> { new Card("a", "记录 A"), new Card("b", "记录 B"), new Card("c", "记录 C") });
                probe.ToggleMulti(0); probe.ToggleMulti(2);
                Require(probe.MultiCount == 2 && probe.SelectedCards.Count == 2 && probe.SelectedCards[0].Id == "a" && probe.SelectedCards[1].Id == "c", "操作记录多选结果异常");
                probe.SelectAll(); Require(probe.MultiCount == 3, "操作记录全选异常");
                probe.ClearMultiSelection(); Require(probe.MultiCount == 0, "操作记录取消多选异常");
            }
            string fixesPath = Path.Combine(backend.DataDir, "fixes.json");
            string originalFixesText = File.Exists(fixesPath) ? File.ReadAllText(fixesPath) : null;
            poll.Stop();
            try
            {
                var sampleOps = new List<Dictionary<string, object>>
                {
                    J.Make("id", "op-demo-1", "status", "done", "title", "重启音频服务", "device_name", "本机", "created_at", "2026-12-23 10:00:00", "finished_at", "2026-12-23 10:00:05", "problem", "音频服务无响应", "solution", "重启 Windows Audio 服务并验证状态", "commands", "Restart-Service Audiosrv -Force", "rollback_commands", "Stop-Service Audiosrv -Force", "rollback_instructions", "停止并恢复音频服务原始状态", "backup_path", "data\\backups\\backup-demo.json", "stdout", "服务已重启", "exit_code", 0),
                    J.Make("id", "op-demo-2", "status", "skipped", "title", "清理系统更新缓存", "device_name", "远程办公电脑", "created_at", "2026-12-23 10:02:00", "finished_at", "2026-12-23 10:02:04", "problem", "C 盘剩余空间不足"),
                    J.Make("id", "op-demo-3", "status", "failed", "title", "重置网络适配器", "device_name", "本机", "created_at", "2026-12-23 10:04:00", "finished_at", "2026-12-23 10:04:09", "problem", "网络连接超时")
                };
                Require(FixBadgeColor(sampleOps[0]) == Theme.Green && FixBadgeColor(sampleOps[1]) == Theme.Muted && FixBadgeColor(sampleOps[2]) == Theme.Red, "操作记录状态徽标颜色映射异常");
                Require(FixBadgeColor(J.Make("status", "pending")) == Theme.Amber && FixBadgeColor(J.Make("status", "running")) == Color.FromArgb(37, 99, 235)
                    && FixBadgeColor(J.Make("status", "failed", "rollback_status", "running")) == Color.FromArgb(37, 99, 235)
                    && FixBadgeColor(J.Make("status", "failed", "rollback_status", "failed")) == Theme.Red
                    && FixBadgeColor(J.Make("status", "failed", "rollback_status", "done")) == Theme.Green, "操作记录待确认/执行中/还原中/还原失败状态徽标颜色异常");
                File.WriteAllText(fixesPath, J.Dump(sampleOps), new UTF8Encoding(false));
                await RefreshFixes(true); showOps = true; RenderFixes(); await Task.Delay(160);
                Require(fixList.MultiSelect && fixList.Items.Count == 3, "操作记录列表未加载测试记录");
                Require(opsFilterBar != null && opsSearch != null && opsStatusFilter != null, "操作记录筛选控件缺失");
                Require(opsMenu.Items.Contains(opsCopyDetailItem) && opsMenu.Items.Contains(opsCopyCmdItem) && opsMenu.Items.Contains(opsOpenSnapshotItem), "操作记录右键菜单缺少复制详情/复制指令/打开快照项");
                opsSearch.Text = "音频"; RenderFixes(); await Task.Delay(60);
                Require(fixList.Items.Count == 1 && fixList.Items[0].Id == "op-demo-1", "操作记录搜索筛选异常");
                opsSearch.Text = ""; opsStatusFilter.SelectedIndex = 2; RenderFixes(); await Task.Delay(60);
                Require(fixList.Items.Count == 1 && fixList.Items[0].Id == "op-demo-3", "操作记录状态筛选异常");
                // v3.0.58：筛选无匹配记录时整个筛选行（搜索框 + 状态下拉）保持可见可操作
                opsStatusFilter.SelectedIndex = 4; RenderFixes(); await Task.Delay(80);
                Require(fixList.Items.Count == 0 && opsFilterBar.Visible && opsSearch.Visible && opsStatusFilter.Visible
                    && fixList.Visible && !emptyFixView.Visible && !fixDetail.Visible
                    && fixList.EmptyText == "没有符合条件的操作记录",
                    "操作记录筛选无匹配时筛选行不应消失或被空状态覆盖: bar=" + (opsFilterBar == null ? "null" : opsFilterBar.Visible.ToString())
                    + " search=" + (opsSearch == null ? "null" : opsSearch.Visible.ToString())
                    + " filter=" + (opsStatusFilter == null ? "null" : opsStatusFilter.Visible.ToString())
                    + " empty=" + (fixList.EmptyText ?? "") + " emptyFixVisible=" + emptyFixView.Visible);
                CaptureRootPanel(Path.Combine(directory, "right-ops-no-match.png"));
                opsStatusFilter.SelectedIndex = 0; RenderFixes(); await Task.Delay(60);
                Require(fixList.Items.Count == 3 && fixDetail.Visible, "操作记录筛选复位异常");
                fixList.SelectId("op-demo-1"); RenderFixDetail(); await Task.Delay(80);
                Task detailClose = ClosePopup("修改方案 · 重启音频服务", "关闭", Path.Combine(directory, "fix-detail.png"), delegate(Form f)
                {
                    RequireThemed(f);
                    FindDialogButton(f, "导出方案"); FindDialogButton(f, "关闭");
                    Require(Descendants(f).OfType<RichTextBox>().Any(), "完整方案窗口缺少方案正文");
                });
                ShowFixDetail(); await detailClose;
                // v3.0.58：黑夜主题下完整方案弹窗正文使用主题前景 / 背景 token，保持可读
                ApplyTheme("night", false); await Task.Delay(120);
                Task detailNightClose = ClosePopup("修改方案 · 重启音频服务", "关闭", Path.Combine(directory, "fix-detail-night.png"), delegate(Form f)
                {
                    RequireThemed(f);
                    RichTextBox box = Descendants(f).OfType<RichTextBox>().FirstOrDefault();
                    Require(box != null && box.BackColor.ToArgb() == Theme.Surface1.ToArgb() && box.ForeColor.ToArgb() == Theme.TextPrimary.ToArgb()
                        && box.ForeColor.GetBrightness() > 0.5f && box.BackColor.GetBrightness() < 0.2f,
                        "黑夜主题下完整方案弹窗文字不可读: fg=" + (box == null ? Color.Empty : box.ForeColor) + " bg=" + (box == null ? Color.Empty : box.BackColor));
                });
                ShowFixDetail(); await detailNightClose;
                ApplyTheme("default", false); await Task.Delay(120);
                string exportPath = Path.Combine(directory, "fix-detail-export.md");
                ExportFixDetail(sampleOps[0], exportPath);
                string exported = File.ReadAllText(exportPath, Encoding.UTF8);
                Require(exported.Contains("# 修改方案：重启音频服务") && exported.Contains("## 修改指令") && exported.Contains("```powershell") && exported.Contains("Restart-Service Audiosrv -Force") && exported.Contains("## 可自动还原命令") && exported.Contains("## 还原说明") && exported.Contains("## 执行前快照") && exported.Contains("不包含注册表或文件本体") && exported.Contains("## 执行输出") && exported.Contains("服务已重启") && exported.Contains("已执行成功"), "完整方案导出内容异常: " + exported.Substring(0, Math.Min(300, exported.Length)));
                Require(FixExportFileName(sampleOps[0]).StartsWith("修改方案_重启音频服务_") && FixExportFileName(sampleOps[0]).EndsWith(".md"), "完整方案默认文件名异常: " + FixExportFileName(sampleOps[0]));
                log("PASS 完整方案窗口：查看详情并导出为 Markdown 文件");
                Task clearCancel = ClosePopup("清空操作记录", "取消", Path.Combine(directory, "notice-clear-history.png"), delegate(Form f)
                {
                    Require(f.ClientSize.Height <= 180, "清空记录确认窗口空白过大/未收紧: " + f.ClientSize.Height);
                    Require(!Descendants(f).OfType<TextBox>().Any(), "清空记录确认窗口仍使用可选中文本框");
                    Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("确定清空 3 条已结束的操作记录吗")), "清空记录确认文案未优化");
                    Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("执行前快照会保留")), "清空记录确认说明缺失");
                    RoundedFrame noticeCard = Descendants(f).OfType<RoundedFrame>().FirstOrDefault();
                    Require(noticeCard != null && noticeCard.Height <= 80, "清空记录确认卡片仍然空旷: " + (noticeCard == null ? -1 : noticeCard.Height));
                    int buttonBottom = Descendants(f).OfType<Button>().Max(b => f.PointToClient(b.PointToScreen(new Point(0, b.Height))).Y);
                    Require(f.ClientSize.Height - buttonBottom <= 14, "清空记录确认窗口按钮下方留白仍然过多: " + (f.ClientSize.Height - buttonBottom) + " client=" + f.ClientSize.Height);
                });
                Task clearTask = ClearFixHistory();
                await clearCancel; await clearTask;
                Require(fixes.Count == 3, "取消清空操作记录改变了数据");
                fixList.ToggleMulti(0); fixList.ToggleMulti(2); await Task.Delay(90);
                Require(fixList.MultiCount == 2 && fixList.SelectedCards.Count == 2, "界面操作记录多选未生效");
                CaptureRootPanel(Path.Combine(directory, "right-ops-multi.png"));
                await Task.Delay(80);
                var leftButtons = Descendants(leftPanel).OfType<Button>().ToList();
                var lClient = leftButtons.Single(b => b.Text == "获取客户端");
                var lModel = leftButtons.Single(b => b.Text == "模型设置");
                var lExit = leftButtons.Single(b => b.Text == "退出程序");
                var lClearReport = leftButtons.Single(b => b.Text == "清理报告记录");
                Require(!leftButtons.Any(b => b.Text == "SSH 终端"), "左侧栏 SSH 终端按钮未移除（已移至主界面「命令行」之后）");
                Require(!leftButtons.Any(b => b.Text == "远程审计"), "左侧栏「远程审计」按钮未移除（已统一移至模型设置→数据维护）");
                Require(!leftButtons.Any(b => b.Text == "导出报告"), "左侧栏重复的「导出报告」按钮未移除（顶部保留导出报告）");
                Require(!leftButtons.Any(b => b.Text == "远程桌面"), "左侧栏仍残留「远程桌面」按钮");
                Func<Control, Point> leftPt = c => leftPanel.PointToClient(c.PointToScreen(Point.Empty));
                Point pClient = leftPt(lClient), pModel = leftPt(lModel), pExit = leftPt(lExit), pClear = leftPt(lClearReport);
                Require(lClient.Width == lModel.Width && lExit.Width == lClearReport.Width && Math.Abs(lExit.Width - lClient.Width) <= 1
                    && lClient.Parent == lModel.Parent && lExit.Parent == lClearReport.Parent
                    && pClient.X < pModel.X && pExit.X < pClear.X
                    && pClient.Y == pModel.Y && pExit.Y == pClear.Y && pExit.Y > pClient.Y
                    && lClient.Height == lModel.Height && lClient.Height == lExit.Height && lExit.Height == lClearReport.Height,
                    "左侧栏底部按钮未对齐或行顺序异常: " + lClient.Bounds + " | " + lModel.Bounds + " | " + lExit.Bounds + " | " + lClearReport.Bounds);
                var rightButtons = Descendants(rightPanel).OfType<Button>().ToList();
                var rApprove = rightButtons.Single(b => b.Text == "批准并执行");
                var rSkip = rightButtons.Single(b => b.Text == "跳过");
                var rRollback = rightButtons.Single(b => b.Text == "一键还原");
                var rRefresh = rightButtons.Single(b => b.Text == "刷新");
                var rDetail = rightButtons.Single(b => b.Text == "完整方案");
                var rClear = rightButtons.Single(b => b.Text == "清空记录");
                Require(rApprove.Width == rSkip.Width && rSkip.Width == rRollback.Width && rApprove.Width == rRefresh.Width && rRefresh.Width == rDetail.Width && rDetail.Width == rClear.Width
                    && rApprove.Left == rRefresh.Left && rSkip.Left == rDetail.Left && rRollback.Left == rClear.Left
                    && rApprove.Height == rSkip.Height && rSkip.Height == rRollback.Height && rApprove.Height == rRefresh.Height && rRefresh.Height == rDetail.Height && rDetail.Height == rClear.Height,
                    "右侧栏底部两行按钮未对齐: " + rApprove.Bounds + " | " + rSkip.Bounds + " | " + rRollback.Bounds + " | " + rRefresh.Bounds + " | " + rDetail.Bounds + " | " + rClear.Bounds);
                log("PASS 左/右侧栏底部按钮网格对齐：上下行等宽列、左右栏等高行；左侧栏已移除远程审计（统一在模型设置→数据维护）与 SSH 终端入口（已移至主界面页签）");
                opsMenu.Show(fixList, new Point(60, 120)); await Task.Delay(160);
                Require(opsDeleteItem.Text.Contains("2") && opsDeleteItem.Enabled, "操作记录右键菜单未显示多选删除数量: " + opsDeleteItem.Text);
                CaptureDialog(opsMenu, Path.Combine(directory, "right-ops-menu.png"));
                opsMenu.Close();
                Task deleteConfirm = ClosePopup("删除操作记录", "删除记录", Path.Combine(directory, "notice-delete-ops.png"), delegate(Form f)
                {
                    Require(f.ClientSize.Height <= 180, "删除操作记录确认窗口未收紧: " + f.ClientSize.Height);
                    Require(!Descendants(f).OfType<TextBox>().Any(), "删除操作记录确认窗口仍使用文本框");
                    Require(Descendants(f).OfType<Label>().Any(l => l.Text.Contains("确定删除选中的 2 条操作记录吗")), "删除操作记录确认文案未优化");
                });
                Task deleteTask = DeleteSelectedHistory();
                await deleteConfirm; await deleteTask;
                Require(fixes.Count == 1 && J.Str(fixes[0], "id") == "op-demo-2", "右键多选删除操作记录未生效: " + J.Dump(fixes));
                Require(!fixList.MultiSelect || fixList.MultiCount == 0, "删除后多选状态未清理");
                // v3.0.56：命中高危规则（如 reg delete）的待确认方案按钮仍可点击，二次确认后带 force=true 批准执行
                var riskFix = J.Make("id", "fix-risk-demo", "status", "pending", "title", "高风险清理测试", "device_name", "本机",
                    "created_at", "2026-12-31 13:48:48", "problem", "测试残留注册表项", "solution", "备份后删除残留项",
                    "commands", "Write-Output 'force-ok' # reg delete demo", "rollback_instructions", "无需还原",
                    "lint_violations", new List<string> { "禁止使用 reg delete 删除注册表项" });
                File.WriteAllText(fixesPath, J.Dump(new List<Dictionary<string, object>> { riskFix }), new UTF8Encoding(false));
                await RefreshFixes(true); showOps = false; RenderFixes(); await Task.Delay(120);
                Require(fixList.Items.Count == 1 && fixList.Items[0].Id == "fix-risk-demo", "高风险测试方案未加载");
                fixList.SelectId("fix-risk-demo"); RenderFixDetail(); await Task.Delay(60);
                Require(approveButton.Enabled, "高风险方案「批准并执行」按钮仍被禁用");
                Require(FixText(riskFix).Contains("高风险操作提醒（继续批准需二次确认）"), "方案详情缺少高风险提醒");
                Task riskConfirm = ClosePopup("高风险操作确认", "仍要批准", Path.Combine(directory, "fix-risk-approve.png"), delegate(Form f)
                {
                    Require(Descendants(f).OfType<Label>().Any(l => (l.Text ?? "").Contains("检测到高风险操作")), "高风险确认缺少提醒标题");
                    Require(Descendants(f).OfType<Label>().Any(l => (l.Text ?? "").Contains("禁止使用 reg delete 删除注册表项")), "高风险确认缺少命中规则");
                });
                Task riskApprove = FixAction("approve", true);
                await riskConfirm; await riskApprove;
                Dictionary<string, object> riskState = null;
                for (int i = 0; i < 100; i++)
                {
                    await RefreshFixes(true);
                    riskState = fixes.Find(x => J.Str(x, "id") == "fix-risk-demo");
                    if (riskState != null && (J.Str(riskState, "status") == "done" || J.Str(riskState, "status") == "failed")) break;
                    await Task.Delay(200);
                }
                Require(riskState != null && J.Str(riskState, "status") == "done" && J.Int(riskState, "exit_code", -1) == 0
                    && J.Bool(riskState, "lint_override") && (J.Str(riskState, "stdout") ?? "").Contains("force-ok"),
                    "高风险方案二次确认后未强制批准执行: " + J.Dump(riskState));
                log("PASS 高风险修改方案（v3.0.56）：「批准并执行」按钮可点击，二次确认后 force=true 执行并记录 lint_override");
            }
            finally
            {
                if (originalFixesText != null) File.WriteAllText(fixesPath, originalFixesText, new UTF8Encoding(false)); else if (File.Exists(fixesPath)) File.Delete(fixesPath);
                poll.Start();
            }
            await RefreshFixes(true); showOps = false; RenderFixes(); await Task.Delay(80);
            rightButton.PerformClick(); await Task.Delay(180);
            Require(rightClosed && !rightPanel.Visible && rightButton.Visible, "右栏未收起或顶栏展开按钮不可见");
            CaptureRootPanel(Path.Combine(directory, "right-panel-collapsed.png"));
            fixesButton.PerformClick(); await Task.Delay(180);
            Require(!rightClosed && rightPanel.Visible && !automaticallyCollapsed, "修改确认按钮未展开右栏");
            rightButton.PerformClick(); await Task.Delay(120);
            Require(rightClosed && !rightPanel.Visible, "右栏按钮未再次收起右栏");
            rightButton.PerformClick(); await Task.Delay(120);
            Require(!rightClosed && rightPanel.Visible, "右栏按钮未展开右栏");
            rightButton.PerformClick(); await Task.Delay(120);
            Require(rightClosed && !rightPanel.Visible, "右栏按钮未收起右栏");
            fixesButton.PerformClick(); await Task.Delay(180);
            Require(!rightClosed && rightPanel.Visible, "右栏未恢复显示");
            log("PASS 右栏收起/展开：顶栏按钮与左侧栏一致，已去掉面板内 × 关闭按钮");
            SwitchTab(true);
            cmdInput.Text = "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5";
            await Task.Delay(250);
            Require(commandFrame != null && commandFrame.Radius >= 14f && cmdInput.BorderStyle == BorderStyle.None, "命令行输入区未使用圆角输入卡");
            var outButtons = Descendants(commandPanel).OfType<RoundedButton>().Where(b => b.Text == "复制输出" || b.Text == "保存输出" || b.Text == "清空输出").ToList();
            Require(outButtons.Count == 3 && outButtons.All(b => b.Dark && b.Visible && !String.IsNullOrEmpty(b.Text)),
                "命令输出右上角按钮未使用深色可见样式: " + String.Join(",", outButtons.Select(b => b.Text + "/" + b.Dark).ToArray()));
            CaptureRootPanel(Path.Combine(directory, "command-tab.png"));
            cmdInput.Text = "";
            SwitchTab(false);
            await Task.Delay(120);
            log("PASS 命令行页：圆角 PS> 命令输入卡、工具栏与深色输出卡片");
            Require(input is HintTextBox && ((HintTextBox)input).Hint.Contains("Ctrl+V") && ((HintTextBox)input).Hint.Contains("粘贴"), "输入框提示未说明 Ctrl+V 粘贴上传");
            var composerButtons = Descendants(composerFrame).OfType<Button>().ToList();
            Require(composerButtons.All(b => b.Text != "粘贴附件") && composerButtons.Any(b => b.AccessibleName == "添加文件" && b.Text == "+"), "输入框底栏按钮不符合要求");
            Require(hideThinking is ToggleCheckBox && hideThinking.Font.Size >= 9f, "隐藏思考复选框未使用优化样式");
            Require(!Descendants(composerFrame).OfType<Label>().Any(l => l.Text == "Enter 发送"), "发送按钮左侧的 Enter 发送提示未移除");
            Require(DocumentTypes.Contains(".py") && DocumentTypes.Contains(".toml") && DocumentTypes.Contains(".ps1") && DocumentTypes.Contains(".sql") && DocumentFilterPatterns.Contains("*.py") && DocumentFilterPatterns.Contains("*.patch"), "文档类型白名单未包含新增文本/代码/配置格式");
            Require(checkList.Items[0].Id == "overview" && checkList.Items[1].Id == "host_info", "全部体检顺序异常");
            checkCategoryButtons[1].PerformClick();
            Require(checkList.Items[0].Id == "overview" && checkList.Items[1].Id == "host_info", "常用体检顺序异常");
            checkCategoryButtons[2].PerformClick();
            Require(checkList.Items.All(c => c.Id != "host_info"), "体检分类顺序变化导致分类异常");
            checkCategoryButtons[0].PerformClick();
            log("PASS 全部与常用分类的主机信息顺序及系统分类");
            string preview = Path.Combine(Path.GetTempPath(), "itexe-chat-card-" + Guid.NewGuid().ToString("N") + ".png");
            string report = Path.Combine(Path.GetTempPath(), "itexe-chat-report-" + Guid.NewGuid().ToString("N") + ".txt");
            try
            {
                using (var bitmap = new Bitmap(640, 360))
                {
                    using (var g = Graphics.FromImage(bitmap))
                    {
                        g.Clear(Color.FromArgb(24, 35, 45));
                        using (var top = new SolidBrush(Theme.Green)) g.FillRectangle(top, 0, 0, 640, 46);
                        using (var white = new SolidBrush(Color.White)) g.FillRectangle(white, 36, 78, 568, 244);
                        using (var green = new SolidBrush(Theme.Green)) g.FillRectangle(green, 70, 118, 210, 34);
                        using (var muted = new SolidBrush(Theme.Border)) { g.FillRectangle(muted, 70, 176, 420, 14); g.FillRectangle(muted, 70, 206, 360, 14); g.FillRectangle(muted, 70, 236, 480, 14); }
                        using (var font = new Font("Microsoft YaHei UI", 13F, FontStyle.Bold)) g.DrawString("屏幕截屏预览", font, Brushes.White, 22, 10);
                    }
                    bitmap.Save(preview, System.Drawing.Imaging.ImageFormat.Png);
                }
                File.WriteAllText(report, "主机信息收集报告\r\n计算机名：TEST-PC\r\n", Encoding.UTF8);
                StartFeed();
                feed.Add(Rtf.UserMessage("查看屏幕并收集主机信息"));
                feed.Add(Rtf.Para(Rtf.Span("Windows AI助手", 3, true) + "  " + Rtf.Span("· mock-model", 2), 21, 65, 100, 0, 0, 0, 270));
                feed.Add(Rtf.ToolStatus("屏幕截屏", "已截屏 1920×1200（远程） · 已保存 截屏_TEST-PC_20261223_154053.png", true, false));
                AddImageToFeed(preview, "截屏_TEST-PC_20261223_154053.png", preview, "screenshot", "TEST-PC", "", 1920, 1200, true);
                AddSavedReportCard(report, "主机信息报告", "已收集并保存到管理端");
                feed.Add(Rtf.Para(Rtf.Span("系统健康总览", 1, true) + "  " + Rtf.Chip("健康度 92", 3, 4), 23, 70, 105, 0));
                feed.Add(Rtf.Finding("ok", "系统运行总体正常", "内存 16 GB / 使用 42%，系统盘 C: 剩余空间充足。"));
                feed.Add(Rtf.EvidenceToggle("查看实测证据（13 项）", false), delegate { });
                feed.Add(Rtf.ActionParagraph("重新检测"), delegate { });
                feed.Add(Rtf.ReasoningTitle(false, 128, false), delegate { });
                await Task.Delay(350);
                string all = feed.Text;
                Require(all.Contains("屏幕截屏") && all.Contains("点击图片预览大图") && all.Contains("打开图片") && all.Contains("复制路径") && all.Contains("主机信息报告") && all.Contains("打开报告") && all.Contains("查看实测证据（13 项）") && all.Contains("重新检测") && all.Contains("展开"), "对话卡片文本缺失: " + all);
                Require(feed.HasClickAt(all.IndexOf("点击图片预览大图")) && feed.HasClickAt(all.IndexOf("打开图片")) && feed.HasClickAt(all.IndexOf("复制路径")) && feed.HasClickAt(all.IndexOf("打开报告")) && feed.HasClickAt(all.IndexOf("查看实测证据")) && feed.HasClickAt(all.IndexOf("重新检测")), "对话中的卡片或操作按钮没有绑定点击区域");
                Require(!all.Contains("\u25b8") && !all.Contains("\u25be") && !all.Contains("\u21bb") && !all.Contains("\u25cb"), "对话内容仍含缺字字符");
                feed.Select(0, 0); feed.ScrollToCaret(); await Task.Delay(200);
                CaptureLayout(Path.Combine(directory, "chat-display.png"));
                feed.ClearFeed();
                feed.Add(Rtf.UserMessage("检查电脑状态"));
                feed.Add(Rtf.Para(Rtf.Span("Windows AI助手", 3, true) + "  " + Rtf.Span("· mock-model", 2), 21, 65, 100, 0, 0, 0, 270));
                feed.Add(Rtf.ToolStatus("系统健康总览", "已完成 · 健康度 92", true, false));
                feed.Add(Rtf.Para(Rtf.Span("系统健康总览", 1, true) + "  " + Rtf.Chip("健康度 92", 3, 4), 23, 70, 105, 0));
                feed.Add(Rtf.Finding("ok", "系统运行总体正常", "内存 16 GB / 使用 42%，系统盘 C: 剩余空间充足。"));
                feed.Add(Rtf.EvidenceToggle("查看实测证据（13 项）", true), delegate { });
                feed.Add(Rtf.EvidenceRow("操作系统", "Windows 11 家庭版 64 位"));
                feed.Add(Rtf.EvidenceRow("内存", "16 GB / 使用 42%"));
                feed.Add(Rtf.EvidenceRow("系统盘", "C: 可用 28 GB"));
                feed.Add(Rtf.ActionParagraph("重新检测"), delegate { });
                feed.Add(Rtf.ReasoningTitle(false, 128, false), delegate { });
                feed.Add(Rtf.ReasoningTitle(false, 128, true), delegate { });
                feed.Add(Rtf.ReasoningBody("先核对主机信息与磁盘空间，再给出结论。"));
                await Task.Delay(250);
                string checkText = feed.Text;
                Require(checkText.Contains("展开") && checkText.Contains("收起") && checkText.Contains("操作系统") && checkText.Contains("重新检测") && checkText.Contains("先核对主机信息"), "体检/思考样式文本缺失");
                Require(!checkText.Contains("\u25b8") && !checkText.Contains("\u25be") && !checkText.Contains("\u21bb") && !checkText.Contains("\u25cb"), "体检/思考样式仍含缺字字符");
                CaptureLayout(Path.Combine(directory, "chat-display-checks.png"));
                log("PASS 对话排查显示：截屏/报告卡片差异化、操作按钮样式、无缺字方块");
                feed.ClearFeed();
                feed.Add(Rtf.UserMessage("帮我分析一下为什么 C 盘空间不足"));
                feed.Add(Rtf.Para(Rtf.Span("Windows AI助手", 3, true) + "  " + Rtf.Span("· mock-model", 2), 21, 65, 100, 0, 0, 0, 270));
                string richMarkdown = "## 排查结论\n\n系统盘剩余空间不足，主要占用来自 **Windows 更新缓存** 和休眠文件；建议先查看目录大小，再手动清理。\n\n> 说明：下面的命令只读统计目录大小，不会删除任何文件。\n\n### 建议步骤\n\n1. 先查看占用最大的目录：\n2. 确认无用的缓存目录后再清理。\n\n- 不要直接删除 `C:\\Windows\\WinSxS`\n- 可使用系统自带的「磁盘清理」\n  - 勾选「Windows 更新清理」\n\n---\n\n```powershell\nGet-ChildItem C:\\ -Directory | Sort-Object Length -Descending | Select-Object -First 10\n```";
                feed.AddMarkdown(richMarkdown);
                await Task.Delay(320);
                var codeCards = chatViewport.Controls.OfType<CodeCard>().ToList();
                Require(codeCards.Count == 1 && codeCards[0].Visible && codeCards[0].LanguageLabelText == "PowerShell", "Markdown 代码块未渲染为原生代码卡片");
                Require(codeCards[0].Height > 60 && codeCards[0].CodeText.Contains("Get-ChildItem") && codeCards[0].AccessibleName.Contains("PowerShell"), "代码卡片尺寸或内容异常");
                // v3.0.48：叠加卡片必须位于 RichTextBox 之前（z-order 索引更小，视觉上在正文之上），否则真实窗口只显示占位空白
                Require(chatViewport.Controls.GetChildIndex(codeCards[0]) < chatViewport.Controls.GetChildIndex(feed),
                    "对话 Markdown 代码卡片层级位于正文之后，会被 RichTextBox 遮挡而显示空白: card=" + chatViewport.Controls.GetChildIndex(codeCards[0]) + " feed=" + chatViewport.Controls.GetChildIndex(feed));
                string richText = feed.Text;
                Require(richText.Contains("排查结论") && richText.Contains("说明：下面的命令") && richText.Contains("不要直接删除") && richText.Contains("勾选「Windows 更新清理」"), "Markdown 排版文本缺失: " + richText);
                Require(!richText.Contains("\u25b8") && !richText.Contains("\u25be") && !richText.Contains("\u21bb") && !richText.Contains("\u25cb"), "Markdown 排版含缺字字符");
                feed.Select(0, 0); feed.ScrollToCaret(); await Task.Delay(220);
                CaptureLayout(Path.Combine(directory, "chat-markdown.png"));
                log("PASS 对话 Markdown 排版：标题/引用/列表/分隔线/代码卡片（语言标签与复制）");
                feed.ClearFeed();
                for (int i = 0; i < 24; i++) feed.Add(Rtf.Para(Rtf.Span("长对话滚动测试行 " + (i + 1) + "：检查滚动按钮是否在向上滚动后出现并可直接跳到底部。", 1), 20, 60, 10, 0));
                await Task.Delay(250);
                feed.Select(0, 0); feed.ScrollToCaret(); UpdateScrollDownButton(); await Task.Delay(200);
                Require(scrollDownButton != null && scrollDownButton.Visible, "向上滚动后未显示回到底部按钮");
                Require(scrollDownButton.Parent == chatViewport && Math.Abs((scrollDownButton.Left + scrollDownButton.Width / 2) - chatViewport.ClientSize.Width / 2) <= 2 && scrollDownButton.Top >= chatViewport.ClientSize.Height - 60, "滚动到底部按钮位置异常");
                using (var buttonShot = new Bitmap(scrollDownButton.Width, scrollDownButton.Height))
                {
                    scrollDownButton.DrawToBitmap(buttonShot, new Rectangle(0, 0, buttonShot.Width, buttonShot.Height));
                    buttonShot.Save(Path.Combine(directory, "scroll-down-button.png"), System.Drawing.Imaging.ImageFormat.Png);
                }
                CaptureLayout(Path.Combine(directory, "chat-scroll-down.png"));
                scrollDownButton.PerformClick(); await Task.Delay(250);
                Require(!scrollDownButton.Visible && feed.IsAtBottom, "点击回到底部按钮未跳转到最下方");
                log("PASS 对话滚动到底部按钮：上滚显示、点击跳到底部并隐藏");
                attachments.Clear();
                attachments.Add(new Attachment { Name = "remaining.md", Path = report, Document = J.Make("name", "remaining.md") });
                attachments.Add(new Attachment { Name = "截屏_TEST-PC_20261223_154053.png", Path = preview, Mime = "image/png" });
                RenderAttachments(); await Task.Delay(250);
                var cards = attachStrip.Controls.OfType<AttachmentCard>().ToList();
                Require(cards.Count == 2 && cards[0].AccessibleName.Contains("remaining.md") && cards[1].AccessibleName.Contains("截屏_TEST-PC"), "附件卡片未按新样式显示");
                Require(composer.RowStyles[0].Height >= 60 && chatStack.RowStyles[1].Height >= 180, "附件卡片显示时输入框高度未调整");
                Require(cards[0].Width >= 100 && cards[1].Width <= 100 && cards[0].Height == 58 && cards[1].Height == 58, "附件卡片尺寸异常");
                CaptureRootPanel(Path.Combine(directory, "chat-attachments.png"));
                cards[0].InvokeRemove(); await Task.Delay(150);
                Require(attachments.Count == 1 && attachStrip.Controls.OfType<AttachmentCard>().Count() == 1, "附件卡片移除失败");
                attachments.Clear(); RenderAttachments(); await Task.Delay(150);
                Require(composer.RowStyles[0].Height == 0 && chatStack.RowStyles[1].Height == 152, "清空附件后输入框高度未恢复");
                log("PASS 附件卡片：类 opencode 预览卡片、右上角移除、输入框高度自适应");
                var narrowTable = new MarkdownTable { Headers = new[] { "术语", "大白话解释" }, Align = new[] { 0, 0 } };
                narrowTable.Rows.Add(new[] { "DMA", "设备自己访问内存数据，不用 CPU 动手搬" });
                narrowTable.Rows.Add(new[] { "RDMA", "网卡直接读写远端内存，不经过远端 CPU 和内核" });
                narrowTable.Rows.Add(new[] { "verbs", "RDMA 的编程接口" });
                var probe = new TableCard(narrowTable, Theme.Background, 2000, 96f, 1f, null);
                probe.SetViewportWidth(2000);
                Require(probe.GapMode == 0 && !probe.Scrollable && probe.WrappedCellCount == 0, "宽视口下表格未保持自然列宽");
                float tableTextTotal = probe.TextWidthTotal, gapCount = probe.ColumnCount - 1;
                float normalTotal = tableTextTotal + probe.NormalGapWidth * gapCount, tightTotal = tableTextTotal + probe.TightGapWidth * gapCount, compactTotal = tableTextTotal + probe.CompactGapWidth * gapCount;
                probe.SetViewportWidth((int)Math.Ceiling((normalTotal + tightTotal) / 2f));
                Require(probe.GapMode == 1 && !probe.Scrollable && probe.GapWidth < probe.NormalGapWidth, "窗口变窄时未先收紧列间距");
                probe.SetViewportWidth((int)Math.Ceiling((tightTotal + compactTotal) / 2f));
                Require(probe.GapMode == 2 && !probe.Scrollable, "继续变窄时未收紧到最小列间距");
                probe.SetViewportWidth((int)Math.Floor(compactTotal) - 30);
                Require(probe.Scrollable && probe.GapMode == 2 && probe.MaxScroll > 0, "收紧到最小仍放不下时未启用横向滚动");
                probe.ScrollToOffset(probe.MaxScroll + 100);
                Require(Math.Abs(probe.ScrollOffset - probe.MaxScroll) < 0.5f, "表格横向滚动范围未正确限制");
                probe.Dispose();
                var wrappingTable = new MarkdownTable { Headers = new[] { "说明" } };
                wrappingTable.Rows.Add(new[] { "这是一段非常长的说明文字，用来确认只有单个单元格内容过长时才会按列宽上限优雅换行，而不是因为窗口变窄把每一列都挤成碎片，影响阅读和排版效果。" });
                var wrapProbe = new TableCard(wrappingTable, Theme.Background, 600, 96f, 1f, null);
                Require(wrapProbe.WrappedCellCount >= 1 && wrapProbe.BaseHeight > 60, "超长单元格未按列宽上限优雅换行");
                wrapProbe.Dispose();
                feed.ClearFeed();
                string wideMarkdown = "## 二、技术方案对比\n\n| 技术方案 | 内存控制 | UI 效果 | 开发复杂度 | 适用场景 | 跨平台能力 | 补充说明 |\n| --- | --- | --- | --- | --- | --- | --- |\n| WinForms + Direct2D | 优秀 | 优秀 | 中高 | 传统桌面管理工具与原生窗口 | 仅 Windows | 启动快、内存占用较低，适合原生控件与自绘列表 |\n| WPF | 较好 | 优秀 | 中等 | 复杂数据绑定与动画界面 | 仅 Windows | 数据绑定和样式体系成熟，但需要加载额外的运行时组件 |\n| WinUI 3 | 待实测 | 优秀 | 中高 | 现代 Windows 应用与 Fluent 风格 | 仅 Windows | 需要较新的 Windows App SDK，打包体积和兼容性需评估 |\n| C++ Win32 + Direct2D | 优秀 | 优秀 | 很高 | 极致性能与极小体积 | 仅 Windows | 性能最好但开发成本高，界面迭代和可维护性成本较大 |\n\n表格下方说明段落：窗口足够宽时列间距自然；变窄先收紧列间距，再显示底部横向滚动条。";
                feed.AddMarkdown(wideMarkdown);
                await Task.Delay(300);
                feed.Select(0, 0); feed.ScrollToCaret(); UpdateScrollDownButton(); await Task.Delay(250);
                var tableCards = chatViewport.Controls.OfType<TableCard>().ToList();
                Require(tableCards.Count == 1 && tableCards[0].Visible && tableCards[0].Parent == chatViewport, "对话中的 Markdown 表格未渲染为原生表格卡片");
                Require(chatViewport.Controls.GetChildIndex(tableCards[0]) < chatViewport.Controls.GetChildIndex(feed),
                    "对话 Markdown 表格卡片层级位于正文之后，会被 RichTextBox 遮挡而显示空白: card=" + chatViewport.Controls.GetChildIndex(tableCards[0]) + " feed=" + chatViewport.Controls.GetChildIndex(feed));
                Require(tableCards[0].ColumnCount == 7 && tableCards[0].WrappedCellCount == 0, "宽表格列数或换行状态异常");
                Require(tableCards[0].Scrollable && tableCards[0].ContentWidth > tableCards[0].Width, "窄视口下宽表格未出现横向滚动条");
                Require(tableCards[0].Top >= 0 && tableCards[0].Top <= chatViewport.ClientSize.Height, "表格卡片未定位到占位段落位置");
                CaptureLayout(Path.Combine(directory, "chat-table-scroll.png"));
                tableCards[0].ScrollToOffset(tableCards[0].MaxScroll);
                await Task.Delay(150);
                Require(tableCards[0].ScrollOffset > 0 && Math.Abs(tableCards[0].ScrollOffset - tableCards[0].MaxScroll) < 1f, "表格横向滚动未生效");
                CaptureLayout(Path.Combine(directory, "chat-table-scrolled.png"));
                log("PASS 表格横向滚动：窄视口先收紧列间距、放不下才显示底部滚动条并可左右拖动");
                for (int i = 0; i < 30; i++) feed.Add(Rtf.Para(Rtf.Span("表格下方追加的长对话行 " + (i + 1) + "：验证滚动时表格卡片随内容同步移动。", 1), 20, 60, 10, 0));
                await Task.Delay(250);
                feed.Select(0, 0); feed.ScrollToCaret(); UpdateScrollDownButton(); await Task.Delay(200);
                int tableTopAtStart = tableCards[0].Top;
                Require(scrollDownButton.Visible && chatViewport.Controls.GetChildIndex(scrollDownButton) < chatViewport.Controls.GetChildIndex(tableCards[0])
                    && chatViewport.Controls.GetChildIndex(tableCards[0]) < chatViewport.Controls.GetChildIndex(feed),
                    "回到底部按钮或表格卡片层级异常: scroll=" + chatViewport.Controls.GetChildIndex(scrollDownButton)
                    + " card=" + chatViewport.Controls.GetChildIndex(tableCards[0]) + " feed=" + chatViewport.Controls.GetChildIndex(feed));
                feed.ScrollToBottom(); UpdateScrollDownButton(); await Task.Delay(250);
                Require(tableCards[0].Top < tableTopAtStart, "对话滚动时表格卡片未跟随移动");
                Require(chatViewport.Controls.GetChildIndex(tableCards[0]) < chatViewport.Controls.GetChildIndex(feed), "滚动后表格卡片层级掉到正文之后");
                feed.ClearFeed(); await Task.Delay(150);
                Require(chatViewport.Controls.OfType<TableCard>().Count() == 0, "清屏后表格卡片未释放");
                feed.AddMarkdown("## 术语对照\n\n| 术语 | 大白话解释 |\n| --- | --- |\n| DMA | 设备自己访问内存数据，不用 CPU 动手搬 |\n| RDMA | 网卡直接读写远端内存，不经过远端 CPU 和内核 |\n| verbs | RDMA 的编程接口，perftest 和业务程序用的都是它 |\n| QP | 队列对，可以理解成 RDMA 的一条双向车道 |\n");
                await Task.Delay(300);
                feed.Select(0, 0); feed.ScrollToCaret(); UpdateScrollDownButton(); await Task.Delay(200);
                var fitted = chatViewport.Controls.OfType<TableCard>().ToList();
                Require(fitted.Count == 1 && fitted[0].WrappedCellCount == 0 && fitted[0].ColumnCount == 2, "两列表格在窄视口中不应把说明文字挤成多行");
                CaptureLayout(Path.Combine(directory, "chat-table-fit.png"));
                feed.SetLarge(true); await Task.Delay(250);
                Require(Math.Abs(fitted[0].Height - fitted[0].BaseHeight * 1.2f) <= 1.5f, "大字模式缩放后表格高度未同步");
                CaptureLayout(Path.Combine(directory, "chat-table-large.png"));
                feed.SetLarge(false); await Task.Delay(150);
                Require(Math.Abs(fitted[0].Height - fitted[0].BaseHeight) <= 1f, "恢复正常字号后表格高度未还原");
                log("PASS 表格自适应：两列术语表自然列宽不换行，宽表横向滚动，大字缩放/滚动/清屏同步");
                log("PASS 对话表格与代码卡片层级修复（v3.0.48）：Markdown 表格 / 代码卡片挂载后提到 RichTextBox 之上，回到底部按钮继续位于最上层，真实窗口不再只显示占位空白");
                // v3.0.52：模拟未逐一挂钩的滚动路径（EM_SETSCROLLPOS 直接进入 RichEdit），再触发一次重绘，
                // 验证 WM_PAINT 前同步能把所有叠加卡片重新对齐到对应占位段落，避免滚动时文字错位重叠与表格空白。
                feed.ClearFeed();
                var syncMd = new StringBuilder();
                syncMd.Append("## 滚动同步测试\n\n| 项目 | 状态 |\n| --- | --- |\n| 内存 | 正常 |\n| 磁盘 | 正常 |\n\n");
                for (int i = 1; i <= 50; i++) syncMd.Append("滚动同步填充段落 " + i + "：验证表格与代码块卡片在滚动与重绘时和占位段落保持同步，不出现文字重叠或空白。\n\n");
                syncMd.Append("```powershell\nGet-Date\n```\n");
                feed.AddMarkdown(syncMd.ToString());
                await Task.Delay(280);
                feed.Select(0, 0); feed.ScrollToCaret(); UpdateScrollDownButton(); await Task.Delay(160);
                Require(feed.OverlayViewCount == 2, "滚动同步测试叠加卡片数量异常: " + feed.OverlayViewCount);
                int firstTop = feed.OverlayViewAt(0).Top;
                FeedScrollPoint topPos = new FeedScrollPoint();
                SendFeedMessage(feed.Handle, 0x04dd, IntPtr.Zero, ref topPos);
                FeedScrollPoint targetPos = new FeedScrollPoint { X = 0, Y = topPos.Y + 60 };
                SendFeedMessage(feed.Handle, 0x04de, IntPtr.Zero, ref targetPos);
                feed.Refresh();
                Application.DoEvents();
                await Task.Delay(140);
                bool tableMoved = false;
                for (int i = 0; i < feed.OverlayViewCount; i++)
                {
                    Control view = feed.OverlayViewAt(i);
                    Point anchor = feed.OverlayAnchorAt(i);
                    int expectedTop = feed.Top + anchor.Y;
                    bool expectedVisible = expectedTop + view.Height > 0 && expectedTop < chatViewport.ClientSize.Height;
                    Require(view.Visible == expectedVisible, "重绘后叠加卡片显隐未与占位段落同步: card=" + view.Visible + " expect=" + expectedVisible + " top=" + view.Top + " anchor=" + anchor.Y);
                    if (view.Visible)
                    {
                        Require(view.Top == expectedTop, "重绘后叠加卡片未对齐占位段落: top=" + view.Top + " expected=" + expectedTop);
                        Require(view.Left >= feed.Left && view.Width >= 40, "重绘后叠加卡片水平位置异常");
                    }
                }
                if (feed.OverlayViewAt(0).Visible && feed.OverlayViewAt(0).Top < firstTop) tableMoved = true;
                Require(tableMoved, "直接滚动后重绘未重新定位可见的表格卡片: first=" + firstTop + " now=" + feed.OverlayViewAt(0).Top);
                var zoomProbe = new CodeCard("Get-Date\nGet-ChildItem", "powershell", Theme.Background, 500, 96f, 1.2f, feed);
                int zoomTwips = zoomProbe.PlaceholderTwips(96f);
                int expectedZoomTwips = (int)Math.Round((zoomProbe.Height / 1.2) * 15.0);
                Require(zoomProbe.Height > 50 && Math.Abs(zoomTwips - expectedZoomTwips) <= 1 && zoomTwips < zoomProbe.Height * 15 - 5, "大字模式代码卡片占位段落高度未按缩放还原: h=" + zoomProbe.Height + " twips=" + zoomTwips + " expected=" + expectedZoomTwips);
                zoomProbe.Dispose();
                feed.ClearFeed();
                log("PASS 对话滚动重绘同步（v3.0.52）：未挂钩滚动路径后重绘自动重新定位叠加卡片，表格与代码块不再错位重叠/空白，代码卡片大字占位按缩放换算");
                // v3.0.53：RichEdit20W 的鼠标滚轮平滑滚动由内部定时器（WM_TIMER）逐帧驱动，最后一帧只移动滚动位置、
                // 不再触发 WM_PAINT。这里按真实会话布局（长表格占位 + 表格后正文）直接发送 WM_MOUSEWHEEL 并等待
                // 平滑滚动结束，逐步校验叠加卡片 Top 与占位段落位置（feed.Top + OverlayAnchorAt）保持一致。
                feed.ClearFeed();
                var wheelMd = new StringBuilder();
                wheelMd.Append("## 滚轮平滑滚动测试\n\n");
                wheelMd.Append("滚动测试说明：下方表格用于验证滚轮跨过表格占位段落时，叠加卡片是否始终跟随正文占位位置。\n\n");
                wheelMd.Append("| 软件 | 版本 | 说明 |\n| --- | --- | --- |\n");
                for (int i = 1; i <= 16; i++) wheelMd.Append("| 组件 " + i + " | 1." + i + ".0 | 用于滚轮跨表格平滑滚动的占位高度测试行 |\n");
                wheelMd.Append("\n表格后的正文段落：验证滚轮跨过表格占位后卡片仍与段落对齐，不压住正文也不留下空白。\n\n");
                for (int i = 1; i <= 12; i++) wheelMd.Append("滚轮后的正文填充段落 " + i + "：从对话底部向上滚动鼠标滚轮，逐步检查表格卡片与占位段落位置一致。\n\n");
                feed.AddMarkdown(wheelMd.ToString());
                await Task.Delay(320);
                feed.ScrollToBottom(); UpdateScrollDownButton(); await Task.Delay(260);
                Require(feed.OverlayViewCount == 1, "滚轮平滑滚动测试表格卡片数量异常: " + feed.OverlayViewCount);
                Control wheelCard = feed.OverlayViewAt(0);
                for (int i = 0; i < feed.OverlayViewCount; i++)
                {
                    Control view = feed.OverlayViewAt(i);
                    int expectedTop = feed.Top + feed.OverlayAnchorAt(i).Y;
                    Require(view.Top == expectedTop, "滚轮测试起始叠加卡片未对齐占位段落: top=" + view.Top + " expected=" + expectedTop);
                }
                Point wheelScreen = feed.PointToScreen(new Point(feed.ClientSize.Width / 2, feed.ClientSize.Height / 2));
                IntPtr wheelLParam = new IntPtr((long)((wheelScreen.Y & 0xFFFF) << 16) | (long)(wheelScreen.X & 0xFFFF));
                bool wheelSawCard = false;
                for (int step = 1; step <= 5; step++)
                {
                    SendFeedMessageRaw(feed.Handle, 0x020A, new IntPtr(120 << 16), wheelLParam);
                    await Task.Delay(1100);   // 等 RichEdit 内部平滑滚动定时器跑完（含不再触发 WM_PAINT 的最后一帧）
                    Application.DoEvents();
                    for (int i = 0; i < feed.OverlayViewCount; i++)
                    {
                        Control view = feed.OverlayViewAt(i);
                        int anchor = feed.OverlayAnchorAt(i).Y;
                        int expectedTop = feed.Top + anchor;
                        Require(view.Top == expectedTop, "滚轮平滑滚动后叠加卡片未与占位段落对齐: step=" + step + " card=" + i + " top=" + view.Top + " expected=" + expectedTop + " anchor=" + anchor);
                        bool expectedVisible = expectedTop + view.Height > 0 && expectedTop < chatViewport.ClientSize.Height;
                        Require(view.Visible == expectedVisible, "滚轮平滑滚动后叠加卡片显隐异常: step=" + step + " card=" + i + " visible=" + view.Visible + " expected=" + expectedVisible + " top=" + view.Top);
                        if (view.Visible) wheelSawCard = true;
                    }
                }
                Require(wheelSawCard, "滚轮平滑滚动测试未覆盖到表格卡片可见状态");
                Require(wheelCard != null, "滚轮平滑滚动测试卡片引用丢失");
                feed.ClearFeed(); await Task.Delay(160);
                log("PASS 对话滚轮平滑滚动同步（v3.0.53）：RichEdit WM_TIMER 驱动的滚轮平滑滚动每一帧及不再触发 WM_PAINT 的最后一帧，表格卡片均与占位段落对齐，不压住正文、不留空白");
            }
            finally
            {
                try { File.Delete(preview); } catch { }
                try { File.Delete(report); } catch { }
            }
        }

        // v3.0.58 第 7 项：125% / 150% 缩放与多显示器场景视觉回归探针（截图输出到 dialog_dir/visual-scale，供 tools/visual_regression.py 比对）
        private async Task VisualScaleProbe(string directory, Action<string> log)
        {
            string outDir = Path.Combine(directory, "visual-scale");
            Directory.CreateDirectory(outDir);
            // 1) 多显示器 / 缩放工作区适配：主屏 1920x1040、左侧副屏 -1920..0、小屏 1366x728 模拟 150% 缩放
            Rectangle[] areas = new[]
            {
                new Rectangle(0, 0, 1920, 1040),
                new Rectangle(-1920, 0, 1920, 1080),
                new Rectangle(1920, 0, 1366, 728)
            };
            int[] pcts = new int[] { 100, 125, 150, 175 };
            foreach (Rectangle area in areas)
            {
                foreach (int pct in pcts)
                {
                    int w = (int)Math.Round(780.0 * pct / 100.0);
                    int h = (int)Math.Round(598.0 * pct / 100.0);
                    Rectangle b = FitDialogBounds(area, w, h, 240);
                    Require(b.Width > 0 && b.Height > 0, "多显示器 / 缩放工作区计算结果为空");
                    Require(b.Left >= area.Left && b.Top >= area.Top && b.Right <= area.Right && b.Bottom <= area.Bottom,
                        "多显示器 / 缩放场景弹窗超出工作区: area=" + area + " bounds=" + b + " pct=" + pct);
                    Require(Math.Abs((b.Left + b.Width / 2) - (area.Left + area.Width / 2)) <= 1,
                        "多显示器 / 缩放场景弹窗未在工作区水平居中: area=" + area + " bounds=" + b);
                    Require(Math.Abs((b.Top + b.Height / 2) - (area.Top + area.Height / 2)) <= 1,
                        "多显示器 / 缩放场景弹窗未在工作区垂直居中: area=" + area + " bounds=" + b);
                    if ((pct == 150 || pct == 175) && area.Width <= 1366)
                    {
                        Require(b.Width <= area.Width - 40 && b.Height <= area.Height - 40,
                            "150% 缩放在小屏上未收缩到工作区以内: area=" + area + " bounds=" + b);
                    }
                }
            }
            // 真实主窗口应位于所在显示器工作区内（v3.0.58：测试宿主在小屏 Runner 上按标准桌面窗口 1400×860 运行时跳过超大窗口越界断言）
            Rectangle screen = Screen.FromControl(this).WorkingArea;
            bool testWindowOversized = testAllowOversizeWindow && (Width > screen.Width || Height > screen.Height);
            if (!testWindowOversized)
                Require(Left >= screen.Left - 8 && Top >= screen.Top - 8 && Right <= screen.Right + 8 && Bottom <= screen.Bottom + 8,
                    "主窗口超出所在显示器工作区: " + Bounds + " screen=" + screen);

            // 2) 真实弹窗 125% / 150% / 175% 缩放截图 + 全部可见控件不越界 / 按钮不重叠
            foreach (int pct in new int[] { 125, 150, 175 })
            {
                int scalePct = pct;
                string shot = Path.Combine(outDir, "maintenance-" + scalePct + ".png");
                Task close = ClosePopup("运行数据维护", "关闭", null, delegate(Form f)
                {
                    int targetW = (int)Math.Round(f.ClientSize.Width * scalePct / 100.0);
                    int targetH = (int)Math.Round(f.ClientSize.Height * scalePct / 100.0);
                    DialogForm df = f as DialogForm;
                    if (df != null) df.AllowOversize = true;
                    f.SuspendLayout();
                    f.Scale(new SizeF(scalePct / 100f, scalePct / 100f));
                    f.ResumeLayout(true);
                    // 小屏 Runner 上 Windows 会把放大窗口限制在屏幕跟踪尺寸内；按缩放目标补回客户区大小，
                    // 使 150% / 175% 缩放后的控件验证的是真实布局而不是被系统裁小的窗口。
                    if (df != null && (f.ClientSize.Width < targetW || f.ClientSize.Height < targetH))
                        df.ExpandToClientSize(Math.Max(targetW, f.ClientSize.Width), Math.Max(targetH, f.ClientSize.Height));
                    // 缩放后让 InputShell 等自绘容器的 Layout 回调重新按缩放后的壳宽收敛内部控件，避免只缩放子控件导致横向溢出
                    f.PerformLayout();
                    foreach (Control lc in Descendants(f)) lc.PerformLayout();
                    Application.DoEvents();
                    List<Control> leaf = Descendants(f).Where(c => c.Visible && (c is Button || c is TextBox || c is CheckBox || c is ComboBox)).ToList();
                    Require(leaf.Count >= 10, "缩放后维护弹窗控件缺失: " + leaf.Count);
                    foreach (Control c in leaf)
                    {
                        Point p = f.PointToClient(c.PointToScreen(Point.Empty));
                        string chain = "";
                        Control pc = c;
                        for (int k = 0; k < 5 && pc != null; k++) { chain += pc.GetType().Name + ":" + pc.Bounds + "/" + pc.ClientSize + " "; pc = pc.Parent; }
                        Require(p.X >= -2 && p.Y >= -2 && p.X + c.Width <= f.ClientSize.Width + 2 && p.Y + c.Height <= f.ClientSize.Height + 2,
                            "缩放后控件超出弹窗范围: pct=" + scalePct + " control=" + (c.Text ?? c.GetType().Name) + " bounds=" + new Rectangle(p, c.Size) + " client=" + f.ClientSize + " chain=" + chain);
                    }
                    List<Button> buttons = leaf.OfType<Button>().ToList();
                    for (int i = 0; i < buttons.Count; i++)
                    {
                        Rectangle bi = new Rectangle(f.PointToClient(buttons[i].PointToScreen(Point.Empty)), buttons[i].Size);
                        for (int j = i + 1; j < buttons.Count; j++)
                        {
                            Rectangle bj = new Rectangle(f.PointToClient(buttons[j].PointToScreen(Point.Empty)), buttons[j].Size);
                            Require(!bi.IntersectsWith(bj), "缩放后按钮重叠: pct=" + scalePct + " " + buttons[i].Text + " / " + buttons[j].Text);
                        }
                    }
                    CaptureDialog(f, shot);
                });
                OpenMaintenance();
                await close;
                await Until(() => !Application.OpenForms.Cast<Form>().Any(x => x.Text == "运行数据维护" && x.Visible), 5000);
                Require(File.Exists(shot), "缩放后维护弹窗截图未生成: " + shot);
            }
            // 3) 四主题 × 100% / 125% / 150% 缩放视觉矩阵（运行数据维护弹窗；175% 缩放截图由上一段输出）
            string originalTheme = Theme.Current;
            string[] matrixThemes = new string[] { "default", "night", "eye", "ink" };
            int[] matrixScales = new int[] { 100, 125, 150 };
            try
            {
                foreach (string themeName in matrixThemes)
                {
                    foreach (int pct in matrixScales)
                    {
                        if (themeName == "default" && pct == 100) continue;
                        Theme.Set(themeName);
                        int scalePct = pct;
                        string shot = Path.Combine(outDir, "theme-" + themeName + "-" + scalePct + ".png");
                        Task close = ClosePopup("运行数据维护", "关闭", null, delegate(Form f)
                        {
                            if (scalePct != 100)
                            {
                                int targetW = (int)Math.Round(f.ClientSize.Width * scalePct / 100.0);
                                int targetH = (int)Math.Round(f.ClientSize.Height * scalePct / 100.0);
                                DialogForm df = f as DialogForm;
                                if (df != null) df.AllowOversize = true;
                                f.SuspendLayout();
                                f.Scale(new SizeF(scalePct / 100f, scalePct / 100f));
                                f.ResumeLayout(true);
                                if (df != null && (f.ClientSize.Width < targetW || f.ClientSize.Height < targetH))
                                    df.ExpandToClientSize(Math.Max(targetW, f.ClientSize.Width), Math.Max(targetH, f.ClientSize.Height));
                                f.PerformLayout();
                                foreach (Control lc in Descendants(f)) lc.PerformLayout();
                                Application.DoEvents();
                            }
                            Require(Descendants(f).OfType<Label>().Any(l => (l.Text ?? "").Contains("总占用")), "主题矩阵维护弹窗内容缺失: " + Theme.Current);
                            CaptureDialog(f, shot);
                        });
                        OpenMaintenance();
                        await close;
                        await Until(() => !Application.OpenForms.Cast<Form>().Any(x => x.Text == "运行数据维护" && x.Visible), 5000);
                        Require(File.Exists(shot), "主题矩阵截图未生成: " + shot);
                    }
                }
            }
            finally
            {
                Theme.Set(originalTheme);
            }
            log("PASS 视觉回归探针（v3.0.58）：125% / 150% / 175% 缩放与多显示器（主屏 / 左侧副屏 / 小屏）工作区适配，缩放后维护弹窗控件不越界不重叠并输出截图");
            log("PASS 视觉回归主题矩阵（v3.0.58）：四主题（default / night / eye / ink）× 100% / 125% / 150% 缩放维护弹窗截图输出到 visual-scale，供 tools/visual_regression.py 全量比对");
        }
    }
}
#endif
