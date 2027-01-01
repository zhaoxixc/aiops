using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("Windows AI助手-管理端")]
[assembly: AssemblyProduct("Windows AI助手")]
[assembly: AssemblyCompany("一颗种子")]
[assembly: AssemblyCopyright("Copyright © 一颗种子")]

namespace WindowsAIAssistant.Native
{
    internal static class Program
    {
        internal const string Title = "Windows AI助手-管理端";
        internal const string Version = BuildInfo.Version;
        internal const string ShowMessageName = "WindowsAIAssistant_ShowWindow";
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern uint RegisterWindowMessage(string name);
        [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam);
        [STAThread] private static void Main(string[] args)
        {
            Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
            bool multi = Array.IndexOf(args, "--allow-multi") >= 0 || Environment.GetEnvironmentVariable("ITEXE_ALLOW_MULTI") == "1"; bool created = true;
            using (var mutex = multi ? new Mutex() : new Mutex(false, @"Local\WindowsAIAssistant_Controller_v1", out created))
            {
                if (!multi && !created) { PostMessage(new IntPtr(0xffff), RegisterWindowMessage(ShowMessageName), IntPtr.Zero, IntPtr.Zero); return; }
                using (var form = new MainWindow()) Application.Run(form);
            }
            DirectCanvas.ReleaseFactories();
        }
    }

    internal sealed partial class MainWindow : Form
    {
        private readonly string appDir = AppDomain.CurrentDomain.BaseDirectory;
        private readonly Stopwatch startup = Stopwatch.StartNew();
        private readonly Backend backend;
        private readonly Task backendStart;
        private readonly NotifyIcon tray = new NotifyIcon();
        private readonly System.Windows.Forms.Timer poll = new System.Windows.Forms.Timer { Interval = 2500 };
        private readonly uint showMessage = Program.RegisterWindowMessage(Program.ShowMessageName);
        private readonly SemaphoreSlim prefLock = new SemaphoreSlim(1, 1);
        private readonly TableLayoutPanel root = new TableLayoutPanel();
        private readonly CardList deviceList = new CardList { Dock = DockStyle.Fill, EmptyText = "没有匹配的设备", AccessibleName = "设备列表" };
        private readonly CardList checkList = new CardList { Dock = DockStyle.Fill, Compact = true, AccessibleName = "一键体检列表" };
        private readonly CardList fixList = new CardList { Dock = DockStyle.Fill, EmptyText = "暂无待确认的修改方案", AccessibleName = "修改确认列表" };
        private readonly ChatFeed feed = new ChatFeed { AccessibleName = "对话内容" };
        private readonly TextBox search = new TextBox { AccessibleName = "搜索设备", Dock = DockStyle.Fill };
        private readonly RoundedDropDown groupFilter = new RoundedDropDown { Dock = DockStyle.Fill, AccessibleName = "设备分组筛选" };
        private string checkCategory = "全部";
        private string reportFormatChoice = "md";
        private RoundedButton[] checkCategoryButtons;
        // v3.0.58 增补：体检模块可收起为摘要列表；记录最近一次体检摘要卡与总览
        private bool checkCollapsed;
        private Button checkToggleButton;
        private readonly Dictionary<string, Dictionary<string, object>> checkLast = new Dictionary<string, Dictionary<string, object>>();
        private RoundedButton chatTab,commandTab,sshTab,pendingTab,opsTab,themeButton,toolsTabButton;
        private RoundedMenuForm themeMenu;
        private readonly Label deviceCount = LabelText("设备", true), hostLabel = LabelText("本机", true), osLabel = LabelText("", false), statusLabel = LabelText("正在启动…", false), commandTarget = LabelText("执行目标：本机", false);
        private readonly TextBox input = new HintTextBox { Hint = "问点什么… 支持 Ctrl+V 粘贴图片或文件（Enter 发送，Shift+Enter 换行）", Multiline = true, ScrollBars = ScrollBars.None, BorderStyle = BorderStyle.None, Dock = DockStyle.Fill, AccessibleName = "输入问题", Font = new Font("Microsoft YaHei UI", 10.5F), BackColor = Color.White, ForeColor = Theme.Ink };
        private readonly TextBox cmdInput = new TextBox { BorderStyle = BorderStyle.None, BackColor = Color.White, ForeColor = Theme.Ink, Font = new Font("Consolas", 11F), Dock = DockStyle.Fill, MaxLength = 4000, AccessibleName = "PowerShell 命令" };
        private readonly RichTextBox cmdOutput = new RichTextBox { Dock = DockStyle.Fill, ReadOnly = true, Font = new Font("Consolas", 10F), BackColor = Color.FromArgb(24, 35, 45), ForeColor = Color.FromArgb(226, 235, 240), BorderStyle = BorderStyle.None, AccessibleName = "命令输出" };
        private readonly RichTextBox fixDetail = new RichTextBox { Dock = DockStyle.Fill, ReadOnly = true, BorderStyle = BorderStyle.None, BackColor = Theme.Surface1, ForeColor = Theme.TextPrimary, Font = Theme.Normal, AccessibleName = "修改方案详情" };
        private readonly ToggleCheckBox hideThinking = new ToggleCheckBox { Text = "隐藏思考", Checked = false, AccessibleName = "隐藏思考", BackColor = Color.White, ForeColor = Theme.Ink, Font = Theme.Normal };
        private readonly CheckBox elevate = new CheckBox { Text = "管理员", AutoSize = false, AccessibleName = "以管理员身份执行", FlatStyle = FlatStyle.Flat, BackColor = Color.White, ForeColor = Theme.Muted, Font = Theme.Small, TextAlign = ContentAlignment.MiddleLeft, CheckAlign = ContentAlignment.MiddleLeft, Cursor = Cursors.Hand };
        private readonly FlowLayoutPanel attachStrip = new FlowLayoutPanel { Dock = DockStyle.Fill, WrapContents = false, AutoScroll = true, BackColor = Color.White };
        private readonly TableLayoutPanel composer = new TableLayoutPanel();
        private readonly ToolTip tips = new ToolTip();
        private RoundedFrame composerFrame, commandFrame;
        private TableLayoutPanel chatStack;
        private ScrollDownButton scrollDownButton;
        private Panel chatViewport;
        private TableLayoutPanel leftStack;
        private readonly WelcomeView welcomeView = new WelcomeView { Dock = DockStyle.Fill };
        private readonly EmptyFixView emptyFixView = new EmptyFixView { Dock = DockStyle.Fill };
        private Control fixContent;
        private readonly Panel mainBody = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Background };
        private Control chatPanel, commandPanel, leftPanel, rightPanel, leftGrip, rightGrip;
        private Control sshPanel;
        private SshTerminalSession sshSession;
        private bool sshPanelBuilt;
        private Button sendButton, commandButton, approveButton, skipButton, rollbackButton, detailsButton, clearHistoryButton, connectionButton, fixesButton, modelButton, leftButton, rightButton;
        private ContextMenuStrip opsMenu;
        private ModelPickerForm modelSwitchMenu;
        private ToolStripMenuItem opsDeleteItem, opsSelectAllItem, opsClearSelectionItem, opsCopyDetailItem, opsCopyCmdItem, opsOpenSnapshotItem;
        private readonly List<Dictionary<string, object>> modules = new List<Dictionary<string, object>>();
        private List<Dictionary<string, object>> devices = new List<Dictionary<string, object>>(), groups = new List<Dictionary<string, object>>(), fixes = new List<Dictionary<string, object>>();
        private Dictionary<string, object> status = J.Make(), config = J.Make(), prefs = J.Make();
        private readonly HashSet<string> checksRunning = new HashSet<string>();
        private string activeId = "local", lastDeviceJson = "", lastFixJson = "";
        private bool ready, closing, welcome = true, trayHint, chatBusy, commandBusy, devicePolling, fixPolling, groupBinding, showOps, leftClosed, rightClosed, automaticallyCollapsed, columnsReady, minimizedLayout;
        private bool presentationPending = true, presentationQueued;
        private int leftWidth = 258, rightWidth = 300, pollCount, activeWork;
        private long backendMs;
        private TextBox opsSearch;
        private RoundedDropDown opsStatusFilter;
        private TableLayoutPanel listDetailPanel;
        private Control opsFilterBar;
        private readonly List<string> cmdHistory = new List<string>();
        private readonly HashSet<string> cmdConfirmSuppressed = new HashSet<string>();
        private int cmdHistoryIndex;
        private string commandRequestId = "";

