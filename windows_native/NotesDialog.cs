using System;
using System.Collections;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // 笔记左侧栏：类似 SSH 终端左侧主机栏的分层目录树（目录可折叠、笔记卡片、细滚动条、圆角右键菜单）。
    // v3.0.40：不显示默认「我的笔记」根节点，顶层直接展示目录与笔记；空白处右键在笔记根目录新建。
    internal sealed class NotesTree : Control
    {
        private sealed class Row
        {
            internal bool Folder;
            internal string Dir = "", Path = "", Name = "";
            internal int Depth;
        }

        private readonly List<Row> rows = new List<Row>();
        private readonly HashSet<string> collapsed = new HashSet<string>();
        private readonly SlimScrollBar bar = new SlimScrollBar { Dock = DockStyle.Right, Width = 12, BackColor = Theme.White, AccessibleName = "笔记目录树滚动条" };
        private RoundedMenuForm notesMenu;
        private List<string> folders = new List<string>();
        private List<Dictionary<string, object>> notes = new List<Dictionary<string, object>>();
        private string selectedDir = "", selectedPath = "";
        private int hoverRow = -1;
        private const int FolderH = 30, NoteH = 34, Gap = 3, Pad = 4;

        internal event Action<string, string> ActionRequested; // action, target(dir/path)
        internal event Action<string> FolderSelected;
        internal event Action<string> NoteActivated;

        internal NotesTree()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.Selectable, true);
            BackColor = Theme.White;
            TabStop = true;
            AccessibleName = "笔记目录树";
            Controls.Add(bar);
            bar.ValueChanged += delegate { Invalidate(); };
            bar.Visible = false;
        }

        internal void SetData(List<string> folderList, List<Dictionary<string, object>> noteList, string dir, string path)
        {
            folders = folderList ?? new List<string>();
            notes = noteList ?? new List<Dictionary<string, object>>();
            selectedDir = dir ?? "";
            selectedPath = path ?? "";
            BuildRows();
        }

        internal void SetSelection(string dir, string path)
        {
            selectedDir = dir ?? "";
            selectedPath = path ?? "";
            Invalidate();
        }

        private static string FolderKey(Row r)
        {
            return "d:" + (r.Dir ?? "");
        }

        private static string ParentOf(string dir)
        {
            int i = (dir ?? "").LastIndexOf('/');
            return i >= 0 ? dir.Substring(0, i) : "";
        }

        private static string LeafOf(string dir)
        {
            string d = dir ?? "";
            int i = d.LastIndexOf('/');
            return i >= 0 ? d.Substring(i + 1) : d;
        }

        private void BuildRows()
        {
            rows.Clear();
            var ordered = new List<string>();
            foreach (string f0 in folders)
            {
                string f = (f0 ?? "").Trim();
                if (f.Length > 0 && !ordered.Contains(f)) ordered.Add(f);
            }
            ordered.Sort(StringComparer.OrdinalIgnoreCase);
            var children = new Dictionary<string, List<string>>();
            foreach (string f in ordered)
            {
                string parent = ParentOf(f);
                if (!children.ContainsKey(parent)) children[parent] = new List<string>();
                children[parent].Add(f);
            }
            var notesByDir = new Dictionary<string, List<Dictionary<string, object>>>();
            foreach (Dictionary<string, object> n in notes)
            {
                string d = J.Str(n, "dir");
                if (!notesByDir.ContainsKey(d)) notesByDir[d] = new List<Dictionary<string, object>>();
                notesByDir[d].Add(n);
            }
            foreach (string k in notesByDir.Keys.ToList())
            {
                notesByDir[k].Sort(delegate(Dictionary<string, object> a, Dictionary<string, object> b)
                {
                    return String.Compare(J.Str(a, "name"), J.Str(b, "name"), StringComparison.OrdinalIgnoreCase);
                });
            }
            Action<string, int> addFolder = null;
            addFolder = delegate(string dir, int depth)
            {
                var r = new Row { Folder = true, Dir = dir ?? "", Name = LeafOf(dir), Depth = depth };
                rows.Add(r);
                if (collapsed.Contains(FolderKey(r))) return;
                List<string> subs;
                if (children.TryGetValue(dir ?? "", out subs))
                {
                    foreach (string sub in subs) addFolder(sub, depth + 1);
                }
                List<Dictionary<string, object>> items;
                if (notesByDir.TryGetValue(dir ?? "", out items))
                {
                    foreach (Dictionary<string, object> n in items)
                    {
                        rows.Add(new Row
                        {
                            Folder = false, Dir = dir ?? "", Path = J.Str(n, "path"), Name = J.Str(n, "name"), Depth = depth + 1
                        });
                    }
                }
            };
            List<string> topFolders;
            if (children.TryGetValue("", out topFolders))
            {
                foreach (string sub in topFolders) addFolder(sub, 0);
            }
            List<Dictionary<string, object>> topNotes;
            if (notesByDir.TryGetValue("", out topNotes))
            {
                foreach (Dictionary<string, object> n in topNotes)
                {
                    rows.Add(new Row { Folder = false, Dir = "", Path = J.Str(n, "path"), Name = J.Str(n, "name"), Depth = 0 });
                }
            }
            UpdateScroll();
            Invalidate();
        }

        private int TotalHeight()
        {
            int total = Pad * 2;
            foreach (Row r in rows) total += (r.Folder ? FolderH : NoteH) + Gap;
            return total;
        }

        private void UpdateScroll()
        {
            int total = TotalHeight();
            bar.LargeChange = Math.Max(1, Height);
            bar.Maximum = Math.Max(0, total - 1);
            bar.Visible = total > Height;
            if (bar.Value > Math.Max(0, total - Height)) bar.Value = Math.Max(0, total - Height);
        }

        private int ContentWidth { get { return Math.Max(10, Width - (bar.Visible ? bar.Width : 0)); } }

        private int[] RowTops()
        {
            var tops = new int[rows.Count];
            int y = Pad - bar.Value;
            for (int i = 0; i < rows.Count; i++)
            {
                tops[i] = y;
                y += (rows[i].Folder ? FolderH : NoteH) + Gap;
            }
            return tops;
        }

        private int RowAt(int y)
        {
            int[] tops = RowTops();
            for (int i = 0; i < rows.Count; i++)
            {
                int h = rows[i].Folder ? FolderH : NoteH;
                if (y >= tops[i] && y < tops[i] + h) return i;
            }
            return -1;
        }

        protected override void OnResize(EventArgs e) { base.OnResize(e); UpdateScroll(); Invalidate(); }

        protected override void OnMouseWheel(MouseEventArgs e)
        {
            base.OnMouseWheel(e);
            int max = Math.Max(0, TotalHeight() - Height);
            bar.Value = Math.Max(0, Math.Min(max, bar.Value - Math.Sign(e.Delta) * 44));
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            int idx = RowAt(e.Y);
            if (idx != hoverRow) { hoverRow = idx; Invalidate(); }
        }

        protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hoverRow = -1; Invalidate(); }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if (e.Button == MouseButtons.Right) { Focus(); ShowMenu(RowAt(e.Y), e.Location); return; }
            if (e.Button != MouseButtons.Left) return;
            int idx = RowAt(e.Y);
            if (idx < 0) return;
            Row r = rows[idx];
            if (r.Folder)
            {
                string key = FolderKey(r);
                if (!collapsed.Remove(key)) collapsed.Add(key);
                BuildRows();
                if (FolderSelected != null) FolderSelected(r.Dir ?? "");
            }
            else if (NoteActivated != null) NoteActivated(r.Path ?? "");
        }

        // ---- 测试辅助：返回当前显示行文本 / 菜单项 / 触发动作
        internal int RowCount { get { return rows.Count; } }

        internal string[] RowTexts()
        {
            var list = new List<string>();
            foreach (Row r in rows) list.Add(r.Name ?? "");
            return list.ToArray();
        }

        internal string RowKind(int idx)
        {
            if (idx < 0 || idx >= rows.Count) return "";
            return rows[idx].Folder ? "folder" : "note";
        }

        internal string RowPath(int idx)
        {
            if (idx < 0 || idx >= rows.Count) return "";
            return rows[idx].Folder ? (rows[idx].Dir ?? "") : (rows[idx].Path ?? "");
        }

        internal int FindRow(string text)
        {
            for (int i = 0; i < rows.Count; i++) if (rows[i].Name == text) return i;
            return -1;
        }

        internal string[] MenuTexts(int idx)
        {
            var texts = new List<string>();
            foreach (RoundedMenuItem it in BuildMenuItems(idx)) if (!it.Separator) texts.Add(it.Text ?? "");
            return texts.ToArray();
        }

        internal string[] MenuIcons(int idx)
        {
            var icons = new List<string>();
            foreach (RoundedMenuItem it in BuildMenuItems(idx)) if (!it.Separator) icons.Add(it.Icon ?? "");
            return icons.ToArray();
        }

        internal bool MenuRoundedStyle { get { return EnsureMenu() is RoundedMenuForm; } }

        internal bool TriggerMenuForTest(int idx, string label)
        {
            foreach (RoundedMenuItem it in BuildMenuItems(idx))
            {
                if (it.Separator || it.Disabled || it.Text != label) continue;
                if (it.Click != null) it.Click();
                return true;
            }
            return false;
        }

        internal void ToggleGroupRow(int idx)
        {
            if (idx < 0 || idx >= rows.Count || !rows[idx].Folder) return;
            string key = FolderKey(rows[idx]);
            if (!collapsed.Remove(key)) collapsed.Add(key);
            BuildRows();
        }

        private List<RoundedMenuItem> BuildMenuItems(int idx)
        {
            var entries = new List<RoundedMenuItem>();
            if (idx < 0 || idx >= rows.Count)
            {
                // 空白区域：在笔记根目录（data/notes）新建
                entries.Add(new RoundedMenuItem("新建笔记", "add", delegate { if (ActionRequested != null) ActionRequested("new-note", ""); }, false, false));
                entries.Add(new RoundedMenuItem("新建目录", "folder-plus", delegate { if (ActionRequested != null) ActionRequested("new-folder", ""); }, false, false));
                return entries;
            }
            Row r = rows[idx];
            if (r.Folder)
            {
                string dir = r.Dir ?? "";
                entries.Add(new RoundedMenuItem("在此新建笔记", "add", delegate { if (ActionRequested != null) ActionRequested("new-note", dir); }, false, false));
                entries.Add(new RoundedMenuItem("新建目录", "folder-plus", delegate { if (ActionRequested != null) ActionRequested("new-folder", dir); }, false, false));
                if (dir.Length > 0)
                {
                    entries.Add(new RoundedMenuItem("重命名目录", "rename", delegate { if (ActionRequested != null) ActionRequested("rename-folder", dir); }, false, false));
                    entries.Add(RoundedMenuItem.Sep());
                    entries.Add(new RoundedMenuItem("删除目录", "delete", delegate { if (ActionRequested != null) ActionRequested("delete-folder", dir); }, true, false));
                }
                return entries;
            }
            string path = r.Path ?? "";
            entries.Add(new RoundedMenuItem("打开", "edit", delegate { if (ActionRequested != null) ActionRequested("open", path); }, false, false));
            entries.Add(new RoundedMenuItem("重命名", "rename", delegate { if (ActionRequested != null) ActionRequested("rename", path); }, false, false));
            entries.Add(new RoundedMenuItem("导出", "export", delegate { if (ActionRequested != null) ActionRequested("export", path); }, false, false));
            entries.Add(RoundedMenuItem.Sep());
            entries.Add(new RoundedMenuItem("删除笔记", "delete", delegate { if (ActionRequested != null) ActionRequested("delete-note", path); }, true, false));
            return entries;
        }

        private RoundedMenuForm EnsureMenu()
        {
            if (notesMenu == null || notesMenu.IsDisposed)
            {
                var menu = new RoundedMenuForm();
                menu.FormClosed += delegate { if (ReferenceEquals(notesMenu, menu)) notesMenu = null; };
                notesMenu = menu;
            }
            return notesMenu;
        }

        private void ShowMenu(int idx, Point at)
        {
            if (IsDisposed || Disposing || !IsHandleCreated) return;
            RoundedMenuForm menu = EnsureMenu();
            if (menu.Visible) { CloseMenu(); return; }
            List<RoundedMenuItem> entries = BuildMenuItems(idx);
            if (entries.Count == 0) return;
            try { menu.ClearItems(); } catch { }
            menu.SetItems(entries);
            try { menu.ShowAt(FindForm(), PointToScreen(at)); }
            catch (ObjectDisposedException) { return; }
            catch (InvalidOperationException) { return; }
            Invalidate();
        }

        private void CloseMenu()
        {
            try { if (notesMenu != null && !notesMenu.IsDisposed && notesMenu.Visible) notesMenu.HideMenu(); } catch { }
        }

        internal bool MenuShowing { get { return notesMenu != null && !notesMenu.IsDisposed && notesMenu.Visible; } }

        internal void ShowMenuForTest(int idx) { ShowMenu(idx, new Point(40, 40)); }

        protected override void Dispose(bool disposing)
        {
            if (disposing && notesMenu != null)
            {
                RoundedMenuForm old = notesMenu;
                notesMenu = null;
                try { if (!old.IsDisposed) { old.HideMenu(); old.Dispose(); } } catch { }
            }
            base.Dispose(disposing);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(BackColor);
            if (rows.Count == 0) return;
            int[] tops = RowTops();
            float s = Math.Max(1f, g.DpiX / 96f);
            int w = ContentWidth;
            for (int i = 0; i < rows.Count; i++)
            {
                Row r = rows[i];
                int y = tops[i];
                int h = r.Folder ? FolderH : NoteH;
                if (y > Height || y + h < 0) continue;
                if (r.Folder)
                {
                    int indent = Pad + (int)(r.Depth * 12f * s);
                    var rr = new RectangleF(indent, y, Math.Max(20f, w - indent - 2f), FolderH - 2f);
                    bool active = String.IsNullOrEmpty(selectedPath) && String.Equals(selectedDir ?? "", r.Dir ?? "", StringComparison.Ordinal);
                    if (active || i == hoverRow)
                    {
                        using (var path = Shapes.Round(rr, 8f))
                        using (var br = new SolidBrush(active ? Theme.Selected : Theme.Hover))
                            g.FillPath(br, path);
                    }
                    float cx = rr.X + 10f * s, cy = y + FolderH / 2f - 1f;
                    bool isCollapsed = collapsed.Contains(FolderKey(r));
                    using (var pen = new Pen(active ? Theme.Green : Theme.Muted, 1.5f * s))
                    {
                        pen.StartCap = pen.EndCap = LineCap.Round;
                        if (isCollapsed)
                            g.DrawLines(pen, new[] { new PointF(cx - 2.4f * s, cy - 4.4f * s), new PointF(cx + 2.4f * s, cy), new PointF(cx - 2.4f * s, cy + 4.4f * s) });
                        else
                            g.DrawLines(pen, new[] { new PointF(cx - 4.4f * s, cy - 2.4f * s), new PointF(cx, cy + 2.4f * s), new PointF(cx + 4.4f * s, cy - 2.4f * s) });
                    }
                    TextRenderer.DrawText(g, r.Name, Theme.Small, new Rectangle((int)(rr.X + 21f * s), y, Math.Max(20, (int)rr.Width - 56), FolderH - 2),
                        active ? Theme.Green : Theme.Muted,
                        TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                    int cnt = 0;
                    foreach (Dictionary<string, object> n in notes) if (J.Str(n, "dir") == (r.Dir ?? "")) cnt++;
                    TextRenderer.DrawText(g, cnt.ToString(CultureInfo.InvariantCulture), Theme.Small, new Rectangle((int)(rr.Right - 34), y, 30, FolderH - 2), Theme.Muted,
                        TextFormatFlags.Right | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                    continue;
                }
                int nindent = Pad + (int)(r.Depth * 14f * s);
                var card = new RectangleF(nindent, y, Math.Max(20f, w - nindent - 2f), NoteH - 2f);
                bool selected = !String.IsNullOrEmpty(selectedPath) && String.Equals(selectedPath, r.Path ?? "", StringComparison.Ordinal);
                bool hovered = i == hoverRow;
                using (var path = Shapes.Round(card, 9f))
                using (var br = new SolidBrush(selected ? Theme.Selected : (hovered ? Theme.Hover : Theme.White)))
                using (var pen = new Pen(selected ? Theme.HoverBorder : Theme.Border))
                {
                    g.FillPath(br, path);
                    g.DrawPath(pen, path);
                }
                TextRenderer.DrawText(g, r.Name, selected ? Theme.Bold : Theme.Normal, new Rectangle((int)(card.X + 11f * s), y, Math.Max(20, (int)(card.Width - 22f * s)), NoteH - 2),
                    Theme.Ink,
                    TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
            }
        }
    }

    // v3.0.40：主界面内嵌笔记面板，支持粘贴图片与富文本保存（三端统一富文本 HTML 片段，导出为独立 HTML 文档）。
    // v3.0.44：标题下单行工具栏（保存 / 加粗 / 代码块 / 文字颜色 / 背景色 / 字号 / 管理）；管理菜单收纳导入导出 / 标签 /
    // 历史 / 回收站 / 备份 / 插图 / 打开目录；移除大纲栏；左栏 ☰ 收起 / 展开；Ctrl+C / Ctrl+X / Ctrl+V 可用；网址可点击打开。
    internal sealed partial class MainWindow
    {
        private Control notesPanel;
        private NotesPanel notesController;
        private bool notesPanelBuilt;
        private RoundedButton notesTabButton;

        private void OpenNotes()
        {
            SwitchTabMode("notes");
        }

        private void EnsureNotesPanel()
        {
            if (notesPanelBuilt) return;
            notesPanelBuilt = true;
            var controller = new NotesPanel(this);
            Control panel = controller.Build();
            notesPanel = panel;
            notesController = controller;
            mainBody.Controls.Add(panel);
            panel.Visible = false;
            Observe(controller.RefreshTreeAsync());
        }

        // Ctrl+S 在笔记视图内保存当前笔记（无论焦点在编辑器还是左侧目录树）
        internal bool SaveNotesFromShortcut()
        {
            if (notesPanel == null || !notesPanel.Visible || notesController == null) return false;
            Observe(notesController.SaveAsync(false));
            return true;
        }

        // v3.0.42：笔记视图内 Ctrl+V 若剪贴板含图片，优先在窗体级处理（无论焦点在编辑器还是目录树，避免被 RichTextBox 快捷键吞掉）
        internal bool PasteNotesImageFromShortcut()
        {
            if (notesPanel == null || !notesPanel.Visible || notesController == null) return false;
            return notesController.PasteClipboardImageOnly();
        }

        // v3.0.44：笔记中的网址点击 / 右键「打开网址」统一走后端 /api/open-url（校验 http/https 并打开默认浏览器；支持干跑开关）
        internal async Task OpenUrlViaBackendAsync(string url)
        {
            try
            {
                Dictionary<string, object> r = await backend.Post("api/open-url", J.Make("url", url));
                string opened = J.Str(r, "url", url);
                SetStatus("已打开网址：" + opened);
            }
            catch (Exception ex)
            {
                ShowNotice(this, "打开网址失败", ex.Message);
            }
        }

        protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
        {
            // v3.0.58 第 7 项：Ctrl+K 全局搜索 / 命令面板（主窗体任意焦点下可用）
            if (keyData == (Keys.Control | Keys.K)) { TogglePalette(); return true; }
            if (keyData == (Keys.Control | Keys.S) && SaveNotesFromShortcut()) return true;
            // v3.0.45：笔记视图内常用 Ctrl 组合统一在窗体级分发（Ctrl+C/X/V、Ctrl+Shift+V、Ctrl+A、Ctrl+Z/Y、Ctrl+B 等）；
            // 编辑器 ShortcutsEnabled=true，未拦截的 Ctrl+方向键 / Home / End / Backspace / Delete 由 RichTextBox 原生处理
            if (notesPanel != null && notesPanel.Visible && notesController != null)
            {
                if (keyData == (Keys.Control | Keys.C) && notesController.CopyFromShortcut()) return true;
                if (keyData == (Keys.Control | Keys.X) && notesController.CutFromShortcut()) return true;
                if (keyData == (Keys.Control | Keys.V) && notesController.PasteFromShortcut()) return true;
                if (keyData == (Keys.Control | Keys.Insert) && notesController.CopyFromShortcut()) return true;
                if (keyData == (Keys.Shift | Keys.Insert) && notesController.PasteFromShortcut()) return true;
                if (keyData == (Keys.Shift | Keys.Delete) && notesController.CutFromShortcut()) return true;
                if (keyData == (Keys.Control | Keys.Shift | Keys.V) && notesController.PastePlainTextFromShortcut()) return true;
                if (keyData == (Keys.Control | Keys.A) && notesController.SelectAllFromShortcut()) return true;
                if (keyData == (Keys.Control | Keys.Z) && notesController.UndoFromShortcut()) return true;
                if ((keyData == (Keys.Control | Keys.Y) || keyData == (Keys.Control | Keys.Shift | Keys.Z)) && notesController.RedoFromShortcut()) return true;
                if (keyData == (Keys.Control | Keys.B) && notesController.ToggleBoldFromShortcut()) return true;
            }
            return base.ProcessCmdKey(ref msg, keyData);
        }

        private sealed class NotesPanel
        {
            private readonly MainWindow owner;
            private Panel panel;
            private NotesTree tree;
            private RichTextBox editor;
            private TextBox searchBox;
            private Control leftPane;
            private TableLayoutPanel bodyLayout;
            private RoundedButton sideToggleBtn, manageBtn;
            private RoundedMenuForm manageMenu, tagFilterMenu, recentMenu;
            private ToolTip tips = new ToolTip();
            private Button saveBtn, exportBtn, openDirBtn, boldBtn, codeBtn, colorBtn, bgColorBtn, sizeBtn;
            private Button recentBtn, importBtn, exportMdBtn, tagBtn, filterTagBtn, historyBtn, trashBtn, backupBtn, insertImageBtn;
            private FlowLayoutPanel extraPanel;
            private Label titleLabel, dirtyLabel, tagsLabel;
            private ContextMenuStrip editorMenu, sizeMenu;
            private System.Windows.Forms.Timer autoSaveTimer, draftTimer, linkTimer, searchTimer;
            private bool sideCollapsed, formattingLinks;
            private string inkOriginContent = "", inkOriginText = "";
            private static readonly Regex LinkRegex = new Regex(@"(https?://[^\s<>""'，。；：！？（）()\[\]【】]+|www\.[^\s<>""'，。；：！？（）()\[\]【】]+)", RegexOptions.IgnoreCase | RegexOptions.Compiled);
            private readonly Font normalFont, boldFont, codeFont, codeBoldFont;
            private readonly Dictionary<string, Font> fontCache = new Dictionary<string, Font>();
            // v3.0.44：颜色改为动态属性，跟随四套主题（墨水主题强制黑白显示在 BuildEditorRtf / ApplyLinkFormatting 中处理）
            private static Color InkColor { get { return Theme.Ink; } }
            private static Color CodeBgColor { get { return Theme.CodeBg; } }
            private static readonly Color DefaultColorPick = Color.FromArgb(192, 57, 43);
            private static readonly Color DefaultBgPick = Color.FromArgb(255, 243, 163);
            private const string CodePlaceholder = "        ";
            private const int AutoSaveMs = 3000;
            private static readonly int[] FontSizes = new[] { 12, 14, 16, 18, 20, 24, 28 };

            private List<string> folders = new List<string>();
            private List<Dictionary<string, object>> notes = new List<Dictionary<string, object>>();
            private List<string> allTags = new List<string>();
            private List<string> recentPaths = new List<string>();
            private List<string> currentTags = new List<string>();
            private List<Dictionary<string, object>> searchResults = new List<Dictionary<string, object>>();
            private bool searchActive;
            private string searchQuery = "", tagFilter = "";
            private string currentDir = "";
            private string currentPath = "";
            private string autoSavedAt = "";
            private bool dirty;
            private bool loadingEditor;
            private bool busy;

            internal NotesPanel(MainWindow owner)
            {
                this.owner = owner;
                normalFont = new Font("Microsoft YaHei UI", 10.5F, FontStyle.Regular);
                boldFont = new Font("Microsoft YaHei UI", 10.5F, FontStyle.Bold);
                codeFont = new Font("Consolas", 9.5F, FontStyle.Regular);
                codeBoldFont = new Font("Consolas", 9.5F, FontStyle.Bold);
                autoSaveTimer = new System.Windows.Forms.Timer { Interval = AutoSaveMs };
                autoSaveTimer.Tick += async delegate
                {
                    autoSaveTimer.Stop();
                    if (!dirty || String.IsNullOrEmpty(currentPath) || busy || loadingEditor) return;
                    await SaveAsync(true, true);
                };
                // v3.0.58 第 7 项：未保存草稿自动保存（比自动保存更早落盘，崩溃 / 异常关闭后可恢复）
                draftTimer = new System.Windows.Forms.Timer { Interval = 1500 };
                draftTimer.Tick += async delegate
                {
                    draftTimer.Stop();
                    await SaveDraftAsync();
                };
                // v3.0.44：移除大纲栏，改为网址识别与链接着色（输入 / 粘贴网址后延迟标记）
                linkTimer = new System.Windows.Forms.Timer { Interval = 280 };
                linkTimer.Tick += delegate { linkTimer.Stop(); ApplyLinkFormatting(); };
                searchTimer = new System.Windows.Forms.Timer { Interval = 250 };
                searchTimer.Tick += async delegate { searchTimer.Stop(); await RunSearchAsync(); };
            }

            internal Control Build()
            {
                panel = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Background, Padding = new Padding(16, 8, 16, 8), AccessibleName = "内嵌笔记面板" };
                var layout = Stack(-100);
                var body = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.Background };
                body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 240));
                body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                bodyLayout = body;
                leftPane = BuildLeft();
                body.Controls.Add(leftPane, 0, 0);
                body.Controls.Add(BuildRight(), 1, 0);
                Place(layout, 0, body);
                panel.Controls.Add(layout);
                panel.Disposed += delegate
                {
                    try { autoSaveTimer.Stop(); autoSaveTimer.Dispose(); } catch { }
                    try { draftTimer.Stop(); draftTimer.Dispose(); } catch { }
                    try { linkTimer.Stop(); linkTimer.Dispose(); } catch { }
                    try { searchTimer.Stop(); searchTimer.Dispose(); } catch { }
                    try { if (manageMenu != null) manageMenu.Dispose(); } catch { }
                    try { if (tagFilterMenu != null) tagFilterMenu.Dispose(); } catch { }
                    try { if (recentMenu != null) recentMenu.Dispose(); } catch { }
                };
                return panel;
            }

            private Control BuildLeft()
            {
                var left = Stack(34, -100);
                left.BackColor = Theme.White;
                var searchRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = new Padding(0, 0, 0, 6), Padding = new Padding(0), BackColor = Theme.White };
                searchRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                searchRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                searchRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 58));
                searchBox = new TextBox { BorderStyle = BorderStyle.None, AccessibleName = "笔记搜索框", Margin = new Padding(0) };
                searchBox.TextChanged += delegate { searchTimer.Stop(); searchTimer.Start(); };
                searchBox.KeyDown += delegate(object sender, KeyEventArgs e)
                {
                    if (e.KeyCode == Keys.Enter)
                    {
                        e.SuppressKeyPress = true;
                        searchTimer.Stop();
                        owner.Observe(RunSearchAsync());
                    }
                    else if (e.KeyCode == Keys.Escape)
                    {
                        e.SuppressKeyPress = true;
                        ClearSearch();
                    }
                };
                Control searchShell = owner.InputShell(searchBox, 30);
                searchShell.Margin = new Padding(0, 0, 6, 0);
                searchRow.Controls.Add(searchShell, 0, 0);
                recentBtn = Btn("最近", null);
                recentBtn.Dock = DockStyle.Fill;
                recentBtn.Height = 30;
                recentBtn.Font = Theme.Small;
                recentBtn.Margin = new Padding(0);
                recentBtn.Click += delegate { ShowRecentMenu(); };
                tips.SetToolTip(recentBtn, "最近打开的笔记");
                searchRow.Controls.Add(recentBtn, 1, 0);
                Place(left, 0, searchRow);
                tree = new NotesTree { Dock = DockStyle.Fill, Margin = new Padding(0) };
                tree.ActionRequested += delegate(string action, string target) { owner.Observe(HandleTreeActionAsync(action, target)); };
                tree.FolderSelected += delegate(string dir)
                {
                    currentDir = dir ?? "";
                    tree.SetSelection(currentDir, currentPath);
                };
                tree.NoteActivated += delegate(string path) { owner.Observe(OpenNoteWithConfirmAsync(path)); };
                Place(left, 1, tree);
                var sideCard = DialogCard(left, 10);
                sideCard.Margin = new Padding(0, 0, 10, 0);
                return sideCard;
            }

            private static int ToolButtonWidth(Button b)
            {
                Size measured = TextRenderer.MeasureText(b.Text ?? "", b.Font ?? Theme.Small,
                    new Size(1000, 100), TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                // v3.0.45：带下拉箭头的按钮（如「管理」）为右侧箭头预留空间，避免文字被截断成「管...」
                RoundedButton rb = b as RoundedButton;
                int extra = rb != null && rb.Chevron ? 28 : 15;
                return Math.Max(38, measured.Width + extra);
            }

            private Control BuildRight()
            {
                var right = Stack(38, 34, -100);
                right.BackColor = Theme.White;
                right.Margin = new Padding(0);

                // v3.0.45：标题行最左 ☰ 侧栏收起 / 展开按钮与 SSH 终端主机栏按钮同款（40px 列 + 标准字号，不截断成「...」）
                var titleRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 4, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.White };
                titleRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                titleRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 40));
                titleRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                titleRow.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                titleRow.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                sideToggleBtn = (RoundedButton)Btn("☰", delegate { ToggleSidebar(); });
                sideToggleBtn.Dock = DockStyle.Fill;
                sideToggleBtn.Margin = new Padding(4, 3, 0, 3);
                sideToggleBtn.AccessibleName = "展开或收起左侧笔记目录栏";
                tips.SetToolTip(sideToggleBtn, "收起 / 展开左侧目录栏");
                titleRow.Controls.Add(sideToggleBtn, 0, 0);
                titleLabel = new Label { Text = "", Dock = DockStyle.Fill, Font = new Font("Microsoft YaHei UI", 13F, FontStyle.Bold), ForeColor = Theme.Ink, TextAlign = ContentAlignment.MiddleLeft, BackColor = Theme.White, AutoEllipsis = true, UseMnemonic = false, AccessibleName = "当前笔记标题" };
                titleRow.Controls.Add(titleLabel, 1, 0);
                tagsLabel = new Label { Text = "", Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Green, TextAlign = ContentAlignment.MiddleRight, BackColor = Theme.White, AutoSize = true, UseMnemonic = false, AccessibleName = "当前笔记标签", Margin = new Padding(0, 0, 10, 0) };
                titleRow.Controls.Add(tagsLabel, 2, 0);
                dirtyLabel = new Label { Text = "", Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted, TextAlign = ContentAlignment.MiddleRight, BackColor = Theme.White, AutoSize = true, UseMnemonic = false, AccessibleName = "笔记保存状态" };
                titleRow.Controls.Add(dirtyLabel, 3, 0);
                Place(right, 0, titleRow);

                // v3.0.44：标题下仅保留文本编辑类按钮（同一行）：保存 / 加粗 / 代码块 / 文字颜色 / 背景色 / 字号 / 管理
                var tools = new FlowLayoutPanel
                {
                    Dock = DockStyle.Fill, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, BackColor = Theme.White,
                    Margin = new Padding(0), Padding = new Padding(0, 2, 0, 3), AccessibleName = "笔记工具栏", AutoScroll = false
                };
                saveBtn = Btn("保存", null, true);
                saveBtn.Click += async delegate { await SaveAsync(false); };
                tips.SetToolTip(saveBtn, "保存笔记（Ctrl+S）");
                exportBtn = Btn("导出", null);
                exportBtn.Click += async delegate { await ExportAsync(null); };
                tips.SetToolTip(exportBtn, "导出为独立 HTML 文档（含图片与格式）");
                openDirBtn = Btn("打开目录", null);
                openDirBtn.Click += delegate { owner.Observe(OpenDirectoryAsync()); };
                tips.SetToolTip(openDirBtn, "在系统文件管理器中打开笔记目录");
                boldBtn = Btn("加粗", null);
                boldBtn.Click += delegate { ToggleBold(); };
                tips.SetToolTip(boldBtn, "加粗选中文字（Ctrl+B）");
                codeBtn = Btn("代码块", null);
                codeBtn.Click += delegate { ToggleCodeBlock(); };
                tips.SetToolTip(codeBtn, "在光标处插入代码块区域，或把选中行设为/取消代码块");
                colorBtn = Btn("文字颜色", null);
                colorBtn.Click += delegate { PickTextColor(); };
                tips.SetToolTip(colorBtn, "设置选中文字的颜色");
                bgColorBtn = Btn("背景色", null);
                bgColorBtn.Click += delegate { PickBackgroundColor(); };
                tips.SetToolTip(bgColorBtn, "设置选中文字的背景色");
                sizeBtn = Btn("字号", null);
                sizeBtn.Click += delegate { ShowFontSizeMenu(); };
                tips.SetToolTip(sizeBtn, "调整选中文字的字号");
                manageBtn = (RoundedButton)Btn("管理", delegate { ShowManageMenu(); });
                manageBtn.Chevron = true;
                tips.SetToolTip(manageBtn, "管理与导出：导入 / 导出 Markdown / 导出 HTML、插图、标签、历史、回收站、备份与打开目录");
                foreach (Button b in new[] { saveBtn, boldBtn, codeBtn, colorBtn, bgColorBtn, sizeBtn, manageBtn })
                {
                    b.Height = 28; b.Font = Theme.Small; b.Margin = new Padding(0, 1, 3, 1);
                    b.Width = ToolButtonWidth(b);
                    tools.Controls.Add(b);
                }
                Place(right, 1, tools);

                // v3.0.44：原第二行快捷按钮（导入 / 导出MD / 标签 / 筛标签 / 历史 / 回收站 / 备份 / 插图）收进「管理」菜单；
                // 这里保留按钮对象（字段与事件不变，便于旧逻辑与测试兼容），但不放入任何可见布局
                var extra = new FlowLayoutPanel
                {
                    Dock = DockStyle.Fill, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, BackColor = Theme.White,
                    Margin = new Padding(0), Padding = new Padding(0, 1, 0, 2), AccessibleName = "笔记快捷操作", AutoScroll = false
                };
                extraPanel = extra;
                importBtn = Btn("导入", null);
                importBtn.Click += async delegate { await ImportMarkdownAsync(); };
                tips.SetToolTip(importBtn, "导入 Markdown 文件");
                exportMdBtn = Btn("导出MD", null);
                exportMdBtn.Click += async delegate { await ExportMarkdownAsync(null); };
                tips.SetToolTip(exportMdBtn, "导出为 Markdown 文档");
                tagBtn = Btn("标签", null);
                tagBtn.Click += async delegate { await EditTagsAsync(); };
                tips.SetToolTip(tagBtn, "编辑当前笔记的标签");
                filterTagBtn = Btn("筛标签", null);
                filterTagBtn.Click += delegate { ShowTagFilterMenu(); };
                tips.SetToolTip(filterTagBtn, "按标签筛选笔记");
                historyBtn = Btn("历史", null);
                historyBtn.Click += async delegate { await OpenHistoryAsync(null); };
                tips.SetToolTip(historyBtn, "查看与恢复版本历史");
                trashBtn = Btn("回收站", null);
                trashBtn.Click += async delegate { await OpenTrashAsync(); };
                tips.SetToolTip(trashBtn, "查看与恢复已删除的笔记");
                backupBtn = Btn("备份", null);
                backupBtn.Click += async delegate { await BackupAsync(); };
                tips.SetToolTip(backupBtn, "备份全部笔记为 ZIP 压缩包");
                insertImageBtn = Btn("插图", null);
                insertImageBtn.Click += delegate { PickImages(); };
                tips.SetToolTip(insertImageBtn, "插入本地图片文件");
                foreach (Button b in new[] { importBtn, exportMdBtn, tagBtn, filterTagBtn, historyBtn, trashBtn, backupBtn, insertImageBtn })
                {
                    b.Height = 26; b.Font = Theme.Small; b.Margin = new Padding(0, 1, 3, 1);
                    b.Width = ToolButtonWidth(b);
                    extra.Controls.Add(b);
                }
                extra.Visible = false;

                // v3.0.44：DetectUrls=true 让编辑区自动识别网址；点击链接触发 LinkClicked 直接在浏览器打开
                editor = new RichTextBox
                {
                    Dock = DockStyle.Fill, BorderStyle = BorderStyle.None, BackColor = Theme.White, ForeColor = InkColor,
                    Font = normalFont, WordWrap = true, ScrollBars = RichTextBoxScrollBars.Vertical,
                    AcceptsTab = true, DetectUrls = true, HideSelection = false, ShortcutsEnabled = true,
                    AccessibleName = "笔记编辑区", ReadOnly = true, Margin = new Padding(0), AllowDrop = true
                };
                editor.TextChanged += delegate { if (!loadingEditor && !formattingLinks) SetDirty(true); };
                editor.KeyDown += delegate(object sender, KeyEventArgs e) { HandleEditorKeyDown(e); };
                editor.KeyPress += delegate(object sender, KeyPressEventArgs e) { HandleEditorKeyPress(e); };
                editor.LinkClicked += delegate(object sender, LinkClickedEventArgs e) { HandleLinkClicked(e.LinkText); };
                editor.DragEnter += delegate(object sender, DragEventArgs e)
                {
                    e.Effect = DragDropEffects.None;
                    if (editor.ReadOnly || e.Data == null || !e.Data.GetDataPresent(DataFormats.FileDrop)) return;
                    string[] files = e.Data.GetData(DataFormats.FileDrop) as string[];
                    if (files == null) return;
                    foreach (string f in files) if (IsImagePath(f)) { e.Effect = DragDropEffects.Copy; return; }
                };
                editor.DragDrop += delegate(object sender, DragEventArgs e)
                {
                    if (editor.ReadOnly || e.Data == null || !e.Data.GetDataPresent(DataFormats.FileDrop)) return;
                    string[] files = e.Data.GetData(DataFormats.FileDrop) as string[];
                    if (files == null || files.Length == 0) return;
                    int pos = editor.SelectionStart;
                    try { pos = editor.GetCharIndexFromPosition(editor.PointToClient(new Point(e.X, e.Y))); } catch { }
                    editor.Select(Math.Max(0, Math.Min(editor.TextLength, pos)), 0);
                    InsertImageFiles(files);
                };
                editorMenu = new ContextMenuStrip { Font = Theme.Normal };
                editorMenu.Items.Add("加粗", null, delegate { ToggleBold(); });
                editorMenu.Items.Add("代码块", null, delegate { ToggleCodeBlock(); });
                editorMenu.Items.Add("字号", null, delegate { ShowFontSizeMenu(); });
                editorMenu.Items.Add("文字颜色…", null, delegate { PickTextColor(); });
                editorMenu.Items.Add("背景色…", null, delegate { PickBackgroundColor(); });
                editorMenu.Items.Add(new ToolStripSeparator());
                editorMenu.Items.Add("撤销", null, delegate { UndoEdit(); });
                editorMenu.Items.Add("重做", null, delegate { RedoEdit(); });
                editorMenu.Items.Add(new ToolStripSeparator());
                editorMenu.Items.Add("剪切", null, delegate { CutSelection(); });
                editorMenu.Items.Add("复制", null, delegate { CopySelection(); });
                editorMenu.Items.Add("粘贴", null, delegate { PasteClipboard(); });
                editorMenu.Items.Add("粘贴为纯文本", null, delegate { PastePlainText(); });
                editorMenu.Items.Add("粘贴图片", null, delegate { if (!PasteClipboardImageOnly()) owner.ShowNotice(owner, "粘贴图片", "剪贴板中没有图片，可先截图或右键复制图片后再试。"); });
                editorMenu.Items.Add("插入图片…", null, delegate { PickImages(); });
                editorMenu.Items.Add(new ToolStripSeparator());
                editorMenu.Items.Add("打开网址", null, delegate { OpenLinkAtCaret(); });
                editorMenu.Items.Add("全选", null, delegate { SelectAllText(); });
                editor.ContextMenuStrip = editorMenu;
                var editorShell = new RoundedFrame
                {
                    Dock = DockStyle.Fill, BackColor = Theme.White, FillColor = Theme.White, BorderColor = Theme.Border,
                    Radius = 10f, Padding = new Padding(10, 8, 8, 8), Margin = new Padding(0, 2, 0, 0)
                };
                editorShell.Controls.Add(editor);

                // v3.0.44：移除笔记大纲栏，编辑区占满右侧
                var editorBody = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.White };
                editorBody.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                editorBody.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                editorBody.Controls.Add(editorShell, 0, 0);
                Place(right, 2, editorBody);

                return DialogCard(right, 10);
            }

            internal void FocusEditor()
            {
                try
                {
                    if (editor != null && !editor.ReadOnly && editor.CanFocus) editor.Focus();
                    else if (tree != null && tree.CanFocus) tree.Focus();
                }
                catch { }
            }

            private static List<string> ToStringList(object raw)
            {
                var result = new List<string>();
                IEnumerable seq = raw as IEnumerable;
                if (seq == null || raw is string) return result;
                foreach (object item in seq)
                {
                    if (item == null) continue;
                    result.Add(Convert.ToString(item, CultureInfo.InvariantCulture));
                }
                return result;
            }

            private static string BaseName(string path)
            {
                string p = path ?? "";
                int i = p.LastIndexOf('/');
                return i >= 0 ? p.Substring(i + 1) : p;
            }

            private static string ParentDir(string dir)
            {
                string d = dir ?? "";
                int i = d.LastIndexOf('/');
                return i >= 0 ? d.Substring(0, i) : "";
            }

            private static string ReplaceDirPrefix(string value, string oldDir, string newDir)
            {
                string v = value ?? "";
                if (v.Length == 0 || String.IsNullOrEmpty(oldDir) || String.IsNullOrEmpty(newDir)) return v;
                if (String.Equals(v, oldDir, StringComparison.Ordinal)) return newDir;
                if (v.StartsWith(oldDir + "/", StringComparison.Ordinal)) return newDir + v.Substring(oldDir.Length);
                return v;
            }

            private void SetDirty(bool value)
            {
                dirty = value;
                if (value)
                {
                    autoSavedAt = "";
                    if (autoSaveTimer != null) { autoSaveTimer.Stop(); autoSaveTimer.Start(); }
                    if (draftTimer != null) { draftTimer.Stop(); draftTimer.Start(); }
                    if (linkTimer != null) { linkTimer.Stop(); linkTimer.Start(); }
                }
                else
                {
                    autoSavedAt = "";
                    if (draftTimer != null) draftTimer.Stop();
                }
                UpdateHeader();
                UpdateControls();
            }

            // v3.0.58 第 7 项：未保存草稿（data/notes/.meta/drafts）
            private async Task SaveDraftAsync()
            {
                if (!dirty || String.IsNullOrEmpty(currentPath) || busy || loadingEditor) return;
                try
                {
                    string content = EditorContentForSave();
                    await owner.backend.Post("api/notes/draft", J.Make("path", currentPath, "content", content));
                }
                catch { }
            }

            private async Task DiscardDraftAsync(string path)
            {
                if (String.IsNullOrEmpty(path)) return;
                try { await owner.backend.Post("api/notes/draft/discard", J.Make("path", path)); } catch { }
            }

            private static string TagText(List<string> tags)
            {
                if (tags == null || tags.Count == 0) return "";
                var sb = new StringBuilder();
                foreach (string t in tags)
                {
                    if (String.IsNullOrEmpty(t)) continue;
                    if (sb.Length > 0) sb.Append(' ');
                    sb.Append('#').Append(t);
                }
                return sb.ToString();
            }

            private void UpdateHeader()
            {
                string name = BaseName(currentPath);
                titleLabel.Text = name;
                titleLabel.ForeColor = name.Length > 0 ? Theme.Ink : Theme.Muted;
                if (dirty) dirtyLabel.Text = "● 未保存";
                else if (name.Length > 0) dirtyLabel.Text = "已保存" + (autoSavedAt.Length > 0 ? " · 自动保存 " + autoSavedAt : "");
                else dirtyLabel.Text = "";
                dirtyLabel.ForeColor = dirty ? Theme.Amber : Theme.Muted;
                if (tagsLabel != null) tagsLabel.Text = currentPath.Length > 0 ? TagText(currentTags) : "";
            }

            private void UpdateControls()
            {
                bool hasNote = !String.IsNullOrEmpty(currentPath) && !busy;
                foreach (Button b in new[] { openDirBtn, importBtn, filterTagBtn, trashBtn, backupBtn })
                    if (b != null) b.Enabled = !busy;
                foreach (Button b in new[] { saveBtn, exportBtn, exportMdBtn, tagBtn, historyBtn, insertImageBtn, boldBtn, codeBtn, colorBtn, bgColorBtn, sizeBtn })
                    if (b != null) b.Enabled = hasNote;
                if (manageBtn != null) manageBtn.Enabled = !busy;
                if (recentBtn != null) recentBtn.Enabled = !busy;
            }

            private void SetEditor(string content, bool isDirty)
            {
                loadingEditor = true;
                if (autoSaveTimer != null) autoSaveTimer.Stop();
                if (draftTimer != null) draftTimer.Stop();
                if (linkTimer != null) linkTimer.Stop();
                autoSavedAt = "";
                string html = content ?? "";
                bool ink = Theme.Current == "ink";
                try
                {
                    // v3.0.44：墨水主题下强制黑白显示（忽略原有文字颜色 / 背景色，图片转灰度；不改动磁盘数据）
                    editor.Rtf = NotesRich.BuildEditorRtf(html, ink);
                    editor.BackColor = Theme.White;
                    editor.ForeColor = Theme.Ink;
                    editor.Select(0, 0);
                    editor.ClearUndo();
                    inkOriginContent = ink ? html : "";
                    inkOriginText = ink ? (editor.Text ?? "") : "";
                }
                finally { loadingEditor = false; }
                editor.ReadOnly = String.IsNullOrEmpty(currentPath);
                dirty = isDirty;
                UpdateHeader();
                UpdateControls();
                ApplyLinkFormatting();
            }

            // 保存时取内容：墨水主题下若正文未编辑，返回进入墨水模式前的原始内容（保留原有颜色 / 背景色，切换回其它主题不丢色）
            internal string EditorContentForSave()
            {
                if (Theme.Current == "ink" && inkOriginContent.Length > 0 && String.Equals(editor.Text ?? "", inkOriginText, StringComparison.Ordinal))
                    return inkOriginContent;
                return NotesRich.SerializeRtf(editor.Rtf);
            }

            internal void RefreshTheme()
            {
                RefreshTheme(null);
            }

            // 主题切换回调：按新主题重新渲染编辑区（墨水主题强制黑白；其他主题恢复原色）并同步链接颜色。
            // htmlOverride：离开墨水主题前预先取出的原始内容（未编辑时保留原颜色 / 背景色）。
            internal void RefreshTheme(string htmlOverride)
            {
                if (panel == null || panel.IsDisposed) return;
                bool hadNote = !String.IsNullOrEmpty(currentPath);
                string html = htmlOverride ?? (hadNote ? EditorContentForSave() : "");
                SetEditor(html, dirty);
                if (editorMenu != null)
                {
                    try { editorMenu.BackColor = Theme.White; editorMenu.ForeColor = Theme.Ink; editorMenu.Refresh(); } catch { }
                }
                UpdateHeader();
            }

            // ------------------------------------------------------------ 网址识别 / 打开（v3.0.44）
            private void ApplyLinkFormatting()
            {
                if (editor == null || editor.IsDisposed || loadingEditor) return;
                if (String.IsNullOrEmpty(currentPath)) return;
                string text = "";
                try { text = editor.Text ?? ""; } catch { return; }
                int selStart = 0, selLen = 0;
                try { selStart = editor.SelectionStart; selLen = editor.SelectionLength; } catch { }
                Color linkColor = Theme.Current == "ink" ? Color.FromArgb(17, 17, 17) : Theme.Green;
                formattingLinks = true;
                try
                {
                    foreach (Match m in LinkRegex.Matches(text))
                    {
                        string raw = m.Value.TrimEnd('.', ',', ';', ':', '!', '?', ')', ']');
                        if (raw.Length < 4) continue;
                        int len = Math.Min(raw.Length, Math.Max(0, editor.TextLength - m.Index));
                        if (len <= 0) continue;
                        editor.Select(m.Index, len);
                        if (editor.SelectionColor.ToArgb() != linkColor.ToArgb()) editor.SelectionColor = linkColor;
                    }
                }
                catch { }
                finally
                {
                    try
                    {
                        int restore = Math.Max(0, Math.Min(editor.TextLength, selStart));
                        editor.Select(restore, Math.Max(0, Math.Min(selLen, editor.TextLength - restore)));
                    }
                    catch { }
                    formattingLinks = false;
                }
            }

            internal void HandleLinkClicked(string linkText)
            {
                OpenUrl(linkText);
            }

            internal bool OpenUrl(string url)
            {
                string target = (url ?? "").Trim().TrimEnd('.', ',', ';', ':', '!', '?', ')', ']');
                if (target.Length == 0) return false;
                string lower = target.ToLowerInvariant();
                if (!lower.StartsWith("http://", StringComparison.Ordinal) && !lower.StartsWith("https://", StringComparison.Ordinal))
                {
                    if (lower.StartsWith("www.", StringComparison.Ordinal)) target = "http://" + target;
                    else return false;
                }
                try
                {
                    // 通过本地后端统一校验并打开（与 Web / Tk 共用同一规则；ITEXE_OPEN_URL_DRY_RUN=1 时仅校验）
                    owner.Observe(owner.OpenUrlViaBackendAsync(target));
                    return true;
                }
                catch { return false; }
            }

            private string UrlAtCaret()
            {
                if (editor == null || editor.IsDisposed) return "";
                try
                {
                    string text = editor.Text ?? "";
                    int pos = Math.Max(0, Math.Min(text.Length, editor.SelectionStart));
                    foreach (Match m in LinkRegex.Matches(text))
                    {
                        int end = m.Index + m.Value.Length;
                        if (pos >= m.Index && pos <= end)
                            return m.Value.TrimEnd('.', ',', ';', ':', '!', '?', ')', ']');
                    }
                }
                catch { }
                return "";
            }

            private void OpenLinkAtCaret()
            {
                string url = UrlAtCaret();
                if (url.Length == 0)
                {
                    owner.ShowNotice(owner, "打开网址", "光标位置没有可打开的网址（支持 http:// 或 https:// 开头的链接）。");
                    return;
                }
                OpenUrl(url);
            }

            // ------------------------------------------------------------ 左侧栏收起 / 展开（v3.0.44）
            internal void ToggleSidebar()
            {
                if (bodyLayout == null || bodyLayout.IsDisposed) return;
                sideCollapsed = !sideCollapsed;
                try
                {
                    bodyLayout.SuspendLayout();
                    if (bodyLayout.ColumnStyles.Count > 0) bodyLayout.ColumnStyles[0].Width = sideCollapsed ? 0f : 240f;
                    if (leftPane != null)
                    {
                        leftPane.Visible = !sideCollapsed;
                        leftPane.Margin = sideCollapsed ? new Padding(0) : new Padding(0, 0, 10, 0);
                    }
                    if (sideToggleBtn != null)
                    {
                        sideToggleBtn.SelectedStyle = sideCollapsed;
                        sideToggleBtn.Invalidate();
                    }
                    bodyLayout.ResumeLayout(true);
                }
                catch { try { bodyLayout.ResumeLayout(true); } catch { } }
            }

            // ------------------------------------------------------------ 「管理」菜单（v3.0.44）
            private List<RoundedMenuItem> BuildManageMenu()
            {
                bool noNote = String.IsNullOrEmpty(currentPath);
                var items = new List<RoundedMenuItem>();
                items.Add(new RoundedMenuItem("导入 Markdown…", "export", delegate { owner.Observe(ImportMarkdownAsync()); }, false, !noNote && busy));
                items.Add(new RoundedMenuItem("导出 Markdown", "export", delegate { owner.Observe(ExportMarkdownAsync(null)); }, false, noNote));
                items.Add(new RoundedMenuItem("导出 HTML", "export", delegate { owner.Observe(ExportAsync(null)); }, false, noNote));
                items.Add(RoundedMenuItem.Sep());
                items.Add(new RoundedMenuItem("插入图片…", "add", delegate { PickImages(); }, false, noNote));
                items.Add(new RoundedMenuItem("编辑标签…", "edit", delegate { owner.Observe(EditTagsAsync()); }, false, noNote));
                items.Add(new RoundedMenuItem("按标签筛选", "folder", delegate { ShowTagFilterMenu(); }, false, false));
                items.Add(RoundedMenuItem.Sep());
                items.Add(new RoundedMenuItem("版本历史…", "copy", delegate { owner.Observe(OpenHistoryAsync(null)); }, false, noNote));
                items.Add(new RoundedMenuItem("回收站…", "delete", delegate { owner.Observe(OpenTrashAsync()); }, false, false));
                items.Add(new RoundedMenuItem("备份全部笔记", "export", delegate { owner.Observe(BackupAsync()); }, false, false));
                items.Add(RoundedMenuItem.Sep());
                items.Add(new RoundedMenuItem("打开笔记目录", "folder", delegate { owner.Observe(OpenDirectoryAsync()); }, false, false));
                return items;
            }

            private void EnsureManageMenu()
            {
                if (manageMenu != null && !manageMenu.IsDisposed) return;
                manageMenu = new RoundedMenuForm();
                manageMenu.FormClosed += delegate { try { manageMenu.Dispose(); } catch { } manageMenu = null; };
            }

            private void ShowManageMenu()
            {
                EnsureManageMenu();
                manageMenu.SetItems(BuildManageMenu());
                Point p = manageBtn != null ? manageBtn.PointToScreen(new Point(0, manageBtn.Height + 4)) : panel.PointToScreen(new Point(20, 60));
                manageMenu.ShowAt(owner, p);
            }

            // 回归测试钩子：返回「管理」菜单的菜单项文本（不弹出菜单）
            internal string[] ManageMenuTextsForTest()
            {
                EnsureManageMenu();
                manageMenu.SetItems(BuildManageMenu());
                return manageMenu.ItemTexts();
            }

            internal bool SideCollapsed { get { return sideCollapsed; } }

            private bool HandleCodeTab(bool shift)
            {
                if (editor == null || editor.ReadOnly) return false;
                string text = editor.Text ?? "";
                int start = Math.Max(0, Math.Min(text.Length, editor.SelectionStart));
                int end = Math.Max(start, Math.Min(text.Length, editor.SelectionStart + editor.SelectionLength));
                if (end > start && text[end - 1] == '\n') end--;
                int ls = start;
                while (ls > 0 && text[ls - 1] != '\n') ls--;
                int le = end;
                while (le < text.Length && text[le] != '\n') le++;
                if (start == end)
                {
                    editor.Select(start, 0);
                    bool inCode = IsCodeFont(editor.SelectionFont) || IsCodeBgColor(editor.SelectionBackColor);
                    if (!inCode) return false;
                    if (shift)
                    {
                        int remove = 0;
                        while (remove < 4 && start - remove > ls && text[start - remove - 1] == ' ') remove++;
                        if (remove > 0) { editor.Select(start - remove, remove); editor.SelectedText = ""; }
                    }
                    else
                    {
                        editor.Select(start, 0);
                        editor.SelectedText = "    ";
                    }
                    editor.Focus();
                    return true;
                }
                editor.Select(ls, Math.Max(1, le - ls));
                bool anyCode = IsCodeFont(editor.SelectionFont) || IsCodeBgColor(editor.SelectionBackColor);
                if (!anyCode) return false;
                var sb = new StringBuilder();
                string[] lines = text.Substring(ls, le - ls).Split('\n');
                for (int i = 0; i < lines.Length; i++)
                {
                    string ln = lines[i];
                    if (shift)
                    {
                        int remove = 0;
                        while (remove < 4 && remove < ln.Length && ln[remove] == ' ') remove++;
                        ln = ln.Substring(remove);
                    }
                    else
                    {
                        ln = "    " + ln;
                    }
                    if (i > 0) sb.Append('\n');
                    sb.Append(ln);
                }
                int oldStart = start, oldLen = end - start;
                editor.Select(ls, le - ls);
                editor.SelectedText = sb.ToString();
                int newStart = oldStart + (shift ? 0 : 4);
                int newLen = sb.Length - (oldStart - ls) - (le - end);
                editor.Select(Math.Max(ls, Math.Min(ls + sb.Length, newStart)), Math.Max(0, Math.Min(sb.Length, newLen)));
                editor.Focus();
                return true;
            }

            private void HandleEditorKeyDown(KeyEventArgs e)
            {
                if (e.Control && e.Shift && !e.Alt && e.KeyCode == Keys.V)
                {
                    e.SuppressKeyPress = true;
                    e.Handled = true;
                    PastePlainText();
                    return;
                }
                if (e.KeyCode == Keys.Tab && !e.Control && !e.Alt)
                {
                    if (HandleCodeTab(e.Shift)) { e.SuppressKeyPress = true; e.Handled = true; }
                    return;
                }
                if (!e.Control || e.Alt) return;
                if (e.KeyCode == Keys.V) { e.SuppressKeyPress = true; e.Handled = true; PasteClipboard(); }
                else if (e.KeyCode == Keys.B) { e.SuppressKeyPress = true; e.Handled = true; ToggleBold(); }
                else if (e.KeyCode == Keys.C) { e.SuppressKeyPress = true; e.Handled = true; CopySelection(); }
                else if (e.KeyCode == Keys.X) { e.SuppressKeyPress = true; e.Handled = true; CutSelection(); }
                else if (e.KeyCode == Keys.A) { e.SuppressKeyPress = true; e.Handled = true; SelectAllText(); }
                else if (e.KeyCode == Keys.Z) { e.SuppressKeyPress = true; e.Handled = true; UndoEdit(); }
                else if (e.KeyCode == Keys.Y) { e.SuppressKeyPress = true; e.Handled = true; RedoEdit(); }
            }

            // 用户点在代码块占位空格行上直接输入时，自动用占位空格作为选区，使输入字符替换占位并保持代码格式
            private void HandleEditorKeyPress(KeyPressEventArgs e)
            {
                if (editor == null || editor.ReadOnly || e.Handled) return;
                if (e.KeyChar < 32 || e.KeyChar == 127) return;
                if (editor.SelectionLength != 0) return;
                try
                {
                    string text = editor.Text ?? "";
                    int pos = Math.Max(0, Math.Min(text.Length, editor.SelectionStart));
                    int ls = pos;
                    while (ls > 0 && text[ls - 1] != '\n') ls--;
                    int le = pos;
                    while (le < text.Length && text[le] != '\n') le++;
                    if (le - ls == CodePlaceholder.Length && text.Substring(ls, le - ls) == CodePlaceholder)
                        editor.Select(ls, CodePlaceholder.Length);
                }
                catch { }
            }

            private void RefreshTreeDisplay()
            {
                if (tree == null || tree.IsDisposed) return;
                if (!searchActive)
                {
                    tree.SetData(folders, notes, currentDir, currentPath);
                    return;
                }
                var display = new List<Dictionary<string, object>>();
                foreach (Dictionary<string, object> n in searchResults)
                {
                    if (n == null) continue;
                    var copy = new Dictionary<string, object>();
                    string path = J.Str(n, "path");
                    string name = J.Str(n, "name");
                    string tagText = TagText(ToStringList(J.Get(n, "tags")));
                    if (tagText.Length > 0) name = name + "  " + tagText;
                    copy["path"] = path;
                    copy["name"] = name;
                    copy["dir"] = "";
                    display.Add(copy);
                }
                tree.SetData(new List<string>(), display, "", currentPath);
            }

            private void ApplyTree(Dictionary<string, object> treeData)
            {
                if (treeData == null) return;
                folders = ToStringList(J.Get(treeData, "folders"));
                notes = J.List(treeData, "notes");
                allTags = ToStringList(J.Get(treeData, "all_tags"));
                recentPaths = ToStringList(J.Get(treeData, "recent"));
                if (currentDir.Length > 0 && !folders.Contains(currentDir)) currentDir = "";
                List<string> foundTags = null;
                if (currentPath.Length > 0)
                {
                    foreach (Dictionary<string, object> n in notes)
                    {
                        if (n != null && J.Str(n, "path") == currentPath) { foundTags = ToStringList(J.Get(n, "tags")); break; }
                    }
                }
                if (foundTags != null) currentTags = foundTags;
                else if (currentPath.Length == 0) currentTags = new List<string>();
                RefreshTreeDisplay();
                UpdateHeader();
                UpdateControls();
            }

            // ------------------------------------------------------------ 搜索 / 标签 / 最近打开
            private async Task RunSearchAsync()
            {
                if (panel == null || panel.IsDisposed) return;
                string q = searchBox != null ? (searchBox.Text ?? "").Trim() : "";
                string tag = tagFilter ?? "";
                searchQuery = q;
                if (q.Length == 0 && tag.Length == 0)
                {
                    searchActive = false;
                    searchResults.Clear();
                    RefreshTreeDisplay();
                    return;
                }
                try
                {
                    string url = "api/notes/search?q=" + Uri.EscapeDataString(q) + "&tag=" + Uri.EscapeDataString(tag);
                    Dictionary<string, object> r = await owner.backend.Get(url);
                    if (panel == null || panel.IsDisposed) return;
                    if ((searchBox != null ? (searchBox.Text ?? "").Trim() : "") != q || (tagFilter ?? "") != tag) return;
                    searchResults = J.List(r, "results");
                    searchActive = true;
                    RefreshTreeDisplay();
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.SetStatus("搜索笔记失败：" + ex.Message);
                }
            }

            private void ClearSearch()
            {
                if (searchTimer != null) searchTimer.Stop();
                if (searchBox != null && searchBox.TextLength > 0) searchBox.Text = "";
                if (searchTimer != null) searchTimer.Stop();
                searchQuery = "";
                tagFilter = "";
                searchActive = false;
                searchResults.Clear();
                RefreshTreeDisplay();
            }

            private void SetTagFilter(string tag)
            {
                tagFilter = tag ?? "";
                if (searchTimer != null) searchTimer.Stop();
                searchQuery = searchBox != null ? (searchBox.Text ?? "").Trim() : "";
                owner.Observe(RunSearchAsync());
            }

            private void ShowTagFilterMenu()
            {
                if (allTags.Count == 0 && String.IsNullOrEmpty(tagFilter))
                {
                    owner.ShowNotice(owner, "标签筛选", "还没有标签：打开一篇笔记后使用「标签」按钮添加。");
                    return;
                }
                // v3.0.44：改用跟随主题的自绘圆角菜单
                if (tagFilterMenu == null)
                {
                    tagFilterMenu = new RoundedMenuForm();
                    tagFilterMenu.FormClosed += delegate { try { tagFilterMenu.Dispose(); } catch { } tagFilterMenu = null; };
                    tagFilterMenu.Deactivate += delegate { try { tagFilterMenu.Hide(); } catch { } };
                }
                var items = new List<RoundedMenuItem>();
                items.Add(new RoundedMenuItem((String.IsNullOrEmpty(tagFilter) ? "✓ " : "") + "全部标签", "", delegate { SetTagFilter(""); }, false, false));
                foreach (string tag in allTags)
                {
                    string t = tag;
                    bool selectedTag = !String.IsNullOrEmpty(tagFilter) && String.Equals(tagFilter, t, StringComparison.OrdinalIgnoreCase);
                    items.Add(new RoundedMenuItem((selectedTag ? "✓ #" : "#") + t, "", delegate { SetTagFilter(selectedTag ? "" : t); }, false, false));
                }
                tagFilterMenu.SetItems(items);
                Control anchor = manageBtn != null ? (Control)manageBtn : filterTagBtn;
                if (anchor != null) tagFilterMenu.ShowAt(owner, anchor.PointToScreen(new Point(0, anchor.Height + 4)));
            }

            private void ShowRecentMenu()
            {
                if (recentPaths.Count == 0)
                {
                    owner.ShowNotice(owner, "最近打开", "暂无最近打开的笔记。");
                    return;
                }
                if (recentMenu == null)
                {
                    recentMenu = new RoundedMenuForm();
                    recentMenu.FormClosed += delegate { try { recentMenu.Dispose(); } catch { } recentMenu = null; };
                }
                var items = new List<RoundedMenuItem>();
                int count = Math.Min(12, recentPaths.Count);
                for (int i = 0; i < count; i++)
                {
                    string p = recentPaths[i];
                    items.Add(new RoundedMenuItem(BaseName(p), "", delegate { owner.Observe(OpenNoteWithConfirmAsync(p)); }, false, false));
                }
                recentMenu.SetItems(items);
                if (recentBtn != null) recentMenu.ShowAt(owner, recentBtn.PointToScreen(new Point(0, recentBtn.Height + 4)));
            }

            internal async Task EditTagsAsync()
            {
                if (busy) return;
                if (String.IsNullOrEmpty(currentPath))
                {
                    owner.ShowNotice(owner, "编辑标签", "请先新建或打开一篇笔记。");
                    return;
                }
                string initial = String.Join(", ", currentTags.ToArray());
                string value = null;
                // 高度按内容精确计算：上内边距 14 + 说明行 24 + 输入卡片 92 + 按钮行 46 + 下内边距 16 = 192
                using (var dialog = owner.SurfaceDialog("编辑标签", 480, 192, 170))
                {
                    var layout = Stack(24, 92, 46);
                    Place(layout, 0, DialogHero("签", "编辑标签", "多个标签用逗号或顿号分隔（最多 12 个，每个不超过 20 字）"));
                    var input = new TextBox { Text = initial, AccessibleName = "标签" };
                    Control card = DialogCard(FieldBlock("标签", owner.InputShell(input, 40)));
                    card.Margin = new Padding(0, 0, 0, 4);
                    Place(layout, 1, card);
                    var ok = DialogResultButton("确定", DialogResult.OK, true);
                    var cancel = DialogResultButton("取消", DialogResult.Cancel);
                    Place(layout, 2, DialogActions(cancel, ok));
                    dialog.AcceptButton = ok;
                    dialog.CancelButton = cancel;
                    dialog.Shown += delegate { input.Focus(); input.SelectAll(); };
                    dialog.Controls.Add(layout);
                    if (dialog.ShowDialog(owner) == DialogResult.OK) value = input.Text;
                }
                if (value == null) return;
                busy = true;
                UpdateControls();
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/notes/tags", J.Make("path", currentPath, "tags", value));
                    if (panel == null || panel.IsDisposed) return;
                    currentTags = ToStringList(J.Get(r, "tags"));
                    ApplyTree(J.Map(r, "tree"));
                    tree.SetSelection(currentDir, currentPath);
                    UpdateHeader();
                    owner.SetStatus(currentTags.Count > 0 ? ("标签已保存：" + TagText(currentTags)) : "已清空标签");
                    if (searchActive) owner.Observe(RunSearchAsync());
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "保存标签失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            // ------------------------------------------------------------ 大纲 / 预览文本
            private static string PlainTextFromContent(string content)
            {
                var sb = new StringBuilder();
                try
                {
                    foreach (RichBlock b in NotesRich.BlocksFromContent(content ?? ""))
                    {
                        if (b == null) continue;
                        if (b.Code) { sb.Append(b.CodeText ?? "").Append('\n'); continue; }
                        foreach (RichRun r in b.Runs)
                        {
                            if (r != null && !r.IsImage && !String.IsNullOrEmpty(r.Text)) sb.Append(r.Text);
                        }
                        sb.Append('\n');
                    }
                }
                catch { }
                string text = sb.ToString().Replace("\r\n", "\n").Replace('\r', '\n');
                while (text.IndexOf("\n\n\n", StringComparison.Ordinal) >= 0) text = text.Replace("\n\n\n", "\n\n");
                return text.Trim();
            }

            private static string FormatSize(long bytes)
            {
                if (bytes < 1024) return bytes.ToString(CultureInfo.InvariantCulture) + " B";
                if (bytes < 1024 * 1024) return (bytes / 1024.0).ToString("0.#", CultureInfo.InvariantCulture) + " KB";
                return (bytes / 1024.0 / 1024.0).ToString("0.#", CultureInfo.InvariantCulture) + " MB";
            }

            internal async Task RefreshTreeAsync(string preferredDir = null, string preferredPath = null)
            {
                if (busy) return;
                busy = true;
                UpdateControls();
                try
                {
                    Dictionary<string, object> r = await owner.backend.Get("api/notes");
                    if (panel == null || panel.IsDisposed) return;
                    if (preferredDir != null) currentDir = preferredDir;
                    if (preferredPath != null) currentPath = preferredPath;
                    ApplyTree(r);
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "读取笔记失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            private async Task<bool> ConfirmUnsavedAsync()
            {
                if (!dirty || String.IsNullOrEmpty(currentPath)) return true;
                // 高度按内容精确计算：上内边距 14 + 卡片 64 + 间距 8 + 按钮行 40 + 下内边距 8 = 134，
                // 避免固定高度过大导致按钮下方出现大片空白，且按钮行高 40 可完整容纳 36px 按钮（含 4px 顶部间距）。
                using (var dlg = owner.SurfaceDialog("未保存的修改", 460, 134, 120))
                {
                    dlg.Padding = new Padding(20, 14, 20, 8);
                    var layout = Stack(64, 8, 40);
                    var text = new Label
                    {
                        Text = "当前笔记有未保存的修改，是否先保存？", Dock = DockStyle.Fill, Font = Theme.Normal,
                        ForeColor = Theme.Ink, TextAlign = ContentAlignment.MiddleLeft, BackColor = Theme.White, UseMnemonic = false
                    };
                    Place(layout, 0, DialogCard(text, 12));
                    var save = DialogResultButton("保存", DialogResult.Yes, true);
                    var discard = DialogResultButton("不保存", DialogResult.No);
                    var cancel = DialogResultButton("取消", DialogResult.Cancel);
                    Place(layout, 2, DialogActions(discard, cancel, save));
                    dlg.AcceptButton = save;
                    dlg.CancelButton = cancel;
                    dlg.Controls.Add(layout);
                    DialogResult result = dlg.ShowDialog(owner);
                    if (result == DialogResult.Yes) return await SaveAsync(true);
                    if (result == DialogResult.No)
                    {
                        string dropPath = currentPath;
                        dirty = false;
                        if (autoSaveTimer != null) autoSaveTimer.Stop();
                        if (draftTimer != null) draftTimer.Stop();
                        UpdateHeader();
                        UpdateControls();
                        await DiscardDraftAsync(dropPath);
                        return true;
                    }
                    return false;
                }
            }

            private async Task<bool> EnsureSavedBeforeLeaveAsync()
            {
                if (!dirty || String.IsNullOrEmpty(currentPath)) return true;
                return await ConfirmUnsavedAsync();
            }

            private async Task HandleTreeActionAsync(string action, string target)
            {
                if (action == "open") { await OpenNoteWithConfirmAsync(target); return; }
                if (action == "new-note") { await NewNoteAsync(target); return; }
                if (action == "new-folder") { await NewFolderAsync(target); return; }
                if (action == "rename") { await RenameAsync(target); return; }
                if (action == "rename-folder") { await RenameFolderAsync(target); return; }
                if (action == "export") { await ExportAsync(target); return; }
                if (action == "delete-note") { await DeleteNoteAsync(target); return; }
                if (action == "delete-folder") { await DeleteFolderAsync(target); return; }
            }

            private async Task OpenNoteWithConfirmAsync(string path)
            {
                if (String.IsNullOrEmpty(path) || path == currentPath) return;
                if (!await EnsureSavedBeforeLeaveAsync())
                {
                    RefreshTreeDisplay();
                    return;
                }
                await OpenNoteAsync(path);
            }

            internal async Task OpenNoteAsync(string path)
            {
                if (String.IsNullOrEmpty(path)) return;
                busy = true;
                UpdateControls();
                try
                {
                    Dictionary<string, object> r = await owner.backend.Get("api/notes/read?path=" + Uri.EscapeDataString(path));
                    if (panel == null || panel.IsDisposed) return;
                    string realPath = J.Str(r, "path", path);
                    string diskContent = J.Str(r, "content");
                    string openContent = diskContent;
                    bool restoredDraft = false;
                    try
                    {
                        Dictionary<string, object> d = await owner.backend.Get("api/notes/draft?path=" + Uri.EscapeDataString(realPath));
                        Dictionary<string, object> draft = J.Map(d, "draft");
                        string draftContent = J.Str(draft, "content");
                        if (draftContent.Length > 0 && draftContent != diskContent)
                        {
                            string updated = J.Str(draft, "updated_at", "未知时间");
                            DialogResult ans = owner.ShowNotice(owner, "恢复未保存草稿",
                                "检测到这篇笔记有未保存的草稿（" + updated + "），是否恢复草稿内容？\n\n选择「恢复草稿」载入草稿内容；选择「取消」丢弃草稿并使用笔记文件。",
                                "恢复草稿", true);
                            if (ans == DialogResult.Yes)
                            {
                                openContent = draftContent;
                                restoredDraft = true;
                            }
                            else
                            {
                                try { await owner.backend.Post("api/notes/draft/discard", J.Make("path", realPath)); } catch { }
                            }
                        }
                    }
                    catch { }
                    if (panel == null || panel.IsDisposed) return;
                    currentPath = realPath;
                    currentDir = J.Str(r, "dir");
                    currentTags = ToStringList(J.Get(r, "tags"));
                    recentPaths.Remove(currentPath);
                    recentPaths.Insert(0, currentPath);
                    if (recentPaths.Count > 12) recentPaths.RemoveRange(12, recentPaths.Count - 12);
                    SetEditor(openContent, restoredDraft);
                    if (restoredDraft) owner.SetStatus("已恢复未保存草稿：" + BaseName(currentPath));
                    RefreshTreeDisplay();
                    tree.SetSelection(currentDir, currentPath);
                    UpdateHeader();
                    UpdateControls();
                    FocusEditor();
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "打开笔记失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            internal async Task NewFolderAsync(string parentDir)
            {
                if (busy) return;
                string targetParent = parentDir == null ? currentDir : (parentDir ?? "");
                string name = owner.Prompt(owner, "新建目录", "目录名称", "", "");
                if (name == null) return;
                name = name.Trim();
                if (name.Length == 0)
                {
                    owner.ShowNotice(owner, "新建目录", "目录名称不能为空。");
                    return;
                }
                busy = true;
                UpdateControls();
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/notes/mkdir", J.Make("dir", targetParent, "name", name));
                    if (panel == null || panel.IsDisposed) return;
                    currentDir = J.Str(r, "dir", name);
                    ApplyTree(J.Map(r, "tree"));
                    tree.SetSelection(currentDir, currentPath);
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "新建目录失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            internal async Task NewNoteAsync(string dir)
            {
                if (busy) return;
                string targetDir = dir == null ? currentDir : (dir ?? "");
                if (!await EnsureSavedBeforeLeaveAsync())
                {
                    RefreshTreeDisplay();
                    return;
                }
                // v3.0.40：不再提供格式下拉，默认创建 .md；名称中显式带扩展名（如 笔记.txt）时按该格式创建
                string ext = ".md";
                string name = owner.Prompt(owner, "新建笔记", "笔记名称", "新建笔记", "");
                if (name == null) return;
                name = name.Trim();
                if (name.Length == 0)
                {
                    owner.ShowNotice(owner, "新建笔记", "笔记名称不能为空。");
                    return;
                }
                busy = true;
                UpdateControls();
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/notes/create", J.Make("dir", targetDir, "name", name, "ext", ext));
                    if (panel == null || panel.IsDisposed) return;
                    currentDir = J.Str(r, "dir", targetDir);
                    currentPath = J.Str(r, "path");
                    currentTags = ToStringList(J.Get(r, "tags"));
                    SetEditor(J.Str(r, "content"), false);
                    ApplyTree(J.Map(r, "tree"));
                    tree.SetSelection(currentDir, currentPath);
                    FocusEditor();
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "新建笔记失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            internal async Task RenameAsync(string path)
            {
                if (busy) return;
                string target = String.IsNullOrEmpty(path) ? currentPath : path;
                if (String.IsNullOrEmpty(target))
                {
                    owner.ShowNotice(owner, "重命名笔记", "请先在左侧选择要重命名的笔记。");
                    return;
                }
                if (target == currentPath && dirty && !await SaveAsync(true)) return;
                string oldName = BaseName(target);
                string name = owner.Prompt(owner, "重命名笔记", "新的笔记名称", oldName, "");
                if (name == null) return;
                name = name.Trim();
                if (name.Length == 0)
                {
                    owner.ShowNotice(owner, "重命名笔记", "笔记名称不能为空。");
                    return;
                }
                busy = true;
                UpdateControls();
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/notes/rename", J.Make("path", target, "new_name", name));
                    if (panel == null || panel.IsDisposed) return;
                    string newPath = J.Str(r, "path", target);
                    if (target == currentPath)
                    {
                        currentPath = newPath;
                        currentDir = J.Str(r, "dir", currentDir);
                        currentTags = ToStringList(J.Get(r, "tags"));
                    }
                    ApplyTree(J.Map(r, "tree"));
                    tree.SetSelection(currentDir, currentPath);
                    dirty = false;
                    UpdateHeader();
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "重命名失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            internal async Task RenameFolderAsync(string dir)
            {
                if (busy) return;
                string target = String.IsNullOrEmpty(dir) ? currentDir : dir;
                if (String.IsNullOrEmpty(target))
                {
                    owner.ShowNotice(owner, "重命名目录", "根目录不能重命名。");
                    return;
                }
                string oldName = BaseName(target);
                string name = owner.Prompt(owner, "重命名目录", "新的目录名称", oldName, "");
                if (name == null) return;
                name = name.Trim();
                if (name.Length == 0)
                {
                    owner.ShowNotice(owner, "重命名目录", "目录名称不能为空。");
                    return;
                }
                if (String.Equals(name, oldName, StringComparison.Ordinal)) return;
                busy = true;
                UpdateControls();
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/notes/rename-dir", J.Make("dir", target, "new_name", name));
                    if (panel == null || panel.IsDisposed) return;
                    string newDir = J.Str(r, "dir", target);
                    currentDir = ReplaceDirPrefix(currentDir, target, newDir);
                    currentPath = ReplaceDirPrefix(currentPath, target, newDir);
                    for (int i = 0; i < recentPaths.Count; i++) recentPaths[i] = ReplaceDirPrefix(recentPaths[i], target, newDir);
                    ApplyTree(J.Map(r, "tree"));
                    tree.SetSelection(currentDir, currentPath);
                    owner.SetStatus("已重命名目录：" + newDir);
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "重命名目录失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            internal async Task DeleteNoteAsync(string path)
            {
                if (busy) return;
                string target = String.IsNullOrEmpty(path) ? currentPath : path;
                if (String.IsNullOrEmpty(target))
                {
                    owner.ShowNotice(owner, "删除笔记", "请先在左侧选择要删除的笔记。");
                    return;
                }
                DialogResult confirm = owner.ShowNotice(owner, "删除笔记",
                    "确定删除笔记「" + BaseName(target) + "」吗？\n删除后会移入回收站，可在「回收站」中恢复。", "确定删除", true, true);
                if (confirm != DialogResult.Yes) return;
                busy = true;
                UpdateControls();
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/notes/delete", J.Make("path", target));
                    if (panel == null || panel.IsDisposed) return;
                    if (target == currentPath)
                    {
                        currentPath = "";
                        currentTags = new List<string>();
                        SetEditor("", false);
                    }
                    ApplyTree(J.Map(r, "tree"));
                    tree.SetSelection(currentDir, currentPath);
                    if (searchActive) owner.Observe(RunSearchAsync());
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "删除笔记失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            internal async Task DeleteFolderAsync(string dir)
            {
                if (busy) return;
                string target = String.IsNullOrEmpty(dir) ? currentDir : dir;
                if (String.IsNullOrEmpty(target))
                {
                    owner.ShowNotice(owner, "删除目录", "根目录不能删除。");
                    return;
                }
                DialogResult confirm = owner.ShowNotice(owner, "删除目录",
                    "确定删除目录「" + target + "」吗？\n仅空目录可删除。", "确定删除", true, true);
                if (confirm != DialogResult.Yes) return;
                busy = true;
                UpdateControls();
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/notes/delete-dir", J.Make("dir", target));
                    if (panel == null || panel.IsDisposed) return;
                    string parent = ParentDir(target);
                    if (currentDir == target || currentDir.StartsWith(target + "/", StringComparison.Ordinal)) currentDir = parent;
                    if (currentPath == target || currentPath.StartsWith(target + "/", StringComparison.Ordinal))
                    {
                        currentPath = "";
                        currentTags = new List<string>();
                        SetEditor("", false);
                    }
                    ApplyTree(J.Map(r, "tree"));
                    tree.SetSelection(currentDir, currentPath);
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "删除目录失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            internal Task<bool> SaveAsync(bool silent)
            {
                return SaveAsync(silent, false);
            }

            internal async Task<bool> SaveAsync(bool silent, bool auto)
            {
                if (String.IsNullOrEmpty(currentPath))
                {
                    if (!silent) owner.ShowNotice(owner, "保存笔记", "请先新建或打开一篇笔记。");
                    return false;
                }
                if (busy)
                {
                    if (auto && autoSaveTimer != null && dirty) { autoSaveTimer.Stop(); autoSaveTimer.Start(); }
                    return false;
                }
                if (autoSaveTimer != null) autoSaveTimer.Stop();
                if (draftTimer != null) draftTimer.Stop();
                busy = true;
                UpdateControls();
                bool ok = false;
                try
                {
                    string content = EditorContentForSave();
                    Dictionary<string, object> r = await owner.backend.Post("api/notes/save", J.Make("path", currentPath, "content", content));
                    if (panel == null || panel.IsDisposed) return false;
                    currentPath = J.Str(r, "path", currentPath);
                    dirty = false;
                    if (Theme.Current == "ink")
                    {
                        inkOriginContent = content;
                        inkOriginText = editor.Text ?? "";
                    }
                    else { inkOriginContent = ""; inkOriginText = ""; }
                    autoSavedAt = auto ? DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture) : "";
                    ApplyTree(J.Map(r, "tree"));
                    tree.SetSelection(currentDir, currentPath);
                    UpdateHeader();
                    ok = true;
                }
                catch (Exception ex)
                {
                    if (auto)
                    {
                        if (panel != null && !panel.IsDisposed) owner.SetStatus("自动保存失败：" + ex.Message);
                        if (autoSaveTimer != null && dirty) { autoSaveTimer.Stop(); autoSaveTimer.Start(); }
                        if (draftTimer != null && dirty) { draftTimer.Stop(); draftTimer.Start(); }
                    }
                    else if (panel != null && !panel.IsDisposed)
                    {
                        owner.ShowNotice(owner, "保存笔记失败", ex.Message);
                    }
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
                return ok;
            }

            internal async Task ExportAsync(string path)
            {
                string target = String.IsNullOrEmpty(path) ? currentPath : path;
                if (String.IsNullOrEmpty(target))
                {
                    owner.ShowNotice(owner, "导出笔记", "请先新建或打开要导出的笔记。");
                    return;
                }
                if (target == currentPath && dirty && !await SaveAsync(true)) return;
                try
                {
                    Dictionary<string, object> r = await owner.backend.Get("api/notes/export-html?path=" + Uri.EscapeDataString(target));
                    string content = J.Str(r, "content");
                    string name = J.Str(r, "name", BaseName(target) + ".html");
                    using (var sf = new SaveFileDialog
                    {
                        Title = "导出笔记", FileName = name, Filter = "HTML 文档 (*.html)|*.html|所有文件 (*.*)|*.*",
                        AddExtension = true, DefaultExt = "html", OverwritePrompt = true
                    })
                    {
                        if (sf.ShowDialog(owner) != DialogResult.OK) return;
                        File.WriteAllText(sf.FileName, content, new UTF8Encoding(false));
                        owner.SetStatus("已导出笔记：" + sf.FileName);
                    }
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "导出笔记失败", ex.Message);
                }
            }

            internal async Task OpenDirectoryAsync()
            {
                try
                {
                    Dictionary<string, object> r = await owner.backend.Post("api/notes/open-dir", J.Make());
                    if (panel == null || panel.IsDisposed) return;
                    if (J.Bool(r, "ok", false)) owner.SetStatus("已打开笔记目录");
                    else owner.ShowNotice(owner, "打开目录失败", J.Str(r, "error", "未知错误"));
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "打开目录失败", ex.Message);
                }
            }

            // ------------------------------------------------------------ Markdown / 备份 / 插图
            internal async Task ExportMarkdownAsync(string path)
            {
                string target = String.IsNullOrEmpty(path) ? currentPath : path;
                if (String.IsNullOrEmpty(target))
                {
                    owner.ShowNotice(owner, "导出 Markdown", "请先新建或打开要导出的笔记。");
                    return;
                }
                if (target == currentPath && dirty && !await SaveAsync(true)) return;
                try
                {
                    Dictionary<string, object> r = await owner.backend.Get("api/notes/export-markdown?path=" + Uri.EscapeDataString(target));
                    string content = J.Str(r, "content");
                    string name = J.Str(r, "name", BaseName(target) + ".md");
                    using (var sf = new SaveFileDialog
                    {
                        Title = "导出 Markdown", FileName = name, Filter = "Markdown 文档 (*.md)|*.md|所有文件 (*.*)|*.*",
                        AddExtension = true, DefaultExt = "md", OverwritePrompt = true
                    })
                    {
                        if (sf.ShowDialog(owner) != DialogResult.OK) return;
                        File.WriteAllText(sf.FileName, content, new UTF8Encoding(false));
                        owner.SetStatus("已导出 Markdown：" + sf.FileName);
                    }
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "导出 Markdown 失败", ex.Message);
                }
            }

            internal async Task ImportMarkdownAsync()
            {
                if (busy) return;
                if (!await EnsureSavedBeforeLeaveAsync()) return;
                string[] files;
                using (var of = new OpenFileDialog
                {
                    Title = "导入 Markdown", Multiselect = true,
                    Filter = "Markdown / 文本文件 (*.md;*.markdown;*.txt)|*.md;*.markdown;*.txt|所有文件 (*.*)|*.*"
                })
                {
                    if (of.ShowDialog(owner) != DialogResult.OK) return;
                    files = of.FileNames;
                }
                if (files == null || files.Length == 0) return;
                busy = true;
                UpdateControls();
                try
                {
                    string lastPath = "";
                    int imported = 0;
                    foreach (string file in files)
                    {
                        string text;
                        try { text = File.ReadAllText(file, Encoding.UTF8); }
                        catch { text = File.ReadAllText(file, Encoding.Default); }
                        Dictionary<string, object> r = await owner.backend.Post("api/notes/import", J.Make("dir", currentDir ?? "", "name", Path.GetFileName(file), "content", text));
                        if (panel == null || panel.IsDisposed) return;
                        imported++;
                        lastPath = J.Str(r, "path");
                        currentDir = J.Str(r, "dir", currentDir);
                        currentPath = J.Str(r, "path", lastPath);
                        currentTags = ToStringList(J.Get(r, "tags"));
                        SetEditor(J.Str(r, "content"), false);
                        ApplyTree(J.Map(r, "tree"));
                        tree.SetSelection(currentDir, currentPath);
                        recentPaths.Remove(currentPath);
                        recentPaths.Insert(0, currentPath);
                    }
                    owner.SetStatus("已导入 " + imported.ToString(CultureInfo.InvariantCulture) + " 篇 Markdown 笔记：" + BaseName(lastPath));
                    FocusEditor();
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "导入 Markdown 失败", ex.Message);
                }
                finally
                {
                    busy = false;
                    if (panel != null && !panel.IsDisposed) UpdateControls();
                }
            }

            internal async Task BackupAsync()
            {
                if (busy) return;
                string defaultName = "notes-backup-" + DateTime.Now.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture) + ".zip";
                using (var sf = new SaveFileDialog
                {
                    Title = "备份全部笔记", FileName = defaultName, Filter = "ZIP 压缩包 (*.zip)|*.zip|所有文件 (*.*)|*.*",
                    AddExtension = true, DefaultExt = "zip", OverwritePrompt = true
                })
                {
                    if (sf.ShowDialog(owner) != DialogResult.OK) return;
                    busy = true;
                    UpdateControls();
                    try
                    {
                        await owner.backend.Download("api/notes/backup", sf.FileName);
                        if (panel == null || panel.IsDisposed) return;
                        owner.SetStatus("全部笔记已备份：" + sf.FileName);
                    }
                    catch (Exception ex)
                    {
                        if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "备份笔记失败", ex.Message);
                    }
                    finally
                    {
                        busy = false;
                        if (panel != null && !panel.IsDisposed) UpdateControls();
                    }
                }
            }

            private static bool IsImagePath(string file)
            {
                string ext = Path.GetExtension(file ?? "").ToLowerInvariant();
                return ext == ".png" || ext == ".jpg" || ext == ".jpeg" || ext == ".gif" || ext == ".bmp" || ext == ".webp";
            }

            private void PickImages()
            {
                if (busy) return;
                if (String.IsNullOrEmpty(currentPath) || editor == null || editor.ReadOnly)
                {
                    owner.ShowNotice(owner, "插入图片", "请先新建或打开一篇笔记。");
                    return;
                }
                using (var of = new OpenFileDialog
                {
                    Title = "插入图片", Multiselect = true,
                    Filter = "图片文件 (*.png;*.jpg;*.jpeg;*.gif;*.bmp;*.webp)|*.png;*.jpg;*.jpeg;*.gif;*.bmp;*.webp|所有文件 (*.*)|*.*"
                })
                {
                    if (of.ShowDialog(owner) != DialogResult.OK) return;
                    InsertImageFiles(of.FileNames);
                }
            }

            private bool InsertImageFiles(IEnumerable<string> files)
            {
                if (editor == null || editor.ReadOnly || files == null) return false;
                int ok = 0;
                foreach (string f in files) if (InsertImageFile(f)) ok++;
                if (ok > 0) owner.SetStatus("已插入 " + ok.ToString(CultureInfo.InvariantCulture) + " 张图片");
                return ok > 0;
            }

            private bool InsertImageFile(string file)
            {
                if (editor == null || editor.ReadOnly) return false;
                if (!IsImagePath(file))
                {
                    owner.ShowNotice(owner, "插入图片", "仅支持 PNG / JPG / GIF / BMP / WebP 图片。");
                    return false;
                }
                byte[] png = LoadImageFilePng(file);
                if (png == null || png.Length == 0)
                {
                    owner.ShowNotice(owner, "插入图片", "无法读取该图片文件。");
                    return false;
                }
                string uri = "data:image/png;base64," + Convert.ToBase64String(png);
                string frag = NotesRich.BuildImageRtfFragment(uri);
                if (frag.Length == 0)
                {
                    owner.ShowNotice(owner, "插入图片失败", "图片无法转换为笔记图片。");
                    return false;
                }
                int pos = Math.Max(0, Math.Min(editor.TextLength, editor.SelectionStart));
                if (editor.SelectionLength > 0)
                {
                    int selLen = Math.Min(editor.SelectionLength, Math.Max(0, editor.TextLength - pos));
                    editor.Select(pos, selLen);
                    editor.SelectedText = "";
                    pos = Math.Min(pos, editor.TextLength);
                }
                int beforeLen = editor.TextLength;
                editor.Select(pos, 0);
                try { editor.SelectedRtf = frag; } catch { }
                if (editor.TextLength > beforeLen)
                {
                    editor.Select(Math.Min(editor.TextLength, pos + 1), 0);
                    SetDirty(true);
                    try { editor.ScrollToCaret(); } catch { }
                    editor.Focus();
                    return true;
                }
                return false;
            }

            // ------------------------------------------------------------ 版本历史弹窗
            internal async Task OpenHistoryAsync(string path)
            {
                if (busy) return;
                string target = String.IsNullOrEmpty(path) ? currentPath : path;
                if (String.IsNullOrEmpty(target))
                {
                    owner.ShowNotice(owner, "版本历史", "请先新建或打开一篇笔记。");
                    return;
                }
                if (target == currentPath && dirty && !await SaveAsync(true)) return;
                List<Dictionary<string, object>> versions;
                try
                {
                    Dictionary<string, object> r = await owner.backend.Get("api/notes/history?path=" + Uri.EscapeDataString(target));
                    versions = J.List(r, "versions");
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "读取版本历史失败", ex.Message);
                    return;
                }
                if (panel == null || panel.IsDisposed) return;
                using (var dlg = owner.SurfaceDialog("版本历史 · " + BaseName(target), 880, 560, 420, true))
                {
                    var layout = Stack(28, -100, 46);
                    Place(layout, 0, DialogText("共 " + versions.Count.ToString(CultureInfo.InvariantCulture) + " 个历史版本（最多保留 30 个）", true));
                    var body = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.Background };
                    body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                    body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 220));
                    body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                    var list = new ListBox { Dock = DockStyle.Fill, BorderStyle = BorderStyle.None, Font = Theme.Normal, ForeColor = Theme.Ink, BackColor = Theme.White, IntegralHeight = false, Margin = new Padding(0), AccessibleName = "历史版本列表" };
                    var leftCard = DialogCard(list, 10);
                    leftCard.Margin = new Padding(0, 0, 10, 0);
                    var preview = new TextBox { Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, BorderStyle = BorderStyle.None, Font = Theme.Normal, ForeColor = Theme.Ink, BackColor = Theme.White, Margin = new Padding(0), AccessibleName = "历史版本预览" };
                    var rightCard = DialogCard(preview, 12);
                    rightCard.Margin = new Padding(0);
                    body.Controls.Add(leftCard, 0, 0);
                    body.Controls.Add(rightCard, 1, 0);
                    Place(layout, 1, body);
                    foreach (Dictionary<string, object> v in versions)
                        list.Items.Add(J.Str(v, "time") + "  ·  " + FormatSize(J.Int(v, "size", 0)));
                    EventHandler showPreview = async delegate
                    {
                        int idx = list.SelectedIndex;
                        if (idx < 0 || idx >= versions.Count) return;
                        Dictionary<string, object> v = versions[idx];
                        preview.Text = "正在读取历史版本…";
                        try
                        {
                            Dictionary<string, object> hr = await owner.backend.Get("api/notes/history/read?path=" + Uri.EscapeDataString(target) + "&id=" + Uri.EscapeDataString(J.Str(v, "id")));
                            if (dlg.IsDisposed) return;
                            string txt = PlainTextFromContent(J.Str(hr, "content"));
                            preview.Text = txt.Length > 0 ? txt : "（该版本没有可显示的文本内容）";
                        }
                        catch (Exception ex)
                        {
                            if (!dlg.IsDisposed) preview.Text = "读取历史版本失败：" + ex.Message;
                        }
                    };
                    list.SelectedIndexChanged += showPreview;
                    if (versions.Count > 0) list.SelectedIndex = 0;
                    else preview.Text = "暂无历史版本。保存修改后，旧内容会自动保留在这里，可随时恢复。";
                    var restoreBtn = Btn("恢复此版本", null, true);
                    restoreBtn.Click += async delegate
                    {
                        int idx = list.SelectedIndex;
                        if (idx < 0 || idx >= versions.Count)
                        {
                            owner.ShowNotice(dlg, "恢复版本", "请先选择一个历史版本。");
                            return;
                        }
                        Dictionary<string, object> v = versions[idx];
                        string when = J.Str(v, "time");
                        if (owner.ShowNotice(dlg, "恢复版本", "确定恢复到 " + when + " 的版本吗？\n当前内容会先保存为新的历史版本，可随时再次恢复。", "恢复", true, true) != DialogResult.Yes) return;
                        restoreBtn.Enabled = false;
                        try
                        {
                            Dictionary<string, object> res = await owner.backend.Post("api/notes/history/restore", J.Make("path", target, "id", J.Str(v, "id")));
                            if (dlg.IsDisposed) return;
                            if (target == currentPath)
                            {
                                currentTags = ToStringList(J.Get(res, "tags"));
                                SetEditor(J.Str(res, "content"), false);
                            }
                            ApplyTree(J.Map(res, "tree"));
                            tree.SetSelection(currentDir, currentPath);
                            UpdateHeader();
                            dlg.Close();
                            owner.SetStatus("已恢复历史版本（" + J.Str(res, "restored_time", when) + "）");
                            if (target == currentPath) FocusEditor();
                        }
                        catch (Exception ex)
                        {
                            if (!dlg.IsDisposed) { restoreBtn.Enabled = true; owner.ShowNotice(dlg, "恢复历史版本失败", ex.Message); }
                        }
                    };
                    var closeBtn = DialogResultButton("关闭", DialogResult.Cancel);
                    Place(layout, 2, DialogActions(closeBtn, restoreBtn));
                    dlg.CancelButton = closeBtn;
                    dlg.Controls.Add(layout);
                    dlg.ShowDialog(owner);
                }
            }

            // ------------------------------------------------------------ 回收站弹窗
            internal async Task OpenTrashAsync()
            {
                if (busy) return;
                List<Dictionary<string, object>> items;
                try
                {
                    Dictionary<string, object> r = await owner.backend.Get("api/notes/trash");
                    items = J.List(r, "items");
                }
                catch (Exception ex)
                {
                    if (panel != null && !panel.IsDisposed) owner.ShowNotice(owner, "回收站", ex.Message);
                    return;
                }
                if (panel == null || panel.IsDisposed) return;
                using (var dlg = owner.SurfaceDialog("回收站", 880, 560, 420, true))
                {
                    var layout = Stack(28, -100, 46);
                    var countLabel = DialogText("", true);
                    Place(layout, 0, countLabel);
                    var body = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.Background };
                    body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                    body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 280));
                    body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                    var list = new ListBox { Dock = DockStyle.Fill, BorderStyle = BorderStyle.None, Font = Theme.Normal, ForeColor = Theme.Ink, BackColor = Theme.White, IntegralHeight = false, Margin = new Padding(0), AccessibleName = "回收站列表" };
                    var leftCard = DialogCard(list, 10);
                    leftCard.Margin = new Padding(0, 0, 10, 0);
                    var preview = new TextBox { Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, BorderStyle = BorderStyle.None, Font = Theme.Normal, ForeColor = Theme.Ink, BackColor = Theme.White, Margin = new Padding(0), AccessibleName = "回收站预览" };
                    var rightCard = DialogCard(preview, 12);
                    rightCard.Margin = new Padding(0);
                    body.Controls.Add(leftCard, 0, 0);
                    body.Controls.Add(rightCard, 1, 0);
                    Place(layout, 1, body);
                    Action showSelected = delegate
                    {
                        int idx = list.SelectedIndex;
                        if (idx < 0 || idx >= items.Count) { preview.Text = ""; return; }
                        Dictionary<string, object> it = items[idx];
                        var sb = new StringBuilder();
                        sb.Append("原路径：").Append(J.Str(it, "path")).Append("\r\n");
                        sb.Append("删除时间：").Append(J.Str(it, "deleted")).Append("\r\n");
                        sb.Append("大小：").Append(FormatSize(J.Int(it, "size", 0)));
                        string tg = TagText(ToStringList(J.Get(it, "tags")));
                        if (tg.Length > 0) sb.Append("\r\n标签：").Append(tg);
                        string pv = J.Str(it, "preview");
                        if (pv.Length > 0) sb.Append("\r\n\r\n").Append(pv);
                        preview.Text = sb.ToString();
                    };
                    Action renderItems = delegate
                    {
                        list.BeginUpdate();
                        list.Items.Clear();
                        foreach (Dictionary<string, object> it in items)
                            list.Items.Add(J.Str(it, "deleted") + "  " + J.Str(it, "name", BaseName(J.Str(it, "path"))));
                        list.EndUpdate();
                        countLabel.Text = "回收站共 " + items.Count.ToString(CultureInfo.InvariantCulture) + " 项（删除的笔记会先保存在这里，可随时恢复）";
                        if (items.Count > 0) { list.SelectedIndex = 0; showSelected(); }
                        else { list.SelectedIndex = -1; preview.Text = "回收站是空的。删除的笔记会先保存在这里，可随时恢复。"; }
                    };
                    Func<Task> reload = async delegate
                    {
                        try
                        {
                            Dictionary<string, object> lr = await owner.backend.Get("api/notes/trash");
                            if (dlg.IsDisposed) return;
                            items = J.List(lr, "items");
                            renderItems();
                        }
                        catch (Exception ex)
                        {
                            if (!dlg.IsDisposed) preview.Text = "读取回收站失败：" + ex.Message;
                        }
                    };
                    list.SelectedIndexChanged += delegate { showSelected(); };
                    renderItems();
                    var restoreBtn = Btn("恢复", null, true);
                    var purgeBtn = Btn("彻底删除", null);
                    var emptyBtn = Btn("清空回收站", null);
                    restoreBtn.Click += async delegate
                    {
                        int idx = list.SelectedIndex;
                        if (idx < 0 || idx >= items.Count)
                        {
                            owner.ShowNotice(dlg, "恢复笔记", "请先选择要恢复的笔记。");
                            return;
                        }
                        Dictionary<string, object> it = items[idx];
                        restoreBtn.Enabled = false;
                        try
                        {
                            Dictionary<string, object> res = await owner.backend.Post("api/notes/trash/restore", J.Make("id", J.Str(it, "id")));
                            if (dlg.IsDisposed) return;
                            ApplyTree(J.Map(res, "tree"));
                            tree.SetSelection(currentDir, currentPath);
                            owner.SetStatus("已恢复笔记：" + J.Str(res, "path"));
                            await reload();
                        }
                        catch (Exception ex)
                        {
                            if (!dlg.IsDisposed) owner.ShowNotice(dlg, "恢复笔记失败", ex.Message);
                        }
                        finally
                        {
                            if (!dlg.IsDisposed) restoreBtn.Enabled = true;
                        }
                    };
                    purgeBtn.Click += async delegate
                    {
                        int idx = list.SelectedIndex;
                        if (idx < 0 || idx >= items.Count)
                        {
                            owner.ShowNotice(dlg, "彻底删除", "请先选择要彻底删除的笔记。");
                            return;
                        }
                        Dictionary<string, object> it = items[idx];
                        if (owner.ShowNotice(dlg, "彻底删除", "彻底删除后无法恢复，确定删除「" + J.Str(it, "name", BaseName(J.Str(it, "path"))) + "」吗？", "彻底删除", true, true) != DialogResult.Yes) return;
                        purgeBtn.Enabled = false;
                        try
                        {
                            await owner.backend.Post("api/notes/trash/purge", J.Make("id", J.Str(it, "id")));
                            if (dlg.IsDisposed) return;
                            owner.SetStatus("已彻底删除");
                            await reload();
                        }
                        catch (Exception ex)
                        {
                            if (!dlg.IsDisposed) owner.ShowNotice(dlg, "彻底删除失败", ex.Message);
                        }
                        finally
                        {
                            if (!dlg.IsDisposed) purgeBtn.Enabled = true;
                        }
                    };
                    emptyBtn.Click += async delegate
                    {
                        if (items.Count == 0) return;
                        if (owner.ShowNotice(dlg, "清空回收站", "确定清空回收站吗？\n回收站中的全部笔记将被彻底删除，无法恢复。", "清空", true, true) != DialogResult.Yes) return;
                        emptyBtn.Enabled = false;
                        try
                        {
                            Dictionary<string, object> res = await owner.backend.Post("api/notes/trash/empty", J.Make());
                            if (dlg.IsDisposed) return;
                            owner.SetStatus("回收站已清空（" + J.Int(res, "removed", 0).ToString(CultureInfo.InvariantCulture) + " 项）");
                            await reload();
                        }
                        catch (Exception ex)
                        {
                            if (!dlg.IsDisposed) owner.ShowNotice(dlg, "清空回收站失败", ex.Message);
                        }
                        finally
                        {
                            if (!dlg.IsDisposed) emptyBtn.Enabled = true;
                        }
                    };
                    var closeBtn = DialogResultButton("关闭", DialogResult.Cancel);
                    Place(layout, 2, DialogActions(closeBtn, emptyBtn, purgeBtn, restoreBtn));
                    dlg.CancelButton = closeBtn;
                    dlg.Controls.Add(layout);
                    dlg.ShowDialog(owner);
                }
            }

            // ------------------------------------------------------------ 富文本格式
            private static bool IsCodeFont(Font f)
            {
                return f != null && f.FontFamily != null && String.Equals(f.FontFamily.Name, "Consolas", StringComparison.OrdinalIgnoreCase);
            }

            private static bool IsCodeBgColor(Color c)
            {
                return c.R == CodeBgColor.R && c.G == CodeBgColor.G && c.B == CodeBgColor.B;
            }

            private Font GetCachedFont(string family, float sizePt, bool bold)
            {
                string fam = String.IsNullOrEmpty(family) ? "Microsoft YaHei UI" : family;
                string key = fam + "|" + sizePt.ToString("0.##", CultureInfo.InvariantCulture) + "|" + (bold ? "b" : "r");
                Font cached;
                if (fontCache.TryGetValue(key, out cached)) return cached;
                Font created = new Font(fam, sizePt, bold ? FontStyle.Bold : FontStyle.Regular);
                fontCache[key] = created;
                return created;
            }

            internal void ToggleBold()
            {
                if (editor == null || editor.ReadOnly) return;
                if (editor.SelectionLength <= 0)
                {
                    owner.ShowNotice(owner, "加粗", "请先在编辑区选中要加粗的文字。");
                    return;
                }
                int start = editor.SelectionStart, len = editor.SelectionLength;
                editor.Select(start, 1);
                Font first = editor.SelectionFont;
                bool bold = first != null && first.Bold;
                string family = first != null && first.FontFamily != null ? first.FontFamily.Name : "Microsoft YaHei UI";
                float sizePt = first != null ? first.Size : 10.5f;
                Font target = GetCachedFont(family, sizePt, !bold);
                editor.Select(start, len);
                editor.SelectionFont = target;
                editor.Select(start, len);
                SetDirty(true);
                editor.Focus();
            }

            // v3.0.41：字号调整（按像素规格 12~28，转换为磅值并保留字体族与加粗状态）
            internal bool ApplyFontSize(int px)
            {
                if (editor == null || editor.ReadOnly) return false;
                if (px < 8 || px > 72) return false;
                if (editor.SelectionLength <= 0)
                {
                    owner.ShowNotice(owner, "字号", "请先在编辑区选中要调整字号的文字。");
                    return false;
                }
                int start = editor.SelectionStart, len = editor.SelectionLength;
                editor.Select(start, 1);
                Font first = editor.SelectionFont;
                string family = first != null && first.FontFamily != null ? first.FontFamily.Name : "Microsoft YaHei UI";
                bool bold = first != null && first.Bold;
                float sizePt = px * 0.75f;
                editor.Select(start, len);
                editor.SelectionFont = GetCachedFont(family, sizePt, bold);
                editor.Select(start, len);
                SetDirty(true);
                editor.Focus();
                return true;
            }

            internal string[] FontSizeMenuTexts()
            {
                var labels = new List<string>();
                foreach (int px in FontSizes) labels.Add(px.ToString(CultureInfo.InvariantCulture) + " px");
                return labels.ToArray();
            }

            internal void ShowFontSizeMenu()
            {
                if (editor == null || editor.ReadOnly) return;
                if (editor.SelectionLength <= 0)
                {
                    owner.ShowNotice(owner, "字号", "请先在编辑区选中要调整字号的文字。");
                    return;
                }
                if (sizeMenu == null)
                {
                    sizeMenu = new ContextMenuStrip { Font = Theme.Normal, BackColor = Theme.White, ShowImageMargin = false, ShowCheckMargin = false };
                    foreach (int px in FontSizes)
                    {
                        int value = px;
                        sizeMenu.Items.Add(px.ToString(CultureInfo.InvariantCulture) + " px", null, delegate { ApplyFontSize(value); });
                    }
                }
                try { sizeMenu.Show(sizeBtn, new Point(0, sizeBtn.Height)); } catch { }
            }

            internal void ApplyTextColor(Color c)
            {
                if (editor == null || editor.ReadOnly) return;
                if (editor.SelectionLength <= 0) return;
                int start = editor.SelectionStart, len = editor.SelectionLength;
                editor.SelectionColor = c;
                editor.Select(start, len);
                SetDirty(true);
                editor.Focus();
            }

            internal void ApplyBackgroundColor(Color c)
            {
                if (editor == null || editor.ReadOnly) return;
                if (editor.SelectionLength <= 0) return;
                int start = editor.SelectionStart, len = editor.SelectionLength;
                editor.SelectionBackColor = c;
                editor.Select(start, len);
                SetDirty(true);
                editor.Focus();
            }

            private void PickTextColor()
            {
                if (editor == null || editor.ReadOnly) return;
                if (editor.SelectionLength <= 0)
                {
                    owner.ShowNotice(owner, "文字颜色", "请先在编辑区选中要设置颜色的文字。");
                    return;
                }
                Color initial = DefaultColorPick;
                try
                {
                    Color cur = editor.SelectionColor;
                    if (!cur.IsEmpty && cur != Color.Transparent) initial = cur;
                }
                catch { }
                using (var dlg = new ColorDialog { FullOpen = true, AllowFullOpen = true, Color = initial })
                {
                    if (dlg.ShowDialog(owner) != DialogResult.OK) return;
                    ApplyTextColor(dlg.Color);
                }
            }

            private void PickBackgroundColor()
            {
                if (editor == null || editor.ReadOnly) return;
                if (editor.SelectionLength <= 0)
                {
                    owner.ShowNotice(owner, "背景色", "请先在编辑区选中要设置背景色的文字。");
                    return;
                }
                using (var dlg = new ColorDialog { FullOpen = true, AllowFullOpen = true, Color = DefaultBgPick })
                {
                    if (dlg.ShowDialog(owner) != DialogResult.OK) return;
                    ApplyBackgroundColor(dlg.Color);
                }
            }

            internal void ToggleCodeBlock()
            {
                if (editor == null || editor.ReadOnly) return;
                string text = editor.Text ?? "";
                if (editor.SelectionLength <= 0)
                {
                    // v3.0.41：无选区 → 光标所在行已是代码行时再次点击取消为普通段落，否则在光标处插入可填写的代码块区域
                    int cpos = Math.Max(0, Math.Min(text.Length, editor.SelectionStart));
                    int cls = cpos;
                    while (cls > 0 && text[cls - 1] != '\n') cls--;
                    int cle = cpos;
                    while (cle < text.Length && text[cle] != '\n') cle++;
                    string cline = cle > cls ? text.Substring(cls, cle - cls) : "";
                    editor.Select(cpos, 0);
                    bool caretCode = IsCodeFont(editor.SelectionFont) || IsCodeBgColor(editor.SelectionBackColor);
                    if (caretCode)
                    {
                        if (cline == CodePlaceholder)
                        {
                            editor.Select(cls, cle - cls);
                            editor.SelectedText = "";
                            editor.Select(cls, 0);
                        }
                        else if (cle > cls)
                        {
                            editor.Select(cls, cle - cls);
                        }
                        else
                        {
                            editor.Select(cls, 0);
                        }
                        editor.SelectionFont = normalFont;
                        editor.SelectionColor = InkColor;
                        editor.SelectionBackColor = Theme.White;
                        if (cline != CodePlaceholder && cle > cls) editor.Select(cle, 0);
                        SetDirty(true);
                        editor.Focus();
                        return;
                    }
                    InsertCodeBlockArea();
                    return;
                }
                int start = Math.Max(0, Math.Min(text.Length, editor.SelectionStart));
                int end = Math.Max(start, Math.Min(text.Length, editor.SelectionStart + editor.SelectionLength));
                string selText = end > start ? text.Substring(start, end - start) : "";
                if (selText == CodePlaceholder)
                {
                    // 新建代码块后默认选中的占位空格：再次点击「代码块」取消该区域
                    editor.Select(start, end - start);
                    editor.SelectedText = "";
                    SetDirty(true);
                    editor.Focus();
                    return;
                }
                if (end > start && text[end - 1] == '\n') end--;
                int ls = start;
                while (ls > 0 && text[ls - 1] != '\n') ls--;
                int le = end;
                while (le < text.Length && text[le] != '\n') le++;
                if (le <= ls)
                {
                    owner.ShowNotice(owner, "代码块", "请先在编辑区选中要设为代码块的文字。");
                    return;
                }
                editor.Select(ls, Math.Min(1, le - ls));
                bool wasCode = IsCodeFont(editor.SelectionFont) || IsCodeBgColor(editor.SelectionBackColor);
                editor.Select(ls, le - ls);
                editor.SelectionFont = wasCode ? normalFont : codeFont;
                editor.SelectionColor = InkColor;
                editor.SelectionBackColor = wasCode ? Theme.White : CodeBgColor;
                editor.Select(ls, le - ls);
                SetDirty(true);
                editor.Focus();
            }

            // v3.0.41：在光标处新增一个可填写的代码块区域（8 个占位空格，默认选中，直接输入即可覆盖）
            internal void InsertCodeBlockArea()
            {
                if (editor == null || editor.ReadOnly) return;
                string text = editor.Text ?? "";
                int pos = Math.Max(0, Math.Min(text.Length, editor.SelectionStart));
                if (editor.SelectionLength > 0)
                {
                    int selEnd = Math.Min(text.Length, pos + editor.SelectionLength);
                    editor.Select(pos, selEnd - pos);
                    editor.SelectedText = "";
                    text = editor.Text ?? "";
                    pos = Math.Min(pos, text.Length);
                }
                int ls = pos;
                while (ls > 0 && text[ls - 1] != '\n') ls--;
                int le = pos;
                while (le < text.Length && text[le] != '\n') le++;
                string lineText = text.Substring(ls, le - ls);
                int phStart;
                if (lineText.Trim().Length == 0)
                {
                    editor.Select(ls, le - ls);
                    editor.SelectedText = CodePlaceholder;
                    phStart = ls;
                }
                else
                {
                    // 当前行已有正文：在本行下方插入代码块区域（当前行后已有换行则沿用；文末不额外补空行，避免把空行算进代码块）
                    editor.Select(le, 0);
                    editor.SelectedText = "\n" + CodePlaceholder;
                    phStart = le + 1;
                }
                editor.Select(phStart, CodePlaceholder.Length);
                editor.SelectionFont = codeFont;
                editor.SelectionColor = InkColor;
                editor.SelectionBackColor = CodeBgColor;
                SetDirty(true);
                editor.Focus();
            }

            // ------------------------------------------------------------ 常用文本操作（右键菜单 / 快捷键）
            private bool EditorFocused
            {
                get { try { return editor != null && !editor.IsDisposed && (editor.Focused || editor.ContainsFocus); } catch { return false; } }
            }

            // v3.0.45：窗体级 Ctrl 快捷入口（仅当焦点在笔记编辑区）；编辑器 ShortcutsEnabled=true，
            // 未在这里拦截的 Ctrl+方向键 / Home / End / Backspace / Delete 等由 RichTextBox 原生处理
            internal bool SelectAllFromShortcut()
            {
                if (!EditorFocused) return false;
                editor.SelectAll();
                return true;
            }

            internal bool UndoFromShortcut()
            {
                if (!EditorFocused || editor.ReadOnly) return false;
                if (editor.CanUndo) editor.Undo();
                return true;
            }

            internal bool RedoFromShortcut()
            {
                if (!EditorFocused || editor.ReadOnly) return false;
                if (editor.CanRedo) editor.Redo();
                return true;
            }

            internal bool ToggleBoldFromShortcut()
            {
                if (!EditorFocused || editor.ReadOnly) return false;
                ToggleBold();
                return true;
            }

            internal bool PastePlainTextFromShortcut()
            {
                if (!EditorFocused || editor.ReadOnly) return false;
                PastePlainText();
                return true;
            }

            // v3.0.44：窗体级 Ctrl+C / Ctrl+X / Ctrl+V 入口（仅当焦点在笔记编辑区）
            internal bool CopyFromShortcut()
            {
                if (!EditorFocused || editor.SelectionLength <= 0) return false;
                CopyToClipboard();
                return true;
            }

            internal bool CutFromShortcut()
            {
                if (!EditorFocused || editor.ReadOnly || editor.SelectionLength <= 0) return false;
                editor.Cut();
                return true;
            }

            internal bool PasteFromShortcut()
            {
                if (!EditorFocused || editor.ReadOnly) return false;
                PasteClipboard();
                return true;
            }

            private void CopyToClipboard()
            {
                string selected = "";
                try { selected = editor.SelectedText ?? ""; } catch { selected = ""; }
                try { editor.Copy(); } catch { }
                // 兜底：若系统剪贴板没有文本（极端环境下 WM_COPY 未生效），直接写入纯文本
                try
                {
                    if (selected.Length > 0 && !Clipboard.ContainsText()) Clipboard.SetText(selected);
                }
                catch { }
            }

            internal void CopySelection()
            {
                if (editor.SelectionLength <= 0)
                {
                    owner.ShowNotice(owner, "复制", "请先在编辑区选中要复制的文本。");
                    return;
                }
                CopyToClipboard();
                editor.Focus();
            }

            internal void CutSelection()
            {
                if (editor.SelectionLength <= 0)
                {
                    owner.ShowNotice(owner, "剪切", "请先在编辑区选中要剪切的文本。");
                    return;
                }
                editor.Cut();
                editor.Focus();
            }

            private static byte[] ReadClipboardBytes(object raw)
            {
                byte[] bytes = raw as byte[];
                if (bytes != null) return bytes;
                MemoryStream ms = raw as MemoryStream;
                if (ms != null) return ms.ToArray();
                Stream stream = raw as Stream;
                if (stream != null)
                {
                    try
                    {
                        using (var copy = new MemoryStream())
                        {
                            if (stream.CanSeek) stream.Position = 0;
                            stream.CopyTo(copy);
                            return copy.ToArray();
                        }
                    }
                    catch { }
                }
                return null;
            }

            private static bool AllAlphaZero(byte[] dib, int pixelOffset)
            {
                for (int a = pixelOffset + 3; a < dib.Length; a += 4)
                {
                    if (dib[a] != 0) return false;
                }
                return true;
            }

            // 把剪贴板的 CF_DIBV5 / CF_DIB 数据（无 14 字节 BMP 文件头）补头后解码为 PNG
            private static byte[] DibToPng(byte[] dib)
            {
                if (dib == null || dib.Length < 40) return null;
                try
                {
                    int headerSize = BitConverter.ToInt32(dib, 0);
                    if (headerSize < 40 || headerSize > dib.Length) return null;
                    int width = BitConverter.ToInt32(dib, 4);
                    int height = BitConverter.ToInt32(dib, 8);
                    if (width <= 0 || height == 0) return null;
                    int bitCount = BitConverter.ToInt16(dib, 14);
                    int compression = BitConverter.ToInt32(dib, 16);
                    int clrUsed = BitConverter.ToInt32(dib, 32);
                    int extra = 0;
                    if (headerSize == 40 && compression == 3) extra = 12;
                    else if (headerSize == 40 && compression == 6) extra = 16;
                    int palette = 0;
                    if (clrUsed > 0) palette = clrUsed * 4;
                    else if (bitCount <= 8) palette = (1 << bitCount) * 4;
                    int pixelOffset = headerSize + extra + palette;
                    if (pixelOffset >= dib.Length) return null;
                    byte[] body = dib;
                    // v3.0.42：32bpp 的 alpha 字节常为 0 或未定义（BI_RGB 不使用 alpha；CF_DIBV5 截图把 alpha 全写 0，或
                    // bV5AlphaMask=0 而保留脏字节）。若照搬成透明通道，后续扁平化会得到一张全白/透明的“空白图”，看起来就像没粘贴成功。
                    // 因此：alpha 未定义一律补不透明；标准 alpha 掩码下若全为 0 也补不透明；真实带透明通道的图保持原样。
                    if (bitCount == 32 && (compression == 0 || compression == 3 || compression == 6))
                    {
                        int alphaMask = 0;
                        if (headerSize >= 56) alphaMask = BitConverter.ToInt32(dib, 52);
                        else if (headerSize == 40 && compression == 6 && dib.Length >= 56) alphaMask = BitConverter.ToInt32(dib, 52);
                        int pixelBytes = dib.Length - pixelOffset;
                        if (pixelBytes >= 4)
                        {
                            bool alphaUndefined = compression == 0 || alphaMask == 0;
                            bool standardAlphaAllZero = alphaMask == unchecked((int)0xFF000000) && AllAlphaZero(dib, pixelOffset);
                            if (alphaUndefined || standardAlphaAllZero)
                            {
                                body = (byte[])dib.Clone();
                                for (int a = pixelOffset + 3; a < body.Length; a += 4) body[a] = 0xFF;
                            }
                        }
                    }
                    using (var ms = new MemoryStream())
                    {
                        ms.WriteByte((byte)'B'); ms.WriteByte((byte)'M');
                        byte[] total = BitConverter.GetBytes(14 + body.Length); ms.Write(total, 0, 4);
                        byte[] reserved = new byte[4]; ms.Write(reserved, 0, 4);
                        byte[] off = BitConverter.GetBytes(14 + pixelOffset); ms.Write(off, 0, 4);
                        ms.Write(body, 0, body.Length);
                        ms.Position = 0;
                        using (Image img = Image.FromStream(ms))
                        using (var png = new MemoryStream())
                        {
                            img.Save(png, ImageFormat.Png);
                            return png.ToArray();
                        }
                    }
                }
                catch { return null; }
            }

            private static byte[] PngFromImage(Image img)
            {
                if (img == null) return null;
                try
                {
                    using (var png = new MemoryStream())
                    {
                        img.Save(png, ImageFormat.Png);
                        return png.ToArray();
                    }
                }
                catch { return null; }
            }

            private static byte[] LoadImageFilePng(string file)
            {
                try
                {
                    if (String.IsNullOrEmpty(file) || !File.Exists(file)) return null;
                    using (Image img = Image.FromFile(file))
                    {
                        int max = 1600;
                        if (img.Width > max || img.Height > max)
                        {
                            double scale = Math.Min((double)max / img.Width, (double)max / img.Height);
                            int w = Math.Max(1, (int)Math.Round(img.Width * scale));
                            int h = Math.Max(1, (int)Math.Round(img.Height * scale));
                            using (var bmp = new Bitmap(w, h, PixelFormat.Format32bppArgb))
                            {
                                using (var g = Graphics.FromImage(bmp))
                                {
                                    g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                                    g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                                    g.DrawImage(img, new Rectangle(0, 0, w, h));
                                }
                                return PngFromImage(bmp);
                            }
                        }
                        return PngFromImage(img);
                    }
                }
                catch { return null; }
            }

            // v3.0.42：部分应用复制图片时只写入 HTML（data URI 或本地 file:/// 图片），从剪贴板 HTML 中提取图片作为兜底
            private static byte[] ClipboardHtmlImagePng()
            {
                try
                {
                    object raw = Clipboard.GetData(DataFormats.Html);
                    string html = raw as string;
                    if (String.IsNullOrEmpty(html))
                    {
                        byte[] hb = ReadClipboardBytes(raw);
                        if (hb != null && hb.Length > 0) html = Encoding.UTF8.GetString(hb);
                    }
                    if (String.IsNullOrEmpty(html)) return null;
                    Match dm = Regex.Match(html, "<img[^>]+src\\s*=\\s*[\"']data:image/(?:png|jpe?g|gif|bmp);base64,([^\"']+)[\"']", RegexOptions.IgnoreCase);
                    if (dm.Success)
                    {
                        string b64 = Regex.Replace(dm.Groups[1].Value, @"\s+", "");
                        byte[] bytes = Convert.FromBase64String(b64);
                        using (var ms = new MemoryStream(bytes))
                        using (Image img = Image.FromStream(ms))
                        {
                            byte[] png = PngFromImage(img);
                            if (png != null && png.Length > 0) return png;
                        }
                    }
                    Match fm = Regex.Match(html, "<img[^>]+src\\s*=\\s*[\"']file:///([^\"']+)[\"']", RegexOptions.IgnoreCase);
                    if (fm.Success)
                    {
                        string file = Uri.UnescapeDataString(fm.Groups[1].Value).Replace('/', '\\');
                        byte[] png = LoadImageFilePng(file);
                        if (png != null && png.Length > 0) return png;
                    }
                }
                catch { }
                return null;
            }

            // v3.0.42：Office / WPS / 画图等复制矢量图时仅提供 CF_ENHMETAFILE / CF_METAFILEPICT，渲染为位图再转 PNG
            private static byte[] ClipboardMetafilePng()
            {
                try
                {
                    object raw = Clipboard.GetData(DataFormats.EnhancedMetafile);
                    Metafile mf = raw as Metafile;
                    if (mf == null)
                    {
                        raw = Clipboard.GetData(DataFormats.MetafilePict);
                        mf = raw as Metafile;
                    }
                    if (mf == null) return null;
                    int w = Math.Max(1, mf.Width);
                    int h = Math.Max(1, mf.Height);
                    int max = 1600;
                    if (w > max || h > max)
                    {
                        double scale = Math.Min((double)max / w, (double)max / h);
                        w = Math.Max(1, (int)Math.Round(w * scale));
                        h = Math.Max(1, (int)Math.Round(h * scale));
                    }
                    using (var bmp = new Bitmap(w, h, PixelFormat.Format24bppRgb))
                    {
                        using (var g = Graphics.FromImage(bmp))
                        {
                            g.Clear(Color.White);
                            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                            g.DrawImage(mf, new Rectangle(0, 0, w, h));
                        }
                        byte[] png = PngFromImage(bmp);
                        if (png != null && png.Length > 0) return png;
                    }
                }
                catch { }
                return null;
            }

            // v3.0.41：按多种剪贴板格式读取图片并统一转为 PNG 字节（注册 PNG / image/png → 图片文件 → CF_DIBV5/CF_DIB/CF_BITMAP → Clipboard.GetImage）
            // v3.0.42：补充剪贴板被占用时重试、CF_DIBV5 全 0 alpha 补不透明、图元文件与 HTML 图片兜底
            internal static byte[] ClipboardImagePng()
            {
                for (int attempt = 0; attempt < 5; attempt++)
                {
                    try
                    {
                        byte[] png = ClipboardImagePngOnce();
                        if (png != null && png.Length > 0) return png;
                        return null;
                    }
                    catch (System.Runtime.InteropServices.ExternalException)
                    {
                        if (attempt < 4)
                        {
                            try { System.Threading.Thread.Sleep(35); } catch { }
                        }
                    }
                    catch { return null; }
                }
                return null;
            }

            private static byte[] ClipboardImagePngOnce()
            {
                // 剪贴板被其它程序短暂占用时 GetDataObject 会抛出 ExternalException，交由外层重试
                if (Clipboard.GetDataObject() == null) return null;
                // 1. 截图工具 / 浏览器 / 聊天软件写入的注册 PNG 格式
                foreach (string fmtName in new[] { "PNG", "image/png" })
                {
                    try
                    {
                        if (!Clipboard.ContainsData(fmtName)) continue;
                        byte[] bytes = ReadClipboardBytes(Clipboard.GetData(fmtName));
                        if (bytes != null && bytes.Length > 8 && bytes[0] == 0x89 && bytes[1] == 0x50 && bytes[2] == 0x4E && bytes[3] == 0x47)
                            return bytes;
                    }
                    catch (System.Runtime.InteropServices.ExternalException) { throw; }
                    catch { }
                }
                // 2. 资源管理器中复制的图片文件
                try
                {
                    if (Clipboard.ContainsFileDropList())
                    {
                        foreach (string file in Clipboard.GetFileDropList())
                        {
                            string ext = Path.GetExtension(file ?? "").ToLowerInvariant();
                            if (ext != ".png" && ext != ".jpg" && ext != ".jpeg" && ext != ".gif" && ext != ".bmp" && ext != ".webp") continue;
                            byte[] png = LoadImageFilePng(file);
                            if (png != null && png.Length > 0) return png;
                        }
                    }
                }
                catch (System.Runtime.InteropServices.ExternalException) { throw; }
                catch { }
                // 3. CF_DIBV5（.NET 中名为 Format17）/ CF_DIB / CF_BITMAP 原始字节
                foreach (string fmtName in new[] { "Format17", "DeviceIndependentBitmapV5", DataFormats.Dib, "DeviceIndependentBitmap" })
                {
                    try
                    {
                        if (!Clipboard.ContainsData(fmtName)) continue;
                        byte[] dib = ReadClipboardBytes(Clipboard.GetData(fmtName));
                        byte[] png = DibToPng(dib);
                        if (png != null && png.Length > 0) return png;
                    }
                    catch (System.Runtime.InteropServices.ExternalException) { throw; }
                    catch { }
                }
                // 4. 标准 GDI+ 读取（CF_BITMAP / CF_DIB）
                try
                {
                    using (Image img = Clipboard.GetImage())
                    {
                        byte[] png = PngFromImage(img);
                        if (png != null && png.Length > 0) return png;
                    }
                }
                catch (System.Runtime.InteropServices.ExternalException) { throw; }
                catch { }
                // 5. 图元文件（Office / WPS / 画图等复制的矢量图）
                byte[] metaPng = ClipboardMetafilePng();
                if (metaPng != null && metaPng.Length > 0) return metaPng;
                // 6. HTML 中的 data URI / file:/// 图片兜底
                byte[] htmlPng = ClipboardHtmlImagePng();
                if (htmlPng != null && htmlPng.Length > 0) return htmlPng;
                return null;
            }

            internal static string ClipboardImageDataUri()
            {
                byte[] png = ClipboardImagePng();
                return png == null || png.Length == 0 ? "" : "data:image/png;base64," + Convert.ToBase64String(png);
            }

            private bool InsertClipboardImage(string imageUri)
            {
                string frag = NotesRich.BuildImageRtfFragment(imageUri);
                if (frag.Length == 0)
                {
                    owner.ShowNotice(owner, "粘贴图片失败", "剪贴板图片无法转换为笔记图片，请重新复制图片后再试。");
                    editor.Focus();
                    return false;
                }
                int pos = Math.Max(0, Math.Min(editor.TextLength, editor.SelectionStart));
                if (editor.SelectionLength > 0)
                {
                    int selLen = Math.Min(editor.SelectionLength, Math.Max(0, editor.TextLength - pos));
                    editor.Select(pos, selLen);
                    editor.SelectedText = "";
                    pos = Math.Min(pos, editor.TextLength);
                }
                int beforeLen = editor.TextLength;
                editor.Select(pos, 0);
                try { editor.SelectedRtf = frag; } catch { }
                if (editor.TextLength > beforeLen)
                {
                    editor.Select(Math.Min(editor.TextLength, pos + 1), 0);
                    SetDirty(true);
                    try { editor.ScrollToCaret(); } catch { }
                    editor.Focus();
                    return true;
                }
                owner.ShowNotice(owner, "粘贴图片失败", "无法把剪贴板图片写入笔记编辑区，请重新复制图片后再试。");
                editor.Focus();
                return false;
            }

            // v3.0.42：仅尝试粘贴剪贴板图片（供主窗体 Ctrl+V 快捷键在任意焦点下调用；无图片时返回 false 交给编辑器正常粘贴文本）
            internal bool PasteClipboardImageOnly()
            {
                if (editor == null || editor.ReadOnly) return false;
                string imageUri = ClipboardImageDataUri();
                if (imageUri.Length == 0) return false;
                InsertClipboardImage(imageUri);
                return true;
            }

            internal void PasteClipboard()
            {
                if (editor == null || editor.ReadOnly) return;
                string imageUri = ClipboardImageDataUri();
                if (imageUri.Length > 0)
                {
                    InsertClipboardImage(imageUri);
                    return;
                }
                string text = "";
                try
                {
                    if (Clipboard.ContainsText(TextDataFormat.UnicodeText)) text = Clipboard.GetText(TextDataFormat.UnicodeText);
                    else if (Clipboard.ContainsText()) text = Clipboard.GetText();
                }
                catch { text = ""; }
                if (text.Length > 0)
                {
                    // v3.0.44：用 SelectedText 插入纯文本（比 RichTextBox.Paste(DataFormat) 在 ShortcutsEnabled=false 下更可靠）；
                    // 插入后立即做网址识别，粘贴进来的网址可直接点击打开
                    int before = editor.TextLength;
                    try { editor.SelectedText = text; }
                    catch { try { editor.Paste(); } catch { } }
                    if (editor.TextLength != before)
                    {
                        SetDirty(true);
                        ApplyLinkFormatting();
                    }
                    editor.Focus();
                    return;
                }
                bool hasImage = false;
                try { hasImage = Clipboard.ContainsImage(); } catch { hasImage = false; }
                if (hasImage)
                {
                    int before = editor.TextLength;
                    try { editor.Paste(); } catch { }
                    if (editor.TextLength != before) SetDirty(true);
                    editor.Focus();
                    return;
                }
                owner.ShowNotice(owner, "粘贴", "剪贴板中没有可粘贴的文字或图片。若要粘贴图片，请先截图或右键复制图片，再回到笔记编辑区按 Ctrl+V。");
                editor.Focus();
            }

            internal void PastePlainText()
            {
                if (editor == null || editor.ReadOnly) return;
                bool hasText = false;
                try { hasText = Clipboard.ContainsText(); } catch { hasText = false; }
                if (!hasText)
                {
                    owner.ShowNotice(owner, "粘贴为纯文本", "剪贴板中没有可粘贴的文字。");
                    return;
                }
                try
                {
                    string text = Clipboard.GetText(TextDataFormat.UnicodeText);
                    if (String.IsNullOrEmpty(text)) text = Clipboard.GetText();
                    if (String.IsNullOrEmpty(text)) return;
                    editor.SelectedText = text;
                    SetDirty(true);
                    editor.Focus();
                }
                catch (Exception ex)
                {
                    owner.ShowNotice(owner, "粘贴为纯文本失败", ex.Message);
                }
            }

            internal void SelectAllText()
            {
                editor.Focus();
                editor.SelectAll();
            }

            internal void UndoEdit()
            {
                if (editor.CanUndo) editor.Undo();
                editor.Focus();
            }

            internal void RedoEdit()
            {
                if (editor.CanRedo) editor.Redo();
                editor.Focus();
            }
        }
    }
}
