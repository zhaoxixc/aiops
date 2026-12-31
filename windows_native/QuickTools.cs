using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // v3.0.45：主界面「常用工具」页签（内嵌视图，不弹出新窗口）——在笔记按钮右侧。
    // 可手动输入程序 / 文件 / 文件夹路径或 CMD 命令（例如 control 打开控制面板），也可选择文件或把文件拖入卡片区域上传；
    // 默认显示工具原图标（由后端从程序 / 文件中提取为 PNG data URI）；卡片为圆角正方形（仅图标 + 名称），
    // 左键单击直接打开，右键菜单支持打开 / 编辑（修改名称、目标路径、类型）/ 删除。
    internal sealed partial class MainWindow
    {
        private Control toolsPanel;
        private QuickToolsPanel toolsController;
        private bool toolsPanelBuilt;

        private void OpenTools()
        {
            SwitchTabMode("tools");
        }

        private void EnsureToolsPanel()
        {
            if (toolsPanelBuilt) return;
            toolsPanelBuilt = true;
            var controller = new QuickToolsPanel(this);
            Control built = controller.Build();
            toolsPanel = built;
            toolsController = controller;
            mainBody.Controls.Add(built);
            built.Visible = false;
            Observe(controller.RefreshAsync());
        }

        private sealed class QuickToolsPanel
        {
            private readonly MainWindow owner;
            private Panel panel;
            private TableLayoutPanel layout;
            private Panel cardsHost;
            private FlowLayoutPanel cards;
            private RoundedFrame emptyCard;
            private Label emptyTitle;
            private Panel formHost;
            private RoundedFrame formCard;
            private TextBox nameBox, targetBox;
            private RoundedDropDown kindDrop;
            private RoundedButton addToggleButton, pickButton, refreshButton, confirmButton, cancelButton, browseButton;
            private readonly List<Dictionary<string, object>> tools = new List<Dictionary<string, object>>();
            private readonly List<Image> icons = new List<Image>();
            private bool busy, formVisible;
            // v3.0.49：常用工具分页与拖拽排序
            private int page, pageSize;
            private Panel pagerBar;
            private Label pagerInfo;
            private RoundedButton prevButton, nextButton, jumpButton;
            private TextBox jumpBox;
            private bool rendering;
            private int testPageSize;
            private const string ReorderFormat = "ITEXEQuickToolId";

            internal QuickToolsPanel(MainWindow owner)
            {
                this.owner = owner;
            }

            internal Control Build()
            {
                panel = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Background, Padding = new Padding(16, 8, 16, 8), AccessibleName = "内嵌常用工具面板" };
                layout = Stack(46, 0, -100);
                layout.BackColor = Theme.Background;

                var header = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0) };
                header.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                header.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                header.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                var titles = Stack(-100);
                titles.BackColor = Theme.Background;
                var titleLbl = new Label { Text = "常用工具", Dock = DockStyle.Fill, Font = Theme.Heading, ForeColor = Theme.Ink, TextAlign = ContentAlignment.MiddleLeft, BackColor = Theme.Background, UseMnemonic = false, AccessibleName = "常用工具标题" };
                Place(titles, 0, titleLbl);
                header.Controls.Add(titles, 0, 0);
                var acts = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.RightToLeft, WrapContents = false, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0, 7, 0, 0), AutoSize = true };
                addToggleButton = (RoundedButton)Btn("＋ 添加工具", delegate { SetFormVisible(!formVisible); }, true);
                addToggleButton.Height = 32; addToggleButton.Width = 108; addToggleButton.Font = Theme.Small;
                addToggleButton.AccessibleName = "添加常用工具";
                pickButton = (RoundedButton)Btn("选择文件…", delegate { PickFiles(); });
                pickButton.Height = 32; pickButton.Width = 94; pickButton.Font = Theme.Small;
                pickButton.AccessibleName = "选择文件上传为常用工具";
                refreshButton = (RoundedButton)Btn("刷新", delegate { owner.Observe(RefreshAsync()); });
                refreshButton.Height = 32; refreshButton.Width = 62; refreshButton.Font = Theme.Small;
                acts.Controls.Add(addToggleButton);
                acts.Controls.Add(pickButton);
                acts.Controls.Add(refreshButton);
                header.Controls.Add(acts, 1, 0);
                Place(layout, 0, header);

                BuildForm();
                Place(layout, 1, formHost);

                cardsHost = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0, 8, 0, 0) };
                cards = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.LeftToRight, WrapContents = true, AutoScroll = true, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0), AccessibleName = "常用工具列表" };
                cards.Resize += delegate { HandleCardsResize(); };
                emptyCard = new RoundedFrame { Dock = DockStyle.Fill, FillColor = Theme.White, BorderColor = Theme.Border, BackColor = Theme.Background, Radius = 14f, Padding = new Padding(20, 16, 20, 16), Margin = new Padding(0), AccessibleName = "常用工具空状态" };
                var emptyInner = Stack(-100, 26, -100);
                emptyInner.BackColor = Theme.White;
                emptyTitle = new Label { Text = "还没有常用工具", Dock = DockStyle.Fill, Font = Theme.Bold, ForeColor = Theme.Ink, TextAlign = ContentAlignment.MiddleLeft, BackColor = Theme.White, UseMnemonic = false };
                Place(emptyInner, 1, emptyTitle);
                emptyCard.Controls.Add(emptyInner);

                EnableFileDrop(cardsHost);
                EnableFileDrop(cards);
                EnableFileDrop(emptyCard);
                EnableReorderDrop(cardsHost);
                EnableReorderDrop(cards);
                cardsHost.Controls.Add(cards);
                cardsHost.Controls.Add(emptyCard);
                emptyCard.BringToFront();
                cards.Visible = false;
                Place(layout, 2, cardsHost);

                layout.RowCount = 4;
                layout.RowStyles.Add(new RowStyle(SizeType.Absolute, 40));
                BuildPager();
                Place(layout, 3, pagerBar);

                panel.Controls.Add(layout);
                return panel;
            }

            private void BuildPager()
            {
                pagerBar = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0), Visible = false, AccessibleName = "常用工具翻页栏" };
                var row = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 7, RowCount = 1, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0) };
                row.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                row.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                prevButton = (RoundedButton)Btn("上一页", delegate { GoPage(page - 1); });
                prevButton.Height = 28; prevButton.Width = 66; prevButton.Font = Theme.Small; prevButton.Margin = new Padding(0, 2, 8, 2);
                prevButton.AccessibleName = "上一页常用工具";
                nextButton = (RoundedButton)Btn("下一页", delegate { GoPage(page + 1); });
                nextButton.Height = 28; nextButton.Width = 66; nextButton.Font = Theme.Small; nextButton.Margin = new Padding(8, 2, 8, 2);
                nextButton.AccessibleName = "下一页常用工具";
                pagerInfo = new Label { Text = "第 1 / 1 页", AutoSize = false, Width = 110, Height = 28, Font = Theme.Small, ForeColor = Theme.Ink, BackColor = Theme.Background, TextAlign = ContentAlignment.MiddleCenter, Margin = new Padding(0, 2, 0, 2), UseMnemonic = false, AccessibleName = "常用工具页码" };
                jumpBox = new TextBox { Width = 42, Height = 26, Font = Theme.Small, TextAlign = HorizontalAlignment.Center, MaxLength = 3, Margin = new Padding(8, 4, 4, 2), AccessibleName = "常用工具跳转页码" };
                jumpButton = (RoundedButton)Btn("跳转", delegate { JumpPage(); });
                jumpButton.Height = 28; jumpButton.Width = 52; jumpButton.Font = Theme.Small; jumpButton.Margin = new Padding(0, 2, 0, 2);
                jumpButton.AccessibleName = "跳转到常用工具页码";
                row.Controls.Add(prevButton, 1, 0);
                row.Controls.Add(pagerInfo, 2, 0);
                row.Controls.Add(nextButton, 3, 0);
                row.Controls.Add(jumpBox, 4, 0);
                row.Controls.Add(jumpButton, 5, 0);
                pagerBar.Controls.Add(row);
            }

            private void EnableReorderDrop(Control target)
            {
                target.AllowDrop = true;
                target.DragEnter += delegate(object sender, DragEventArgs e)
                {
                    if (e.Data != null && e.Data.GetDataPresent(ReorderFormat)) e.Effect = DragDropEffects.Move;
                };
                target.DragOver += delegate(object sender, DragEventArgs e)
                {
                    if (e.Data != null && e.Data.GetDataPresent(ReorderFormat)) e.Effect = DragDropEffects.Move;
                };
                Control dropTarget = target;
                target.DragDrop += delegate(object sender, DragEventArgs e)
                {
                    if (e.Data == null || !e.Data.GetDataPresent(ReorderFormat)) return;
                    string dragId = e.Data.GetData(ReorderFormat) as string;
                    if (String.IsNullOrEmpty(dragId) || cards == null) return;
                    Point screen = dropTarget.PointToScreen(new Point(e.X, e.Y));
                    Point inCards = cards.PointToClient(screen);
                    int local = InsertionIndexAt(inCards);
                    int global = page * Math.Max(1, pageSize) + local;
                    owner.Observe(ReorderAsync(dragId, global));
                };
            }

            private int InsertionIndexAt(Point pt)
            {
                if (cards == null) return 0;
                int idx = 0;
                foreach (Control c in cards.Controls)
                {
                    Rectangle b = c.Bounds;
                    bool sameRow = pt.Y >= b.Top && pt.Y <= b.Bottom;
                    if (sameRow && pt.X < b.Left + b.Width / 2) return idx;
                    if (pt.Y < b.Top) return idx;
                    idx++;
                }
                return idx;
            }

            private int MeasurePageSize()
            {
                if (cards == null) return 1;
                if (testPageSize > 0) return testPageSize;
                int w = cards.ClientSize.Width, h = cards.ClientSize.Height;
                if (w <= 1) w = 800;
                if (h <= 1) h = 700;
                int cols = Math.Max(1, (w + 12) / 136);
                int rows = Math.Max(1, (h + 12) / 136);
                return Math.Max(1, cols * rows);
            }

            private void HandleCardsResize()
            {
                if (rendering || cards == null || cards.IsDisposed) return;
                int old = Math.Max(1, pageSize);
                int now = MeasurePageSize();
                if (old == now) return;
                int first = Math.Max(0, page) * old;
                page = first / now;
                RenderTools();
            }

            private void GoPage(int target)
            {
                int total = PageCountForTest;
                int n = Math.Max(0, Math.Min(total - 1, target));
                if (n == page) return;
                page = n;
                RenderTools();
            }

            private void JumpPage()
            {
                int total = PageCountForTest;
                int n;
                if (jumpBox == null || !Int32.TryParse((jumpBox.Text ?? "").Trim(), out n) || n < 1 || n > total)
                {
                    owner.ShowNotice(owner, "常用工具翻页", "请输入 1 - " + total.ToString(CultureInfo.InvariantCulture) + " 之间的页码。");
                    return;
                }
                GoPage(n - 1);
            }

            private void UpdatePager(int total, bool empty)
            {
                if (pagerBar == null) return;
                pagerBar.Visible = !empty;
                if (pagerInfo != null) pagerInfo.Text = "第 " + (page + 1).ToString(CultureInfo.InvariantCulture) + " / " + total.ToString(CultureInfo.InvariantCulture) + " 页";
                if (prevButton != null) prevButton.Enabled = !empty && page > 0;
                if (nextButton != null) nextButton.Enabled = !empty && page < total - 1;
                if (jumpBox != null)
                {
                    jumpBox.Enabled = !empty && total > 1;
                    try { if (!jumpBox.Focused) jumpBox.Text = (page + 1).ToString(CultureInfo.InvariantCulture); } catch { }
                }
                if (jumpButton != null) jumpButton.Enabled = !empty && total > 1;
            }

            private void EnableFileDrop(Control target)
            {
                target.AllowDrop = true;
                target.DragEnter += delegate(object sender, DragEventArgs e)
                {
                    if (e.Data != null && e.Data.GetDataPresent(DataFormats.FileDrop)) e.Effect = DragDropEffects.Copy;
                };
                target.DragDrop += delegate(object sender, DragEventArgs e)
                {
                    string[] files = e.Data == null ? null : e.Data.GetData(DataFormats.FileDrop) as string[];
                    if (files != null && files.Length > 0) owner.Observe(UploadFiles(files));
                };
            }

            private void BuildForm()
            {
                formHost = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Background, Visible = false, Margin = new Padding(0), Padding = new Padding(0, 2, 0, 10) };
                formCard = new RoundedFrame { Dock = DockStyle.Fill, FillColor = Theme.White, BorderColor = Theme.Border, BackColor = Theme.Background, Radius = 14f, Padding = new Padding(14, 8, 14, 8) };
                var grid = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0) };
                grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 60));
                grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 60));
                grid.RowStyles.Add(new RowStyle(SizeType.Percent, 100));

                nameBox = new TextBox { BorderStyle = BorderStyle.None, AccessibleName = "常用工具名称", Margin = new Padding(0) };
                kindDrop = new RoundedDropDown { Font = Theme.Normal, AccessibleName = "常用工具类型", Height = 34, Margin = new Padding(0) };
                kindDrop.SetItems(new object[] { "自动识别", "程序 / 文件路径", "CMD 命令" }, 0);

                var topRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.White, Margin = new Padding(0, 2, 0, 2), Padding = new Padding(0) };
                topRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                topRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                topRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 190));
                Control rowName = owner.SshSideField("名称（可选）", owner.InputShell(nameBox, 34), 34, 0);
                rowName.Dock = DockStyle.Fill;
                rowName.Margin = new Padding(0, 0, 10, 0);
                topRow.Controls.Add(rowName, 0, 0);
                Control rowKind = owner.SshSideField("类型", kindDrop, 34, 0);
                rowKind.Dock = DockStyle.Fill;
                rowKind.Margin = new Padding(0);
                topRow.Controls.Add(rowKind, 1, 0);
                grid.Controls.Add(topRow, 0, 0);

                targetBox = new TextBox { BorderStyle = BorderStyle.None, AccessibleName = "常用工具目标", Margin = new Padding(0) };
                var targetRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0), Height = 34 };
                targetRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                targetRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                targetRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 78));
                Control targetShell = owner.InputShell(targetBox, 34);
                targetShell.BackColor = Theme.White;
                targetShell.Margin = new Padding(0, 0, 6, 0);
                targetRow.Controls.Add(targetShell, 0, 0);
                browseButton = (RoundedButton)Btn("浏览…", delegate { BrowseInto(owner, targetBox, nameBox); });
                browseButton.Dock = DockStyle.Fill;
                browseButton.Height = 34;
                browseButton.Margin = new Padding(0);
                browseButton.Font = Theme.Small;
                browseButton.AccessibleName = "浏览选择程序或文件";
                targetRow.Controls.Add(browseButton, 1, 0);
                Control rowTarget = owner.SshSideField("目标", targetRow, 34, 0);
                rowTarget.Dock = DockStyle.Fill;
                rowTarget.Margin = new Padding(0, 2, 0, 2);
                grid.Controls.Add(rowTarget, 0, 1);

                var actions = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 3, RowCount = 1, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0) };
                actions.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                actions.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                actions.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 76));
                actions.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 92));
                cancelButton = (RoundedButton)Btn("取消", delegate { SetFormVisible(false); });
                cancelButton.Dock = DockStyle.Fill; cancelButton.Height = 32; cancelButton.Margin = new Padding(0, 4, 8, 4); cancelButton.Font = Theme.Small;
                actions.Controls.Add(cancelButton, 1, 0);
                confirmButton = (RoundedButton)Btn("添加", delegate { owner.Observe(AddFromFormAsync()); }, true);
                confirmButton.Dock = DockStyle.Fill; confirmButton.Height = 32; confirmButton.Margin = new Padding(0, 4, 0, 4); confirmButton.Font = Theme.Small;
                confirmButton.AccessibleName = "确定添加常用工具";
                actions.Controls.Add(confirmButton, 2, 0);
                grid.Controls.Add(actions, 0, 2);

                formCard.Controls.Add(grid);
                formHost.Controls.Add(formCard);
            }

            private void SetFormVisible(bool show)
            {
                formVisible = show;
                if (formHost == null || layout == null) return;
                formHost.Visible = show;
                try { if (layout.RowStyles.Count > 1) layout.RowStyles[1].Height = show ? 190f : 0f; } catch { }
                if (show && targetBox != null)
                {
                    try { targetBox.Focus(); } catch { }
                }
            }

            private void BrowseInto(IWin32Window dialogOwner, TextBox target, TextBox name)
            {
                using (var ofd = new OpenFileDialog { Title = "选择程序或文件", Filter = "程序与文件 (*.*)|*.*", CheckFileExists = true })
                {
                    if (ofd.ShowDialog(dialogOwner) != DialogResult.OK) return;
                    if (target != null) target.Text = ofd.FileName;
                    if (name != null && (name.Text ?? "").Trim().Length == 0)
                        name.Text = Path.GetFileNameWithoutExtension(ofd.FileName);
                }
            }

            private void PickFiles()
            {
                using (var ofd = new OpenFileDialog { Title = "选择要添加的程序或文件", Multiselect = true, Filter = "程序与文件 (*.*)|*.*", CheckFileExists = true })
                {
                    if (ofd.ShowDialog(owner) == DialogResult.OK) owner.Observe(UploadFiles(ofd.FileNames));
                }
            }

            internal bool HasInputFocus()
            {
                try { return panel != null && panel.ContainsFocus; } catch { return false; }
            }

            internal void FocusPrimary()
            {
                try { if (addToggleButton != null && addToggleButton.CanFocus) addToggleButton.Focus(); } catch { }
            }

            private void SetBusy(bool value)
            {
                busy = value;
                Button[] buttons = new Button[] { addToggleButton, pickButton, refreshButton, confirmButton, browseButton };
                foreach (Button b in buttons)
                {
                    if (b != null) b.Enabled = !value;
                }
                if (nameBox != null) nameBox.Enabled = !value;
                if (targetBox != null) targetBox.Enabled = !value;
                if (kindDrop != null) kindDrop.Enabled = !value;
            }

            // ------------------------------------------------------------ 数据
            internal async Task RefreshAsync(bool goLast = false)
            {
                if (busy || panel == null || panel.IsDisposed) return;
                try
                {
                    Dictionary<string, object> r = await owner.backend.Get("api/quick-tools");
                    if (panel == null || panel.IsDisposed) return;
                    ApplyTools(J.List(r, "tools"), goLast);
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.SetStatus("读取常用工具失败：" + ex.Message, true);
                }
            }

            private void ApplyTools(List<Dictionary<string, object>> items, bool goLast = false)
            {
                tools.Clear();
                if (items != null) tools.AddRange(items);
                if (goLast) page = 1000000;
                RenderTools();
            }

            internal async Task AddFromFormAsync()
            {
                if (busy) return;
                string target = targetBox == null ? "" : (targetBox.Text ?? "").Trim();
                string name = nameBox == null ? "" : (nameBox.Text ?? "").Trim();
                if (target.Length == 0)
                {
                    owner.ShowNotice(owner, "添加常用工具", "请先填写程序 / 文件路径，或输入 CMD 命令（例如 control）。");
                    return;
                }
                string kind = "";
                try
                {
                    int idx = kindDrop == null ? 0 : kindDrop.SelectedIndex;
                    if (idx == 1) kind = "path";
                    else if (idx == 2) kind = "command";
                }
                catch { kind = ""; }
                SetBusy(true);
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/quick-tools/add", J.Make("name", name, "target", target, "kind", kind));
                    if (panel == null || panel.IsDisposed) return;
                    SetFormVisible(false);
                    ApplyTools(J.List(r, "tools"), true);
                    if (nameBox != null) nameBox.Text = "";
                    if (targetBox != null) targetBox.Text = "";
                    try { if (kindDrop != null) kindDrop.SelectedIndex = 0; } catch { }
                    SetFormVisible(false);
                    owner.SetStatus("已添加常用工具：" + (name.Length > 0 ? name : target));
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "添加常用工具失败", ex.Message);
                }
                finally { SetBusy(false); }
            }

            internal async Task UpdateAsync(string id, string name, string target, string kind)
            {
                if (busy || String.IsNullOrEmpty(id)) return;
                SetBusy(true);
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/quick-tools/update",
                        J.Make("id", id, "name", name ?? "", "target", target ?? "", "kind", kind ?? ""));
                    if (panel == null || panel.IsDisposed) return;
                    if (r != null && r.ContainsKey("tools")) ApplyTools(J.List(r, "tools"));
                    else await RefreshAsync();
                    string label = J.Str(J.Map(r, "tool"), "name", "");
                    if (label.Length == 0) label = (target ?? "").Trim();
                    owner.SetStatus("已更新常用工具：" + label);
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "编辑常用工具失败", ex.Message);
                }
                finally { SetBusy(false); }
            }

            internal async Task UploadFiles(string[] files)
            {
                if (files == null || files.Length == 0) return;
                int added = 0;
                string lastErr = "";
                SetBusy(true);
                try
                {
                    foreach (string f0 in files)
                    {
                        try
                        {
                            string f = (f0 ?? "").Trim();
                            if (f.Length == 0 || !File.Exists(f)) continue;
                            byte[] raw = File.ReadAllBytes(f);
                            if (raw.Length == 0) continue;
                            string b64 = Convert.ToBase64String(raw);
                            await owner.backend.Post("api/quick-tools/upload", J.Make("filename", Path.GetFileName(f), "data", b64));
                            added++;
                        }
                        catch (Exception ex) { lastErr = ex.Message; }
                    }
                }
                finally { SetBusy(false); }
                if (panel == null || panel.IsDisposed) return;
                await RefreshAsync(added > 0);
                if (added > 0) owner.SetStatus("已添加 " + added.ToString(CultureInfo.InvariantCulture) + " 个常用工具");
                else if (lastErr.Length > 0) owner.ShowNotice(owner, "添加文件失败", lastErr);
            }

            internal async Task LaunchAsync(string id, string name)
            {
                if (busy || String.IsNullOrEmpty(id)) return;
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/quick-tools/launch", J.Make("id", id));
                    string label = (name ?? "").Trim();
                    if (label.Length == 0) label = J.Str(r, "target", "");
                    owner.SetStatus("已打开：" + label);
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "打开工具失败", ex.Message);
                }
            }

            internal async Task DeleteAsync(string id)
            {
                if (busy || String.IsNullOrEmpty(id)) return;
                SetBusy(true);
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/quick-tools/delete", J.Make("id", id));
                    if (panel == null || panel.IsDisposed) return;
                    if (r != null && r.ContainsKey("tools")) ApplyTools(J.List(r, "tools"));
                    else await RefreshAsync();
                    owner.SetStatus("已删除常用工具");
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "删除常用工具失败", ex.Message);
                }
                finally { SetBusy(false); }
            }

            private void ConfirmDelete(string id, string name)
            {
                if (busy || String.IsNullOrEmpty(id)) return;
                if (owner.ShowNotice(owner, "删除常用工具", "确定删除常用工具「" + name + "」吗？", "删除", true, true) != DialogResult.Yes) return;
                owner.Observe(DeleteAsync(id));
            }

            internal async Task ReorderAsync(string id, int toIndex)
            {
                if (busy || String.IsNullOrEmpty(id)) return;
                int old = -1;
                for (int i = 0; i < tools.Count; i++) if (tools[i] != null && J.Str(tools[i], "id") == id) { old = i; break; }
                if (old < 0) return;
                int target = Math.Max(0, Math.Min(tools.Count, toIndex));
                if (old < target) target--;
                target = Math.Max(0, Math.Min(tools.Count - 1, target));
                if (target == old) return;
                Dictionary<string, object> moved = tools[old];
                tools.RemoveAt(old);
                tools.Insert(target, moved);
                page = target / Math.Max(1, pageSize);
                RenderTools();
                SetBusy(true);
                string reorderError = "";
                try
                {
                    var ids = new string[tools.Count];
                    for (int i = 0; i < tools.Count; i++) ids[i] = J.Str(tools[i], "id");
                    Dictionary<string, object> r = await owner.backend.Post("api/quick-tools/reorder", J.Make("ids", ids));
                    if (panel == null || panel.IsDisposed) return;
                    if (r != null && r.ContainsKey("tools")) ApplyTools(J.List(r, "tools"));
                    else await RefreshAsync();
                    owner.SetStatus("已调整常用工具顺序");
                }
                catch (Exception ex) { reorderError = ex.Message ?? ""; }
                finally { SetBusy(false); }
                if (reorderError.Length > 0)
                {
                    await RefreshAsync();
                    if (panel != null && !panel.IsDisposed) owner.SetStatus("调整常用工具顺序失败：" + reorderError, true);
                }
            }

            // ------------------------------------------------------------ 编辑名称 / 目标 / 类型
            private void EditTool(string id)
            {
                if (busy || String.IsNullOrEmpty(id)) return;
                Dictionary<string, object> item = null;
                foreach (Dictionary<string, object> t in tools)
                {
                    if (t != null && J.Str(t, "id") == id) { item = t; break; }
                }
                if (item == null) return;
                string oldName = J.Str(item, "name");
                string oldTarget = J.Str(item, "target");
                string oldKind = J.Str(item, "kind");
                string newName = null, newTarget = null, newKind = null;
                TextBox nameInput, targetInput;
                RoundedDropDown editKind;
                using (var dialog = BuildEditDialog(oldName, oldTarget, oldKind, out nameInput, out targetInput, out editKind))
                {
                    if (dialog.ShowDialog(owner) != DialogResult.OK) return;
                    newName = nameInput.Text;
                    newTarget = targetInput.Text;
                    int ki = editKind.SelectedIndex;
                    newKind = ki == 1 ? "path" : ki == 2 ? "command" : "";
                }
                owner.Observe(UpdateAsync(id, newName, newTarget, newKind));
            }

            private Form BuildEditDialog(string oldName, string oldTarget, string oldKind, out TextBox nameInput, out TextBox targetInput, out RoundedDropDown editKind)
            {
                Form dialog = owner.SurfaceDialog("编辑常用工具", 560, 312, 290);
                var layout = Stack(228, 10, 44);
                var editNameInput = new TextBox { Text = oldName, AccessibleName = "编辑工具名称" };
                var editTargetInput = new TextBox { Text = oldTarget, AccessibleName = "编辑工具目标" };
                var editKindDrop = new RoundedDropDown { Font = Theme.Normal, AccessibleName = "编辑工具类型", Height = 34, Margin = new Padding(0) };
                editKindDrop.SetItems(new object[] { "自动识别", "程序 / 文件路径", "CMD 命令" }, oldKind == "path" ? 1 : oldKind == "command" ? 2 : 0);
                var editTargetRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0), Height = 34 };
                editTargetRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                editTargetRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                editTargetRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 78));
                Control editShell = owner.InputShell(editTargetInput, 34);
                editShell.BackColor = Theme.White;
                editShell.Margin = new Padding(0, 0, 6, 0);
                editTargetRow.Controls.Add(editShell, 0, 0);
                var editBrowse = (RoundedButton)Btn("浏览…", delegate { BrowseInto(dialog, editTargetInput, editNameInput); });
                editBrowse.Dock = DockStyle.Fill; editBrowse.Height = 34; editBrowse.Margin = new Padding(0); editBrowse.Font = Theme.Small;
                editBrowse.AccessibleName = "编辑浏览选择程序或文件";
                editTargetRow.Controls.Add(editBrowse, 1, 0);

                var fields = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0) };
                fields.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                fields.RowStyles.Add(new RowStyle(SizeType.Absolute, 68));
                fields.RowStyles.Add(new RowStyle(SizeType.Absolute, 68));
                fields.RowStyles.Add(new RowStyle(SizeType.Absolute, 68));
                Control fName = owner.SshSideField("名称（可选）", owner.InputShell(editNameInput, 34), 34, 0);
                fName.Dock = DockStyle.Fill; fName.Margin = new Padding(0, 2, 0, 4);
                fields.Controls.Add(fName, 0, 0);
                Control fKind = owner.SshSideField("类型", editKindDrop, 34, 0);
                fKind.Dock = DockStyle.Fill; fKind.Margin = new Padding(0, 2, 0, 4);
                fields.Controls.Add(fKind, 0, 1);
                Control fTarget = owner.SshSideField("目标", editTargetRow, 34, 0);
                fTarget.Dock = DockStyle.Fill; fTarget.Margin = new Padding(0, 2, 0, 4);
                fields.Controls.Add(fTarget, 0, 2);
                Control bodyCard = DialogCard(fields, 14);
                bodyCard.Margin = new Padding(0);
                Place(layout, 0, bodyCard);

                var cancel = DialogResultButton("取消", DialogResult.Cancel);
                var save = (RoundedButton)Btn("保存", null, true);
                save.DialogResult = DialogResult.None;
                save.Click += delegate
                {
                    if ((editTargetInput.Text ?? "").Trim().Length == 0)
                    {
                        owner.ShowNotice(dialog, "编辑常用工具", "请先填写程序 / 文件路径，或输入 CMD 命令（例如 control）。");
                        editTargetInput.Focus();
                        return;
                    }
                    dialog.DialogResult = DialogResult.OK;
                    dialog.Close();
                };
                Place(layout, 2, DialogActions(cancel, save));
                dialog.AcceptButton = save;
                dialog.CancelButton = cancel;
                dialog.Shown += delegate { editNameInput.Focus(); editNameInput.SelectAll(); };
                dialog.Controls.Add(layout);
                nameInput = editNameInput;
                targetInput = editTargetInput;
                editKind = editKindDrop;
                return dialog;
            }

            // ------------------------------------------------------------ 渲染
            internal void RefreshTheme()
            {
                if (panel == null || panel.IsDisposed) return;
                panel.BackColor = Theme.Background;
                if (layout != null) layout.BackColor = Theme.Background;
                RenderTools();
            }

            private void RenderTools()
            {
                if (cards == null || cards.IsDisposed) return;
                rendering = true;
                cards.SuspendLayout();
                try
                {
                    while (cards.Controls.Count > 0)
                    {
                        Control c0 = cards.Controls[0];
                        cards.Controls.RemoveAt(0);
                        try { c0.Dispose(); } catch { }
                    }
                    foreach (Image im in icons)
                    {
                        try { im.Dispose(); } catch { }
                    }
                    icons.Clear();
                    cards.BackColor = Theme.Background;
                    bool empty = tools.Count == 0;
                    pageSize = MeasurePageSize();
                    int total = Math.Max(1, (tools.Count + pageSize - 1) / pageSize);
                    if (empty) page = 0;
                    else page = Math.Max(0, Math.Min(total - 1, page));
                    if (cardsHost != null && emptyCard != null)
                    {
                        cards.Visible = !empty;
                        emptyCard.Visible = empty;
                        if (empty) emptyCard.BringToFront(); else cards.BringToFront();
                    }
                    if (!empty)
                    {
                        int start = page * pageSize;
                        int end = Math.Min(tools.Count, start + pageSize);
                        for (int i = start; i < end; i++) cards.Controls.Add(BuildToolCard(tools[i]));
                    }
                    UpdatePager(total, empty);
                }
                catch { }
                finally
                {
                    rendering = false;
                    cards.ResumeLayout(true);
                }
            }

            private static Image DecodeIcon(string uri)
            {
                string raw = uri ?? "";
                if (!raw.StartsWith("data:image/", StringComparison.OrdinalIgnoreCase)) return null;
                int comma = raw.IndexOf(',');
                if (comma <= 0) return null;
                try
                {
                    byte[] bytes = Convert.FromBase64String(raw.Substring(comma + 1));
                    using (var ms = new MemoryStream(bytes))
                    using (Image src = Image.FromStream(ms))
                    {
                        return new Bitmap(src);
                    }
                }
                catch { return null; }
            }

            private Control BuildToolCard(Dictionary<string, object> it)
            {
                string id = J.Str(it, "id");
                string name = J.Str(it, "name", "未命名工具");
                string target = J.Str(it, "target");
                bool exists = !it.ContainsKey("exists") || J.Bool(it, "exists", true);
                bool isCmd = J.Str(it, "kind") == "command";
                bool missing = !isCmd && !exists;
                Image img = DecodeIcon(J.Str(it, "icon"));
                if (img != null) icons.Add(img);
                var tile = new QuickToolTile { Title = name, Icon = img, Missing = missing, ToolId = id, AccessibleName = "常用工具 " + name, AccessibleDescription = target };
                try { owner.tips.SetToolTip(tile, (isCmd ? "命令：" : "目标：") + target + (missing ? "（路径不存在）" : "")); } catch { }
                tile.Click += delegate { if (tile.SuppressClick) return; owner.Observe(LaunchAsync(id, name)); };
                EnableReorderDrop(tile);
                var menu = new ContextMenuStrip { Font = Theme.Normal, ShowImageMargin = false };
                menu.Items.Add("打开", null, delegate { owner.Observe(LaunchAsync(id, name)); });
                menu.Items.Add("编辑…", null, delegate { EditTool(id); });
                menu.Items.Add(new ToolStripSeparator());
                menu.Items.Add("删除", null, delegate { ConfirmDelete(id, name); });
                tile.ContextMenuStrip = menu;
                tile.Disposed += delegate { try { menu.Dispose(); } catch { } };
                return tile;
            }

            // ---- 回归测试钩子（由调用方 RegressionDialogs 仅在测试宿主内调用）
            internal int ToolCountForTest { get { return tools.Count; } }
            internal List<Dictionary<string, object>> ToolsForTest { get { return tools; } }
            internal int PageForTest { get { return page; } }
            internal int PageSizeForTest { get { return pageSize; } }
            internal int PageCountForTest { get { int ps = Math.Max(1, pageSize); return Math.Max(1, (tools.Count + ps - 1) / ps); } }
            internal void GoPageForTest(int target) { GoPage(target); }
            internal async Task ReorderForTest(string id, int toIndex) { await ReorderAsync(id, toIndex); }
            internal void SetPageSizeForTest(int size) { testPageSize = Math.Max(0, size); RenderTools(); }
            internal bool JumpPageForTest(string text)
            {
                int total = PageCountForTest;
                int n;
                if (!Int32.TryParse((text ?? "").Trim(), out n) || n < 1 || n > total) return false;
                GoPage(n - 1);
                return true;
            }
            internal bool PagerVisibleForTest { get { return pagerBar != null && pagerBar.Visible; } }
            internal string PagerTextForTest { get { return pagerInfo == null ? "" : pagerInfo.Text; } }
            internal bool FormVisibleForTest { get { return formVisible; } }
            internal Control CardsHostForTest { get { return cards; } }
            internal Control EmptyCardForTest { get { return emptyCard; } }
            internal bool EmptyVisibleForTest { get { return emptyCard != null && emptyCard.Visible; } }
            internal bool KindIsRoundedDropDownForTest { get { return kindDrop != null && kindDrop is RoundedDropDown; } }
            internal void ToggleFormForTest(bool show) { SetFormVisible(show); }

            internal string[] ToolNamesForTest()
            {
                var names = new List<string>();
                foreach (Dictionary<string, object> it in tools) names.Add(J.Str(it, "name"));
                return names.ToArray();
            }

            internal string[] TileMenuTextsForTest(int index)
            {
                var texts = new List<string>();
                if (cards == null || index < 0 || index >= cards.Controls.Count) return texts.ToArray();
                ContextMenuStrip menu = cards.Controls[index].ContextMenuStrip;
                if (menu == null) return texts.ToArray();
                foreach (ToolStripItem it in menu.Items)
                {
                    if (it is ToolStripSeparator) continue;
                    texts.Add(it.Text ?? "");
                }
                return texts.ToArray();
            }

            internal QuickToolTile[] TilesForTest()
            {
                var list = new List<QuickToolTile>();
                if (cards == null) return list.ToArray();
                foreach (Control c in cards.Controls)
                {
                    QuickToolTile tile = c as QuickToolTile;
                    if (tile != null) list.Add(tile);
                }
                return list.ToArray();
            }

            internal async Task<Dictionary<string, object>> UpdateForTest(string id, string name, string target, int kindIndex)
            {
                string kind = kindIndex == 1 ? "path" : kindIndex == 2 ? "command" : "";
                await UpdateAsync(id, name, target, kind);
                foreach (Dictionary<string, object> t in tools) if (J.Str(t, "id") == id) return t;
                return null;
            }

            internal Form BuildEditDialogForTest(string oldName, string oldTarget, string oldKind)
            {
                TextBox nameInput, targetInput;
                RoundedDropDown editKind;
                return BuildEditDialog(oldName ?? "", oldTarget ?? "", oldKind ?? "", out nameInput, out targetInput, out editKind);
            }

            internal async Task<Dictionary<string, object>> AddForTest(string name, string target, int kindIndex)
            {
                if (nameBox != null) nameBox.Text = name ?? "";
                if (targetBox != null) targetBox.Text = target ?? "";
                try
                {
                    if (kindDrop != null) kindDrop.SelectedIndex = Math.Max(0, Math.Min(kindDrop.Count - 1, kindIndex));
                }
                catch { }
                int before = tools.Count;
                await AddFromFormAsync();
                if (tools.Count > before) return tools[tools.Count - 1];
                return null;
            }
        }
    }

    // v3.0.45：常用工具方形卡片（圆角正方形，仅展示图标与名称；左键打开，右键菜单支持编辑 / 删除）。
    internal sealed class QuickToolTile : Control
    {
        internal Image Icon;
        internal string Title = "";
        internal bool Missing;
        internal string ToolId = "";
        internal bool SuppressClick { get { return DateTime.UtcNow < suppressUntil; } }
        private bool hover, down;
        private DateTime suppressUntil = DateTime.MinValue;
        private Point downAt;
        private static readonly Font GlyphFont = new Font("Microsoft YaHei UI", 15f, FontStyle.Bold);
        private static readonly Font TitleFont = new Font("Microsoft YaHei UI", 9.2f, FontStyle.Regular);

        internal QuickToolTile()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.Selectable, true);
            Size = new Size(124, 124);
            Margin = new Padding(0, 0, 12, 12);
            Cursor = Cursors.Hand;
            TabStop = true;
            BackColor = Theme.Background;
            Font = Theme.Normal;
        }

        protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); hover = true; Invalidate(); }
        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hover = false; down = false; Invalidate(); }
        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if (e.Button == MouseButtons.Left) { down = true; downAt = e.Location; Focus(); Invalidate(); }
        }
        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            if (!down || e.Button != MouseButtons.Left) return;
            Size dragSize = SystemInformation.DragSize;
            if (Math.Abs(e.X - downAt.X) <= dragSize.Width && Math.Abs(e.Y - downAt.Y) <= dragSize.Height) return;
            down = false;
            Invalidate();
            suppressUntil = DateTime.UtcNow.AddMilliseconds(450);
            try { DoDragDrop(new DataObject("ITEXEQuickToolId", ToolId ?? ""), DragDropEffects.Move); }
            catch { }
        }
        protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e); if (down) { down = false; Invalidate(); } }
        protected override void OnGotFocus(EventArgs e) { base.OnGotFocus(e); Invalidate(); }
        protected override void OnLostFocus(EventArgs e) { base.OnLostFocus(e); Invalidate(); }
        protected override bool IsInputKey(Keys keyData)
        {
            Keys k = keyData & Keys.KeyCode;
            if (k == Keys.Enter || k == Keys.Space) return true;
            return base.IsInputKey(keyData);
        }
        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (e.KeyCode == Keys.Enter || e.KeyCode == Keys.Space)
            {
                e.Handled = true;
                OnClick(EventArgs.Empty);
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(Parent != null ? Parent.BackColor : Theme.Background);
            if (Width < 16 || Height < 16) return;
            float s = Math.Max(1f, g.DpiX / 96f);
            Color fill = down ? Theme.Selected : hover ? Theme.Hover : Theme.White;
            Color border = Missing ? Theme.Red : (hover || Focused) ? Theme.HoverBorder : Theme.Border;
            using (GraphicsPath path = Shapes.Round(new RectangleF(1f, 1f, Width - 3f, Height - 3f), 20f * s))
            using (SolidBrush brush = new SolidBrush(fill))
            using (Pen pen = new Pen(border, Focused && !Missing ? 1.6f : 1f))
            {
                g.FillPath(brush, path);
                g.DrawPath(pen, path);
            }
            int iconBox = (int)Math.Round(48f * s);
            int iconX = (Width - iconBox) / 2;
            int iconY = Math.Max(8, (int)Math.Round(Height * 0.16f));
            var iconRect = new Rectangle(iconX, iconY, iconBox, iconBox);
            if (Icon != null)
            {
                float scale = Math.Min(iconBox / (float)Math.Max(1, Icon.Width), iconBox / (float)Math.Max(1, Icon.Height));
                int dw = Math.Max(1, (int)Math.Round(Icon.Width * scale));
                int dh = Math.Max(1, (int)Math.Round(Icon.Height * scale));
                var dest = new Rectangle(iconX + (iconBox - dw) / 2, iconY + (iconBox - dh) / 2, dw, dh);
                using (var attrs = new ImageAttributes())
                {
                    attrs.SetWrapMode(WrapMode.TileFlipXY);
                    g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                    g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                    g.DrawImage(Icon, dest, 0, 0, Icon.Width, Icon.Height, GraphicsUnit.Pixel, attrs);
                }
            }
            else
            {
                using (GraphicsPath tile = Shapes.Round(new RectangleF(iconX, iconY, iconBox, iconBox), 12f * s))
                using (SolidBrush tb = new SolidBrush(Theme.Selected))
                using (Pen tp = new Pen(Theme.TileBorder))
                {
                    g.FillPath(tb, tile);
                    g.DrawPath(tp, tile);
                }
                string glyph = String.IsNullOrEmpty(Title) ? "工" : Title.Substring(0, 1);
                TextRenderer.DrawText(g, glyph, GlyphFont, iconRect, Theme.Green, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
            }
            var nameRect = new Rectangle((int)Math.Round(8f * s), Height - (int)Math.Round(42f * s), Width - (int)Math.Round(16f * s), (int)Math.Round(24f * s));
            Color fg = Missing ? Theme.Red : Theme.Ink;
            TextRenderer.DrawText(g, Title ?? "", TitleFont, nameRect, fg, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
        }
    }
}