        internal MainWindow()
        {
            string data = Environment.GetEnvironmentVariable("ITEXE_DATA_DIR");
            backend = new Backend(appDir, String.IsNullOrWhiteSpace(data) ? Path.Combine(appDir, "data") : Path.GetFullPath(data));
            backend.UnexpectedExit += delegate { if (ready && !closing && IsHandleCreated) try { BeginInvoke(new Action(() => { if (!closing) { ShowNotice(this, "本地服务已退出", "本地 Python 后端已退出，请重新启动。", "确定"); ExitWindow(); } })); } catch { } };
            backendStart = backend.StartAsync(); // overlap native control layout with Python imports
            Text = Program.Title; Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); Font = Theme.Normal; BackColor = Theme.Background;
            AutoScaleMode = AutoScaleMode.Dpi; StartPosition = FormStartPosition.CenterScreen; MinimumSize = new Size(840, 580);
            var area = Screen.PrimaryScreen.WorkingArea; Size = new Size(Math.Min(1400, area.Width - 60), Math.Min(860, area.Height - 45));
            BuildLayout(); BindEvents(); RenderWelcome();
            tray.Icon = Icon; tray.Text = Program.Title;
            tray.MouseClick += delegate(object s, MouseEventArgs e) { if (e.Button == MouseButtons.Left) RestoreWindow(); };
            tray.MouseUp += delegate(object s, MouseEventArgs e) { if (e.Button == MouseButtons.Right) ShowTrayMenu(); };
            Shown += OnShown; FormClosing += OnClosing; Resize += delegate { UpdateResponsive(); };
            // v3.0.58：收纳到托盘 / 最小化时仍轮询修改方案状态，以便方案完成 / 还原完成时弹出托盘通知
            poll.Tick += delegate { if (!ready || closing) return; if (!Visible || WindowState == FormWindowState.Minimized) { Observe(RefreshFixes(false)); return; } Observe(RefreshFixes(false)); if (++pollCount % 2 == 0) Observe(RefreshDevices(true)); };
        }

        private static Label LabelText(string text, bool bold)
        {
            return new Label { Text = text, AutoEllipsis = true, TextAlign = ContentAlignment.MiddleLeft, Dock = DockStyle.Fill, Font = bold ? Theme.Bold : Theme.Normal, ForeColor = bold ? Theme.Ink : Theme.Muted };
        }
        private static Button Btn(string text, EventHandler click, bool primary = false)
        {
            var b = new RoundedButton { Text = text, Primary = primary, AccessibleName = text, BackColor = primary ? Theme.Green : Color.White, ForeColor = primary ? Color.White : Theme.Ink, AutoSize = false, Width = Math.Max(68, text.Length * 13 + 18), Height = 30, Padding = new Padding(5, 0, 5, 0), Margin = new Padding(2), Font = Theme.Normal, Cursor = Cursors.Hand, UseVisualStyleBackColor = false };
            b.FlatAppearance.BorderColor = primary ? Theme.Green : Theme.Border; if (click != null) b.Click += click; return b;
        }
        private static TableLayoutPanel Bar(params Control[] controls)
        {
            var panel = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = Math.Max(1,controls.Length), RowCount=1, BackColor = Color.White, Padding = new Padding(0), Margin=new Padding(0) };
            panel.RowStyles.Add(new RowStyle(SizeType.Percent,100));
            for(int i=0;i<controls.Length;i++){Control c=controls[i];float weight=Math.Max(1,Math.Min(2.4f,(c.Text.Length+2)/5f));panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,weight));c.Dock=DockStyle.Fill;c.Margin=new Padding(2);panel.Controls.Add(c,i,0);}return panel;
        }
        private static TableLayoutPanel Stack(params float[] heights)
        {
            var t = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = heights.Length, Margin = new Padding(0), Padding = new Padding(0) };
            t.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100)); foreach (float height in heights) t.RowStyles.Add(height < 0 ? new RowStyle(SizeType.Percent, -height) : new RowStyle(SizeType.Absolute, height)); return t;
        }
        // 等宽列按钮栏：同一侧栏的上下两行使用完全一致的列宽，保证按钮纵向对齐。
        private static TableLayoutPanel EqualBar(params Control[] controls)
        {
            var panel = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = Math.Max(1, controls.Length), RowCount = 1, BackColor = Color.White, Padding = new Padding(0), Margin = new Padding(0) };
            panel.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            for (int i = 0; i < controls.Length; i++)
            {
                panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                Control c = controls[i]; c.Dock = DockStyle.Fill; c.Margin = new Padding(2); panel.Controls.Add(c, i, 0);
            }
            return panel;
        }
        private static void Place(TableLayoutPanel stack, int row, Control c) { c.Dock = DockStyle.Fill; c.Margin = new Padding(0); stack.Controls.Add(c, 0, row); }

        private void BuildLayout()
        {
            SuspendLayout(); root.Dock = DockStyle.Fill; root.ColumnCount = 5; root.RowCount = 1; root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            root.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, leftWidth)); root.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 5)); root.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100)); root.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 5)); root.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, rightWidth));
            leftPanel = BuildLeft(); rightPanel = BuildRight(); var middle = BuildMiddle(); leftGrip = Grip(true); rightGrip = Grip(false);
            foreach (Control control in new[] { leftPanel, leftGrip, middle, rightGrip, rightPanel }) { control.Dock = DockStyle.Fill; control.Margin = new Padding(0); }
            root.Controls.Add(leftPanel, 0, 0); root.Controls.Add(leftGrip, 1, 0); root.Controls.Add(middle, 2, 0); root.Controls.Add(rightGrip, 3, 0); root.Controls.Add(rightPanel, 4, 0); Controls.Add(root); ResumeLayout(true);
        }
        private Control Grip(bool left)
        {
            var p = new Panel { BackColor = Theme.Border, Cursor = Cursors.VSplit }; int x = 0, initial = 0;
            p.MouseDown += delegate(object sender, MouseEventArgs e) { if (e.Button == MouseButtons.Left) { x = p.PointToScreen(e.Location).X; initial = left ? leftWidth : rightWidth; p.Capture = true; } };
            p.MouseMove += delegate(object sender, MouseEventArgs e) { if (!p.Capture) return; int delta = p.PointToScreen(e.Location).X - x; int width = Math.Max(210, Math.Min(Math.Min(540, Width - 410 - (left ? (rightClosed ? 0 : rightWidth) : (leftClosed ? 0 : leftWidth))), initial + (left ? delta : -delta))); if (left) leftWidth = width; else rightWidth = width; LayoutColumns(); };
            p.MouseUp += delegate { if (p.Capture) { p.Capture = false; SavePreference(J.Make(left ? "left_width" : "right_width", left ? leftWidth : rightWidth)); } }; return p;
        }

        private Control BuildLeft()
        {
            var container = new Panel { BackColor = Color.White, Padding = new Padding(10, 10, 10, 6) };
            var t = Stack(52, 28, 36, 38, 84, 0, 38, 32, 34, -100, 38, 38, 24); leftStack=t;
            var brandView = new BrandView(); brandView.LogoDoubleClick += delegate { ShowDeveloperInfo(); }; Place(t, 0, brandView); Place(t, 1, deviceCount);
            // 诊断设备：搜索框与分组下拉统一包进圆角输入壳（InputShell），与整体圆角视觉一致
            var searchShell = InputShell(search, 34); searchShell.Margin = new Padding(0, 1, 0, 1); Place(t, 2, searchShell);
            search.HandleCreated += delegate { SendMessageText(search.Handle, 0x1501, IntPtr.Zero, "搜索名称 / IP / 主机名 / MAC"); };
            var grp = new TableLayoutPanel { ColumnCount = 2, RowCount = 1, Dock = DockStyle.Fill }; grp.RowStyles.Add(new RowStyle(SizeType.Percent,100)); grp.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100)); grp.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 84));
            groupFilter.Margin = new Padding(0, 2, 4, 2); groupFilter.Dock = DockStyle.Fill; grp.Controls.Add(groupFilter, 0, 0);
            var manage=Btn("管理分组",(s,e)=>OpenGroups());manage.Dock=DockStyle.Fill; manage.Height = 34; manage.Margin = new Padding(0, 2, 0, 2); grp.Controls.Add(manage, 1, 0); Place(t, 3, grp);
            Place(t, 4, deviceList); deviceList.Margin = new Padding(0, 2, 0, 2);
            Place(t, 5, Bar(Btn("重连/断开", (s,e) => Observe(ToggleConnection())), Btn("分组", (s,e) => OpenAssignGroup()), Btn("删除", (s,e) => Observe(RemoveDevice()))));
            connectionButton = Btn("＋ 连接其他电脑", (s,e) => OpenConnect(), true); Place(t, 6, connectionButton);
            var checkHead = new TableLayoutPanel { ColumnCount = 2, RowCount = 1, Dock = DockStyle.Fill, Margin = new Padding(0), Padding = new Padding(0), BackColor = Color.White };
            checkHead.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            checkHead.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            checkHead.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 58));
            checkHead.Controls.Add(LabelText("一键体检  ·  只读检查", true), 0, 0);
            checkToggleButton = Btn("收起", (s,e) => ToggleCheckCollapsed());
            checkToggleButton.Dock = DockStyle.Fill; checkToggleButton.Margin = new Padding(2, 0, 0, 0); checkToggleButton.AccessibleName = "收起或展开体检摘要列表";
            tips.SetToolTip(checkToggleButton, "收起后只显示模块名称、健康度与摘要；展开显示模块说明");
            checkHead.Controls.Add(checkToggleButton, 1, 0);
            Place(t, 7, checkHead);
            checkCategoryButtons=new[]{"全部","常用","系统"}.Select(name=>(RoundedButton)Btn(name,(s,e)=>SelectCheckCategory(name))).ToArray();checkCategoryButtons[0].Primary=true;Place(t,8,Bar(checkCategoryButtons)); Place(t, 9, checkList); checkList.Margin = new Padding(0, 0, 0, 4);
            Place(t, 10, EqualBar(Btn("获取客户端", (s,e) => OpenDownloads()), Btn("模型设置", (s,e) => OpenSettings())));
            // v3.0.35：远程审计入口统一收进「模型设置 → 数据维护」，主界面左下角不再保留独立按钮
            Place(t, 11, EqualBar(Btn("退出程序", (s,e) => RequestExit()), Btn("清理报告记录", (s,e) => Observe(ClearReportRecords()))));
            Place(t, 12, LabelText("只读检查 · 执行前保存快照", false)); container.Controls.Add(t); return container;
        }

        private Control BuildMiddle()
        {
            var t = Stack(50, 38, -100, 24); t.BackColor = Theme.Background;
            // v3.0.44：顶栏 5 列，主题按钮位于模型选择按钮左侧
            var top = new TableLayoutPanel { ColumnCount = 5, RowCount = 1, BackColor = Color.White, Padding = new Padding(5), Margin=new Padding(0) };
            top.RowStyles.Add(new RowStyle(SizeType.Percent,100));
            top.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 39)); top.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100)); top.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 118)); top.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 138)); top.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 39));
            leftButton = Btn("☰", (s,e) => { leftClosed = !leftClosed; LayoutColumns(); SavePreference(J.Make("left_closed", leftClosed)); }); leftButton.AccessibleName = "展开或收起左栏"; leftButton.Dock=DockStyle.Fill; top.Controls.Add(leftButton, 0, 0);
            var host = Stack(21, -100); Place(host, 0, hostLabel); Place(host, 1, osLabel); host.Margin=new Padding(2,0,2,0);top.Controls.Add(host, 1, 0);
            themeButton = (RoundedButton)Btn(ThemeButtonText(), (s, e) => ShowThemeMenu());
            themeButton.Chevron = true; themeButton.Font = Theme.Small; themeButton.Dock = DockStyle.Fill; themeButton.AccessibleName = "切换界面主题";
            tips.SetToolTip(themeButton, "切换界面主题：默认 / 黑夜主题 / 护眼 / 墨水（所有界面与弹窗统一换色）");
            top.Controls.Add(themeButton, 2, 0);
            modelButton = Btn("未配置模型", (s,e) => ShowModelMenu()); ((RoundedButton)modelButton).Chevron = true; modelButton.Dock = DockStyle.Fill; tips.SetToolTip(modelButton, "点击切换已添加的模型；也可在「模型设置」中管理多个模型"); top.Controls.Add(modelButton, 3, 0);
            rightButton = Btn("☰", (s,e) => ToggleRightPanel()); rightButton.AccessibleName = "展开或收起右栏"; rightButton.Dock = DockStyle.Fill; tips.SetToolTip(rightButton, "展开或收起右栏"); tips.SetToolTip(leftButton, "展开或收起左栏"); top.Controls.Add(rightButton, 4, 0);
            Place(t, 0, top);
            fixesButton = Btn("修改确认与还原", (s,e) => ShowFixesPanel(), true); tips.SetToolTip(fixesButton, "打开修改确认与还原栏并显示待确认方案");
            chatTab=(RoundedButton)Btn("AI诊断",(s,e)=>SwitchTabMode("chat"));chatTab.SelectedStyle=true;commandTab=(RoundedButton)Btn("命令行",(s,e)=>SwitchTabMode("cmd"));sshTab=(RoundedButton)Btn("SSH 终端",(s,e)=>SwitchTabMode("ssh"));
            tips.SetToolTip(sshTab, "在主界面打开 SSH 终端（分组主机列表点击直接连接；支持 AI执行、导出与自动保存终端日志）");
            // v3.0.41：「导出报告」紧跟在「AI诊断」右侧，「新会话」紧随其后；v3.0.36：移除「大字」按钮
            // v3.0.38：「笔记」按钮位于 SSH 终端右侧；v3.0.39：点击后在主界面内嵌打开笔记视图（不再弹窗）
            notesTabButton = (RoundedButton)Btn("笔记", (s, e) => OpenNotes());
            tips.SetToolTip(notesTabButton, "在主界面打开笔记（左侧目录树右键新建目录/笔记，Ctrl+S 保存）");
            // v3.0.44：笔记右侧新增「常用工具」页签（内嵌视图，不弹出新窗口）
            toolsTabButton = (RoundedButton)Btn("常用工具", (s, e) => OpenTools());
            tips.SetToolTip(toolsTabButton, "在主界面打开常用工具（添加程序 / 文件 / CMD 命令快捷方式，一键快速打开）");
            var reportTabButton = Btn("导出报告", (s, e) => OpenReport());
            Place(t, 1, Bar(chatTab, reportTabButton, Btn("新会话", (s,e) => Observe(ClearConversation(true))), commandTab,sshTab, notesTabButton, toolsTabButton, fixesButton));
            chatPanel = BuildChat(); commandPanel = BuildCommand(); mainBody.Controls.Add(commandPanel); mainBody.Controls.Add(chatPanel); chatPanel.Dock = commandPanel.Dock = DockStyle.Fill; commandPanel.Visible = false; Place(t, 2, mainBody); Place(t, 3, statusLabel); return t;
        }

        private Control BuildChat()
        {
            var panel = new Panel { Padding = new Padding(16, 6, 16, 8), BackColor = Theme.Background };
            var t = Stack(-100, 152); chatStack = t;
            var viewport = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Background };
            chatViewport = viewport;
            viewport.Controls.Add(feed); viewport.Controls.Add(welcomeView); welcomeView.BringToFront();
            welcomeView.Chosen += s => { input.Text = s; Observe(SendChat()); };
            scrollDownButton = new ScrollDownButton { Visible = false, Size = new Size(38, 38) };
            scrollDownButton.Click += delegate { feed.ScrollToBottom(); UpdateScrollDownButton(); };
            tips.SetToolTip(scrollDownButton, "回到最新消息");
            viewport.Controls.Add(scrollDownButton);
            viewport.Resize += delegate { UpdateScrollDownButton(); };
            feed.ScrollChanged += UpdateScrollDownButton;
            feed.AttachOverlayHost(viewport, delegate { if (scrollDownButton != null && scrollDownButton.Visible) scrollDownButton.BringToFront(); });
            Place(t, 0, viewport);

            // Codex-style composer: one rounded dialog card with a clean input area and a compact bottom toolbar.
            // 外框留出足够内边距，避免白色内容区矩形盖住 20px 圆角描边的四角。
            composer.Dock = DockStyle.Fill; composer.BackColor = Color.White; composer.Padding = new Padding(9, 3, 7, 4);
            composer.ColumnCount = 1; composer.RowCount = 3; composer.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            composer.RowStyles.Add(new RowStyle(SizeType.Absolute, 0));
            composer.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            composer.RowStyles.Add(new RowStyle(SizeType.Absolute, 40));

            attachStrip.Dock = DockStyle.Fill; attachStrip.BackColor = Color.White; attachStrip.Margin = new Padding(0); attachStrip.Padding = new Padding(2, 6, 2, 2);
            attachStrip.Visible = false;
            Place(composer, 0, attachStrip);

            var inputHost = new Panel { Dock = DockStyle.Fill, BackColor = Color.White, Padding = new Padding(6, 4, 6, 0), Margin = new Padding(0, 0, 0, 4) };
            inputHost.Controls.Add(input);
            Place(composer, 1, inputHost);

            var actions = new TableLayoutPanel { ColumnCount = 4, RowCount = 1, Dock = DockStyle.Fill, BackColor = Color.White, Margin = new Padding(0), Padding = new Padding(0) };
            actions.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 38));
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 116));
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 86));
            var add = (RoundedButton)Btn("+", (s, e) => SelectFiles());
            add.Circle = true; add.PlusGlyph = true; add.AccessibleName = "添加文件"; add.Font = Theme.Bold; add.Padding = new Padding(0);
            add.Dock = DockStyle.Fill; add.Margin = new Padding(2, 3, 2, 3);
            hideThinking.Dock = DockStyle.Fill; hideThinking.Margin = new Padding(8, 4, 0, 4);
            sendButton = new RoundedButton { Text = "↑ 发送", Primary = true, AccessibleName = "开始排查", Font = Theme.Bold, ForeColor = Color.White, BackColor = Theme.Green, FlatStyle = FlatStyle.Flat, UseVisualStyleBackColor = false, Dock = DockStyle.Fill, Margin = new Padding(0, 4, 0, 4), Cursor = Cursors.Hand };
            sendButton.Click += (s, e) => OnSendButtonClick();
            tips.SetToolTip(input, "Enter 发送，Shift+Enter 换行；支持 Ctrl+V 粘贴图片或文件");
            tips.SetToolTip(add, "添加图片或文档（支持 Ctrl+V 粘贴）");
            tips.SetToolTip(sendButton, "开始排查（Enter）；生成中点击可停止");
            actions.Controls.Add(add, 0, 0); actions.Controls.Add(hideThinking, 1, 0);
            actions.Controls.Add(new Panel { Dock = DockStyle.Fill, BackColor = Color.White, Margin = new Padding(0) }, 2, 0);
            actions.Controls.Add(sendButton, 3, 0);
            Place(composer, 2, actions);

            composerFrame = new RoundedFrame { Dock = DockStyle.Fill, BackColor = Theme.Background, FillColor = Theme.White, BorderColor = Theme.Border, Radius = 20f, Shadow = true, Padding = new Padding(8, 8, 8, 8) };
            composerFrame.Controls.Add(composer);
            Place(t, 1, composerFrame);
            composerFrame.Margin = new Padding(0, 2, 0, 0);
            panel.Controls.Add(t);
            return panel;
        }
        private void PlaceScrollDownButton(Panel viewport)
        {
            if (scrollDownButton == null || viewport == null) return;
            scrollDownButton.Location = new Point(Math.Max(0, (viewport.ClientSize.Width - scrollDownButton.Width) / 2), Math.Max(0, viewport.ClientSize.Height - scrollDownButton.Height - 10));
        }
        private void UpdateScrollDownButton()
        {
            if (scrollDownButton == null || feed == null) return;
            feed.SyncOverlays();
            if (chatViewport != null) PlaceScrollDownButton(chatViewport);
            bool show = !welcome && feed.Visible && chatPanel != null && chatPanel.Visible && !feed.IsAtBottom;
            if (scrollDownButton.Visible != show)
            {
                scrollDownButton.Visible = show;
                if (show) scrollDownButton.BringToFront();
            }
        }
        private Control BuildCommand()
        {
            var panel = new Panel { Padding = new Padding(16, 8, 16, 8), BackColor = Theme.Background };
            var t = Stack(28, 24, 92, -100);

            // 标题行：命令行标题 + 当前执行目标
            var head = new TableLayoutPanel { ColumnCount = 2, RowCount = 1, Dock = DockStyle.Fill, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0) };
            head.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            head.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 44));
            head.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 56));
            head.Controls.Add(new Label { Text = "命令行 · PowerShell", Dock = DockStyle.Fill, Font = Theme.Bold, ForeColor = Theme.Ink, TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false }, 0, 0);
            commandTarget.TextAlign = ContentAlignment.MiddleRight; commandTarget.Font = Theme.Small; commandTarget.ForeColor = Theme.Muted; commandTarget.UseMnemonic = false;
            head.Controls.Add(commandTarget, 1, 0);
            Place(t, 0, head);
            Place(t, 1, new Label { Text = "高风险命令需确认 · 手动执行不保存执行前快照 · 执行中可取消 · ↑/↓ 翻阅历史命令", Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted, TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false });

            // Codex 风格圆角命令输入卡：PS> 提示符 + 无边框输入 + 底部工具栏（管理员 / 提示 / 执行）
            var box = new TableLayoutPanel { Dock = DockStyle.Fill, BackColor = Color.White, Margin = new Padding(0), Padding = new Padding(10, 4, 8, 6), ColumnCount = 1, RowCount = 2 };
            box.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            box.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            box.RowStyles.Add(new RowStyle(SizeType.Absolute, 36));
            var inputRow = new TableLayoutPanel { Dock = DockStyle.Fill, BackColor = Color.White, Margin = new Padding(0), Padding = new Padding(0, 8, 0, 0), ColumnCount = 2, RowCount = 1 };
            inputRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            inputRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 40));
            inputRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            var prompt = new Label { Text = "PS>", Dock = DockStyle.Fill, Margin = new Padding(0), BackColor = Color.White, ForeColor = Theme.Green, Font = new Font("Consolas", 11F, FontStyle.Bold), TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false };
            cmdInput.Margin = new Padding(0);
            inputRow.Controls.Add(prompt, 0, 0);
            inputRow.Controls.Add(cmdInput, 1, 0);
            box.Controls.Add(inputRow, 0, 0);

            var toolbar = new TableLayoutPanel { Dock = DockStyle.Fill, BackColor = Color.White, Margin = new Padding(0), Padding = new Padding(0), ColumnCount = 3, RowCount = 1 };
            toolbar.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 86));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 92));
            elevate.Dock = DockStyle.Fill; elevate.Margin = new Padding(2, 3, 0, 3);
            var cmdHint = new Label { Text = "Enter 执行", Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted, TextAlign = ContentAlignment.MiddleRight, AutoEllipsis = true, UseMnemonic = false, BackColor = Color.White, Margin = new Padding(0, 2, 8, 2) };
            commandButton = new RoundedButton { Text = "执行", Primary = true, AccessibleName = "执行", Font = Theme.Bold, ForeColor = Color.White, BackColor = Theme.Green, FlatStyle = FlatStyle.Flat, UseVisualStyleBackColor = false, Dock = DockStyle.Fill, Margin = new Padding(0, 3, 0, 3), Cursor = Cursors.Hand };
            commandButton.Click += (s, e) => { if (commandBusy) Observe(StopCommand()); else Observe(RunCommand()); };
            toolbar.Controls.Add(elevate, 0, 0); toolbar.Controls.Add(cmdHint, 1, 0); toolbar.Controls.Add(commandButton, 2, 0);
            box.Controls.Add(toolbar, 0, 1);
            commandFrame = new RoundedFrame { Dock = DockStyle.Fill, BackColor = Theme.Background, FillColor = Theme.White, BorderColor = Theme.Border, Radius = 16f, Shadow = true, Padding = new Padding(7, 6, 7, 6), Margin = new Padding(0, 2, 0, 4) };
            commandFrame.Controls.Add(box);
            Place(t, 2, commandFrame);
            cmdInput.HandleCreated += delegate { SendMessageText(cmdInput.Handle, 0x1501, IntPtr.Zero, "输入 PowerShell 命令，Enter 执行"); };
            tips.SetToolTip(cmdInput, "输入 PowerShell 命令后按 Enter 执行");
            tips.SetToolTip(elevate, "勾选后以管理员权限执行本机命令");

            // 圆角深色输出卡片（顶部标题 + 复制/保存/清空输出）
            var outCard = new RoundedFrame { Dock = DockStyle.Fill, BackColor = Theme.Background, FillColor = Color.FromArgb(24, 35, 45), BorderColor = Color.FromArgb(38, 56, 70), Radius = 14f, Padding = new Padding(12, 8, 12, 10) };
            var outStack = new TableLayoutPanel { Dock = DockStyle.Fill, BackColor = Color.FromArgb(24, 35, 45), ColumnCount = 1, RowCount = 2, Margin = new Padding(0), Padding = new Padding(0) };
            outStack.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            outStack.RowStyles.Add(new RowStyle(SizeType.Absolute, 28));
            outStack.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            Color darkBg = Color.FromArgb(24, 35, 45), darkBtn = Color.FromArgb(38, 56, 70), lightText = Color.FromArgb(226, 235, 240);
            var outHead = new TableLayoutPanel { Dock = DockStyle.Fill, BackColor = darkBg, ColumnCount = 4, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0) };
            outHead.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            outHead.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            outHead.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 76));
            outHead.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 76));
            outHead.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 76));
            outHead.Controls.Add(new Label { Text = "输出（↑/↓ 可翻阅历史命令）", Dock = DockStyle.Fill, BackColor = darkBg, ForeColor = Color.FromArgb(143, 163, 176), Font = Theme.Small, TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false }, 0, 0);
            Action<int, string, string, Action> addOutBtn = delegate(int col, string text, string tip, Action click)
            {
                var b = new RoundedButton { Text = text, Dark = true, AutoSize = false, AccessibleName = text, AccessibleDescription = tip, Font = Theme.Small, ForeColor = lightText, BackColor = darkBtn, FlatStyle = FlatStyle.Flat, UseVisualStyleBackColor = false, Dock = DockStyle.Fill, Margin = new Padding(4, 2, 0, 2), Cursor = Cursors.Hand };
                b.Click += delegate { click(); };
                tips.SetToolTip(b, tip);
                outHead.Controls.Add(b, col, 0);
            };
            addOutBtn(1, "复制输出", "复制当前命令输出到剪贴板", CmdCopyOutput);
            addOutBtn(2, "保存输出", "将当前命令输出保存为文本文件", CmdSaveOutput);
            addOutBtn(3, "清空输出", "清空当前命令输出（执行中不可用）", CmdClearOutput);
            outStack.Controls.Add(outHead, 0, 0);
            outStack.Controls.Add(cmdOutput, 0, 1);
            outCard.Controls.Add(outStack);
            cmdOutput.Text = "（输出将显示在这里）";
            Place(t, 3, outCard);
            panel.Controls.Add(t);
            return panel;
        }
        private Control BuildRight()
        {
            var panel = new Panel { BackColor = Color.White, Padding = new Padding(9) }; var t = Stack(32, 38, -100);
            Place(t, 0, LabelText("修改确认与还原", true));pendingTab=(RoundedButton)Btn("待确认",(s,e)=>{showOps=false;RenderFixes();});pendingTab.SelectedStyle=true;opsTab=(RoundedButton)Btn("操作记录",(s,e)=>{showOps=true;RenderFixes();});
            Place(t,1,Bar(pendingTab,opsTab));
            var body=new Panel{Dock=DockStyle.Fill,BackColor=Color.White};
            // 底部两行按钮独立为 38px 绝对行高，避免百分比行取整造成上下行按钮 1px 高度差。
            var content=Stack(-100,76);content.BackColor=Color.White;fixContent=content;
            // v3.0.58：操作记录筛选栏改用圆角输入壳搜索框 + 圆角自绘状态下拉，保证可见边框/提示文字完整且随主题换色
            opsSearch = new HintTextBox { Hint = "搜索标题 / 指令 / 设备…", BorderStyle = BorderStyle.None, Dock = DockStyle.Fill, Font = Theme.Small, AccessibleName = "操作记录搜索" };
            Control opsSearchShell = InputShell(opsSearch, 32); opsSearchShell.Margin = new Padding(0, 0, 6, 0);
            opsStatusFilter = new RoundedDropDown { Dock = DockStyle.Fill, Font = Theme.Small, AccessibleName = "操作记录状态筛选" };
            opsStatusFilter.SetItems(new object[] { "全部状态", "已执行成功", "执行失败", "已跳过", "已还原", "还原失败" }, 0);
            var filterBar = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Color.White, Padding = new Padding(0), Margin = new Padding(0) };
            filterBar.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            filterBar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 64));
            filterBar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 36));
            filterBar.Controls.Add(opsSearchShell, 0, 0); filterBar.Controls.Add(opsStatusFilter, 1, 0);
            opsFilterBar = filterBar; opsFilterBar.Margin = new Padding(0);
            var listDetail=Stack(32,-38,-62);listDetailPanel=listDetail;listDetail.BackColor=Color.White;
            Place(listDetail,0,opsFilterBar);Place(listDetail,1,fixList);Place(listDetail,2,fixDetail);Place(content,0,listDetail);
            approveButton = Btn("批准并执行", (s,e) => Observe(FixAction("approve", true)), true); skipButton = Btn("跳过", (s,e) => Observe(FixAction("skip", true))); rollbackButton = Btn("一键还原", (s,e) => Observe(FixAction("rollback", true)));
            var actionRows=Stack(38,38);actionRows.BackColor=Color.White;
            Place(actionRows,0,EqualBar(approveButton, skipButton, rollbackButton));
            detailsButton = Btn("完整方案", (s,e) => ShowFixDetail()); clearHistoryButton = Btn("清空记录", (s,e) => Observe(ClearFixHistory())); clearHistoryButton.Enabled = false; tips.SetToolTip(clearHistoryButton, "清空已完成/已跳过/已还原的操作记录（保留待确认方案与执行前快照）");
            Place(actionRows,1,EqualBar(Btn("刷新", (s,e) => Observe(RefreshFixes(true))), detailsButton, clearHistoryButton));
            Place(content,1,actionRows);
            body.Controls.Add(content);body.Controls.Add(emptyFixView);emptyFixView.BringToFront();
            opsMenu = new ContextMenuStrip();
            opsDeleteItem = new ToolStripMenuItem("删除记录", null, delegate { Observe(DeleteSelectedHistory()); });
            opsCopyDetailItem = new ToolStripMenuItem("复制详情", null, delegate { CopySelectedFixDetail(); });
            opsCopyCmdItem = new ToolStripMenuItem("复制指令", null, delegate { CopySelectedFixCommand(); });
            opsOpenSnapshotItem = new ToolStripMenuItem("打开快照文件夹", null, delegate { OpenSelectedFixSnapshot(); });
            opsSelectAllItem = new ToolStripMenuItem("全选", null, delegate { if (fixList.MultiSelect) fixList.SelectAll(); });
            opsClearSelectionItem = new ToolStripMenuItem("取消选择", null, delegate { fixList.ClearMultiSelection(); });
            opsMenu.Items.Add(opsDeleteItem); opsMenu.Items.Add(opsCopyDetailItem); opsMenu.Items.Add(opsCopyCmdItem); opsMenu.Items.Add(opsOpenSnapshotItem); opsMenu.Items.Add(new ToolStripSeparator()); opsMenu.Items.Add(opsSelectAllItem); opsMenu.Items.Add(opsClearSelectionItem);
            opsMenu.Opening += delegate(object s, System.ComponentModel.CancelEventArgs e)
            {
                if (!showOps) { e.Cancel = true; return; }
                int n = fixList.SelectedCards.Count;
                opsDeleteItem.Text = n > 1 ? "删除选中的 " + n + " 条记录" : "删除记录";
                opsDeleteItem.Enabled = n > 0;
                var sample = SelectedFix;
                opsCopyDetailItem.Enabled = sample != null;
                opsCopyCmdItem.Enabled = sample != null && J.Str(sample, "commands").Length > 0;
                opsOpenSnapshotItem.Enabled = sample != null && J.Str(sample, "backup_path").Length > 0;
                opsSelectAllItem.Enabled = fixList.Items.Count > 0;
                opsClearSelectionItem.Enabled = fixList.MultiCount > 0;
            };
            fixList.ContextMenuStrip = opsMenu;
            tips.SetToolTip(fixList, "操作记录：点左侧方框或 Ctrl/Shift 点击多选，右键可删除/复制详情/打开快照");
            Place(t,2,body); panel.Controls.Add(t); return panel;
        }

        private void ShowDeveloperInfo()
        {
            ShowNotice(this, "开发者信息", "开发者：一颗种子\n联系方式：fudanwuxi@126.com\n版本信息：v" + Program.Version);
        }

        private void BindEvents()
        {
            welcomeView.DeveloperInfoRequested += delegate { ShowDeveloperInfo(); };
            search.TextChanged += delegate { RenderDevices(); }; groupFilter.SelectedIndexChanged += delegate { if (!groupBinding) RenderDevices(); };
            checkList.CardClicked += c => Observe(RunCheck(c.Id));
            deviceList.CardClicked += c => SelectDevice(c.Id, true); fixList.CardSelected += c => RenderFixDetail();
            hideThinking.CheckedChanged += delegate { if (ready) { SavePreference(J.Make("hide_thinking", hideThinking.Checked)); ChangeThinkingVisibility(); } };
            input.Enter += delegate { if (composerFrame != null) { composerFrame.BorderColor = Color.FromArgb(119, 182, 140); composerFrame.Invalidate(); } };
            input.Leave += delegate { if (composerFrame != null) { composerFrame.BorderColor = Theme.Border; composerFrame.Invalidate(); } };
            input.KeyDown += delegate(object sender, KeyEventArgs e) { if (e.KeyCode == Keys.Enter && !e.Shift && !e.Control) { e.SuppressKeyPress = true; Observe(SendChat()); } else if (e.Control && e.KeyCode == Keys.V && ClipboardHasAttachment()) { e.SuppressKeyPress = true; Observe(PasteAttachments()); } };
            cmdInput.KeyDown += delegate(object sender, KeyEventArgs e)
            {
                if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; Observe(RunCommand()); }
                else if (e.KeyCode == Keys.Up) { e.SuppressKeyPress = true; CmdHistoryStep(-1); }
                else if (e.KeyCode == Keys.Down) { e.SuppressKeyPress = true; CmdHistoryStep(1); }
            };
            cmdInput.Enter += delegate { if (commandFrame != null) { commandFrame.BorderColor = Color.FromArgb(119, 182, 140); commandFrame.Invalidate(); } };
            cmdInput.Leave += delegate { if (commandFrame != null) { commandFrame.BorderColor = Theme.Border; commandFrame.Invalidate(); } };
            if (opsSearch != null) opsSearch.KeyDown += delegate(object sender, KeyEventArgs e) { if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; RenderFixes(); } };
            if (opsStatusFilter != null) opsStatusFilter.SelectedIndexChanged += delegate { if (ready) RenderFixes(); };
            AllowDrop = true; DragEnter += delegate(object s, DragEventArgs e) { if (e.Data.GetDataPresent(DataFormats.FileDrop)) e.Effect = DragDropEffects.Copy; };
            DragDrop += delegate(object s, DragEventArgs e)
            {
                string[] dropped = e.Data == null ? null : e.Data.GetData(DataFormats.FileDrop) as string[];
                if (dropped == null) return;
                // v3.0.44：常用工具视图内拖入文件时作为常用工具上传添加（不是对话附件）
                if (toolsPanel != null && toolsPanel.Visible && toolsController != null)
                {
                    Point pt = toolsPanel.PointToClient(new Point(e.X, e.Y));
                    if (toolsPanel.ClientRectangle.Contains(pt)) { Observe(toolsController.UploadFiles(dropped)); return; }
                }
                Observe(AddFiles(dropped));
            };
        }

        private async void OnShown(object sender, EventArgs e)
        {
            try
            {
                await backendStart; backendMs = startup.ElapsedMilliseconds;
                var initial = await backend.Get("api/desktop/init"); if (closing) return;
                status = J.Map(initial,"status"); config = J.Map(initial,"config"); modules.AddRange(J.List(initial,"modules")); prefs = J.Map(initial,"prefs");
                activeId = J.Str(prefs,"active_device","local"); leftWidth = Math.Max(210,Math.Min(540,J.Int(prefs,"left_width",258))); rightWidth = Math.Max(210,Math.Min(540,J.Int(prefs,"right_width",300))); leftClosed = J.Bool(prefs,"left_closed"); rightClosed = J.Bool(prefs,"right_closed"); hideThinking.Checked = J.Bool(prefs,"hide_thinking");
                checkCollapsed = J.Bool(prefs,"check_collapsed");
                checkLast.Clear();
                foreach (var item in J.List(J.Map(initial,"check_summary"),"items")) { string cid = J.Str(item,"id"); if (cid.Length > 0 && J.Bool(item,"ran")) checkLast[cid] = item; }
                cmdHistory.Clear();
                var rawHist = J.Get(prefs, "cmd_history") as System.Collections.IEnumerable;
                if (rawHist != null) foreach (object item in rawHist) { string h = item as string; if (!String.IsNullOrWhiteSpace(h)) cmdHistory.Add(h.Trim()); }
                if (cmdHistory.Count > 50) cmdHistory.RemoveRange(0, cmdHistory.Count - 50);
                cmdHistoryIndex = cmdHistory.Count;
                ApplyDevices(initial); ApplyFixes(J.Make("fixes",J.Get(initial,"fixes"))); ApplyConfig(); RenderChecks(); UpdateTarget(); UpdateResponsive();LayoutColumns();
                ApplyTheme(J.Str(prefs, "theme", "default"), false);
                ShowChatHistory(J.Map(initial, "history")); lastChatDevice = TargetId;
                ready = true; tray.Visible = true; SetStatus("本地服务已就绪"); Activate(); PresentRestoredFrame(); poll.Start();
                string metrics = Environment.GetEnvironmentVariable("ITEXE_STARTUP_LOG"); if (!String.IsNullOrEmpty(metrics)) File.WriteAllText(metrics, J.Dump(J.Make("ready_ms",startup.ElapsedMilliseconds,"backend_ms",backendMs,"d2d_frames",DirectCanvas.SuccessfulFrames)));
                ShowRecoveryNotice(initial);
                Observe(RefreshDevices(true));
#if ITEXE_TEST
                await RunTestIfRequested();
#endif
            }
            catch (Exception ex) { if (!closing) { ShowNotice(this, "启动失败", "启动失败：" + ex.Message, "确定", false, true); ExitWindow(); } }
        }

        private async void Observe(Task task) { try { await task; } catch(Exception ex) { if (!closing) SetStatus("操作失败：" + ex.Message, true); } }
        private void SetStatus(string message, bool error = false) { if (closing) return; statusLabel.Text = "  " + message; statusLabel.ForeColor = error ? Theme.Red : Theme.Muted; }
        private async void SavePreference(Dictionary<string,object> patch)
        {
            foreach (var kv in patch) prefs[kv.Key] = kv.Value;
            if (!ready || closing) return;
            await prefLock.WaitAsync(); try { if (!closing) await backend.Put("api/ui-state",patch); } catch (Exception ex) { SetStatus("界面设置保存失败：" + ex.Message,true); } finally { prefLock.Release(); }
        }
        private void ToggleRightPanel()
        {
            bool hidden = rightClosed || automaticallyCollapsed;
            rightClosed = !hidden; automaticallyCollapsed = false;
            LayoutColumns();
            SavePreference(J.Make("right_closed", rightClosed));
        }
        private void ShowFixesPanel()
        {
            rightClosed = false; automaticallyCollapsed = false;
            if (showOps) { showOps = false; RenderFixes(); }
            LayoutColumns();
            SavePreference(J.Make("right_closed", false));
        }
        private void LayoutColumns()
        {
            if(root.ColumnStyles.Count<5||leftPanel==null||rightPanel==null)return;bool hideRight = rightClosed || automaticallyCollapsed;
            root.SuspendLayout();try{root.ColumnStyles[0].Width = leftClosed ? 0 : leftWidth; root.ColumnStyles[1].Width = leftClosed ? 0 : 5;root.ColumnStyles[3].Width = hideRight ? 0 : 5; root.ColumnStyles[4].Width = hideRight ? 0 : rightWidth;
                leftPanel.Visible = leftGrip.Visible = !leftClosed; rightPanel.Visible = rightGrip.Visible = !hideRight;
                if(leftButton!=null){((RoundedButton)leftButton).SelectedStyle=leftClosed;leftButton.Invalidate();}
                if(rightButton!=null){((RoundedButton)rightButton).SelectedStyle=hideRight;rightButton.Invalidate();}
                columnsReady=true;}
            finally{root.ResumeLayout(true);}
        }
        private void UpdateResponsive() { if(WindowState==FormWindowState.Minimized||closing)return;bool collapse=Width<1140&&!rightClosed;if(!columnsReady||collapse!=automaticallyCollapsed){automaticallyCollapsed=collapse;LayoutColumns();} }
        private void SwitchTab(bool command) { SwitchTabMode(command ? "cmd" : "chat"); }
        private void SwitchTabMode(string mode)
        {
            bool chat = mode != "cmd" && mode != "ssh" && mode != "notes" && mode != "tools";
            bool cmd = mode == "cmd";
            bool ssh = mode == "ssh";
            bool notes = mode == "notes";
            bool tools = mode == "tools";
            if (ssh) EnsureSshPanel();
            if (notes) EnsureNotesPanel();
            if (tools) EnsureToolsPanel();
            chatTab.SelectedStyle = chat; commandTab.SelectedStyle = cmd; if (sshTab != null) sshTab.SelectedStyle = ssh;
            if (notesTabButton != null) notesTabButton.SelectedStyle = notes;
            if (toolsTabButton != null) toolsTabButton.SelectedStyle = tools;
            chatTab.Invalidate(); commandTab.Invalidate(); if (sshTab != null) sshTab.Invalidate(); if (notesTabButton != null) notesTabButton.Invalidate(); if (toolsTabButton != null) toolsTabButton.Invalidate();
            chatPanel.Visible = chat; commandPanel.Visible = cmd; if (sshPanel != null) sshPanel.Visible = ssh; if (notesPanel != null) notesPanel.Visible = notes; if (toolsPanel != null) toolsPanel.Visible = tools;
            if (chat) { chatPanel.BringToFront(); input.Focus(); }
            else if (cmd) { commandPanel.BringToFront(); cmdInput.Focus(); }
            else if (ssh && sshPanel != null) { sshPanel.BringToFront(); if (sshSession != null) { try { sshSession.View.Focus(); } catch { } } }
            else if (notes && notesPanel != null) { notesPanel.BringToFront(); if (notesController != null) notesController.FocusEditor(); }
            else if (tools && toolsPanel != null) { toolsPanel.BringToFront(); if (toolsController != null) toolsController.FocusPrimary(); }
            UpdateScrollDownButton();
        }

        // ---- 主题（v3.0.44：默认 / 黑夜主题 / 护眼 / 墨水；主界面、弹窗、笔记、常用工具、SSH 终端统一换色）
        private static string ThemeButtonText()
        {
            return "主题：" + Theme.LabelOf(Theme.Current);
        }

        private void ShowThemeMenu()
        {
            if (themeMenu == null)
            {
                themeMenu = new RoundedMenuForm();
                themeMenu.FormClosed += delegate { try { themeMenu.Dispose(); } catch { } themeMenu = null; };
            }
            var items = new List<RoundedMenuItem>();
            string current = Theme.Current;
            foreach (string key in new[] { "default", "night", "eye", "ink" })
            {
                string k = key;
                string label = (key == "night" ? "黑夜主题" : (key == "eye" ? "护眼主题" : (key == "ink" ? "墨水主题" : "默认主题")));
                if (k == current) label = "✓ " + label;
                items.Add(new RoundedMenuItem(label, "", delegate { ApplyTheme(k, true); }, false, false));
            }
            themeMenu.SetItems(items);
            if (themeButton != null) themeMenu.ShowAt(this, themeButton.PointToScreen(new Point(0, themeButton.Height + 4)));
        }

        private void ApplyTheme(string name, bool persist)
        {
            string target = Theme.Normalize(name);
            // 离开墨水主题前先按墨水态取回原始内容（未编辑时保留原颜色 / 背景色数据）
            string notesContentBefore = null;
            if (notesController != null && Theme.Current == "ink" && target != "ink")
            {
                try { notesContentBefore = notesController.EditorContentForSave(); } catch (Exception) { notesContentBefore = null; }
            }
            Theme.Apply(this, target);
            if (themeButton != null)
            {
                themeButton.Text = ThemeButtonText();
                themeButton.Invalidate();
            }
            try { if (notesController != null) notesController.RefreshTheme(notesContentBefore); } catch (Exception) { }
            try { if (toolsController != null) toolsController.RefreshTheme(); } catch (Exception) { }
            try { ApplyConfig(); } catch (Exception) { }
            if (persist) SavePreference(J.Make("theme", target));
        }
        private static string ModelProfileName(string name, string model)
        {
            return !String.IsNullOrWhiteSpace(name) ? name.Trim() : (!String.IsNullOrWhiteSpace(model) ? model.Trim() : "未命名模型");
        }
        private static string ModelProfileLabel(string name, string model, string baseUrl)
        {
            string label = ModelProfileName(name, model);
            string raw = (baseUrl ?? "").Trim(), host = "";
            if (raw.Length > 0)
            {
                try
                {
                    var uri = new Uri(raw.Contains("://") ? raw : "http://" + raw);
                    host = uri.IsDefaultPort ? uri.Host : uri.Host + ":" + uri.Port.ToString(CultureInfo.InvariantCulture);
                }
                catch { }
            }
            if (host.Length > 0 && !String.Equals(host, label, StringComparison.OrdinalIgnoreCase) && label.IndexOf(host, StringComparison.OrdinalIgnoreCase) < 0)
                label += " — " + host;
            return label.Length > 44 ? label.Substring(0, 43) + "…" : label;
        }
        private static string ModelProfileLabel(Dictionary<string, object> profile)
        {
            return profile == null ? "未命名模型" : ModelProfileLabel(J.Str(profile, "name"), J.Str(profile, "model"), J.Str(profile, "base_url"));
        }
        private static string ActiveModelProfileName(Dictionary<string, object> cfg)
        {
            var llm = J.Map(cfg, "llm");
            string activeId = J.Str(cfg, "active_model_id");
            foreach (var profile in J.List(cfg, "models"))
                if (J.Str(profile, "id") == activeId) return ModelProfileName(J.Str(profile, "name"), J.Str(profile, "model"));
            return ModelProfileName("", J.Str(llm, "model"));
        }
        // 模型选择弹窗副标题：模型名 + 接口主机（与主显示名重复的项省略）
        private static string ModelProfileSub(string name, string model, string baseUrl)
        {
            string title = ModelProfileName(name, model);
            var bits = new List<string>();
            string m = (model ?? "").Trim();
            if (m.Length > 0 && !String.Equals(m, title, StringComparison.OrdinalIgnoreCase)) bits.Add(m);
            string raw = (baseUrl ?? "").Trim(), host = "";
            if (raw.Length > 0)
            {
                try
                {
                    var uri = new Uri(raw.Contains("://") ? raw : "http://" + raw);
                    host = uri.IsDefaultPort ? uri.Host : uri.Host + ":" + uri.Port.ToString(CultureInfo.InvariantCulture);
                }
                catch { }
            }
            if (host.Length > 0 && !String.Equals(host, title, StringComparison.OrdinalIgnoreCase) && !bits.Contains(host)) bits.Add(host);
            string sub = String.Join("  ·  ", bits.ToArray());
            return sub.Length > 56 ? sub.Substring(0, 55) + "…" : sub;
        }
        private ModelPickerForm BuildModelMenu()
        {
            var picker = new ModelPickerForm();
            var models = J.List(config, "models");
            string activeId = J.Str(config, "active_model_id");
            foreach (var profile in models)
            {
                string id = J.Str(profile, "id");
                picker.Items.Add(new ModelPickerItem
                {
                    Id = id,
                    Title = ModelProfileName(J.Str(profile, "name"), J.Str(profile, "model")),
                    Sub = ModelProfileSub(J.Str(profile, "name"), J.Str(profile, "model"), J.Str(profile, "base_url")),
                    Active = id.Length > 0 && id == activeId
                });
            }
            picker.Items.Add(new ModelPickerItem { Title = "管理模型…", Manage = true });
            picker.Build(300);
            return picker;
        }
        private void ShowModelMenu()
        {
            var models = J.List(config, "models");
            if (models.Count == 0) { OpenSettings(); return; }
            if (modelSwitchMenu != null) { try { modelSwitchMenu.Close(); modelSwitchMenu.Dispose(); } catch { } modelSwitchMenu = null; }
            ModelPickerForm picker = BuildModelMenu();
            picker.Chosen = delegate(ModelPickerItem item)
            {
                if (item.Manage) OpenSettings();
                else if (item.Id.Length > 0) Observe(ActivateModel(item.Id));
            };
            picker.FormClosed += delegate { if (ReferenceEquals(modelSwitchMenu, picker)) modelSwitchMenu = null; try { picker.Dispose(); } catch { } };
            picker.Deactivate += delegate { try { picker.Close(); } catch { } };
            var area = Screen.FromControl(this).WorkingArea;
            Point origin = modelButton.PointToScreen(new Point(0, modelButton.Height + 4));
            int x = Math.Max(area.Left + 8, Math.Min(origin.X, area.Right - picker.Width - 8));
            int y = Math.Max(area.Top + 8, Math.Min(origin.Y, area.Bottom - picker.Height - 8));
            picker.Location = new Point(x, y);
            modelSwitchMenu = picker;
            picker.Show(this);
            picker.Activate();
        }
        private async Task ActivateModel(string id)
        {
            if (String.IsNullOrEmpty(id) || id == J.Str(config, "active_model_id")) return;
            try
            {
                var result = await backend.Put("api/config", J.Make("active_model_id", id));
                config = J.Map(result, "config");
                status = await backend.Get("api/status");
                ApplyConfig();
                SetStatus("已切换模型：" + ActiveModelProfileName(config));
            }
            catch (Exception ex) { SetStatus("切换模型失败：" + ex.Message, true); }
        }
        private void ApplyConfig()
        {
            var llm = J.Map(config, "llm");
            string model = J.Str(llm, "model", "未配置模型");
            string label = ActiveModelProfileName(config);
            bool configured = !String.IsNullOrWhiteSpace(J.Str(llm, "base_url"));
            modelButton.Text = configured ? (label.Length > 17 ? label.Substring(0, 16) + "…" : label) : "未配置模型接口";
            modelButton.ForeColor = configured ? Theme.Ink : Theme.Amber;
            modelButton.Invalidate();
        }
        private void RenderWelcome()
        {
            feed.ClearFeed(); welcome = true;feed.Visible=false;welcomeView.Visible=true;welcomeView.BringToFront(); UpdateScrollDownButton();
        }
        private void StartFeed() { if (welcome) { feed.ClearFeed(); welcome = false;welcomeView.Visible=false;feed.Visible=true;feed.BringToFront(); UpdateScrollDownButton(); } }

        private void RestoreChatHistory(Dictionary<string, object> view)
        {
            if (view == null) return;
            var raw = J.Get(view, "messages") as System.Collections.IEnumerable;
            if (raw == null) return;
            var messages = new List<Dictionary<string, object>>();
            foreach (object item in raw)
            {
                var m = item as Dictionary<string, object>;
                if (m == null) continue;
                string role = J.Str(m, "role"), text = J.Str(m, "text").Trim();
                if ((role == "user" || role == "assistant") && text.Length > 0) messages.Add(m);
            }
            if (messages.Count == 0) return;
            feed.ClearFeed(); welcome = false; welcomeView.Visible = false; feed.Visible = true; feed.BringToFront();
            int total = J.Int(view, "total", messages.Count);
            feed.Add(Rtf.Paragraph("已恢复上次对话（共 " + total + " 条消息" + (J.Bool(view, "truncated") ? "，仅展示最近部分" : "")
                + "）· 点击「新会话」可清空当前对话并重新开始", 10, true));
            foreach (var m in messages)
            {
                string text = J.Str(m, "text").Trim();
                if (J.Str(m, "role") == "user") feed.Add(Rtf.UserMessage(text));
                else { feed.Add(Rtf.TypeChip("助手回答", 3, 4)); feed.AddMarkdown(text, true); }
            }
            feed.ScrollToBottom();
            UpdateScrollDownButton();
        }

        private void ShowRecoveryNotice(Dictionary<string, object> initial)
        {
            var raw = J.Get(initial, "recovery_notes") as System.Collections.IEnumerable;
            if (raw == null) return;
            var lines = new List<string>();
            int total = 0;
            foreach (object item in raw)
            {
                var note = item as Dictionary<string, object>;
                if (note == null) continue;
                total++;
                if (lines.Count >= 5) continue;
                string kind = J.Str(note, "kind", "corrupt"), file = J.Str(note, "file"), detail = J.Str(note, "detail"), stamp = J.Str(note, "time");
                lines.Add(kind == "interrupted"
                    ? ("· " + stamp + " 执行中断恢复：" + (detail.Length > 0 ? detail : file))
                    : ("· " + stamp + " 数据文件 " + file + " 损坏已隔离：" + (detail.Length > 0 ? detail : "已另存为 .corrupt 备份，原记录从空白恢复")));
            }
            if (lines.Count == 0) return;
            if (total > 5) lines.Insert(0, "… 另有 " + (total - 5) + " 条更早的恢复提示");
            SetStatus("检测到数据恢复提示（" + total + " 条）：详见 data_recovery.json", true);
            ShowNotice(this, "数据恢复提示", "检测到上次运行遗留的数据恢复事件：\n" + String.Join("\n", lines.ToArray())
                + "\n\n损坏文件已另存为 .corrupt-时间戳 保留，详情见数据目录 data_recovery.json。", "我知道了");
            try { Observe(backend.Post("api/recovery/clear", J.Make())); } catch { }
        }
        [DllImport("dwmapi.dll")] private static extern int DwmSetWindowAttribute(IntPtr hwnd,int attribute,ref int value,int size);
        [DllImport("dwmapi.dll")] private static extern int DwmFlush();
        [DllImport("gdi32.dll")] private static extern bool GdiFlush();
        [DllImport("user32.dll")] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool SetLayeredWindowAttributes(IntPtr hwnd, uint colorKey, byte alpha, uint flags);
        [DllImport("user32.dll")] private static extern int GetWindowLong(IntPtr hwnd, int index);
        [DllImport("user32.dll")] private static extern int SetWindowLong(IntPtr hwnd, int index, int value);
        [DllImport("user32.dll")] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool RedrawWindow(IntPtr hwnd, IntPtr updateRect, IntPtr updateRegion, uint flags);
        [DllImport("user32.dll",CharSet=CharSet.Unicode,EntryPoint="SendMessageW")] private static extern IntPtr SendMessageText(IntPtr hwnd,int msg,IntPtr wParam,string text);
        private void DisableWindowTransitions(){if(IsHandleCreated){int disable=1;try{DwmSetWindowAttribute(Handle,3,ref disable,4);}catch{}}}
        private const int WS_EX_LAYERED = 0x00080000;
        private const uint LWA_ALPHA = 2;
        protected override CreateParams CreateParams
        {
            get
            {
                var parameters = base.CreateParams;
                parameters.ExStyle |= WS_EX_LAYERED;
                return parameters;
            }
        }
        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            DisableWindowTransitions();
            presentationPending = true;
            SetPresentationAlpha(0);
            if (ready) QueuePresentation();
        }
        protected override void OnHandleDestroyed(EventArgs e)
        {
            presentationQueued = false;
            base.OnHandleDestroyed(e);
        }
        private void SetPresentationAlpha(byte alpha)
        {
            if (SetLayeredWindowAttributes(Handle, 0, alpha, LWA_ALPHA)) return;
            // Preserve visibility if the graphics environment cannot layer the main HWND.
            const int GWL_EXSTYLE = -20;
            SetWindowLong(Handle, GWL_EXSTYLE, GetWindowLong(Handle, GWL_EXSTYLE) & ~WS_EX_LAYERED);
        }
        private void DeferPresentation()
        {
            if (presentationPending || !IsHandleCreated) return;
            presentationPending = true;
            SetPresentationAlpha(0);
        }
        private void QueuePresentation()
        {
            if (presentationQueued || !presentationPending || closing || !IsHandleCreated) return;
            presentationQueued = true;
            BeginInvoke(new Action(() =>
            {
                presentationQueued = false;
                PresentRestoredFrame();
            }));
        }
        private void PresentRestoredFrame()
        {
            if (!ready || closing || !Visible || WindowState == FormWindowState.Minimized || !presentationPending) return;
            const uint Invalidate = 0x0001, NoErase = 0x0020, AllChildren = 0x0080, UpdateNow = 0x0100;
            // The main HWND keeps its layered surface throughout its lifetime. It is
            // transparent while minimized and while its descendants rebuild the frame.
            RedrawWindow(Handle, IntPtr.Zero, IntPtr.Zero, Invalidate | NoErase | AllChildren | UpdateNow);
            GdiFlush();
            try { DwmFlush(); } catch (DllNotFoundException) { }
            presentationPending = false;
            SetPresentationAlpha(255);
        }
        private void RestoreWindow()
        {
            if (!ready || closing) return;
            bool wasHidden = !Visible;
            Show();
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            if (wasHidden) QueuePresentation();
            Activate(); Observe(RefreshFixes(false)); Observe(RefreshDevices(false));
        }
        protected override void WndProc(ref Message m)
        {
#if ITEXE_TEST
            if (TestWndProcHook(ref m)) return;
#endif
            if(m.Msg==showMessage){RestoreWindow();return;}
            const int WM_SIZE=0x0005,WM_SYSCOMMAND=0x0112,SC_MINIMIZE=0xf020,SC_RESTORE=0xf120;
            int command=m.Msg==WM_SYSCOMMAND?(int)(m.WParam.ToInt64()&0xfff0):0;
            bool minimizing=command==SC_MINIMIZE||(m.Msg==WM_SIZE&&m.WParam.ToInt64()==1);
            if(ready&&minimizing&&!minimizedLayout){DeferPresentation();minimizedLayout=true;SuspendLayout();root.SuspendLayout();}
            if(command==SC_RESTORE)DisableWindowTransitions();
            base.WndProc(ref m);
            if(minimizedLayout&&m.Msg==WM_SIZE&&m.WParam.ToInt64()!=1&&WindowState!=FormWindowState.Minimized)
            {
                minimizedLayout=false;bool changed=root.Size!=ClientSize;root.ResumeLayout(false);ResumeLayout(false);if(changed){PerformLayout();root.PerformLayout();}
                // The restore can arrive via SC_RESTORE or ShowWindow. Wait until
                // the full native message sequence and layout have finished.
                QueuePresentation();
            }
        }
        private void ExitWindow() { closing = true; Close(); }
        private void OnClosing(object sender, FormClosingEventArgs e)
        {
            if (!closing && ready && e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; DeferPresentation(); Hide(); if (!trayHint) { trayHint = true; tray.ShowBalloonTip(2000, Program.Title,"程序继续在托盘运行，点击托盘图标恢复。",ToolTipIcon.Info); } return; }
            closing = true; try { if (sshSession != null) sshSession.Shutdown(); } catch { } poll.Dispose(); tips.Dispose(); tray.Visible = false; tray.Dispose(); DisposeChatResources(); backend.Dispose();
        }
    }
}
