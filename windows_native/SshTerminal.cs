using System;
using System.Collections;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // 剪贴板读写重试：剪贴板被其他程序短暂占用时重试，避免一次失败就静默丢内容。
    internal static class SshClipboard
    {
        internal static bool TrySetText(string text)
        {
            for (int i = 0; i < 6; i++)
            {
                try { Clipboard.SetText(text ?? ""); return true; }
                catch { try { System.Threading.Thread.Sleep(25); } catch { } }
            }
            return false;
        }
        internal static string TryGetText()
        {
            for (int i = 0; i < 6; i++)
            {
                try { return Clipboard.ContainsText() ? (Clipboard.GetText() ?? "") : null; }
                catch { try { System.Threading.Thread.Sleep(25); } catch { } }
            }
            return null;
        }
    }

    // SSH AI 执行结果的 RTF 排版：任务角色标签 + 步骤徽标/命令代码块/输出代码块 + 最终回答 Markdown 渲染。
    internal static class SshAiTranscript
    {
        internal static string UserBlock(string text)
        {
            // v3.0.55：参考 AI 诊断对话，用户任务改为右对齐浅绿气泡
            return Rtf.UserMessage(text ?? "");
        }
        internal static string AssistantHead(string model)
        {
            string name = "Windows AI助手";
            string tail = String.IsNullOrWhiteSpace(model) ? "" : "  " + Rtf.Span("· " + model.Trim(), 2);
            return Rtf.Para(Rtf.Span(name, 3, true) + tail, 22, 45, 120, 0, 0, 0, 280);
        }
        // v3.0.36：SSH AI 结果与对话统一为类 Codex 简洁文档排版——普通背景 + 步骤行 + 浅灰代码块 + Markdown 回答，
        // 不再为整段铺白色卡片底纹（v3.0.34 卡片化样式已替换）。
        private static string CodeBlock(string text, int color, int background, int size)
        {
            return @"\pard\li160\ri160\sa50\sb15\sl250\slmult1\f1\fs" + size + @"\cf" + color + @"\highlight" + background + @"\b0 " + Rtf.Escape(text ?? "") + @"\highlight0\cf18\f0\par ";
        }
        internal static string CardGap()
        {
            return "";
        }
        internal static string StepBlock(int index, Dictionary<string, object> st)
        {
            st = st ?? new Dictionary<string, object>();
            string cmd = J.Str(st, "command", J.Str(st, "tool"));
            long ms = 0;
            try
            {
                object raw = J.Get(st, "duration_ms");
                if (raw != null) ms = Convert.ToInt64(raw, CultureInfo.InvariantCulture);
            }
            catch { ms = 0; }
            bool ok = J.Bool(st, "ok", false), blocked = J.Bool(st, "blocked", false), timedOut = J.Bool(st, "timed_out", false);
            string status = blocked ? "已拦截" : (ok ? "成功" : ("失败" + (timedOut ? "·超时" : "")));
            int statusColor = blocked ? 7 : (ok ? 3 : 11), statusBg = blocked ? 12 : (ok ? 4 : 15);
            string header = Rtf.Chip("步骤 " + index.ToString(CultureInfo.InvariantCulture), 2, 6) + " " + Rtf.Chip(status, statusColor, statusBg);
            if (ms > 0) header += "  " + Rtf.Span((ms / 1000.0).ToString("0.00", CultureInfo.InvariantCulture) + "s", 2);
            var sb = new StringBuilder();
            sb.Append(Rtf.Para(header, 19, 35, 110, 0, 0, 0, 250));
            sb.Append(CodeBlock("$ " + cmd, ok || blocked ? 18 : 11, ok || blocked ? 6 : 15, 19));
            string output = J.Str(st, "output", J.Str(st, "error"));
            if (output.Length > 900) output = output.Substring(0, 900) + "…";
            if (output.Length > 0)
                sb.Append(CodeBlock(output, !ok && !blocked ? 11 : 18, !ok && !blocked ? 15 : 6, 18));
            return sb.ToString();
        }
        internal static string StepRunningBlock(int index, string tool, string command, string output)
        {
            string cmd = String.IsNullOrEmpty(command) ? (tool ?? "") : command;
            string header = Rtf.Chip("步骤 " + index.ToString(CultureInfo.InvariantCulture), 2, 6) + " " + Rtf.Chip("执行中", 13, 14);
            var sb = new StringBuilder();
            sb.Append(Rtf.Para(header, 19, 35, 110, 0, 0, 0, 250));
            sb.Append(CodeBlock("$ " + cmd, 18, 6, 19));
            string live = output ?? "";
            if (live.Length > 1200) live = "…" + live.Substring(live.Length - 1200);
            if (live.Length > 0) sb.Append(CodeBlock(live, 18, 6, 18));
            return sb.ToString();
        }
        internal static string AnswerBlock(string answer, int widthTwips)
        {
            string sb = Rtf.Para(Rtf.Chip("AI 回答", 3, 4), 19, 25, 85, 0, 0, 0, 255);
            string value = answer ?? "";
            if (value.Trim().Length == 0)
                return sb + Rtf.Para(Rtf.Span("（模型未返回文字回答，请查看上方命令输出）", 2), 18, 80, 20, 0, 0, 0, 275);
            return sb + Rtf.Markdown(value, widthTwips, true);
        }
        internal static string PreambleBlock(string text)
        {
            return Rtf.PreambleCard(text);
        }
        internal static string ErrorBlock(string error)
        {
            return Rtf.Para(Rtf.Chip("失败", 11, 15) + " " + Rtf.Span(error ?? "模型未返回结果", 11, true), 20, 90, 55, 0, 0, 0, 275);
        }
        internal static string CancelledBlock()
        {
            return Rtf.Para(Rtf.Chip("已停止", 7, 12) + " " + Rtf.Span("任务已取消", 2), 20, 90, 55, 0, 0, 0, 275);
        }
        internal static string Build(string userText, IEnumerable<Dictionary<string, object>> steps, string answer, string error, bool cancelled, int widthTwips)
        {
            var sb = new StringBuilder();
            sb.Append(UserBlock(userText));
            sb.Append(AssistantHead(""));
            int index = 0;
            if (steps != null) foreach (Dictionary<string, object> st in steps) { index++; sb.Append(StepBlock(index, st)); sb.Append(CardGap()); }
            if (cancelled) sb.Append(CancelledBlock());
            else if (!String.IsNullOrEmpty(error)) sb.Append(ErrorBlock(error));
            else sb.Append(AnswerBlock(answer, widthTwips));
            return sb.ToString();
        }

        /* ---------- v3.0.33：AI 执行结果导出为 Markdown（.md） ---------- */
        private static string MarkdownFence(string text, string lang)
        {
            string value = text ?? "";
            string fence = value.Contains("```") ? "````" : "```";
            return fence + lang + "\r\n" + value + "\r\n" + fence;
        }

        internal static string SafeHostPart(string host)
        {
            string h = (host ?? "").Trim();
            if (h.Length == 0) h = "ssh";
            var sb = new StringBuilder();
            foreach (char c in h) sb.Append(Char.IsLetterOrDigit(c) || c == '.' || c == '-' || c == '_' ? c : '_');
            string s = sb.ToString().Trim('_', '.');
            if (s.Length > 24) s = s.Substring(0, 24);
            return s.Length == 0 ? "ssh" : s;
        }

        internal static string ExportFileName(string host)
        {
            return "AI执行结果-" + SafeHostPart(host) + "-" + DateTime.Now.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture) + ".md";
        }

        internal static string BuildMarkdown(string task, IEnumerable<Dictionary<string, object>> steps, string answer, string error,
            bool cancelled, int durationMs, string host, string time)
        {
            var sb = new StringBuilder();
            sb.AppendLine("# SSH AI 执行结果").AppendLine();
            sb.AppendLine("- 任务：" + (task ?? "").Replace("\r\n", " ").Replace('\n', ' ').Trim());
            if (!String.IsNullOrEmpty(host)) sb.AppendLine("- 主机：" + host);
            if (!String.IsNullOrEmpty(time)) sb.AppendLine("- 时间：" + time);
            string status = cancelled ? "已停止" : (!String.IsNullOrEmpty(error) ? "失败" : "完成");
            sb.AppendLine("- 状态：" + status);
            if (durationMs > 0) sb.AppendLine("- 耗时：" + (durationMs / 1000.0).ToString("0.00", CultureInfo.InvariantCulture) + "s");
            int index = 0;
            if (steps != null)
            {
                foreach (Dictionary<string, object> raw in steps)
                {
                    index++;
                    Dictionary<string, object> st = raw ?? new Dictionary<string, object>();
                    string cmd = J.Str(st, "command", J.Str(st, "tool"));
                    long ms = 0;
                    try { object v = J.Get(st, "duration_ms"); if (v != null) ms = Convert.ToInt64(v, CultureInfo.InvariantCulture); }
                    catch { ms = 0; }
                    bool ok = J.Bool(st, "ok", false), blocked = J.Bool(st, "blocked", false), timedOut = J.Bool(st, "timed_out", false);
                    string statusText = blocked ? "已拦截" : (ok ? "成功" : ("失败" + (timedOut ? "·超时" : "")));
                    sb.AppendLine().AppendLine("## 步骤 " + index.ToString(CultureInfo.InvariantCulture) + " · " + statusText +
                        (ms > 0 ? "（" + (ms / 1000.0).ToString("0.00", CultureInfo.InvariantCulture) + "s）" : "")).AppendLine();
                    sb.AppendLine("命令：").AppendLine().AppendLine(MarkdownFence("$ " + cmd, "powershell")).AppendLine();
                    string output = J.Str(st, "output", J.Str(st, "error"));
                    if (output.Length > 0) sb.AppendLine("输出：").AppendLine().AppendLine(MarkdownFence(output, "text")).AppendLine();
                }
            }
            if (cancelled) sb.AppendLine("## 状态").AppendLine().AppendLine("已停止：任务已取消").AppendLine();
            else if (!String.IsNullOrEmpty(error)) sb.AppendLine("## 错误").AppendLine().AppendLine(error).AppendLine();
            else sb.AppendLine("## AI 回答").AppendLine().AppendLine(String.IsNullOrWhiteSpace(answer) ? "（模型未返回文字回答，请查看上方命令输出）" : answer).AppendLine();
            return sb.ToString().Replace("\r\n", "\n").Replace("\n", "\r\n");
        }
    }

    // SSH 左侧主机列表：分组可折叠 + 主机卡片 + 圆角右键菜单（添加主机 / 新建分组 / 重命名 / 删除 / 连接 / 编辑）+ 细滚动条。
    internal sealed class SshHostList : Control
    {
        private sealed class Row
        {
            internal bool Group, ConfigGroup, NoGroup, Collapsed, Config;
            internal string GroupName = "", Title = "", Sub = "", Note = "", Key = "";
            internal bool Connected, AiBusy;
            internal Dictionary<string, object> Item;
        }
        private readonly List<Row> rows = new List<Row>();
        private readonly HashSet<string> collapsed = new HashSet<string>();
        private readonly Dictionary<string, bool> connectedKeys = new Dictionary<string, bool>();
        private readonly Dictionary<string, bool> aiBusyKeys = new Dictionary<string, bool>();
        private readonly SlimScrollBar bar = new SlimScrollBar { Dock = DockStyle.Right, Width = 12, BackColor = Color.White, AccessibleName = "SSH 主机列表滚动条" };
        private RoundedMenuForm hostMenu;
        private List<Dictionary<string, object>> saved = new List<Dictionary<string, object>>();
        private List<string> groups = new List<string>();
        private List<Dictionary<string, object>> configHosts = new List<Dictionary<string, object>>();
        private int hoverRow = -1;
        private const int GroupH = 30, HostH = 58, Gap = 4, Pad = 4;
        private const string ConfigGroupName = "~/.ssh/config（本机）";
        private const string UngroupedName = "未分组";

        internal event Action<Dictionary<string, object>, bool> HostActivated; // item, isConfig
        internal event Action<string> AddHostRequested;                        // group name ("" = ungrouped)
        internal event Action<string> EditHostRequested;                       // connection id
        internal event Action<string> DeleteHostRequested;                     // connection id
        internal event Action AddGroupRequested;
        internal event Action<string> RenameGroupRequested;
        internal event Action<string> DeleteGroupRequested;

        internal SshHostList()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.Selectable, true);
            BackColor = Theme.White; TabStop = true; AccessibleName = "SSH 主机列表";
            Controls.Add(bar);
            bar.ValueChanged += delegate { Invalidate(); };
            bar.Visible = false;
        }
        internal int RowCount { get { return rows.Count; } }
        internal void SetData(List<Dictionary<string, object>> savedItems, List<string> groupNames, List<Dictionary<string, object>> cfgHosts)
        {
            saved = savedItems ?? new List<Dictionary<string, object>>();
            groups = groupNames ?? new List<string>();
            configHosts = cfgHosts ?? new List<Dictionary<string, object>>();
            BuildRows();
        }
        private static string TargetOf(Dictionary<string, object> c)
        {
            string user = J.Str(c, "user");
            string host = J.Str(c, "host", J.Str(c, "alias"));
            int port = J.Int(c, "port", 22);
            return (user.Length > 0 ? user + "@" : "") + host + (port != 22 && port > 0 ? ":" + port.ToString(CultureInfo.InvariantCulture) : "");
        }
        private static string GroupKey(Row r) { return r.ConfigGroup ? "\u0001cfg" : (r.NoGroup ? "\u0001none" : "g:" + r.GroupName); }
        private Row MakeGroup(string name, bool noGroup, bool cfgGroup)
        {
            var r = new Row { Group = true, GroupName = name, NoGroup = noGroup, ConfigGroup = cfgGroup };
            r.Collapsed = collapsed.Contains(GroupKey(r));
            return r;
        }
        private static string KeyOf(Dictionary<string, object> c, bool cfg)
        {
            c = c ?? new Dictionary<string, object>();
            string port = J.Int(c, "port", 22).ToString(CultureInfo.InvariantCulture);
            if (cfg) return "config:" + J.Str(c, "alias", J.Str(c, "label", J.Str(c, "host"))) + ":" + J.Str(c, "user") + ":" + port;
            string id = J.Str(c, "id");
            return "saved:" + (id.Length > 0 ? id : J.Str(c, "host") + ":" + port + ":" + J.Str(c, "user"));
        }
        private static Row MakeHost(Dictionary<string, object> c, bool cfg)
        {
            string target = TargetOf(c);
            string title = cfg ? J.Str(c, "label", J.Str(c, "alias", J.Str(c, "host"))) : J.Str(c, "name", target);
            return new Row
            {
                Item = c, Config = cfg, Title = title.Length > 0 ? title : target, Key = KeyOf(c, cfg),
                Sub = cfg ? "~/.ssh/config · " + target : target,
                Note = cfg ? J.Str(c, "subtitle") : J.Str(c, "note")
            };
        }
        // v3.0.57：左侧主机卡片仅对存活会话显示「已连接」徽标（未连接不显示任何状态）
        private void ApplyRowStates()
        {
            foreach (Row r in rows)
            {
                if (r.Group) continue;
                r.Connected = r.Key.Length > 0 && connectedKeys.ContainsKey(r.Key);
                r.AiBusy = r.Key.Length > 0 && aiBusyKeys.ContainsKey(r.Key);
            }
        }
        internal void SetStates(Dictionary<string, bool> connected, Dictionary<string, bool> aiBusy)
        {
            connectedKeys.Clear(); aiBusyKeys.Clear();
            if (connected != null) foreach (var kv in connected) if (kv.Value) connectedKeys[kv.Key] = true;
            if (aiBusy != null) foreach (var kv in aiBusy) if (kv.Value) aiBusyKeys[kv.Key] = true;
            ApplyRowStates();
            Invalidate();
        }
        internal bool ConnectedForTest(string title)
        {
            int idx = FindRow(title);
            return idx >= 0 && rows[idx].Connected;
        }
        internal string KeyForTitleForTest(string title)
        {
            int idx = FindRow(title);
            return idx >= 0 ? rows[idx].Key : "";
        }
        private int CountInGroup(Row r)
        {
            if (r.ConfigGroup) return configHosts.Count;
            int n = 0;
            foreach (var c in saved)
            {
                string g = J.Str(c, "group").Trim();
                if (r.NoGroup ? g.Length == 0 : g == r.GroupName) n++;
            }
            return n;
        }
        private void BuildRows()
        {
            rows.Clear();
            var ordered = new List<string>();
            foreach (string g0 in groups) { string g = (g0 ?? "").Trim(); if (g.Length > 0 && !ordered.Contains(g)) ordered.Add(g); }
            foreach (var c in saved) { string g = J.Str(c, "group").Trim(); if (g.Length > 0 && !ordered.Contains(g)) ordered.Add(g); }
            bool hasUngrouped = saved.Any(c => J.Str(c, "group").Trim().Length == 0);
            if (ordered.Count == 0 && hasUngrouped)
            {
                foreach (var c in saved) rows.Add(MakeHost(c, false));
            }
            else
            {
                foreach (string g in ordered)
                {
                    Row gr = MakeGroup(g, false, false); rows.Add(gr);
                    if (!gr.Collapsed) foreach (var c in saved) if (J.Str(c, "group").Trim() == g) rows.Add(MakeHost(c, false));
                }
                if (hasUngrouped)
                {
                    Row gr = MakeGroup(UngroupedName, true, false); rows.Add(gr);
                    if (!gr.Collapsed) foreach (var c in saved) if (J.Str(c, "group").Trim().Length == 0) rows.Add(MakeHost(c, false));
                }
            }
            if (configHosts.Count > 0)
            {
                Row cg = MakeGroup(ConfigGroupName, false, true); rows.Add(cg);
                if (!cg.Collapsed) foreach (var c in configHosts) rows.Add(MakeHost(c, true));
            }
            ApplyRowStates();
            UpdateScroll();
            Invalidate();
        }
        private int TotalHeight()
        {
            int total = Pad * 2;
            foreach (var r in rows) total += (r.Group ? GroupH : HostH) + Gap;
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
            var tops = new int[rows.Count]; int y = Pad - bar.Value;
            for (int i = 0; i < rows.Count; i++) { tops[i] = y; y += (rows[i].Group ? GroupH : HostH) + Gap; }
            return tops;
        }
        private int RowAt(int y)
        {
            int[] tops = RowTops();
            for (int i = 0; i < rows.Count; i++)
            {
                int h = rows[i].Group ? GroupH : HostH;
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
            if (r.Group)
            {
                string key = GroupKey(r);
                if (!collapsed.Remove(key)) collapsed.Add(key);
                BuildRows();
            }
            else if (HostActivated != null) HostActivated(r.Item, r.Config);
        }
        // 测试辅助：按行返回当前显示文本（组名或主机标题），便于回归校验分组与主机卡片。
        internal string[] RowTexts()
        {
            var list = new List<string>();
            foreach (var r in rows) list.Add(r.Group ? (r.ConfigGroup ? ConfigGroupName : (r.NoGroup ? UngroupedName : r.GroupName)) : r.Title);
            return list.ToArray();
        }
        internal int FindRow(string text)
        {
            for (int i = 0; i < rows.Count; i++)
            {
                Row r = rows[i];
                string t = r.Group ? (r.ConfigGroup ? ConfigGroupName : (r.NoGroup ? UngroupedName : r.GroupName)) : r.Title;
                if (t == text) return i;
            }
            return -1;
        }
        // 测试辅助：返回右键菜单项文字（idx=-1 表示空白区域）。
        internal string[] MenuTexts(int idx)
        {
            var texts = new List<string>();
            foreach (RoundedMenuItem it in BuildMenuItems(idx)) if (!it.Separator) texts.Add(it.Text ?? "");
            return texts.ToArray();
        }
        // 测试辅助：返回右键菜单项图标名称（与 MenuTexts 一一对应）。
        internal string[] MenuIcons(int idx)
        {
            var icons = new List<string>();
            foreach (RoundedMenuItem it in BuildMenuItems(idx)) if (!it.Separator) icons.Add(it.Icon ?? "");
            return icons.ToArray();
        }
        internal bool MenuRoundedStyle { get { return EnsureMenu() is RoundedMenuForm; } }
        // 测试辅助：模拟折叠/展开指定分组行。
        internal void ToggleGroupRow(int idx)
        {
            if (idx < 0 || idx >= rows.Count || !rows[idx].Group) return;
            string key = GroupKey(rows[idx]);
            if (!collapsed.Remove(key)) collapsed.Add(key);
            BuildRows();
        }
        private List<RoundedMenuItem> BuildMenuItems(int idx)
        {
            var entries = new List<RoundedMenuItem>();
            if (idx < 0 || idx >= rows.Count)
            {
                entries.Add(new RoundedMenuItem("添加主机", "add", delegate { if (AddHostRequested != null) AddHostRequested(""); }, false, false));
                entries.Add(new RoundedMenuItem("新建分组", "folder-plus", delegate { if (AddGroupRequested != null) AddGroupRequested(); }, false, false));
                return entries;
            }
            Row r = rows[idx];
            if (r.Group)
            {
                if (r.ConfigGroup)
                {
                    entries.Add(new RoundedMenuItem("添加主机", "add", delegate { if (AddHostRequested != null) AddHostRequested(""); }, false, false));
                }
                else if (r.NoGroup)
                {
                    entries.Add(new RoundedMenuItem("添加主机", "add", delegate { if (AddHostRequested != null) AddHostRequested(""); }, false, false));
                    entries.Add(new RoundedMenuItem("新建分组", "folder-plus", delegate { if (AddGroupRequested != null) AddGroupRequested(); }, false, false));
                }
                else
                {
                    string gn = r.GroupName;
                    entries.Add(new RoundedMenuItem("在此分组添加主机", "folder-plus", delegate { if (AddHostRequested != null) AddHostRequested(gn); }, false, false));
                    entries.Add(new RoundedMenuItem("重命名分组", "rename", delegate { if (RenameGroupRequested != null) RenameGroupRequested(gn); }, false, false));
                    entries.Add(RoundedMenuItem.Sep());
                    entries.Add(new RoundedMenuItem("删除分组", "delete", delegate { if (DeleteGroupRequested != null) DeleteGroupRequested(gn); }, true, false));
                }
            }
            else if (r.Config)
            {
                Dictionary<string, object> item = r.Item;
                entries.Add(new RoundedMenuItem("连接", "connect", delegate { if (HostActivated != null) HostActivated(item, true); }, false, false));
            }
            else
            {
                Dictionary<string, object> item = r.Item;
                string id = J.Str(item, "id");
                entries.Add(new RoundedMenuItem("连接", "connect", delegate { if (HostActivated != null) HostActivated(item, false); }, false, false));
                entries.Add(new RoundedMenuItem("编辑主机", "edit", delegate { if (EditHostRequested != null) EditHostRequested(id); }, false, false));
                entries.Add(RoundedMenuItem.Sep());
                entries.Add(new RoundedMenuItem("删除主机", "delete", delegate { if (DeleteHostRequested != null) DeleteHostRequested(id); }, true, false));
            }
            return entries;
        }
        private RoundedMenuForm EnsureMenu()
        {
            if (hostMenu == null || hostMenu.IsDisposed)
            {
                // 菜单由控件持有并复用；隐藏时只清空项不释放窗口，随控件 Dispose 一起释放。
                var menu = new RoundedMenuForm();
                menu.FormClosed += delegate { if (ReferenceEquals(hostMenu, menu)) hostMenu = null; };
                hostMenu = menu;
            }
            return hostMenu;
        }
        private static void ClearMenuItems(RoundedMenuForm menu)
        {
            try { menu.ClearItems(); } catch { }
        }
        private void ShowMenu(int idx, Point at)
        {
            if (IsDisposed || Disposing || !IsHandleCreated) return;
            RoundedMenuForm menu = EnsureMenu();
            if (menu.Visible) { CloseMenu(); return; }
            List<RoundedMenuItem> entries = BuildMenuItems(idx);
            if (entries.Count == 0) return;
            ClearMenuItems(menu);
            menu.SetItems(entries);
            try { menu.ShowAt(FindForm(), PointToScreen(at)); }
            catch (ObjectDisposedException) { return; }
            catch (InvalidOperationException) { return; }
            Invalidate();
        }
        private void CloseMenu()
        {
            try { if (hostMenu != null && !hostMenu.IsDisposed && hostMenu.Visible) hostMenu.HideMenu(); } catch { }
        }
        // 测试辅助：真实展开/收起右键菜单（连续调用两次即打开后收起），验证圆角菜单复用不会抛出异常。
        internal bool MenuShowing { get { return hostMenu != null && !hostMenu.IsDisposed && hostMenu.Visible; } }
        internal void ShowMenuForTest(int idx) { ShowMenu(idx, new Point(40, 40)); }
        protected override void Dispose(bool disposing)
        {
            if (disposing && hostMenu != null)
            {
                RoundedMenuForm old = hostMenu;
                hostMenu = null;
                try { if (!old.IsDisposed) { old.HideMenu(); old.Dispose(); } } catch { }
            }
            base.Dispose(disposing);
        }
        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(BackColor);
            if (rows.Count == 0)
            {
                using (var brush = new SolidBrush(Theme.Muted))
                    g.DrawString("还没有主机。\r\n右键此处可添加主机或新建分组，\r\n也可点击右上角「主机管理」新增。", Theme.Small, brush,
                        new RectangleF(Pad + 8, Pad + 12, Math.Max(60, ContentWidth - 24), Math.Max(60, Height - 24)));
                return;
            }
            int[] tops = RowTops();
            float s = Math.Max(1f, e.Graphics.DpiX / 96f);
            int w = ContentWidth;
            for (int i = 0; i < rows.Count; i++)
            {
                Row r = rows[i]; int y = tops[i]; int h = r.Group ? GroupH : HostH;
                if (y > Height || y + h < 0) continue;
                if (r.Group)
                {
                    var rowRect = new RectangleF(Pad, y, Math.Max(10, w - Pad - 2), GroupH - 2);
                    if (i == hoverRow)
                    {
                        using (var path = Shapes.Round(rowRect, 8f)) using (var br = new SolidBrush(Color.FromArgb(245, 249, 247))) g.FillPath(br, path);
                    }
                    float cx = rowRect.X + 10f * s, cy = y + GroupH / 2f - 1f;
                    using (var pen = new Pen(r.ConfigGroup ? Color.FromArgb(56, 142, 96) : Theme.Muted, 1.5f * s))
                    {
                        pen.StartCap = pen.EndCap = LineCap.Round;
                        if (r.Collapsed) g.DrawLines(pen, new[] { new PointF(cx - 2.4f * s, cy - 4.4f * s), new PointF(cx + 2.4f * s, cy), new PointF(cx - 2.4f * s, cy + 4.4f * s) });
                        else g.DrawLines(pen, new[] { new PointF(cx - 4.4f * s, cy - 2.4f * s), new PointF(cx, cy + 2.4f * s), new PointF(cx + 4.4f * s, cy - 2.4f * s) });
                    }
                    string count = CountInGroup(r).ToString(CultureInfo.InvariantCulture);
                    TextRenderer.DrawText(g, r.GroupName, Theme.Small, new Rectangle((int)(rowRect.X + 21f * s), y, Math.Max(20, (int)rowRect.Width - 58), GroupH - 2),
                        r.ConfigGroup ? Color.FromArgb(46, 125, 84) : Theme.Muted,
                        TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                    TextRenderer.DrawText(g, count, Theme.Small, new Rectangle((int)(rowRect.Right - 34), y, 30, GroupH - 2), Theme.Muted,
                        TextFormatFlags.Right | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                    continue;
                }
                RectangleF card = new RectangleF(Pad, y, Math.Max(20, w - Pad - 2), HostH - 2);
                bool hovered = i == hoverRow;
                using (var path = Shapes.Round(card, 9f))
                using (var br = new SolidBrush(hovered ? Color.FromArgb(244, 250, 246) : Theme.White))
                using (var pen = new Pen(hovered ? Color.FromArgb(140, 192, 162) : Theme.Border))
                {
                    g.FillPath(br, path); g.DrawPath(pen, path);
                }
                float tx = card.X + 10f * s, tw = Math.Max(20, card.Width - 20f * s);
                if (r.Connected)
                {
                    string badge = "已连接";
                    Size badgeSize = TextRenderer.MeasureText(badge, Theme.SmallBold, new Size(200, 20), TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                    int badgeW = badgeSize.Width + 18;
                    RectangleF pill = new RectangleF(card.Right - 10f * s - badgeW, y + 6f * s, badgeW, 19f * s);
                    using (var path = Shapes.Round(pill, 9.5f * s))
                    using (var br = new SolidBrush(Theme.SuccessBg))
                    using (var pen = new Pen(Theme.SuccessBorder, 1f))
                    { g.FillPath(br, path); g.DrawPath(pen, path); }
                    TextRenderer.DrawText(g, badge, Theme.SmallBold, new Rectangle((int)pill.X, (int)pill.Y, (int)pill.Width, (int)pill.Height), Theme.SuccessText,
                        TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                    tw = Math.Max(20, card.Width - 20f * s - badgeW - 6f * s);
                }
                TextRenderer.DrawText(g, r.Title, Theme.Bold, new Rectangle((int)tx, y + 5, (int)tw, 20), Theme.Ink,
                    TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                TextRenderer.DrawText(g, r.Sub, Theme.Small, new Rectangle((int)tx, y + 25, (int)tw, 17), Theme.Muted,
                    TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                if (r.Note.Length > 0)
                    TextRenderer.DrawText(g, r.Note, Theme.Small, new Rectangle((int)tx, y + 41, (int)tw, 15), Color.FromArgb(145, 160, 153),
                        TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
            }
        }
    }

    // v3.0.57：SSH 终端与下方 AI 执行窗口之间的自绘上下拖动分隔条。
    internal sealed class SshAiSplitter : Control
    {
        private bool dragging;
        private int startY;
        internal event Action DragStarted;
        internal event Action<int> DragMoved;
        internal event Action DragEnded;
        internal SshAiSplitter()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            Cursor = Cursors.HSplit; TabStop = false; AccessibleName = "调整终端与 AI 执行窗口高度";
        }
        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            Graphics g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(Parent != null ? Parent.BackColor : Theme.Background);
            float w = Math.Min(58f, Math.Max(10f, Width - 12f));
            using (var br = new SolidBrush(dragging ? Theme.Green : Theme.Border))
            using (var path = Shapes.Round(new RectangleF((Width - w) / 2f, Math.Max(1f, Height / 2f - 2f), w, 4f), 2f))
                g.FillPath(br, path);
        }
        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if (e.Button != MouseButtons.Left) return;
            dragging = true; startY = PointToScreen(e.Location).Y;
            if (DragStarted != null) DragStarted();
            Capture = true; Invalidate();
        }
        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            if (!dragging) return;
            int dy = PointToScreen(e.Location).Y - startY;
            if (DragMoved != null) DragMoved(dy);
        }
        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            if (!dragging) return;
            dragging = false; Capture = false; Invalidate();
            if (DragEnded != null) DragEnded();
        }
        internal void SimulateDragForTest(int dy)
        {
            if (DragStarted != null) DragStarted();
            if (DragMoved != null) DragMoved(dy);
            if (DragEnded != null) DragEnded();
        }
    }

    // SSH 终端自绘视图：按服务端 VT 屏幕快照（runs）用 GDI 绘制，支持回滚历史、光标与完整键盘输入映射。
    internal sealed class SshTerminalView : Control
    {
        private readonly List<List<object[]>> history = new List<List<object[]>>();
        private List<List<object[]>> lines = new List<List<object[]>>();
        private Font termFont = new Font("Consolas", 10.5F);
        private Font termBold = new Font("Consolas", 10.5F, FontStyle.Bold);
        private float termFontPt = 10.5F;
        private const int MaxDisplayHistory = 1000, PadPx = 8;
        private static readonly Color TermBg = Color.FromArgb(11, 18, 32);
        private static readonly Color TermFg = Color.FromArgb(219, 231, 243);
        private static readonly Color SelBg = Color.FromArgb(38, 69, 107);
        private int cursorRow, cursorCol, scrollBack, fitCols = 100, fitRows = 30;
        private bool cursorVisible = true;
        private readonly SlimScrollBar vbar = new SlimScrollBar { Dark = true, BackColor = TermBg, ThumbColor = Color.FromArgb(255, 53, 73, 99), ThumbHoverColor = Color.FromArgb(255, 86, 115, 152) };
        private bool syncingBar;
        private int selLine0 = -1, selCol0, selLine1 = -1, selCol1;
        private bool selDragging;

        internal bool Connected;
        internal event Action<string> SendData;
        internal event Action CopyRequested, PasteRequested, SizeChangedByUser;
        // v3.0.50：把本地文件/文件夹直接拖入终端画面即可上传到当前 SSH 主机（家目录）。
        internal event Action<string[]> FilesDropped;
        internal int FitCols { get { return fitCols; } }
        internal int FitRows { get { return fitRows; } }
        internal float TerminalFontPt { get { return termFontPt; } }
        internal SlimScrollBar ScrollBar { get { return vbar; } }

        internal SshTerminalView()
        {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw | ControlStyles.Selectable, true);
            BackColor = TermBg;
            TabStop = true;
            Cursor = Cursors.IBeam;
            AccessibleName = "SSH 终端画面";
            vbar.Dock = DockStyle.Right;
            vbar.Width = 12;
            vbar.Visible = false;
            vbar.TabStop = false;
            vbar.Minimum = 0;
            vbar.SmallChange = 1;
            vbar.LargeChange = 1;
            vbar.AccessibleName = "SSH 终端滚动条";
            vbar.ValueChanged += delegate
            {
                if (syncingBar) return;
                scrollBack = vbar.Value;
                Invalidate();
            };
            Controls.Add(vbar);
            AllowDrop = true;
            DragEnter += delegate(object s, DragEventArgs e)
            {
                e.Effect = (e.Data != null && e.Data.GetDataPresent(DataFormats.FileDrop)) ? DragDropEffects.Copy : DragDropEffects.None;
            };
            DragOver += delegate(object s, DragEventArgs e)
            {
                e.Effect = (e.Data != null && e.Data.GetDataPresent(DataFormats.FileDrop)) ? DragDropEffects.Copy : DragDropEffects.None;
            };
            DragDrop += delegate(object s, DragEventArgs e)
            {
                if (e.Data == null || !e.Data.GetDataPresent(DataFormats.FileDrop)) return;
                string[] paths = e.Data.GetData(DataFormats.FileDrop) as string[];
                if (paths == null || paths.Length == 0) return;
                e.Effect = DragDropEffects.Copy;
                if (FilesDropped != null) FilesDropped(paths);
            };
        }

        // 测试辅助：模拟把本地文件拖入终端（验证拖拽上传接线，不依赖真实 OLE 拖放）。
        internal void DropFilesForTest(string[] paths)
        {
            if (FilesDropped != null && paths != null && paths.Length > 0) FilesDropped(paths);
        }

        // IME 组合输入：把 WM_IME_CHAR 直接作为终端文本发送（中文输入法提交的字符）。
        protected override void WndProc(ref Message m)
        {
            if (m.Msg == 0x0286)
            {
                char ch = (char)(m.WParam.ToInt64() & 0xFFFF);
                if (ch >= ' ' && ch != '\x7f') { SendSeq(ch.ToString()); return; }
            }
            base.WndProc(ref m);
        }

        private int TextWidth { get { return Math.Max(40, ClientSize.Width - (vbar.Visible ? vbar.Width : 0)); } }
        private int VisibleRows { get { return Math.Max(1, (ClientSize.Height - PadPx * 2) / Math.Max(8, lineH)); } }
        private int TotalLines { get { return history.Count + lines.Count; } }

        /* 终端字号：font_size(10-20) 按约 0.8 比例换算为 pt 并重建 Consolas 字体。 */
        internal void SetTerminalFontSize(float fontSize)
        {
            float pt = Math.Max(8f, Math.Min(18f, fontSize * 0.8f));
            if (Math.Abs(pt - termFontPt) < 0.05f) return;
            termFontPt = pt;
            try { termFont.Dispose(); } catch { }
            try { termBold.Dispose(); } catch { }
            termFont = new Font("Consolas", pt, FontStyle.Regular);
            termBold = new Font("Consolas", pt, FontStyle.Bold);
            RecalcFit(true);
            UpdateScrollBar();
            Invalidate();
        }

        private void UpdateScrollBar()
        {
            int total = TotalLines;
            int visible = VisibleRows;
            int maxBack = Math.Max(0, total - visible);
            if (scrollBack > maxBack) scrollBack = maxBack;
            if (scrollBack < 0) scrollBack = 0;
            bool need = maxBack > 0;
            bool visChanged = vbar.Visible != need;
            syncingBar = true;
            try
            {
                vbar.Visible = need;
                vbar.Minimum = 0;
                vbar.Maximum = maxBack + visible - 1;
                vbar.LargeChange = visible;
                vbar.SmallChange = 1;
                int want = Math.Max(0, Math.Min(maxBack, scrollBack));
                if (vbar.Value != want) vbar.Value = want;
            }
            catch { }
            finally { syncingBar = false; }
            if (visChanged) RecalcFit(true);
        }

        private List<object[]> LineAt(int idx)
        {
            return idx < history.Count ? history[idx] : lines[idx - history.Count];
        }

        private int LineCells(int idx)
        {
            if (idx < 0 || idx >= TotalLines) return 0;
            return Cells(RunsText(LineAt(idx)));
        }

        private static string SliceCells(string text, int c0, int c1)
        {
            if (String.IsNullOrEmpty(text) || c1 <= c0) return "";
            var sb = new StringBuilder();
            int cell = 0;
            for (int i = 0; i < text.Length; i++)
            {
                char ch = text[i];
                if (ch == '\u200b' || ch == '\ufeff') continue;
                int w = IsWide(ch) ? 2 : 1;
                if (cell >= c0 && cell < c1) sb.Append(ch);
                cell += w;
                if (cell >= c1) break;
            }
            return sb.ToString();
        }

        internal bool HasSelection()
        {
            return selLine0 >= 0 && selLine1 >= 0 && (selLine0 != selLine1 || selCol0 != selCol1);
        }

        internal void ClearSelection()
        {
            selLine0 = -1;
            selLine1 = -1;
            selDragging = false;
        }

        internal string SelectedText()
        {
            if (!HasSelection()) return "";
            int l0 = selLine0, c0 = selCol0, l1 = selLine1, c1 = selCol1;
            if (l0 > l1 || (l0 == l1 && c0 > c1)) { int tl = l0; l0 = l1; l1 = tl; int tc = c0; c0 = c1; c1 = tc; }
            int total = TotalLines;
            if (l0 < 0) l0 = 0;
            if (l1 > total - 1) l1 = total - 1;
            if (l1 < l0) return "";
            var sb = new StringBuilder();
            for (int i = l0; i <= l1; i++)
            {
                string text = RunsText(LineAt(i));
                int cells = Cells(text);
                int from = i == l0 ? c0 : 0;
                int to = i == l1 ? c1 : cells;
                if (from < 0) from = 0;
                if (to > cells) to = cells;
                if (i > l0) sb.Append("\r\n");
                sb.Append(SliceCells(text, from, to).TrimEnd());
            }
            return sb.ToString();
        }

        internal bool CopySelection()
        {
            string text = SelectedText();
            if (text.Length == 0) return false;
            return SshClipboard.TrySetText(text);
        }

        private void SelPointFromMouse(int x, int y, bool anchor)
        {
            int total = TotalLines;
            if (total <= 0) return;
            int lh = Math.Max(8, lineH);
            int visible = VisibleRows;
            int end = total - scrollBack;
            int first = Math.Max(0, end - visible);
            int line = first + (y - PadPx) / lh;
            if (line < 0) line = 0;
            if (line > total - 1) line = total - 1;
            int col = (int)Math.Round((x - PadPx) / Math.Max(1f, cellW));
            if (col < 0) col = 0;
            int maxc = LineCells(line);
            if (col > maxc) col = maxc;
            if (anchor) { selLine0 = line; selCol0 = col; }
            selLine1 = line; selCol1 = col;
        }

        private static int RunInt(object value)
        {
            try { return Convert.ToInt32(value, CultureInfo.InvariantCulture); }
            catch { return 0; }
        }

        // 把接口返回的 runs（[[start, text, fg, bg, flags], ...]）转换为稳定的 object[] 列表
        internal static List<object[]> ConvRuns(object raw)
        {
            var result = new List<object[]>();
            var seq = raw as IEnumerable;
            if (seq == null || raw is string) return result;
            foreach (object item in seq)
            {
                var runSeq = item as IEnumerable;
                if (runSeq == null || item is string) continue;
                var vals = new List<object>();
                foreach (object v in runSeq) vals.Add(v);
                if (vals.Count >= 5) result.Add(vals.ToArray());
            }
            return result;
        }

        internal void ResetView()
        {
            history.Clear(); lines.Clear(); cursorRow = 0; cursorCol = 0; cursorVisible = false; scrollBack = 0;
            ClearSelection();
            UpdateScrollBar();
            Invalidate();
        }

        internal void ClearHistory()
        {
            history.Clear(); scrollBack = 0;
            ClearSelection();
            UpdateScrollBar();
            Invalidate();
        }

        internal void ApplyPayload(Dictionary<string, object> data)
        {
            Dictionary<string, object> scr = J.Map(data, "screen");
            bool reset = J.Bool(data, "reset", false);
            if (reset && scr.Count > 0)
            {
                history.Clear();
                foreach (var item in J.List(scr, "history")) history.Add(ConvRuns(J.Get(item, "runs")));
            }
            else
            {
                object scroll = J.Get(data, "scroll");
                var seq = scroll as IEnumerable;
                if (seq != null && !(scroll is string))
                {
                    foreach (object item in seq) history.Add(ConvRuns(item));
                }
            }
            if (history.Count > MaxDisplayHistory) history.RemoveRange(0, history.Count - MaxDisplayHistory);
            if (scr.Count > 0)
            {
                var next = new List<List<object[]>>();
                foreach (var ln in J.List(scr, "lines")) next.Add(ConvRuns(J.Get(ln, "runs")));
                lines = next;
                var cur = new List<int>();
                var curSeq = J.Get(scr, "cursor") as IEnumerable;
                if (curSeq != null && !(J.Get(scr, "cursor") is string)) foreach (object v in curSeq) cur.Add(RunInt(v));
                cursorRow = cur.Count > 0 ? cur[0] : 0;
                cursorCol = cur.Count > 1 ? cur[1] : 0;
                cursorVisible = J.Bool(scr, "cursor_visible", true);
            }
            int total = history.Count + lines.Count;
            if (scrollBack > total) scrollBack = total;
            UpdateScrollBar();
            Invalidate();
        }

        internal string PlainText()
        {
            var sb = new StringBuilder();
            for (int i = 0; i < history.Count; i++) { sb.Append(RunsText(history[i])); sb.Append("\r\n"); }
            for (int i = 0; i < lines.Count; i++) { sb.Append(RunsText(lines[i])); sb.Append("\r\n"); }
            return sb.ToString().TrimEnd('\r', '\n');
        }

        private static bool IsWide(char ch)
        {
            int cp = ch;
            return (cp >= 0x1100 && cp <= 0x115f) || (cp >= 0x2e80 && cp <= 0xa4cf) || (cp >= 0xac00 && cp <= 0xd7a3)
                || (cp >= 0xf900 && cp <= 0xfaff) || (cp >= 0xfe30 && cp <= 0xfe6f) || (cp >= 0xff00 && cp <= 0xff60)
                || (cp >= 0xffe0 && cp <= 0xffe6);
        }

        private static int Cells(string text)
        {
            if (String.IsNullOrEmpty(text)) return 0;
            int n = 0;
            for (int i = 0; i < text.Length; i++)
            {
                char ch = text[i];
                if (ch == '\u200b' || ch == '\ufeff') continue;
                if (Char.IsLowSurrogate(ch)) { n += 1; continue; }
                if (Char.IsHighSurrogate(ch)) { n += 2; continue; }
                n += IsWide(ch) ? 2 : 1;
            }
            return n;
        }

        private static string RunsText(List<object[]> runs)
        {
            if (runs == null) return "";
            var sb = new StringBuilder();
            int col = 0;
            for (int i = 0; i < runs.Count; i++)
            {
                object[] run = runs[i];
                if (run == null || run.Length < 2) continue;
                int start = RunInt(run[0]);
                string text = run[1] == null ? "" : Convert.ToString(run[1], CultureInfo.InvariantCulture);
                if (start > col) sb.Append(' ', Math.Min(240, start - col));
                sb.Append(text);
                col = start + Cells(text);
            }
            return sb.ToString().TrimEnd();
        }

        private static Color ParseColor(string value, Color fallback)
        {
            try
            {
                string v = (value ?? "").Trim();
                if (v.Length == 7 && v[0] == '#') return Color.FromArgb(Convert.ToInt32(v.Substring(1, 2), 16), Convert.ToInt32(v.Substring(3, 2), 16), Convert.ToInt32(v.Substring(5, 2), 16));
            }
            catch { }
            return fallback;
        }

        private void MeasureMetrics(Graphics g)
        {
            float w = 0;
            try { w = TextRenderer.MeasureText(g, "MMMMMMMMMMMMMMMMMMMM", termFont, new Size(4000, 100), TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix).Width / 20f; }
            catch { w = 0; }
            if (w < 4f) w = 7.6f;
            int lh = 16;
            try { lh = (int)Math.Ceiling(termFont.GetHeight(g)) + 1; } catch { lh = 16; }
            if (lh < 12) lh = 12;
            cellW = w; lineH = lh;
        }
        private float cellW = 7.6f;
        private int lineH = 18;

        private void RecalcFit(bool notify)
        {
            if (!IsHandleCreated || ClientSize.Width < 10 || ClientSize.Height < 10) return;
            using (Graphics g = CreateGraphics()) MeasureMetrics(g);
            int nc = Math.Max(20, Math.Min(240, (int)Math.Floor((TextWidth - PadPx * 2) / Math.Max(4f, cellW))));
            int nr = Math.Max(5, Math.Min(80, (int)Math.Floor((ClientSize.Height - PadPx * 2) / (float)lineH)));
            if (nc != fitCols || nr != fitRows)
            {
                fitCols = nc; fitRows = nr;
                if (notify && Connected && SizeChangedByUser != null) SizeChangedByUser();
            }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            RecalcFit(false);
            Invalidate();
        }

        protected override void OnResize(EventArgs e)
        {
            base.OnResize(e);
            RecalcFit(true);
            UpdateScrollBar();
            Invalidate();
        }

        protected override void OnGotFocus(EventArgs e) { base.OnGotFocus(e); Invalidate(); }
        protected override void OnLostFocus(EventArgs e) { base.OnLostFocus(e); Invalidate(); }

        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            Focus();
            if (e.Button == MouseButtons.Left && e.X < TextWidth)
            {
                ClearSelection();
                SelPointFromMouse(e.X, e.Y, true);
                selDragging = true;
                Capture = true;
                Invalidate();
            }
        }

        protected override void OnMouseMove(MouseEventArgs e)
        {
            base.OnMouseMove(e);
            if (selDragging)
            {
                SelPointFromMouse(e.X, e.Y, false);
                Invalidate();
            }
        }

        protected override void OnMouseUp(MouseEventArgs e)
        {
            base.OnMouseUp(e);
            if (selDragging)
            {
                selDragging = false;
                Capture = false;
                if (!HasSelection()) { selLine0 = -1; selLine1 = -1; }
                Invalidate();
            }
        }

        protected override void OnMouseWheel(MouseEventArgs e)
        {
            int total = history.Count + lines.Count;
            int lh = Math.Max(12, lineH);
            int visible = Math.Max(1, (ClientSize.Height - PadPx * 2) / lh);
            int maxBack = Math.Max(0, total - visible);
            int step = Math.Max(1, Math.Abs(e.Delta) / 120) * 3;
            scrollBack = Math.Max(0, Math.Min(maxBack, scrollBack + (e.Delta > 0 ? step : -step)));
            syncingBar = true;
            try { vbar.Value = Math.Min(vbar.Maximum, Math.Max(vbar.Minimum, scrollBack)); }
            catch { }
            finally { syncingBar = false; }
            Invalidate();
        }

        protected override bool IsInputKey(Keys keyData)
        {
            Keys k = keyData & Keys.KeyCode;
            if (k == Keys.Tab || k == Keys.Escape || k == Keys.Enter || k == Keys.Back || k == Keys.Delete || k == Keys.Insert
                || k == Keys.Up || k == Keys.Down || k == Keys.Left || k == Keys.Right || k == Keys.Home || k == Keys.End
                || k == Keys.PageUp || k == Keys.PageDown || (k >= Keys.F1 && k <= Keys.F12)) return true;
            return base.IsInputKey(keyData);
        }

        private static string PlainKeySequence(Keys k, bool shift)
        {
            if (k == Keys.Enter) return "\r";
            if (k == Keys.Back) return "\x7f";
            if (k == Keys.Tab) return shift ? "\x1b[Z" : "\t";
            if (k == Keys.Escape) return "\x1b";
            if (k == Keys.Up) return "\x1b[A";
            if (k == Keys.Down) return "\x1b[B";
            if (k == Keys.Right) return "\x1b[C";
            if (k == Keys.Left) return "\x1b[D";
            if (k == Keys.Home) return "\x1b[H";
            if (k == Keys.End) return "\x1b[F";
            if (k == Keys.PageUp) return "\x1b[5~";
            if (k == Keys.PageDown) return "\x1b[6~";
            if (k == Keys.Delete) return "\x1b[3~";
            if (k == Keys.Insert) return "\x1b[2~";
            if (k == Keys.F1) return "\x1bOP";
            if (k == Keys.F2) return "\x1bOQ";
            if (k == Keys.F3) return "\x1bOR";
            if (k == Keys.F4) return "\x1bOS";
            if (k == Keys.F5) return "\x1b[15~";
            if (k == Keys.F6) return "\x1b[17~";
            if (k == Keys.F7) return "\x1b[18~";
            if (k == Keys.F8) return "\x1b[19~";
            if (k == Keys.F9) return "\x1b[20~";
            if (k == Keys.F10) return "\x1b[21~";
            if (k == Keys.F11) return "\x1b[23~";
            if (k == Keys.F12) return "\x1b[24~";
            return null;
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (e.Handled) return;
            Keys k = e.KeyCode;
            if (scrollBack != 0 && k != Keys.PageUp && k != Keys.PageDown) scrollBack = 0;
            bool ctrl = e.Control && !e.Alt;
            if (ctrl && e.Shift && k == Keys.C) { e.Handled = true; e.SuppressKeyPress = true; if (CopyRequested != null) CopyRequested(); return; }
            if (ctrl && !e.Shift && k == Keys.C && HasSelection())
            {
                e.Handled = true; e.SuppressKeyPress = true;
                if (CopyRequested != null) CopyRequested(); else CopySelection();
                return;
            }
            if (ctrl && !e.Shift && k == Keys.Insert) { e.Handled = true; e.SuppressKeyPress = true; if (CopyRequested != null) CopyRequested(); return; }
            if ((ctrl && k == Keys.V) || (ctrl && e.Shift && k == Keys.Insert))
            {
                e.Handled = true; e.SuppressKeyPress = true;
                if (PasteRequested != null) PasteRequested();
                return;
            }
            if (ctrl)
            {
                e.Handled = true; e.SuppressKeyPress = true;
                if (e.Shift && k == Keys.Up) { SendSeq("\x1b[1;5A"); return; }
                if (e.Shift && k == Keys.Down) { SendSeq("\x1b[1;5B"); return; }
                if (e.Shift && k == Keys.Right) { SendSeq("\x1b[1;5C"); return; }
                if (e.Shift && k == Keys.Left) { SendSeq("\x1b[1;5D"); return; }
                string cseq = ControlSequence(k, e.Shift);
                if (cseq != null) { SendSeq(cseq); return; }
                return;
            }
            if (e.Alt && !e.Control)
            {
                string seqAlt = PlainKeySequence(k, e.Shift);
                if (seqAlt != null && k != Keys.Enter && k != Keys.Back && k != Keys.Tab && k != Keys.Escape)
                {
                    e.Handled = true; e.SuppressKeyPress = true;
                    SendSeq("\x1b" + seqAlt);
                    return;
                }
                string altLetter = AltSequence(k);
                if (altLetter != null)
                {
                    e.Handled = true; e.SuppressKeyPress = true;
                    SendSeq(altLetter);
                }
                return;
            }
            string seq = PlainKeySequence(k, e.Shift);
            if (seq != null)
            {
                e.Handled = true; e.SuppressKeyPress = true;
                SendSeq(seq);
            }
        }

        // v3.0.50：常用 Ctrl 快捷键组合映射（Ctrl+A 行首 / Ctrl+E 行尾 / Ctrl+U 删至行首 / Ctrl+K 删至行尾 /
        // Ctrl+W 删除前一词 / Ctrl+L 清屏 / Ctrl+R 反向搜索 / Ctrl+Z 挂起 / Ctrl+D 发送 EOF 等，三端一致）。
        private static string ControlSequence(Keys k, bool shift)
        {
            if (k >= Keys.A && k <= Keys.Z) return ((char)(k - Keys.A + 1)).ToString();
            if (k == Keys.Space) return "\0";
            if (k == Keys.D2) return "\0";
            if (k == Keys.D3) return "\x1b";
            if (k == Keys.D4) return "\x1c";
            if (k == Keys.D5) return "\x1d";
            if (k == Keys.D6) return "\x1e";
            if (k == Keys.D7) return "\x1f";
            if (k == Keys.D8) return "\x7f";
            if (k == Keys.Oem4) return "\x1b";
            if (k == Keys.Oem5) return "\x1c";
            if (k == Keys.Oem6) return "\x1d";
            if (k == Keys.OemMinus) return "\x1f";
            if (k == Keys.Oem2) return shift ? "\x7f" : "\x1f";
            return null;
        }

        // Alt+字母 发送 ESC 前缀（readline 的 Alt+B / Alt+F / Alt+D 按词操作等）。
        private static string AltSequence(Keys k)
        {
            if (k >= Keys.A && k <= Keys.Z) return "\x1b" + ((char)('a' + (k - Keys.A))).ToString();
            return null;
        }

        // 测试辅助：返回指定快捷键组合将发送给终端的字节序列（不依赖真实键盘焦点）。
        internal static string ShortcutForTest(Keys k, bool shift, bool ctrl, bool alt)
        {
            if (alt && !ctrl) { string altSeq = AltSequence(k); if (altSeq != null) return altSeq; }
            if (ctrl && !alt) { string ctrlSeq = ControlSequence(k, shift); if (ctrlSeq != null) return ctrlSeq; }
            return PlainKeySequence(k, shift);
        }

        protected override void OnKeyPress(KeyPressEventArgs e)
        {
            base.OnKeyPress(e);
            if (e.Handled) return;
            char ch = e.KeyChar;
            if (ch < ' ' || ch == '\x7f') return;
            e.Handled = true;
            scrollBack = 0;
            SendSeq(ch.ToString());
        }

        private void SendSeq(string seq)
        {
            scrollBack = 0;
            if (SendData != null) SendData(seq);
            Invalidate();
        }

        private void DrawLine(Graphics g, List<object[]> runs, float x0, int y, float cw, int lh)
        {
            if (runs == null) return;
            for (int i = 0; i < runs.Count; i++)
            {
                object[] run = runs[i];
                if (run == null || run.Length < 2) continue;
                int start = RunInt(run[0]);
                string text = run[1] == null ? "" : Convert.ToString(run[1], CultureInfo.InvariantCulture);
                if (text.Length == 0) continue;
                Color fg = ParseColor(run.Length > 2 && run[2] != null ? Convert.ToString(run[2], CultureInfo.InvariantCulture) : "", TermFg);
                Color bg = ParseColor(run.Length > 3 && run[3] != null ? Convert.ToString(run[3], CultureInfo.InvariantCulture) : "", TermBg);
                int flags = run.Length > 4 ? RunInt(run[4]) : 0;
                Font f = (flags & 1) != 0 ? termBold : termFont;
                float x = x0 + start * cw;
                Size sz;
                try { sz = TextRenderer.MeasureText(g, text, f, new Size(12000, lh), TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine); }
                catch { sz = new Size((int)(text.Length * cw), lh); }
                int px = (int)Math.Round(x);
                if (bg != TermBg) { using (var brush = new SolidBrush(bg)) g.FillRectangle(brush, px, y, Math.Max(1, sz.Width), lh); }
                TextRenderer.DrawText(g, text, f, new Point(px, y), fg, TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine);
                if ((flags & 8) != 0) { using (var pen = new Pen(fg)) g.DrawLine(pen, px, y + lh - 2, px + sz.Width, y + lh - 2); }
                if ((flags & 32) != 0) { using (var pen = new Pen(fg)) g.DrawLine(pen, px, y + lh / 2, px + sz.Width, y + lh / 2); }
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.Clear(TermBg);
            MeasureMetrics(g);
            float cw = cellW; int lh = lineH;
            int total = history.Count + lines.Count;
            // v3.0.35：终端空状态不再显示提示文字（未连接/等待输出均保持纯终端画面）
            if (total == 0) return;
            int visible = Math.Max(1, (Height - PadPx * 2) / Math.Max(8, lh));
            int maxBack = Math.Max(0, total - visible);
            if (scrollBack > maxBack) scrollBack = maxBack;
            int end = total - scrollBack;
            int first = Math.Max(0, end - visible);
            int sl0 = selLine0, sc0 = selCol0, sl1 = selLine1, sc1 = selCol1;
            if (sl0 > sl1 || (sl0 == sl1 && sc0 > sc1)) { int tl = sl0; sl0 = sl1; sl1 = tl; int tc = sc0; sc0 = sc1; sc1 = tc; }
            bool hasSel = sl0 >= 0 && sl1 >= 0 && (sl0 < sl1 || sc0 < sc1);
            for (int i = first; i < end; i++)
            {
                int y = PadPx + (i - first) * lh;
                List<object[]> runs = i < history.Count ? history[i] : lines[i - history.Count];
                if (hasSel && i >= sl0 && i <= sl1)
                {
                    int lineCells = LineCells(i);
                    int a = i == sl0 ? Math.Min(sc0, lineCells) : 0;
                    int b = i == sl1 ? Math.Min(sc1, lineCells) : lineCells;
                    if (b > a)
                    {
                        int rx = PadPx + (int)Math.Round(a * cw);
                        int rw = Math.Max(2, (int)Math.Round((b - a) * cw));
                        using (var selBrush = new SolidBrush(SelBg)) g.FillRectangle(selBrush, rx, y, rw, lh);
                    }
                }
                DrawLine(g, runs, PadPx, y, cw, lh);
            }
            if (scrollBack == 0 && cursorVisible)
            {
                int cr = history.Count + cursorRow;
                if (cr >= first && cr < end)
                {
                    int cx = PadPx + (int)Math.Round(cursorCol * cw);
                    int cy = PadPx + (cr - first) * lh;
                    Rectangle r = new Rectangle(cx, cy + 1, Math.Max(2, (int)Math.Round(cw)), Math.Max(2, lh - 1));
                    if (Focused) { using (var brush = new SolidBrush(TermFg)) g.FillRectangle(brush, r); }
                    else { using (var pen = new Pen(Color.FromArgb(127, 144, 136))) g.DrawRectangle(pen, r.X, r.Y, r.Width - 1, r.Height - 1); }
                }
            }
            if (scrollBack > 0)
            {
                string tip = "历史回滚 " + scrollBack + " 行 · 滚轮向下到底部可回到实时输出";
                using (var font = new Font("Microsoft YaHei UI", 8F))
                using (var brush = new SolidBrush(Color.FromArgb(150, 170, 190)))
                    g.DrawString(tip, font, brush, new PointF(PadPx + 4, Math.Max(2, Height - 20)));
            }
        }
    }

    internal sealed partial class MainWindow
    {
        private sealed class SshTerminalSession
        {
            private readonly MainWindow window;
            private readonly Form dlg;
            private readonly SshTerminalView view;
            private readonly Label status;
            private readonly RoundedButton disconnectBtn;
            private readonly SshHostList hostList;
            // v3.0.55：按主机保存独立 SSH 会话、终端轮询代次与 AI 执行结果（切换主机只切换视图，不关闭其他主机会话）
            private sealed class SshAiState
            {
                internal bool Busy;
                internal string RequestId = "";
                internal int StepIndex;
                internal ChatFeed Feed;
                internal ConcurrentQueue<Dictionary<string, object>> Events = new ConcurrentQueue<Dictionary<string, object>>();
                internal FeedSection ReasonPart, StreamPart, RunningPart, AnswerPart;
                internal StringBuilder ReasonText = new StringBuilder(), StreamText = new StringBuilder(), RunningText = new StringBuilder();
                internal bool DoneFinalized, ReasonExpanded = true, ReasonDone;
                internal int RunningIndex;
                internal string RunningTool = "", RunningCmd = "";
                internal string Task = "", Answer = "", Error = "", Host = "", FinishedAt = "";
                internal bool Cancelled, HasResult;
                internal List<Dictionary<string, object>> Steps = new List<Dictionary<string, object>>();
                internal DateTime StartedAt;
                internal int ElapsedMs;
                internal bool LogVisible;
                internal string StatusText = "";
                internal Color StatusColor = Theme.Muted;
            }
            private sealed class SshHostState
            {
                internal string Key = "", Kind = "saved", Label = "";
                internal string Host = "", User = "", Auth = "password", SavedPassword = "", Password = "", KeyPath = "", LogDir = "", Name = "", Id = "";
                internal int Port = 22;
                internal bool TrustNew = true, SaveLog = false, IsConfig = false;
                internal string SessionId = "", LogPath = "", EndStatus = "";
                internal bool Alive, Connecting;
                internal int Cursor, Cols, Rows;
                internal SshAiState Ai = new SshAiState();
            }
            private readonly Dictionary<string, SshHostState> hostStates = new Dictionary<string, SshHostState>();
            private string activeHostKey = "";
            private SshHostState aiCtxHost;
            private Control aiLogParent;
            private bool aiDefaultFeedAdopted;
            private TextBox aiBox;
            private RichTextBox aiLog;
            private Label aiStatus;
            private RoundedButton aiRunBtn, aiStopBtn;
            private Control aiLogPanel;
            private TableLayoutPanel rightStack;
            private SshAiSplitter aiSplitter;
            private int aiLogHeight = 190, aiDragStartHeight = 190;
            private const int AiLogDefaultH = 190, AiLogMinH = 80, AiSplitterRowH = 7;
            private ContextMenuStrip viewMenu;
            private string lastResumableTid = "";
            private bool aiBusy;
            private string aiRequestId = "";
            private int aiStepIndex;
            private ChatFeed aiFeed;
            private ConcurrentQueue<Dictionary<string, object>> aiEvents = new ConcurrentQueue<Dictionary<string, object>>();
            private readonly System.Windows.Forms.Timer aiTimer = new System.Windows.Forms.Timer { Interval = 40 };
            private FeedSection aiReasonPart, aiStreamPart, aiRunningPart, aiAnswerPart;
            private StringBuilder aiReasonText = new StringBuilder(), aiStreamText = new StringBuilder(), aiRunningText = new StringBuilder();
            private bool aiDoneFinalized, aiReasonExpanded = true, aiReasonDone;
            private int aiRunningIndex;
            private string aiRunningTool = "", aiRunningCmd = "";
            private RoundedButton aiExportBtn;
            private string aiTask = "", aiAnswer = "", aiError = "", aiHost = "", aiFinishedAt = "";
            private bool aiCancelled, aiHasResult;
            private List<Dictionary<string, object>> aiSteps = new List<Dictionary<string, object>>();
            private DateTime aiStartedAt;
            private int aiElapsedMs;
            private Dictionary<string, object> settings = new Dictionary<string, object>();
            private readonly System.Windows.Forms.Timer resizeTimer = new System.Windows.Forms.Timer { Interval = 240 };
            private readonly System.Windows.Forms.Timer inputTimer = new System.Windows.Forms.Timer { Interval = 30 };
            private readonly object gate = new object();
            private readonly List<string> inputQueue = new List<string>();
            private readonly List<Dictionary<string, object>> saved = new List<Dictionary<string, object>>();
            private readonly List<Dictionary<string, object>> configHosts = new List<Dictionary<string, object>>();
            private readonly List<Dictionary<string, object>> keys = new List<Dictionary<string, object>>();
            private readonly List<string> hostGroups = new List<string>();
            private string sessionId = "", sshVersion = "", sshPath = "", defaultLogDir = "", logPath = "";
            private string connHost = "", connUser = "", connAuth = "password", connPassword = "", connSavedPassword = "", connKeyPath = "", connLogDir = "", connName = "", connId = "";
            private int connPort = 22;
            private bool connTrustNew = true, connSaveLog = false, connIsConfig = false;
            private int cursor, gen, cols, rows;
            private volatile bool alive, closed, connecting, inputBusy;
            private bool available = true;

            internal SshTerminalView View { get { return view; } }
            internal TextBox AiInputBox { get { return aiBox; } }
            internal RichTextBox AiLogBox { get { return aiLog; } }
            internal Label AiStatusLabel { get { return aiStatus; } }
            internal SshHostList HostList { get { return hostList; } }
            internal List<Dictionary<string, object>> Saved { get { return saved; } }
            internal List<string> HostGroups { get { return hostGroups; } }

            internal SshTerminalSession(MainWindow window, Form dlg, SshTerminalView view, Label status, RoundedButton disconnectBtn, SshHostList hostList)
            {
                this.window = window; this.dlg = dlg; this.view = view; this.status = status; this.disconnectBtn = disconnectBtn; this.hostList = hostList;
                resizeTimer.Tick += delegate { resizeTimer.Stop(); PushResize(); };
                aiTimer.Tick += delegate { aiTimer.Stop(); DrainAllAiEvents(); if (AnyAiBusy() && !closed) aiTimer.Start(); };
                inputTimer.Tick += delegate { PumpInput(); };
                view.SendData += Send;
                view.CopyRequested += delegate { CopyOutput(false); };
                view.PasteRequested += delegate { PasteClipboard(false); };
                view.SizeChangedByUser += delegate { if (alive) { resizeTimer.Stop(); resizeTimer.Start(); } };
                // v3.0.50：文件拖入终端直接上传到主机家目录（未连接时给出状态提示）
                view.FilesDropped += delegate(string[] paths) { window.Observe(StartUploadAsync(paths, ".")); };
                hostList.HostActivated += delegate(Dictionary<string, object> item, bool cfg) { ConnectItem(item, cfg); };
                hostList.AddHostRequested += delegate(string group) { OpenHostsDialog(group, "", true); };
                hostList.EditHostRequested += delegate(string id) { OpenHostsDialog(null, id, false); };
                hostList.DeleteHostRequested += delegate(string id) { window.Observe(DeleteHostById(id)); };
                hostList.AddGroupRequested += delegate { window.Observe(GroupAction("create", "", "")); };
                hostList.RenameGroupRequested += delegate(string name) { window.Observe(GroupAction("rename", name, "")); };
                hostList.DeleteGroupRequested += delegate(string name) { window.Observe(GroupAction("delete", name, "")); };
                BuildViewMenu();
                dlg.FormClosed += delegate { Shutdown(); };
            }

            private void BuildViewMenu()
            {
                viewMenu = new ContextMenuStrip { ShowImageMargin = false };
                viewMenu.Items.Add("复制选中", null, delegate { CopyOutput(false); });
                viewMenu.Items.Add("复制全部输出", null, delegate { CopyOutput(true); });
                viewMenu.Items.Add("粘贴", null, delegate { PasteClipboard(false); });
                viewMenu.Items.Add("粘贴并回车", null, delegate { PasteClipboard(true); });
                viewMenu.Items.Add(new ToolStripSeparator());
                viewMenu.Items.Add("导出终端输出…", null, delegate { ExportOutput(); });
                viewMenu.Items.Add("清屏", null, delegate { ClearView(); });
                viewMenu.Items.Add(new ToolStripSeparator());
                viewMenu.Items.Add("上传文件到主机…", null, delegate { window.Observe(UploadDialogAsync()); });
                viewMenu.Items.Add("从主机下载文件…", null, delegate { window.Observe(DownloadDialogAsync()); });
                viewMenu.Items.Add("续传上次传输（断点续传）", null, delegate { window.Observe(ResumeLastTransferAsync()); });
                viewMenu.Opening += delegate(object s, System.ComponentModel.CancelEventArgs e)
                {
                    if (viewMenu.Items.Count > 0) viewMenu.Items[0].Enabled = view.HasSelection();
                };
                view.ContextMenuStrip = viewMenu;
            }

            internal void BindExtras(TableLayoutPanel right, Control aiLogCard, TextBox aiInput, RichTextBox aiLogBox, Label aiStatusLabel,
                RoundedButton aiRun, RoundedButton aiStop, RoundedButton aiExport = null)
            {
                rightStack = right; aiLogPanel = aiLogCard; aiBox = aiInput; aiLog = aiLogBox; aiFeed = aiLogBox as ChatFeed; aiStatus = aiStatusLabel;
                aiLogParent = aiLogBox == null ? null : aiLogBox.Parent;
                aiRunBtn = aiRun; aiStopBtn = aiStop; aiExportBtn = aiExport;
                aiLogHeight = Math.Max(AiLogMinH, Math.Min(600, J.Int(window.prefs, "ssh_ai_height", AiLogDefaultH)));
                aiDragStartHeight = aiLogHeight;
                if (aiBox != null)
                {
                    aiBox.KeyDown += delegate(object s, KeyEventArgs e)
                    {
                        if (e.KeyCode == Keys.Enter) { e.Handled = true; e.SuppressKeyPress = true; window.Observe(RunAiAsync()); }
                    };
                }
                if (aiRunBtn != null) aiRunBtn.Click += delegate { window.Observe(RunAiAsync()); };
                if (aiStopBtn != null) aiStopBtn.Click += delegate { StopAi(); };
                if (aiExportBtn != null) aiExportBtn.Click += delegate { ExportAiResultDialog(); };
                UpdateButtons();
            }

            // v3.0.57：绑定终端与 AI 结果面板之间的上下拖动分隔条（高度写入 ui_state.ssh_ai_height）。
            internal void BindAiSplitter(SshAiSplitter splitter)
            {
                aiSplitter = splitter;
                if (aiSplitter == null) return;
                aiSplitter.DragStarted += delegate { aiDragStartHeight = aiLogHeight; };
                aiSplitter.DragMoved += delegate(int dy) { SetAiLogHeight(aiDragStartHeight - dy); };
                aiSplitter.DragEnded += delegate { try { window.SavePreference(J.Make("ssh_ai_height", aiLogHeight)); } catch { } };
                aiSplitter.DoubleClick += delegate
                {
                    SetAiLogHeight(AiLogDefaultH);
                    try { window.SavePreference(J.Make("ssh_ai_height", aiLogHeight)); } catch { }
                };
            }

            internal int AiLogHeight { get { return aiLogHeight; } }
            internal bool AiSplitterVisible { get { return aiSplitter != null && aiSplitter.Visible; } }
            internal int AiLogRowHeight
            {
                get { try { return (int)rightStack.RowStyles[5].Height; } catch { return 0; } }
            }
            internal void SetAiLogHeightForTest(int height) { SetAiLogHeight(height); }
            internal void ShowAiLogForTest(bool show) { ShowAiLog(show); }
            private void SetAiLogHeight(int height)
            {
                int max = 600;
                try
                {
                    int avail = rightStack != null ? rightStack.ClientSize.Height : 0;
                    if (avail > 0) max = Math.Max(AiLogMinH, avail - 36 - AiSplitterRowH - 20 - 42 - 120);
                }
                catch { }
                aiLogHeight = Math.Max(AiLogMinH, Math.Min(max, height));
                if (rightStack != null && aiLogPanel != null && aiLogPanel.Visible)
                {
                    try
                    {
                        RowStyle rs = rightStack.RowStyles[5];
                        rs.SizeType = SizeType.Absolute; rs.Height = aiLogHeight;
                        rightStack.PerformLayout();
                    }
                    catch { }
                }
                if (aiSplitter != null) aiSplitter.Invalidate();
            }

            internal bool AiExportEnabled { get { return ActiveAiHasResult(); } }

            internal string LastAiMarkdown
            {
                get { return SshAiTranscript.BuildMarkdown(aiTask, aiSteps, aiAnswer, aiError, aiCancelled, aiElapsedMs, aiHost, aiFinishedAt); }
            }

            internal string SuggestAiExportName() { return SshAiTranscript.ExportFileName(aiHost); }

            internal bool ExportAiResult(string path)
            {
                if (!ActiveAiHasResult() || String.IsNullOrEmpty(path)) return false;
                string text = LastAiMarkdown;
                File.WriteAllText(path, text, new UTF8Encoding(true));
                return true;
            }

            private void ExportAiResultDialog()
            {
                if (!ActiveAiHasResult())
                {
                    SetStatus("暂无 AI 执行结果可导出", Theme.Amber);
                    return;
                }
                using (var sf = new SaveFileDialog
                {
                    Title = "导出 AI 执行结果（Markdown）", Filter = "Markdown 文档 (*.md)|*.md|所有文件 (*.*)|*.*",
                    FilterIndex = 1, DefaultExt = "md", AddExtension = true, OverwritePrompt = true,
                    FileName = SuggestAiExportName()
                })
                {
                    if (sf.ShowDialog(dlg) != DialogResult.OK) return;
                    try
                    {
                        ExportAiResult(sf.FileName);
                        SetStatus("已导出 AI 执行结果：" + sf.FileName, Theme.Green);
                    }
                    catch (Exception ex)
                    {
                        window.ShowNotice(dlg, "导出 AI 执行结果失败", ex.Message);
                    }
                }
            }

            internal string DefaultLogDir { get { return defaultLogDir; } }

            private void SetStatus(string text, Color color)
            {
                status.Text = text ?? "";
                status.ForeColor = color;
                try { window.tips.SetToolTip(status, text ?? ""); } catch { }
            }

            private string TargetText()
            {
                return (connUser.Length > 0 ? connUser + "@" : "") + connHost + (connPort != 22 ? ":" + connPort.ToString(CultureInfo.InvariantCulture) : "");
            }

            private static List<string> ParseStringList(object raw)
            {
                var list = new List<string>();
                var seq = raw as IEnumerable;
                if (seq == null || raw is string) return list;
                foreach (object item in seq)
                {
                    string s = Convert.ToString(item, CultureInfo.InvariantCulture) ?? "";
                    s = s.Trim();
                    if (s.Length > 0 && !list.Contains(s)) list.Add(s);
                }
                return list;
            }

            internal async Task RefreshInfo()
            {
                try
                {
                    var r = await window.backend.Get("api/ssh/status");
                    if (closed) return;
                    ApplyInfo(r);
                }
                catch (Exception ex)
                {
                    if (closed) return;
                    SetStatus("读取 SSH 配置失败：" + ex.Message, Theme.Amber);
                }
            }

            private void ApplyInfo(Dictionary<string, object> r)
            {
                available = J.Bool(r, "available", false);
                sshVersion = J.Str(r, "ssh_version");
                sshPath = J.Str(r, "ssh_path");
                saved.Clear(); saved.AddRange(J.List(r, "saved"));
                configHosts.Clear(); configHosts.AddRange(J.List(r, "config_hosts"));
                keys.Clear(); keys.AddRange(J.List(r, "keys"));
                hostGroups.Clear(); hostGroups.AddRange(ParseStringList(J.Get(r, "host_groups")));
                defaultLogDir = J.Str(r, "log_dir");
                Dictionary<string, object> st = J.Map(r, "settings");
                if (st.Count > 0) settings = st;
                try { view.SetTerminalFontSize(J.Int(settings, "font_size", 13)); } catch { }
                RefreshHostList();
                if (!available) SetStatus("未检测到 OpenSSH 客户端（ssh.exe），请先在 Windows「可选功能」中安装 OpenSSH 客户端", Theme.Amber);
            }

            internal void RefreshHostList()
            {
                if (hostList != null && !hostList.IsDisposed) hostList.SetData(saved, hostGroups, configHosts);
            }

            private SshHostState ActiveHost()
            {
                SshHostState h;
                return (activeHostKey.Length > 0 && hostStates.TryGetValue(activeHostKey, out h)) ? h : null;
            }

            private static string HostKeyOf(Dictionary<string, object> item, bool cfg)
            {
                item = item ?? new Dictionary<string, object>();
                string port = J.Int(item, "port", 22).ToString(CultureInfo.InvariantCulture);
                if (cfg)
                    return "config:" + J.Str(item, "alias", J.Str(item, "label", J.Str(item, "host"))) + ":" + J.Str(item, "user") + ":" + port;
                string id = J.Str(item, "id");
                return "saved:" + (id.Length > 0 ? id : J.Str(item, "host") + ":" + port + ":" + J.Str(item, "user"));
            }

            private static string HostLabelOf(Dictionary<string, object> item, bool cfg)
            {
                item = item ?? new Dictionary<string, object>();
                string target = (J.Str(item, "user").Length > 0 ? J.Str(item, "user") + "@" : "") + J.Str(item, "host", J.Str(item, "alias"));
                return cfg ? J.Str(item, "label", J.Str(item, "alias", target)) : J.Str(item, "name", target);
            }

            private static string TargetOfHost(SshHostState h)
            {
                if (h == null) return "";
                return (h.User.Length > 0 ? h.User + "@" : "") + h.Host + (h.Port != 22 ? ":" + h.Port.ToString(CultureInfo.InvariantCulture) : "");
            }

            private void ApplyItemToHost(SshHostState h, Dictionary<string, object> item, bool cfg)
            {
                if (h == null || item == null) return;
                h.IsConfig = cfg;
                h.Host = J.Str(item, "host", J.Str(item, "alias"));
                h.Port = J.Int(item, "port", 22); if (h.Port <= 0) h.Port = 22;
                h.User = J.Str(item, "user");
                string auth = J.Str(item, "auth");
                if (auth.Length == 0 && cfg) auth = J.Str(item, "identity_file").Length > 0 ? "key" : "agent";
                if (auth != "password" && auth != "key" && auth != "agent") auth = "password";
                h.Auth = auth;
                h.KeyPath = auth == "key" ? J.Str(item, "key_path", J.Str(item, "identity_file")) : "";
                h.SavedPassword = auth == "password" ? J.Str(item, "password") : "";
                h.Password = "";
                if (!cfg)
                {
                    h.Id = J.Str(item, "id");
                    h.Name = J.Str(item, "name");
                    h.TrustNew = J.Get(item, "trust_new") is bool ? J.Bool(item, "trust_new", true) : J.Bool(settings, "trust_new", true);
                    h.SaveLog = J.Bool(item, "save_log", false);
                    h.LogDir = J.Str(item, "log_dir");
                }
                else
                {
                    h.Id = "";
                    h.Name = J.Str(item, "label", J.Str(item, "alias", h.Host));
                    h.TrustNew = J.Bool(settings, "trust_new", true);
                    h.SaveLog = J.Bool(settings, "default_save_log", false);
                    h.LogDir = J.Str(settings, "default_log_dir");
                }
            }

            private ChatFeed NewAiFeed()
            {
                var feed = new ChatFeed
                {
                    Font = Theme.Small, ForeColor = Theme.Ink, BackColor = Theme.White,
                    AccessibleName = "AI 助手执行结果", TabStop = false, DetectUrls = false, Dock = DockStyle.Fill, Visible = false
                };
                if (aiLogParent != null) aiLogParent.Controls.Add(feed);
                return feed;
            }

            private void EnsureHostFeed(SshHostState h)
            {
                if (h == null || h.Ai.Feed != null) return;
                if (!aiDefaultFeedAdopted && aiFeed != null)
                {
                    aiDefaultFeedAdopted = true;
                    h.Ai.Feed = aiFeed;
                }
                else
                {
                    h.Ai.Feed = NewAiFeed();
                }
            }

            private SshHostState CreateHostState(Dictionary<string, object> item, bool cfg)
            {
                var h = new SshHostState();
                h.Key = HostKeyOf(item, cfg);
                h.Kind = cfg ? "config" : "saved";
                ApplyItemToHost(h, item, cfg);
                h.Label = HostLabelOf(item, cfg);
                EnsureHostFeed(h);
                return h;
            }

            private void ApplyConnFieldsFromHost(SshHostState h)
            {
                if (h == null) return;
                connIsConfig = h.IsConfig;
                connHost = h.Host; connPort = h.Port; connUser = h.User; connAuth = h.Auth;
                connKeyPath = h.KeyPath; connSavedPassword = h.SavedPassword; connPassword = h.Password;
                connId = h.Id; connName = h.Name; connTrustNew = h.TrustNew; connSaveLog = h.SaveLog; connLogDir = h.LogDir;
            }

            private void SaveActiveConnectionToHost(SshHostState h)
            {
                if (h == null) return;
                h.IsConfig = connIsConfig;
                h.Host = connHost; h.Port = connPort; h.User = connUser; h.Auth = connAuth;
                h.KeyPath = connKeyPath; h.SavedPassword = connSavedPassword; h.Password = connPassword;
                h.Id = connId; h.Name = connName; h.TrustNew = connTrustNew; h.SaveLog = connSaveLog; h.LogDir = connLogDir;
                h.SessionId = sessionId; h.Alive = alive && sessionId.Length > 0; h.Connecting = connecting;
                h.Cursor = cursor; h.Cols = cols; h.Rows = rows; h.LogPath = logPath;
            }

            private void SnapshotAiFieldsTo(SshAiState a)
            {
                if (a == null) return;
                a.Busy = aiBusy; a.RequestId = aiRequestId; a.StepIndex = aiStepIndex;
                a.Feed = aiFeed; a.Events = aiEvents;
                a.ReasonPart = aiReasonPart; a.StreamPart = aiStreamPart; a.RunningPart = aiRunningPart; a.AnswerPart = aiAnswerPart;
                a.ReasonText = aiReasonText; a.StreamText = aiStreamText; a.RunningText = aiRunningText;
                a.DoneFinalized = aiDoneFinalized; a.ReasonExpanded = aiReasonExpanded; a.ReasonDone = aiReasonDone;
                a.RunningIndex = aiRunningIndex; a.RunningTool = aiRunningTool; a.RunningCmd = aiRunningCmd;
                a.Task = aiTask; a.Answer = aiAnswer; a.Error = aiError; a.Host = aiHost; a.FinishedAt = aiFinishedAt;
                a.Cancelled = aiCancelled; a.HasResult = aiHasResult; a.Steps = aiSteps;
                a.StartedAt = aiStartedAt; a.ElapsedMs = aiElapsedMs;
            }

            private void LoadAiFieldsFrom(SshHostState h, bool bindStatusLabel)
            {
                if (h == null) return;
                EnsureHostFeed(h);
                SshAiState a = h.Ai;
                aiBusy = a.Busy; aiRequestId = a.RequestId; aiStepIndex = a.StepIndex; aiFeed = a.Feed;
                if (aiFeed != null) aiLog = aiFeed; else if (aiLogParent != null) aiLog = aiLogParent.Controls.OfType<ChatFeed>().FirstOrDefault();
                aiEvents = a.Events;
                aiReasonPart = a.ReasonPart; aiStreamPart = a.StreamPart; aiRunningPart = a.RunningPart; aiAnswerPart = a.AnswerPart;
                aiReasonText = a.ReasonText; aiStreamText = a.StreamText; aiRunningText = a.RunningText;
                aiDoneFinalized = a.DoneFinalized; aiReasonExpanded = a.ReasonExpanded; aiReasonDone = a.ReasonDone;
                aiRunningIndex = a.RunningIndex; aiRunningTool = a.RunningTool; aiRunningCmd = a.RunningCmd;
                aiTask = a.Task; aiAnswer = a.Answer; aiError = a.Error; aiHost = a.Host; aiFinishedAt = a.FinishedAt;
                aiCancelled = a.Cancelled; aiHasResult = a.HasResult; aiSteps = a.Steps;
                aiStartedAt = a.StartedAt; aiElapsedMs = a.ElapsedMs;
                aiCtxHost = h;
                if (bindStatusLabel && aiStatus != null)
                {
                    aiStatus.ForeColor = a.StatusColor;
                    aiStatus.Text = a.StatusText ?? "";
                }
            }

            private void SetAiStatus(string text, Color color)
            {
                if (aiCtxHost != null)
                {
                    aiCtxHost.Ai.StatusText = text ?? "";
                    aiCtxHost.Ai.StatusColor = color;
                }
                if (aiCtxHost != null && ReferenceEquals(aiCtxHost, ActiveHost()) && aiStatus != null)
                {
                    aiStatus.ForeColor = color;
                    aiStatus.Text = text ?? "";
                }
            }

            private bool ActiveAiHasResult()
            {
                SshHostState h = ActiveHost();
                if (h == null) return aiHasResult;
                if (ReferenceEquals(aiCtxHost, h)) SnapshotAiFieldsTo(h.Ai);
                return h.Ai.HasResult;
            }

            private bool AnyAiBusy()
            {
                foreach (SshHostState h in hostStates.Values)
                {
                    if (h != null && h.Ai != null && h.Ai.Busy) return true;
                }
                return false;
            }

            private void ActivateHost(string key)
            {
                if (String.IsNullOrEmpty(key) || !hostStates.ContainsKey(key)) return;
                if (activeHostKey == key)
                {
                    UpdateButtons();
                    return;
                }
                SshHostState old = ActiveHost();
                if (old != null)
                {
                    SaveActiveConnectionToHost(old);
                    if (ReferenceEquals(aiCtxHost, old)) SnapshotAiFieldsTo(old.Ai);
                    old.Ai.LogVisible = aiLogPanel != null && aiLogPanel.Visible;
                    if (old.Ai.Feed != null) old.Ai.Feed.Visible = false;
                }
                gen++;
                sessionId = ""; alive = false; connecting = false; cursor = 0;
                lock (gate) { inputQueue.Clear(); inputBusy = false; }
                try { inputTimer.Stop(); resizeTimer.Stop(); } catch { }
                activeHostKey = key;
                SshHostState next = hostStates[key];
                ApplyConnFieldsFromHost(next);
                sessionId = next.SessionId; alive = next.Alive && next.SessionId.Length > 0; connecting = next.Connecting;
                next.Cursor = 0; cursor = 0; cols = next.Cols; rows = next.Rows; logPath = next.LogPath;
                EnsureHostFeed(next);
                view.Connected = alive;
                view.ResetView();
                if (next.Ai.Feed != null) next.Ai.Feed.Visible = true;
                LoadAiFieldsFrom(next, true);
                ShowAiLog(next.Ai.LogVisible);
                UpdateButtons();
                if (alive)
                {
                    SetStatus("已恢复 SSH 会话 " + TargetText() + (logPath.Length > 0 ? " · 正在记录日志：" + logPath : ""), Theme.Green);
                    int myGen = gen;
                    window.Observe(PollLoop(myGen));
                    resizeTimer.Stop(); resizeTimer.Start();
                }
                else if (!connecting)
                {
                    SetStatus(next.EndStatus.Length > 0 ? next.EndStatus : "未连接", next.EndStatus.Length > 0 ? Theme.Amber : Theme.Muted);
                }
            }

            private bool HasHostState(SshHostState h)
            {
                return h != null && hostStates.ContainsValue(h);
            }

            private void DropHostState(string key)
            {
                SshHostState h;
                if (String.IsNullOrEmpty(key) || !hostStates.TryGetValue(key, out h)) return;
                hostStates.Remove(key);
                try
                {
                    if (h.Ai.Busy && h.Ai.RequestId.Length > 0)
                        window.Observe(window.backend.Post("api/ssh/ai/stop", J.Make("request_id", h.Ai.RequestId, "id", h.SessionId)));
                    if (h.SessionId.Length > 0)
                        window.Observe(window.backend.Post("api/ssh/close", J.Make("id", h.SessionId)));
                }
                catch { }
                try
                {
                    h.Ai.Feed.Visible = false;
                    if (aiLogParent != null) aiLogParent.Controls.Remove(h.Ai.Feed);
                    h.Ai.Feed.Dispose();
                }
                catch { }
                if (activeHostKey == key)
                {
                    gen++;
                    activeHostKey = ""; sessionId = ""; alive = false; connecting = false; cursor = 0; logPath = "";
                    lock (gate) { inputQueue.Clear(); inputBusy = false; }
                    try { inputTimer.Stop(); resizeTimer.Stop(); } catch { }
                    view.Connected = false;
                    view.ResetView();
                    aiCtxHost = null; aiBusy = false; aiRequestId = ""; aiHasResult = false; aiFeed = null; aiLog = null;
                    if (aiLogPanel != null) ShowAiLog(false);
                    if (aiStatus != null) aiStatus.Text = "";
                    SetStatus("未连接", Theme.Muted);
                    UpdateButtons();
                }
            }

            private void CloseAllHostSessions()
            {
                SshHostState act = ActiveHost();
                if (act != null) SaveActiveConnectionToHost(act);
                foreach (SshHostState h in hostStates.Values)
                {
                    h.Alive = false; h.Connecting = false;
                    string sid = h.SessionId; h.SessionId = "";
                    if (sid.Length > 0)
                    {
                        try
                        {
                            if (h.Ai.Busy && h.Ai.RequestId.Length > 0)
                                window.backend.Post("api/ssh/ai/stop", J.Make("request_id", h.Ai.RequestId, "id", sid));
                            window.backend.Post("api/ssh/close", J.Make("id", sid));
                        }
                        catch { }
                    }
                }
                sessionId = ""; alive = false;
                SyncHostListStates();
            }

            private void ConnectItem(Dictionary<string, object> item, bool cfg)
            {
                if (item == null) return;
                string key = HostKeyOf(item, cfg);
                SshHostState hs;
                if (hostStates.TryGetValue(key, out hs))
                {
                    // v3.0.55：该主机已有存活会话时只切换视图，不重连、不关闭其他主机仍存活的会话
                    if (hs.Alive && hs.SessionId.Length > 0)
                    {
                        if (activeHostKey != key) ActivateHost(key);
                        else
                        {
                            UpdateButtons();
                            SetStatus("已连接 " + TargetText() + (logPath.Length > 0 ? " · 正在记录日志：" + logPath : ""), Theme.Green);
                        }
                        return;
                    }
                    if (activeHostKey != key) ActivateHost(key);
                    ApplyItemToHost(hs, item, cfg);
                    hs.Label = HostLabelOf(item, cfg);
                    hs.EndStatus = "";
                    hs.SessionId = ""; hs.Alive = false; hs.LogPath = ""; hs.Cursor = 0;
                    sessionId = ""; alive = false; cursor = 0; logPath = "";
                    ApplyConnFieldsFromHost(hs);
                }
                else
                {
                    hs = CreateHostState(item, cfg);
                    hostStates[key] = hs;
                    ActivateHost(key);
                }
                string label = hs.Label;
                if (connAuth == "password")
                {
                    // v3.0.50：主机管理中已保存密码时直接使用，不再弹窗询问；未保存密码才询问本次密码。
                    if (connPassword.Length == 0) connPassword = connSavedPassword;
                    if (connPassword.Length == 0)
                    {
                        string pw = PromptPassword(label, TargetText());
                        if (pw == null) { SetStatus("已取消连接「" + label + "」", Theme.Muted); return; }
                        connPassword = pw;
                    }
                }
                hs.Password = connPassword;
                SetStatus("正在连接「" + label + "」…", Theme.Amber);
                UpdateButtons();
                window.Observe(Connect());
            }

            private string PromptPassword(string name, string target)
            {
                using (var pd = new SshPasswordDialog(this, name, target))
                {
                    return pd.ShowDialog(dlg) == DialogResult.OK ? pd.PasswordValue : null;
                }
            }

            private void OpenHostsDialog(string presetGroup, string editId, bool newHost)
            {
                using (var d = new SshHostsDialog(this, newHost, presetGroup ?? "", editId ?? ""))
                {
                    d.ShowDialog(dlg);
                }
                RefreshHostList();
            }

            private async Task DeleteHostById(string id)
            {
                if (String.IsNullOrEmpty(id)) return;
                string name = "";
                foreach (var c in saved) if (J.Str(c, "id") == id) { name = J.Str(c, "name", J.Str(c, "host")); break; }
                if (window.ShowNotice(this.dlg, "删除主机", "确定删除预设主机「" + (name.Length > 0 ? name : id) + "」？\n不会删除远程主机上的任何数据或文件。", "确定删除", true, true) != DialogResult.Yes) return;
                try
                {
                    var r = await window.backend.Post("api/ssh/connections/delete", J.Make("id", id));
                    if (closed) return;
                    saved.Clear(); saved.AddRange(J.List(r, "saved"));
                    DropHostState("saved:" + id);
                    RefreshHostList();
                    SetStatus("已删除主机「" + (name.Length > 0 ? name : id) + "」", Theme.Muted);
                }
                catch (Exception ex) { if (!closed) SetStatus("删除主机失败：" + ex.Message, Theme.Red); }
            }

            private async Task GroupAction(string action, string oldName, string newName)
            {
                if (closed) return;
                if (action == "create")
                {
                    string entered = window.Prompt(dlg, "新建 SSH 主机分组", "分组名称", "", "输入 SSH 主机分组名称，便于在左侧主机列表中归类显示");
                    if (String.IsNullOrWhiteSpace(entered)) return;
                    newName = entered.Trim();
                }
                else if (action == "rename")
                {
                    string entered = window.Prompt(dlg, "重命名 SSH 主机分组", "分组名称", oldName, "输入新的分组名称（组内已保存主机会同步更新分组）");
                    if (String.IsNullOrWhiteSpace(entered)) return;
                    newName = entered.Trim();
                }
                else if (action == "delete")
                {
                    if (window.ShowNotice(dlg, "删除 SSH 主机分组", "确定删除分组「" + oldName + "」？\n组内已保存的主机会保留并改为未分组，不会删除主机记录。", "确定删除", true, true) != DialogResult.Yes) return;
                }
                try
                {
                    var body = J.Make("action", action);
                    if (action == "rename") { body["old_name"] = oldName; body["new_name"] = newName; }
                    else body["name"] = action == "create" ? newName : oldName;
                    var r = await window.backend.Post("api/ssh/groups", body);
                    if (closed) return;
                    saved.Clear(); saved.AddRange(J.List(r, "saved"));
                    hostGroups.Clear(); hostGroups.AddRange(ParseStringList(J.Get(r, "groups")));
                    RefreshHostList();
                    SetStatus(action == "create" ? "已新建分组「" + newName + "」" : (action == "rename" ? "已将分组重命名为「" + newName + "」" : "已删除分组「" + oldName + "」"), Theme.Muted);
                }
                catch (Exception ex) { if (!closed) SetStatus("分组操作失败：" + ex.Message, Theme.Red); }
            }

            internal async Task Connect()
            {
                if (alive || connecting) return;
                SshHostState target = ActiveHost();
                if (target == null) { SetStatus("请先在左侧主机列表点击主机，或右键/「主机管理」添加主机", Theme.Red); return; }
                if (connHost.Length == 0) { SetStatus("请先在左侧主机列表点击主机，或右键/「主机管理」添加主机", Theme.Red); return; }
                if (!available)
                {
                    SetStatus("未检测到 OpenSSH 客户端（ssh.exe），无法连接", Theme.Red);
                    return;
                }
                int c = view.FitCols, r = view.FitRows;
                var body = J.Make("host", connHost, "port", connPort.ToString(CultureInfo.InvariantCulture), "user", connUser, "auth", connAuth,
                    "password", connAuth == "password" ? connPassword : "",
                    "key_path", connAuth == "key" ? connKeyPath : "",
                    "trust_new", connTrustNew, "cols", c, "rows", r,
                    "save_log", connSaveLog, "log_dir", connLogDir, "name", connName);
                if (connId.Length > 0) body["connection_id"] = connId;
                connecting = true; target.Connecting = true;
                UpdateButtons();
                SetStatus("正在连接 " + TargetText() + "…", Theme.Amber);
                try
                {
                    var res = await window.backend.Post("api/ssh/open", body);
                    if (closed) return;
                    var sess = J.Map(res, "session");
                    string sid = J.Str(sess, "id");
                    bool okAlive = J.Bool(sess, "alive", false);
                    string lp = J.Str(sess, "log_path");
                    int cc = J.Int(sess, "cols", c), rr = J.Int(sess, "rows", r);
                    target.SessionId = sid; target.Alive = okAlive; target.LogPath = lp;
                    target.Cols = cc; target.Rows = rr; target.Cursor = 0; target.EndStatus = "";
                    target.Connecting = false;
                    if (ReferenceEquals(ActiveHost(), target))
                    {
                        gen++;
                        sessionId = sid; cursor = 0; alive = okAlive; cols = cc; rows = rr; logPath = lp;
                        view.Connected = alive;
                        view.ResetView();
                        SetStatus("已连接 " + TargetText() + (logPath.Length > 0 ? " · 正在记录日志：" + logPath : ""), Theme.Green);
                        int myGen = gen;
                        window.Observe(PollLoop(myGen));
                        view.Focus();
                        if (alive) { resizeTimer.Stop(); resizeTimer.Start(); }
                    }
                }
                catch (Exception ex)
                {
                    target.EndStatus = "连接失败：" + ex.Message;
                    if (ReferenceEquals(ActiveHost(), target))
                    {
                        logPath = ""; target.LogPath = "";
                        if (!closed) SetStatus("连接失败：" + ex.Message, Theme.Red);
                    }
                }
                finally
                {
                    connPassword = ""; target.Password = ""; target.Connecting = false;
                    if (ReferenceEquals(ActiveHost(), target))
                    {
                        connecting = false;
                        if (!closed) UpdateButtons();
                    }
                }
            }

            private async Task PollLoop(int myGen)
            {
                while (!closed && alive && myGen == gen && sessionId.Length > 0)
                {
                    Dictionary<string, object> data;
                    try
                    {
                        data = await window.backend.Get("api/ssh/read?id=" + EscKey(sessionId) + "&cursor=" + cursor.ToString(CultureInfo.InvariantCulture) + "&wait=1");
                    }
                    catch (Exception ex)
                    {
                        if (closed || myGen != gen) return;
                        alive = false; view.Connected = false;
                        string endText = "读取终端输出中断：" + ex.Message;
                        SshHostState hEnd = ActiveHost(); if (hEnd != null) { hEnd.Alive = false; hEnd.SessionId = sessionId; hEnd.LogPath = logPath; hEnd.EndStatus = endText; }
                        SetStatus(endText, Theme.Red);
                        UpdateButtons();
                        return;
                    }
                    if (closed || myGen != gen) return;
                    if (!J.Bool(data, "ok", false))
                    {
                        alive = false; view.Connected = false;
                        string endText = J.Str(data, "error", "SSH 会话已关闭") + (logPath.Length > 0 ? " · 日志：" + logPath : "");
                        SshHostState hEnd = ActiveHost(); if (hEnd != null) { hEnd.Alive = false; hEnd.SessionId = sessionId; hEnd.LogPath = logPath; hEnd.EndStatus = endText; }
                        SetStatus(endText, Theme.Amber);
                        UpdateButtons();
                        return;
                    }
                    int nextCursor = J.Int(data, "cursor", cursor);
                    // 清屏请求与长轮询并发时丢弃晚到的旧游标响应，避免旧画面回填
                    if (nextCursor < cursor) continue;
                    cursor = nextCursor;
                    ApplyData(data);
                    string st = J.Str(data, "status");
                    if (st != "running" || !J.Bool(data, "alive", false)) { alive = false; view.Connected = false; UpdateButtons(); return; }
                }
            }

            private void ApplyData(Dictionary<string, object> data)
            {
                view.ApplyPayload(data);
                string st = J.Str(data, "status");
                bool isAlive = J.Bool(data, "alive", false);
                string err = J.Str(data, "error");
                string lp = J.Str(data, "log_path");
                if (lp.Length > 0) logPath = lp;
                object codeRaw = J.Get(data, "exit_code");
                string endStatus = null;
                if (st == "running")
                {
                    alive = isAlive;
                    view.Connected = isAlive;
                    if (isAlive) SetStatus("已连接 " + TargetText() + "  ·  " + J.Int(data, "cols", cols).ToString(CultureInfo.InvariantCulture) + "×" + J.Int(data, "rows", rows).ToString(CultureInfo.InvariantCulture) + (logPath.Length > 0 ? " · 正在记录日志" : ""), Theme.Green);
                }
                else if (st == "exited")
                {
                    alive = false; view.Connected = false;
                    string suffix = codeRaw == null ? "" : "（退出码 " + Convert.ToString(codeRaw, CultureInfo.InvariantCulture) + "）";
                    endStatus = "连接已断开 " + TargetText() + suffix + (err.Length > 0 ? " · " + err : "") + (logPath.Length > 0 ? " · 日志已保存：" + logPath : "");
                    SetStatus(endStatus, Theme.Amber);
                }
                else if (st == "closed")
                {
                    alive = false; view.Connected = false;
                    endStatus = "SSH 会话已关闭" + (err.Length > 0 ? " · " + err : "") + (logPath.Length > 0 ? " · 日志已保存：" + logPath : "");
                    SetStatus(endStatus, Theme.Muted);
                }
                else if (err.Length > 0) SetStatus(err, Theme.Red);
                SshHostState h = ActiveHost();
                if (h != null)
                {
                    h.Alive = alive && sessionId.Length > 0; h.SessionId = sessionId; h.LogPath = logPath;
                    h.Cols = cols; h.Rows = rows; h.Cursor = cursor;
                    if (st == "running") { if (isAlive) h.EndStatus = ""; }
                    else if (endStatus != null) h.EndStatus = endStatus;
                }
                UpdateButtons();
            }

            private void UpdateButtons()
            {
                SshHostState act = ActiveHost();
                if (act != null && ReferenceEquals(aiCtxHost, act)) SnapshotAiFieldsTo(act.Ai);
                bool live = alive && sessionId.Length > 0;
                bool busy = act != null ? act.Ai.Busy : aiBusy;
                bool hasResult = act != null ? act.Ai.HasResult : aiHasResult;
                // v3.0.50：工具栏不再提供「断开」按钮，会话对象仍兼容为空传入。
                if (disconnectBtn != null) disconnectBtn.Enabled = live;
                if (aiRunBtn != null) aiRunBtn.Enabled = live && !busy;
                if (aiStopBtn != null) aiStopBtn.Enabled = busy;
                if (aiExportBtn != null) aiExportBtn.Enabled = hasResult && !busy;
                SyncHostListStates();
            }
            // v3.0.57：把每台主机的存活会话 / AI 执行状态同步到左侧主机卡片（未连接不显示状态）。
            private void SyncHostListStates()
            {
                if (hostList == null || hostList.IsDisposed) return;
                var connected = new Dictionary<string, bool>();
                var busy = new Dictionary<string, bool>();
                foreach (var kv in hostStates)
                {
                    SshHostState h = kv.Value;
                    if (h == null) continue;
                    bool hostAlive = kv.Key == activeHostKey ? (alive && sessionId.Length > 0) : (h.Alive && h.SessionId.Length > 0);
                    connected[kv.Key] = hostAlive;
                    if (hostAlive && h.Ai != null && h.Ai.Busy) busy[kv.Key] = true;
                }
                hostList.SetStates(connected, busy);
            }

            internal void Send(string data)
            {
                if (String.IsNullOrEmpty(data)) return;
                if (!alive || sessionId.Length == 0) { SetStatus("SSH 会话未连接，输入未发送", Theme.Amber); return; }
                lock (gate) { inputQueue.Add(data); }
                if (!inputTimer.Enabled) inputTimer.Start();
            }

            private void PumpInput()
            {
                string chunk;
                lock (gate)
                {
                    if (inputQueue.Count == 0) { inputTimer.Stop(); return; }
                    if (inputBusy) return;
                    inputBusy = true;
                    chunk = inputQueue[0];
                    inputQueue.RemoveAt(0);
                }
                window.Observe(PumpChunk(sessionId, gen, chunk));
            }

            private async Task PumpChunk(string sid, int myGen, string chunk)
            {
                try
                {
                    if (!closed && myGen == gen && sid.Length > 0)
                        await window.backend.Post("api/ssh/input", J.Make("id", sid, "data", chunk));
                }
                catch (Exception ex)
                {
                    if (!closed && myGen == gen) SetStatus("发送输入失败：" + ex.Message, Theme.Red);
                }
                finally
                {
                    bool more;
                    lock (gate) { inputBusy = false; more = inputQueue.Count > 0; }
                    if (!closed && more && myGen == gen && !inputTimer.Enabled) inputTimer.Start();
                }
            }

            private void PushResize()
            {
                if (closed || !alive || sessionId.Length == 0) return;
                int c = view.FitCols, r = view.FitRows;
                if (c == cols && r == rows) return;
                cols = c; rows = r;
                window.Observe(ResizeAsync(sessionId, gen, c, r));
            }

            private async Task ResizeAsync(string sid, int myGen, int c, int r)
            {
                try { if (!closed && myGen == gen && sid.Length > 0) await window.backend.Post("api/ssh/resize", J.Make("id", sid, "cols", c, "rows", r)); }
                catch { }
            }

            internal void Disconnect()
            {
                SshHostState h = ActiveHost();
                string sid = sessionId;
                gen++; sessionId = ""; alive = false; cursor = 0; connecting = false;
                lock (gate) { inputQueue.Clear(); inputBusy = false; }
                try { inputTimer.Stop(); resizeTimer.Stop(); } catch { }
                view.Connected = false;
                if (sid.Length > 0)
                {
                    bool stopAi = h != null ? h.Ai.Busy : aiBusy;
                    string rid = h != null ? h.Ai.RequestId : aiRequestId;
                    if (stopAi) window.Observe(window.backend.Post("api/ssh/ai/stop", J.Make("request_id", rid, "id", sid)));
                    window.Observe(window.backend.Post("api/ssh/close", J.Make("id", sid)));
                }
                string savedLog = logPath;
                logPath = "";
                string endText = "已断开 SSH 会话" + (savedLog.Length > 0 ? " · 日志已保存：" + savedLog : "");
                if (h != null)
                {
                    h.SessionId = ""; h.Alive = false; h.Connecting = false; h.LogPath = ""; h.Cursor = 0; h.EndStatus = endText;
                }
                SetStatus(endText, Theme.Muted);
                UpdateButtons();
            }

            internal void Reconnect()
            {
                if (connHost.Length == 0) { SetStatus("请先在左侧主机列表点击主机连接", Theme.Amber); return; }
                if (connAuth == "password" && connPassword.Length == 0)
                {
                    if (connSavedPassword.Length > 0)
                    {
                        connPassword = connSavedPassword;
                    }
                    else
                    {
                        string pw = PromptPassword(connName.Length > 0 ? connName : TargetText(), TargetText());
                        if (pw == null) { SetStatus("已取消重连", Theme.Muted); return; }
                        connPassword = pw;
                    }
                }
                if (sessionId.Length > 0) Disconnect();
                window.Observe(Connect());
            }

            internal void ClearView()
            {
                // v3.0.39：类似执行 clear 的清屏——后端清空屏幕/回滚历史/滚动日志并在首行保留提示符，同时丢弃本地旧画面
                view.ClearHistory();
                if (!alive || sessionId.Length == 0)
                {
                    view.ResetView();
                    view.Focus();
                    return;
                }
                string sid = sessionId;
                int myGen = gen;
                window.Observe(ClearViewAsync(sid, myGen));
                view.Focus();
            }

            private async Task ClearViewAsync(string sid, int myGen)
            {
                try
                {
                    Dictionary<string, object> r = await window.backend.Post("api/ssh/clear", J.Make("id", sid));
                    if (closed || myGen != gen || sid != sessionId) return;
                    if (!J.Bool(r, "ok", false))
                    {
                        SetStatus(J.Str(r, "error", "清屏失败"), Theme.Amber);
                        return;
                    }
                    int nextCursor = J.Int(r, "cursor", cursor);
                    if (nextCursor >= cursor) cursor = nextCursor;
                    ApplyData(r);
                }
                catch (Exception ex)
                {
                    if (!closed && myGen == gen) SetStatus("清屏失败：" + ex.Message, Theme.Amber);
                }
            }

            internal void CopyOutput() { CopyOutput(false); }

            private void CopyOutput(bool all)
            {
                try
                {
                    bool hasSel = !all && view.HasSelection();
                    string text = hasSel ? view.SelectedText() : view.PlainText();
                    if (text.Length == 0) { SetStatus("终端没有可复制的文本", Theme.Amber); return; }
                    if (SshClipboard.TrySetText(text))
                        SetStatus(hasSel ? "已复制选中内容到剪贴板" : "已复制终端输出到剪贴板", Theme.Muted);
                    else
                        SetStatus("复制失败：剪贴板被其他程序占用，请稍后重试", Theme.Red);
                }
                catch (Exception ex) { SetStatus("复制失败：" + ex.Message, Theme.Red); }
            }

            /* 导出全部终端输出为文本文件（UTF-8 BOM + CRLF）。 */
            internal bool ExportOutput(string path)
            {
                string text = view.PlainText();
                string data = text + (text.Length > 0 ? "\r\n" : "");
                File.WriteAllText(path, data, new UTF8Encoding(true));
                SetStatus("已导出终端输出：" + path, Theme.Muted);
                return true;
            }

            internal void ExportOutput()
            {
                string host = connHost;
                var safe = new StringBuilder();
                for (int i = 0; i < host.Length && safe.Length < 60; i++)
                {
                    char ch = host[i];
                    safe.Append((ch == '.' || ch == '_' || ch == '-' || (ch >= '0' && ch <= '9') || (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z')) ? ch : '_');
                }
                string name = "ssh-" + (safe.Length > 0 ? safe.ToString() : "terminal") + "-" + DateTime.Now.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture) + ".txt";
                using (var dlg = new SaveFileDialog
                {
                    Title = "导出 SSH 终端输出", Filter = "文本文件 (*.txt)|*.txt|所有文件 (*.*)|*.*",
                    DefaultExt = "txt", AddExtension = true, FileName = name, OverwritePrompt = true
                })
                {
                    try
                    {
                        string dir = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
                        if (dir.Length > 0 && Directory.Exists(dir)) dlg.InitialDirectory = dir;
                    }
                    catch { }
                    if (dlg.ShowDialog(this.dlg) != DialogResult.OK) return;
                    try { ExportOutput(dlg.FileName); }
                    catch (Exception ex) { SetStatus("导出失败：" + ex.Message, Theme.Red); }
                }
            }

            /* ---------- AI 助手：在当前 SSH 会话中调用已配置的模型执行任务（v3.0.34：SSE 流式 + 卡片式结果） ---------- */
            private int AiWidthTwips()
            {
                try
                {
                    using (Graphics g = aiLog.CreateGraphics())
                        return Math.Max(1800, (int)((Math.Max(220, aiLog.ClientSize.Width - 26)) * 1440.0 / Math.Max(96f, g.DpiX)));
                }
                catch { return 4200; }
            }

            private void ShowAiLog(bool show)
            {
                SshHostState ah = ActiveHost();
                if (ah != null) ah.Ai.LogVisible = show;
                if (aiLogPanel == null || rightStack == null) return;
                if (aiSplitter != null)
                {
                    aiSplitter.Visible = show;
                    try
                    {
                        RowStyle sp = rightStack.RowStyles[2];
                        sp.SizeType = SizeType.Absolute;
                        sp.Height = show ? AiSplitterRowH : 0;
                    }
                    catch { }
                }
                if (aiLogPanel.Visible == show)
                {
                    if (show)
                    {
                        try
                        {
                            RowStyle cur = rightStack.RowStyles[5];
                            cur.SizeType = SizeType.Absolute; cur.Height = aiLogHeight;
                            rightStack.PerformLayout();
                        }
                        catch { }
                    }
                    return;
                }
                aiLogPanel.Visible = show;
                try
                {
                    RowStyle rs = rightStack.RowStyles[5];
                    rs.SizeType = SizeType.Absolute;
                    rs.Height = show ? aiLogHeight : 0;
                    rightStack.PerformLayout();
                }
                catch { }
            }

            private void ResetAiStreamState()
            {
                aiStepIndex = 0;
                aiDoneFinalized = false;
                aiReasonExpanded = true; aiReasonDone = false;
                aiReasonPart = null; aiStreamPart = null; aiRunningPart = null; aiAnswerPart = null;
                aiReasonText.Length = 0; aiStreamText.Length = 0; aiRunningText.Length = 0;
                aiRunningIndex = 0; aiRunningTool = ""; aiRunningCmd = "";
                Dictionary<string, object> ignored;
                while (aiEvents.TryDequeue(out ignored)) { }
                try { aiTimer.Stop(); } catch { }
            }

            private void RenderAiReason()
            {
                if (aiReasonPart == null || aiFeed == null) return;
                string value = Rtf.ReasoningTitle(!aiReasonDone, aiReasonText.Length, aiReasonExpanded);
                if (aiReasonExpanded) value += Rtf.ReasoningBody(aiReasonText.ToString());
                aiFeed.Replace(aiReasonPart, value);
            }

            private void FinishAiReason()
            {
                if (aiReasonPart == null || aiReasonDone) return;
                aiReasonDone = true; aiReasonExpanded = false;
                RenderAiReason();
            }

            private void FlushAiStreamAsPreamble()
            {
                if (aiStreamPart == null || aiFeed == null) return;
                string value = aiStreamText.ToString();
                if (!String.IsNullOrWhiteSpace(value)) aiFeed.Replace(aiStreamPart, SshAiTranscript.PreambleBlock(value));
                else aiFeed.Replace(aiStreamPart, "");
                aiStreamPart = null; aiStreamText.Length = 0;
            }

            private bool AiContextIsActive()
            {
                SshHostState act = ActiveHost();
                return act != null && ReferenceEquals(aiCtxHost, act);
            }

            private string CurrentModelName()
            {
                try { return J.Str(J.Map(window.config, "llm"), "model"); }
                catch { return ""; }
            }

            private void ExecuteInAiHost(SshHostState h, Action fn)
            {
                if (h == null || fn == null) return;
                SshHostState act = ActiveHost();
                if (ReferenceEquals(aiCtxHost, h))
                {
                    try { fn(); }
                    finally { SnapshotAiFieldsTo(h.Ai); }
                    return;
                }
                if (act != null && ReferenceEquals(aiCtxHost, act)) SnapshotAiFieldsTo(act.Ai);
                LoadAiFieldsFrom(h, false);
                try { fn(); }
                finally
                {
                    SnapshotAiFieldsTo(h.Ai);
                    if (act != null) LoadAiFieldsFrom(act, true);
                }
            }

            private void DrainAiEventsForHost(SshHostState h)
            {
                if (closed || h == null) return;
                SshHostState act = ActiveHost();
                if (ReferenceEquals(aiCtxHost, h))
                {
                    try { DrainAiEvents(); }
                    finally { SnapshotAiFieldsTo(h.Ai); }
                    return;
                }
                if (act != null && ReferenceEquals(aiCtxHost, act)) SnapshotAiFieldsTo(act.Ai);
                LoadAiFieldsFrom(h, false);
                try { DrainAiEvents(); }
                finally
                {
                    SnapshotAiFieldsTo(h.Ai);
                    if (act != null) LoadAiFieldsFrom(act, true);
                }
            }

            private void DrainAllAiEvents()
            {
                if (closed) return;
                var list = new List<SshHostState>(hostStates.Values);
                foreach (SshHostState h in list)
                {
                    if (closed) break;
                    if (h == null || (!h.Ai.Busy && (h.Ai.Events == null || h.Ai.Events.IsEmpty))) continue;
                    try { DrainAiEventsForHost(h); }
                    catch (Exception ex)
                    {
                        try { if (AiContextIsActive()) SetStatus("AI 界面渲染失败：" + ex.Message, Theme.Red); } catch { }
                    }
                }
            }

            private void DrainAiEvents()
            {
                if (closed) return;
                Dictionary<string, object> ev;
                string pendingType = ""; var pendingText = new StringBuilder();
                while (aiEvents.TryDequeue(out ev))
                {
                    if (ev == null) continue;
                    string type = J.Str(ev, "type");
                    if (type == "reasoning" || type == "delta")
                    {
                        if (pendingType.Length > 0 && pendingType != type)
                        {
                            HandleAiEvent(J.Make("type", pendingType, "text", pendingText.ToString()));
                            pendingText.Length = 0;
                        }
                        pendingType = type; pendingText.Append(J.Str(ev, "text"));
                    }
                    else
                    {
                        if (pendingText.Length > 0)
                        {
                            HandleAiEvent(J.Make("type", pendingType, "text", pendingText.ToString()));
                            pendingText.Length = 0; pendingType = "";
                        }
                        HandleAiEvent(ev);
                    }
                }
                if (pendingText.Length > 0) HandleAiEvent(J.Make("type", pendingType, "text", pendingText.ToString()));
            }

            private void HandleAiEvent(Dictionary<string, object> ev)
            {
                if (closed || aiFeed == null || ev == null) return;
                string type = J.Str(ev, "type");
                try
                {
                    switch (type)
                    {
                        case "reasoning":
                            aiReasonText.Append(J.Str(ev, "text"));
                            if (aiReasonPart == null)
                            {
                                aiReasonPart = aiFeed.Add("", delegate
                                {
                                    if (aiReasonPart == null) return;
                                    aiReasonExpanded = !aiReasonExpanded;
                                    RenderAiReason();
                                });
                            }
                            if (!aiReasonExpanded) aiReasonExpanded = true;
                            RenderAiReason();
                            SetAiStatus("AI执行中：模型思考中…（已输出 " + aiReasonText.Length.ToString(CultureInfo.InvariantCulture) + " 字）", Theme.Muted);
                            break;
                        case "delta":
                            FinishAiReason();
                            if (aiStreamPart == null) { aiStreamPart = aiFeed.Add(Rtf.StreamCardStart()); aiStreamText.Length = 0; }
                            string deltaText = J.Str(ev, "text");
                            aiStreamText.Append(deltaText);
                            aiFeed.Extend(aiStreamPart, deltaText, 1, true);
                            SetAiStatus("AI执行中：正在生成回答…", Theme.Muted);
                            break;
                        case "answer_reset":
                            FlushAiStreamAsPreamble();
                            break;
                        case "step_start":
                            FinishAiReason();
                            FlushAiStreamAsPreamble();
                            aiRunningIndex = J.Int(ev, "index", aiStepIndex + 1);
                            if (aiRunningIndex <= 0) aiRunningIndex = aiStepIndex + 1;
                            aiRunningTool = J.Str(ev, "tool");
                            aiRunningCmd = J.Str(ev, "command", aiRunningTool);
                            aiRunningText.Length = 0;
                            string runRtf = SshAiTranscript.StepRunningBlock(aiRunningIndex, aiRunningTool, aiRunningCmd, "");
                            if (aiRunningPart == null) aiRunningPart = aiFeed.Add(runRtf);
                            else aiFeed.Replace(aiRunningPart, runRtf);
                            SetAiStatus("AI执行中：正在执行步骤 " + aiRunningIndex.ToString(CultureInfo.InvariantCulture) + "…", Theme.Muted);
                            break;
                        case "step_output":
                            string liveText = J.Str(ev, "output");
                            aiRunningText.Length = 0; aiRunningText.Append(liveText);
                            string liveRtf = SshAiTranscript.StepRunningBlock(aiRunningIndex, aiRunningTool, aiRunningCmd, liveText);
                            if (aiRunningPart == null) aiRunningPart = aiFeed.Add(liveRtf);
                            else aiFeed.Replace(aiRunningPart, liveRtf);
                            break;
                        case "step":
                            Dictionary<string, object> step = J.Map(ev, "step");
                            int stepNo = J.Int(ev, "index", aiStepIndex + 1);
                            if (stepNo <= 0) stepNo = aiStepIndex + 1;
                            aiStepIndex = Math.Max(aiStepIndex, stepNo);
                            aiSteps.Add(step);
                            string stepRtf = SshAiTranscript.StepBlock(stepNo, step) + SshAiTranscript.CardGap();
                            if (aiRunningPart == null) aiFeed.Add(stepRtf);
                            else { aiFeed.Replace(aiRunningPart, stepRtf); aiRunningPart = null; }
                            SetAiStatus("AI执行中：已完成 " + aiStepIndex.ToString(CultureInfo.InvariantCulture) + " 步，模型继续处理…", Theme.Muted);
                            break;
                        case "error":
                            aiError = J.Str(ev, "error", "模型执行失败");
                            SetAiStatus("AI执行中：遇到错误…", Theme.Red);
                            break;
                        case "done":
                            FinalizeAi(J.Map(ev, "result"));
                            break;
                    }
                }
                catch (Exception ex)
                {
                    try { if (AiContextIsActive()) SetStatus("AI 界面渲染失败：" + ex.Message, Theme.Red); } catch { }
                }
            }

            private void FinalizeAi(Dictionary<string, object> raw)
            {
                if (closed || aiDoneFinalized || aiFeed == null) return;
                aiDoneFinalized = true;
                Dictionary<string, object> r = raw ?? new Dictionary<string, object>();
                FinishAiReason();
                if (aiRunningPart != null) { aiFeed.Replace(aiRunningPart, ""); aiRunningPart = null; }
                List<Dictionary<string, object>> steps = J.List(r, "steps");
                if (steps != null && steps.Count > aiSteps.Count)
                {
                    for (int i = aiSteps.Count; i < steps.Count; i++)
                    {
                        aiStepIndex++;
                        Dictionary<string, object> extra = steps[i] ?? new Dictionary<string, object>();
                        aiSteps.Add(extra);
                        aiFeed.Add(SshAiTranscript.StepBlock(aiStepIndex, extra) + SshAiTranscript.CardGap());
                    }
                }
                if (J.Bool(r, "cancelled", false))
                {
                    aiCancelled = true;
                    FlushAiStreamAsPreamble();
                    aiFeed.Add(SshAiTranscript.CancelledBlock());
                    SetAiStatus("已停止", Theme.Amber);
                    if (AiContextIsActive()) SetStatus("AI 助手任务已停止", Theme.Amber);
                }
                else if (J.Bool(r, "ok", false))
                {
                    aiAnswer = J.Str(r, "answer");
                    if (aiAnswer.Length == 0 && aiStreamText.Length > 0) aiAnswer = aiStreamText.ToString();
                    if (aiAnswerPart == null)
                    {
                        string block = SshAiTranscript.AnswerBlock(aiAnswer, AiWidthTwips());
                        if (aiStreamPart != null)
                        {
                            aiFeed.Replace(aiStreamPart, block);
                            aiAnswerPart = aiStreamPart;
                            aiStreamPart = null; aiStreamText.Length = 0;
                        }
                        else aiAnswerPart = aiFeed.Add(block);
                    }
                    else aiFeed.ReplaceMarkdown(aiAnswerPart, aiAnswer, true);
                    SetAiStatus("完成" + (aiSteps.Count > 0 ? "（" + aiSteps.Count.ToString(CultureInfo.InvariantCulture) + " 步）" : ""), Theme.Green);
                    if (AiContextIsActive()) SetStatus("AI 助手已完成任务", Theme.Green);
                }
                else
                {
                    string errText = J.Str(r, "error", aiError.Length > 0 ? aiError : "模型未返回结果");
                    aiError = errText;
                    FlushAiStreamAsPreamble();
                    aiFeed.Add(SshAiTranscript.ErrorBlock(errText));
                    SetAiStatus("失败：" + errText, Theme.Red);
                    if (AiContextIsActive()) SetStatus("AI 助手执行失败", Theme.Amber);
                }
                aiElapsedMs = (int)Math.Max(0, (DateTime.Now - aiStartedAt).TotalMilliseconds);
                aiFinishedAt = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture);
                aiHasResult = true;
                try { aiFeed.ScrollToBottom(); } catch { }
                UpdateButtons();
            }

            internal async Task RunAiAsync()
            {
                if (aiBusy) return;
                SshHostState target = ActiveHost();
                if (!alive || sessionId.Length == 0 || target == null)
                {
                    SetStatus("请先在左侧主机列表点击主机连接，再点击「AI执行」", Theme.Amber);
                    SetAiStatus("SSH 未连接：请先点击左侧主机连接", Theme.Amber);
                    return;
                }
                string text = aiBox == null ? "" : (aiBox.Text ?? "").Trim();
                if (text.Length == 0)
                {
                    SetStatus("请输入要交给模型的任务", Theme.Amber);
                    if (aiBox != null) aiBox.Focus();
                    return;
                }
                if (settings.ContainsKey("ai_exec_enabled") && !J.Bool(settings, "ai_exec_enabled", true))
                {
                    SetStatus("已在 SSH 终端「设置」中关闭「允许模型执行命令」，请先开启", Theme.Amber);
                    SetAiStatus("允许模型执行命令已关闭：请在「设置」中开启", Theme.Amber);
                    return;
                }
                aiBox.Text = "";
                ShowAiLog(true);
                ResetAiStreamState();
                aiEvents = target.Ai.Events;
                aiTask = text; aiAnswer = ""; aiError = ""; aiCancelled = false; aiHasResult = false;
                aiSteps.Clear(); aiStartedAt = DateTime.Now; aiFinishedAt = ""; aiElapsedMs = 0; aiHost = TargetText();
                try
                {
                    aiFeed.ClearFeed();
                    aiFeed.Add(SshAiTranscript.UserBlock(text));
                    aiFeed.Add(SshAiTranscript.AssistantHead(CurrentModelName()));
                    aiFeed.ScrollToBottom();
                }
                catch { try { aiLog.Text = ""; } catch { } }
                aiRequestId = "native-ssh-ai-" + DateTime.Now.ToString("HHmmssfff", CultureInfo.InvariantCulture);
                string reqId = aiRequestId;
                string sid = sessionId;
                ConcurrentQueue<Dictionary<string, object>> queue = target.Ai.Events;
                aiBusy = true;
                SnapshotAiFieldsTo(target.Ai);
                UpdateButtons();
                SetAiStatus("模型正在处理…（会在当前终端会话中执行命令）", Theme.Muted);
                aiTimer.Interval = 40;
                try { aiTimer.Start(); } catch { }
                try
                {
                    await window.backend.StreamPost("api/ssh/ai/stream", J.Make("id", sid, "text", text, "request_id", reqId),
                        delegate(Dictionary<string, object> ev) { if (ev != null) queue.Enqueue(ev); });
                    if (!closed && HasHostState(target))
                    {
                        try { aiTimer.Stop(); } catch { }
                        DrainAiEventsForHost(target);
                        if (!target.Ai.DoneFinalized)
                            ExecuteInAiHost(target, delegate { if (!aiDoneFinalized) FinalizeAi(J.Make("ok", false, "error", "连接中断：未收到完整结果", "cancelled", false, "answer", "")); });
                    }
                }
                catch (Exception ex)
                {
                    if (!closed && HasHostState(target))
                    {
                        try { aiTimer.Stop(); } catch { }
                        DrainAiEventsForHost(target);
                        if (!target.Ai.DoneFinalized)
                            ExecuteInAiHost(target, delegate { if (!aiDoneFinalized) FinalizeAi(J.Make("ok", false, "error", ex.Message, "cancelled", false, "answer", "")); });
                    }
                }
                finally
                {
                    bool stillHost = HasHostState(target);
                    if (stillHost && ReferenceEquals(aiCtxHost, target))
                    {
                        if (reqId == aiRequestId) { aiBusy = false; aiRequestId = ""; }
                        SnapshotAiFieldsTo(target.Ai);
                    }
                    else
                    {
                        if (reqId == target.Ai.RequestId) { target.Ai.Busy = false; target.Ai.RequestId = ""; }
                    }
                    if (!closed)
                    {
                        UpdateButtons();
                        if (stillHost && ReferenceEquals(ActiveHost(), target) && aiBox != null) aiBox.Focus();
                        if (AnyAiBusy()) { aiTimer.Interval = 40; try { if (!aiTimer.Enabled) aiTimer.Start(); } catch { } }
                        else { try { aiTimer.Stop(); } catch { } }
                    }
                }
            }

            internal void StopAi()
            {
                if (!aiBusy) return;
                SetAiStatus("正在停止…", Theme.Muted);
                string rid = aiRequestId, sid = sessionId;
                try { window.Observe(window.backend.Post("api/ssh/ai/stop", J.Make("request_id", rid, "id", sid))); }
                catch { }
            }

            internal void PasteClipboard() { PasteClipboard(false); }

            private void PasteClipboard(bool enter)
            {
                string text = SshClipboard.TryGetText();
                if (text == null) { SetStatus("剪贴板中没有可粘贴的文本", Theme.Amber); return; }
                if (text.Length == 0) { SetStatus("剪贴板文本为空，未粘贴", Theme.Amber); return; }
                if (!alive || sessionId.Length == 0) { SetStatus("SSH 会话未连接，无法粘贴", Theme.Amber); return; }
                Send(text.Replace("\r\n", "\r").Replace("\n", "\r") + (enter ? "\r" : ""));
                SetStatus(enter ? "已粘贴剪贴板内容并回车" : "已粘贴剪贴板内容到终端", Theme.Muted);
                view.Focus();
            }

            /* ---------- 设置弹窗 / 主机管理弹窗 ---------- */
            private static void SyncFlowWidth(FlowLayoutPanel flow)
            {
                if (flow == null || flow.IsDisposed) return;
                try
                {
                    int avail = flow.ClientSize.Width - flow.Padding.Horizontal - 2;
                    if (flow.VerticalScroll.Visible) avail -= SystemInformation.VerticalScrollBarWidth;
                    int w = Math.Max(150, avail);
                    foreach (Control c in flow.Controls) { if (c.Visible && c.Width != w) c.Width = w; }
                }
                catch { }
            }

            private void ApplySettingsFromDict(Dictionary<string, object> st)
            {
                if (st != null && st.Count > 0) settings = st;
                try { view.SetTerminalFontSize(J.Int(settings, "font_size", 13)); } catch { }
            }

            // v3.0.49：SSH 文件传输（本地上传到主机 / 从主机下载到本地）
            internal async Task UploadDialogAsync()
            {
                if (!alive || sessionId.Length == 0) { SetStatus("SSH 未连接，无法上传文件", Theme.Amber); return; }
                string[] files;
                using (var ofd = new OpenFileDialog { Title = "选择要上传到主机的文件", Multiselect = true, CheckFileExists = true })
                {
                    if (ofd.ShowDialog(dlg) != DialogResult.OK) return;
                    files = ofd.FileNames;
                }
                if (files == null || files.Length == 0) return;
                string dir = window.Prompt(dlg, "上传文件到主机", "目标主机目录", ".", "留空或 . 上传到主机家目录，可填 /tmp 等绝对路径");
                if (dir == null) return;
                await StartUploadAsync(files, dir);
            }

            internal async Task<Dictionary<string, object>> StartUploadAsync(string[] paths, string remoteDir)
            {
                if (!alive || sessionId.Length == 0) { SetStatus("SSH 未连接，无法上传文件", Theme.Amber); return null; }
                string dir = String.IsNullOrWhiteSpace(remoteDir) ? "." : remoteDir.Trim();
                var list = new List<string>();
                if (paths != null) foreach (string p in paths) if (!String.IsNullOrWhiteSpace(p)) list.Add(p.Trim());
                if (list.Count == 0) { SetStatus("请选择要上传的本地文件", Theme.Amber); return null; }
                lastResumableTid = "";
                SetStatus("正在上传 " + list.Count.ToString(CultureInfo.InvariantCulture) + " 个文件到 " + dir + "…", Theme.Muted);
                Dictionary<string, object> r;
                try { r = await window.backend.Post("api/ssh/upload", J.Make("id", sessionId, "paths", list.ToArray(), "remote_dir", dir)); }
                catch (Exception ex) { SetStatus("上传失败：" + ex.Message, Theme.Red); window.ShowNotice(dlg, "上传文件失败", ex.Message); return null; }
                Dictionary<string, object> info = await WaitTransferAsync(r, "upload");
                if (info != null && J.Str(info, "state") == "done")
                {
                    string msg = J.Str(info, "message", "文件已上传");
                    SetStatus(msg, Theme.Green);
                    window.SetStatus(msg);
                    try { await window.backend.Post("api/ssh/transfer/release", J.Make("id", J.Str(info, "id"))); } catch { }
                }
                return info;
            }

            internal async Task DownloadDialogAsync()
            {
                if (!alive || sessionId.Length == 0) { SetStatus("SSH 未连接，无法下载文件", Theme.Amber); return; }
                string remote = window.Prompt(dlg, "从主机下载文件", "远端文件或目录路径", "", "例如 /etc/hosts 或 /var/log（目录会以压缩包保存）");
                if (remote == null) return;
                remote = remote.Trim();
                if (remote.Length == 0) return;
                await StartDownloadAsync(remote);
            }

            internal async Task<string> StartDownloadAsync(string remotePath)
            {
                if (!alive || sessionId.Length == 0) { SetStatus("SSH 未连接，无法下载文件", Theme.Amber); return ""; }
                lastResumableTid = "";
                SetStatus("正在从主机下载 " + remotePath + "…", Theme.Muted);
                Dictionary<string, object> start;
                try { start = await window.backend.Post("api/ssh/download", J.Make("id", sessionId, "remote_path", remotePath)); }
                catch (Exception ex) { SetStatus("下载失败：" + ex.Message, Theme.Red); window.ShowNotice(dlg, "下载文件失败", ex.Message); return ""; }
                Dictionary<string, object> info = await WaitTransferAsync(start, "download");
                if (info == null) return "";
                return await SaveDownloadedAsync(info);
            }

            // v3.0.58 增补：下载完成后的保存 / 打开 / 释放逻辑（首传与续传共用）
            private async Task<string> SaveDownloadedAsync(Dictionary<string, object> info)
            {
                if (info == null) return "";
                List<Dictionary<string, object>> files = J.List(info, "files");
                string tid = J.Str(info, "id");
                string url;
                string defaultName;
                if (files.Count == 1)
                {
                    string rel = J.Str(files[0], "name");
                    defaultName = Path.GetFileName(rel.Replace('/', '\\'));
                    if (defaultName.Length == 0) defaultName = "download.bin";
                    url = "api/ssh/transfer/file?id=" + EscKey(tid) + "&name=" + EscKey(rel);
                }
                else
                {
                    url = "api/ssh/transfer/archive?id=" + EscKey(tid);
                    defaultName = "ssh-download.zip";
                }
                string savePath;
                using (var sfd = new SaveFileDialog { Title = "保存从主机下载的文件", FileName = defaultName, Filter = "所有文件 (*.*)|*.*", AddExtension = true, OverwritePrompt = true })
                {
                    if (sfd.ShowDialog(dlg) != DialogResult.OK)
                    {
                        try { await window.backend.Post("api/ssh/transfer/release", J.Make("id", tid)); } catch { }
                        SetStatus("已取消保存下载的文件", Theme.Amber);
                        return "";
                    }
                    savePath = sfd.FileName;
                }
                try
                {
                    await window.backend.Download(url, savePath);
                    string okMsg = "已下载到：" + savePath;
                    SetStatus(okMsg, Theme.Green);
                    window.SetStatus("SSH 文件已下载：" + savePath);
                    try { if (File.Exists(savePath)) System.Diagnostics.Process.Start("explorer.exe", "/select,\"" + savePath + "\""); } catch { }
                }
                catch (Exception ex)
                {
                    SetStatus("保存下载文件失败：" + ex.Message, Theme.Red);
                    window.ShowNotice(dlg, "保存下载文件失败", ex.Message);
                    savePath = "";
                }
                try { await window.backend.Post("api/ssh/transfer/release", J.Make("id", tid)); } catch { }
                return savePath;
            }

            private static long TransferLong(Dictionary<string, object> obj, string key)
            {
                long n; return Int64.TryParse(J.Str(obj, key), NumberStyles.Integer, CultureInfo.InvariantCulture, out n) ? n : 0L;
            }
            private static string TransferBytes(long value)
            {
                if (value >= 1024L * 1024L * 1024L) return (value / (1024.0 * 1024.0 * 1024.0)).ToString("0.0", CultureInfo.InvariantCulture) + " GB";
                if (value >= 1024L * 1024L) return (value / (1024.0 * 1024.0)).ToString("0.0", CultureInfo.InvariantCulture) + " MB";
                if (value >= 1024L) return (value / 1024.0).ToString("0.0", CultureInfo.InvariantCulture) + " KB";
                return value.ToString(CultureInfo.InvariantCulture) + " B";
            }
            private static string TransferEta(int seconds)
            {
                if (seconds < 0) return "";
                if (seconds >= 3600) return (seconds / 3600).ToString(CultureInfo.InvariantCulture) + ":" + ((seconds % 3600) / 60).ToString("00", CultureInfo.InvariantCulture) + ":" + (seconds % 60).ToString("00", CultureInfo.InvariantCulture);
                return (seconds / 60).ToString(CultureInfo.InvariantCulture) + ":" + (seconds % 60).ToString("00", CultureInfo.InvariantCulture);
            }
            // v3.0.58 增补：格式化传输进度（百分比 / 已传÷总量 / 速度 / 剩余时间 / 文件序号 / 当前文件）
            private static string TransferProgressText(Dictionary<string, object> info, string verb)
            {
                if (info == null) return "";
                Dictionary<string, object> p = J.Map(info, "progress");
                if (p.Count == 0) return "";
                var bits = new List<string>();
                int pct = J.Int(p, "percent", 0); if (pct < 0) pct = 0; if (pct > 100) pct = 100;
                bits.Add("正在" + verb + " " + pct.ToString(CultureInfo.InvariantCulture) + "%");
                long total = TransferLong(p, "total");
                if (total > 0) bits.Add(TransferBytes(TransferLong(p, "transferred")) + " / " + TransferBytes(total));
                long speed = TransferLong(p, "speed");
                if (speed > 0) bits.Add(TransferBytes(speed) + "/s");
                if (J.Get(p, "eta") != null && J.Str(p, "eta").Length > 0) bits.Add("剩余 " + TransferEta(J.Int(p, "eta", 0)));
                int filesTotal = J.Int(p, "files_total", 0);
                if (filesTotal > 0) bits.Add("文件 " + J.Int(p, "files_done", 0).ToString(CultureInfo.InvariantCulture) + "/" + filesTotal.ToString(CultureInfo.InvariantCulture));
                string current = J.Str(p, "current");
                if (current.Length > 0) bits.Add(current.Length > 28 ? current.Substring(0, 28) + "…" : current);
                int resumedFiles = J.Int(p, "resumed_files", 0);
                if (resumedFiles > 0) bits.Add("续传自 " + resumedFiles.ToString(CultureInfo.InvariantCulture) + " 个已完成文件");
                else { long resumedFrom = TransferLong(p, "resumed_from"); if (resumedFrom > 0) bits.Add("续传自 " + TransferBytes(resumedFrom)); }
                return String.Join(" · ", bits.ToArray());
            }

            private async Task<Dictionary<string, object>> WaitTransferAsync(Dictionary<string, object> start, string direction)
            {
                Dictionary<string, object> info = start == null ? null : J.Map(start, "transfer");
                if (info != null && J.Str(info, "direction").Length > 0) direction = J.Str(info, "direction");
                string verb = direction == "upload" ? "上传" : "下载";
                string tid = info == null ? "" : J.Str(info, "id");
                if (tid.Length == 0) { SetStatus(verb + "失败：未返回传输任务", Theme.Red); return null; }
                DateTime deadline = DateTime.UtcNow.AddMinutes(30);
                while (DateTime.UtcNow < deadline && !closed)
                {
                    string state = info == null ? "" : J.Str(info, "state");
                    if (state != "running") break;
                    string label = info == null ? "" : TransferProgressText(info, verb);
                    if (label.Length == 0 && info != null) label = J.Str(info, "message", "正在" + verb + "…");
                    try { SetStatus(label.Length > 0 ? label : ("正在" + verb + "…"), Theme.Muted); } catch { }
                    await Task.Delay(220);
                    try
                    {
                        Dictionary<string, object> sr = await window.backend.Get("api/ssh/transfer/status?id=" + EscKey(tid));
                        info = J.Map(sr, "transfer");
                    }
                    catch (Exception ex) { SetStatus(verb + "状态读取失败：" + ex.Message, Theme.Red); return null; }
                }
                string finalState = info == null ? "" : J.Str(info, "state");
                if (finalState == "done") return info;
                bool resumable = info != null && (J.Bool(info, "resumable") || J.Bool(J.Map(info, "progress"), "resumable"));
                string tip = resumable ? "（可右键终端选择「续传上次传输」继续）" : "";
                if (finalState == "running") { SetStatus(verb + "超时" + tip, Theme.Red); }
                else if (finalState == "cancelled") { SetStatus("已取消文件" + verb + tip, Theme.Amber); }
                else
                {
                    string err = info == null ? "" : J.Str(info, "error", J.Str(info, "message", verb + "失败"));
                    SetStatus(verb + "失败：" + err + tip, Theme.Red);
                    if (!closed && dlg != null && !dlg.IsDisposed) window.ShowNotice(dlg, "SSH 文件" + verb + "失败", err + (resumable ? "\n\n已完成的部分会保留：右键终端选择「续传上次传输」可从断点继续。" : ""));
                }
                if (resumable) lastResumableTid = tid;
                else
                {
                    if (tid == lastResumableTid) lastResumableTid = "";
                    try { await window.backend.Post("api/ssh/transfer/release", J.Make("id", tid)); } catch { }
                }
                return null;
            }

            // v3.0.58 增补：续传上次中断的上传 / 下载任务（上传跳过已完成文件，下载在新临时目录重新拉取）
            internal async Task<Dictionary<string, object>> ResumeLastTransferAsync()
            {
                string tid = lastResumableTid;
                if (tid.Length == 0) { SetStatus("没有可续传的文件传输任务", Theme.Amber); return null; }
                Dictionary<string, object> r;
                try { r = await window.backend.Post("api/ssh/transfer/resume", J.Make("id", tid)); }
                catch (Exception ex)
                {
                    SetStatus("续传失败：" + ex.Message, Theme.Red);
                    if (dlg != null && !dlg.IsDisposed) window.ShowNotice(dlg, "续传文件失败", ex.Message);
                    return null;
                }
                lastResumableTid = "";
                try { await window.backend.Post("api/ssh/transfer/release", J.Make("id", tid)); } catch { }
                Dictionary<string, object> started = J.Map(r, "transfer");
                string direction = J.Str(started, "direction", "upload");
                SetStatus("正在续传上次中断的" + (direction == "upload" ? "上传" : "下载") + "…", Theme.Muted);
                Dictionary<string, object> info = await WaitTransferAsync(r, direction);
                if (info == null) return null;
                if (direction == "upload")
                {
                    string msg = J.Str(info, "message", "文件已上传");
                    SetStatus(msg, Theme.Green); window.SetStatus(msg);
                    try { await window.backend.Post("api/ssh/transfer/release", J.Make("id", J.Str(info, "id"))); } catch { }
                    return info;
                }
                string saved = await SaveDownloadedAsync(info);
                return saved.Length > 0 ? info : null;
            }

            internal async Task OpenSettingsDialog()
            {
                try
                {
                    var r = await window.backend.Get("api/ssh/settings");
                    if (!closed)
                    {
                        Dictionary<string, object> st = J.Map(r, "settings");
                        if (st.Count > 0) settings = st;
                    }
                }
                catch { }
                if (closed) return;
                using (var d = new SshSettingsDialog(this)) d.ShowDialog(dlg);
            }

            internal void OpenHostsDialog()
            {
                OpenHostsDialog("", "", false);
            }

            private sealed class SshSettingsDialog : IDisposable
            {
                private readonly SshTerminalSession owner;
                private readonly Form sd;
                private NumericUpDown fontNum, rounds;
                private CheckBox defLog, trustNew, aiExec;
                private TextBox defDir;

                internal SshSettingsDialog(SshTerminalSession owner)
                {
                    this.owner = owner;
                    // v3.0.33：精简 SSH 设置弹窗，删除右侧整栏说明文字，仅保留左侧默认选项表单
                    sd = owner.window.SurfaceDialog("SSH 终端设置", 560, 500, 360);
                    sd.Padding = new Padding(16, 12, 16, 12);
                    var layout = Stack(24, -100, 40);
                    Place(layout, 0, DialogHero(null, "SSH 终端设置", "默认终端选项"));

                    var body = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.Background };
                    body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                    body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));

                    fontNum = new NumericUpDown { Minimum = 10, Maximum = 20, Value = 13, TextAlign = HorizontalAlignment.Left, AccessibleName = "SSH 终端字号" };
                    defLog = new CheckBox { Text = "默认自动保存终端日志（.log）", AutoSize = false, Height = 24, Margin = new Padding(0, 0, 0, 6), BackColor = Theme.White, ForeColor = Theme.Ink, Font = Theme.Normal, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false, AccessibleName = "SSH 默认自动保存日志" };
                    defDir = new TextBox { AccessibleName = "SSH 默认日志目录" };
                    defDir.HandleCreated += delegate { SendMessageText(defDir.Handle, 0x1501, IntPtr.Zero, "留空使用默认日志目录"); };
                    trustNew = new CheckBox { Text = "首次连接默认自动信任主机指纹（TOFU）", AutoSize = false, Height = 24, Margin = new Padding(0, 0, 0, 6), BackColor = Theme.White, ForeColor = Theme.Ink, Font = Theme.Normal, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false, AccessibleName = "SSH 默认信任新主机指纹" };
                    aiExec = new CheckBox { Text = "允许模型在 SSH 会话中执行命令", AutoSize = false, Height = 24, Margin = new Padding(0, 0, 0, 6), BackColor = Theme.White, ForeColor = Theme.Ink, Font = Theme.Normal, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false, AccessibleName = "SSH 允许模型执行命令" };
                    rounds = new NumericUpDown { Minimum = 1, Maximum = 30, Value = 12, TextAlign = HorizontalAlignment.Left, AccessibleName = "SSH 模型最大轮数" };

                    var left = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoScroll = true, BackColor = Theme.White, Padding = new Padding(0, 0, 2, 0), Margin = new Padding(0) };
                    left.Controls.Add(owner.window.SshSideField("终端字号（10-20）", owner.window.InputShell(fontNum, 34), 34, 6));
                    left.Controls.Add(defLog);

                    var dirRow = new TableLayoutPanel { ColumnCount = 3, RowCount = 1, Margin = new Padding(0, 0, 0, 5), Padding = new Padding(0), BackColor = Theme.White, Height = 36 };
                    dirRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                    dirRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 64));
                    dirRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 108));
                    dirRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                    Control dirShell = owner.window.InputShell(defDir, 36); dirShell.Margin = new Padding(0, 0, 6, 0); dirShell.Dock = DockStyle.Fill;
                    var dirBrowse = (RoundedButton)Btn("浏览…", null); dirBrowse.Height = 36; dirBrowse.Dock = DockStyle.Fill; dirBrowse.Margin = new Padding(0, 0, 6, 0);
                    var dirOpen = (RoundedButton)Btn("打开日志目录", null); dirOpen.Height = 36; dirOpen.Width = 108; dirOpen.Dock = DockStyle.Fill; dirOpen.Margin = new Padding(0); dirOpen.AccessibleName = "打开日志目录";
                    dirOpen.ForeColor = Theme.Green; dirOpen.Font = Theme.Bold;
                    dirRow.Controls.Add(dirShell, 0, 0);
                    dirRow.Controls.Add(dirBrowse, 1, 0);
                    dirRow.Controls.Add(dirOpen, 2, 0);
                    dirOpen.Click += async delegate
                    {
                        try
                        {
                            Dictionary<string, object> r = await owner.window.backend.Post("api/ssh/open-log-dir", J.Make("log_dir", defDir.Text.Trim()));
                            if (owner.closed || sd.IsDisposed) return;
                            owner.SetStatus("已打开日志目录：" + J.Str(r, "path"), Theme.Green);
                        }
                        catch (Exception ex)
                        {
                            if (!owner.closed && !sd.IsDisposed) owner.window.ShowNotice(sd, "打开日志目录失败", ex.Message);
                        }
                    };
                    left.Controls.Add(owner.window.SshSideField("默认日志目录（留空使用 data\\ssh_logs）", dirRow, 36, 6));
                    left.Controls.Add(trustNew);
                    left.Controls.Add(aiExec);
                    left.Controls.Add(owner.window.SshSideField("模型最大工具调用轮数（1-30）", owner.window.InputShell(rounds, 34), 34, 6));
                    left.Layout += delegate { SyncFlowWidth(left); };
                    left.Resize += delegate { SyncFlowWidth(left); };
                    var leftCard = DialogCard(left, 12); leftCard.Margin = new Padding(0);
                    body.Controls.Add(leftCard, 0, 0);
                    Place(layout, 1, body);

                    var cancelBtn = (RoundedButton)Btn("取消", null); cancelBtn.DialogResult = DialogResult.Cancel;
                    var saveBtn = (RoundedButton)Btn("保存设置", null, true);
                    Place(layout, 2, DialogActions(cancelBtn, saveBtn));

                    cancelBtn.Click += delegate { sd.Close(); };
                    saveBtn.Click += async delegate { await SaveAsync(); };
                    dirBrowse.Click += delegate
                    {
                        using (var pick = new FolderBrowserDialog { Description = "选择 SSH 默认日志保存目录", ShowNewFolderButton = true })
                        {
                            try { string cur = defDir.Text.Trim(); if (cur.Length > 0 && Directory.Exists(cur)) pick.SelectedPath = cur; } catch { }
                            if (pick.ShowDialog(sd) == DialogResult.OK) defDir.Text = pick.SelectedPath;
                        }
                    };
                    sd.Shown += delegate
                    {
                        try
                        {
                            fontNum.Value = Math.Max(10, Math.Min(20, J.Int(owner.settings, "font_size", 13)));
                            defLog.Checked = J.Bool(owner.settings, "default_save_log", false);
                            defDir.Text = J.Str(owner.settings, "default_log_dir");
                            trustNew.Checked = J.Bool(owner.settings, "trust_new", true);
                            aiExec.Checked = J.Bool(owner.settings, "ai_exec_enabled", true);
                            rounds.Value = Math.Max(1, Math.Min(30, J.Int(owner.settings, "ai_max_rounds", 12)));
                        }
                        catch { }
                        left.PerformLayout();
                        SyncFlowWidth(left);
                    };
                    sd.AcceptButton = saveBtn;
                    sd.CancelButton = cancelBtn;
                    sd.Controls.Add(layout);
                }

                private async Task SaveAsync()
                {
                    var body = J.Make("font_size", (int)fontNum.Value, "default_save_log", defLog.Checked,
                        "default_log_dir", defDir.Text.Trim(), "trust_new", trustNew.Checked,
                        "ai_exec_enabled", aiExec.Checked, "ai_max_rounds", (int)rounds.Value);
                    try
                    {
                        var r = await owner.window.backend.Post("api/ssh/settings", body);
                        if (owner.closed) return;
                        if (sd.IsDisposed) return;
                        Dictionary<string, object> st = J.Map(r, "settings");
                        owner.ApplySettingsFromDict(st.Count > 0 ? st : body);
                        owner.SetStatus("SSH 终端设置已保存", Theme.Green);
                        sd.Close();
                    }
                    catch (Exception ex)
                    {
                        if (!owner.closed && !sd.IsDisposed) owner.window.ShowNotice(sd, "保存 SSH 设置失败", ex.Message);
                    }
                }

                internal void ShowDialog(Form ownerForm)
                {
                    sd.ShowDialog(ownerForm);
                }

                public void Dispose()
                {
                    try { sd.Dispose(); } catch { }
                }
            }

            // 密码认证主机连接前弹窗询问本次密码（不保存；留空则在终端中手动输入）。
            private sealed class SshPasswordDialog : IDisposable
            {
                private readonly Form pd;
                private readonly TextBox box;
                internal string PasswordValue { get { return box.Text ?? ""; } }

                internal SshPasswordDialog(SshTerminalSession owner, string name, string target)
                {
                    // v3.0.50：按内容收紧窗口高度（原 248 底部有大片空白），说明行 24 + 密码卡片 80 + 按钮行 40 + 上下内边距 20。
                    pd = owner.window.SurfaceDialog("连接 · 输入 SSH 密码", 540, 168, 150);
                    pd.Padding = new Padding(16, 10, 16, 10);
                    var layout = Stack(24, 80, 40);
                    Place(layout, 0, DialogHero(null, "连接 " + (name.Length > 0 ? name : target), "目标：" + target + " · 密码仅本次连接使用，不保存；留空可在终端中手动输入"));
                    box = new TextBox { UseSystemPasswordChar = true, AccessibleName = "SSH 连接密码" };
                    box.HandleCreated += delegate { SendMessageText(box.Handle, 0x1501, IntPtr.Zero, "请输入 SSH 密码（可留空，在终端中手动输入）"); };
                    var card = DialogCard(owner.window.SshSideField("SSH 密码（仅本次使用，不保存）", owner.window.InputShell(box, 36), 36, 0), 12);
                    card.Margin = new Padding(0, 0, 0, 4);
                    Place(layout, 1, card);
                    var cancel = (RoundedButton)Btn("取消", null); cancel.DialogResult = DialogResult.Cancel;
                    var ok = (RoundedButton)Btn("连接", null, true); ok.DialogResult = DialogResult.OK;
                    Place(layout, 2, DialogActions(cancel, ok));
                    pd.AcceptButton = ok;
                    pd.CancelButton = cancel;
                    pd.Shown += delegate { box.Focus(); };
                    pd.Controls.Add(layout);
                }
                internal DialogResult ShowDialog(Form ownerForm) { return pd.ShowDialog(ownerForm); }
                public void Dispose() { try { pd.Dispose(); } catch { } }
            }

            private sealed class SshHostsDialog : IDisposable
            {
                private readonly SshTerminalSession owner;
                private readonly Form hd;
                private readonly ListBox list;
                private readonly TextBox nameBox, groupBox, portBox, hostBox, userBox, keyBox, passwordBox, noteBox, dirBox;
                private readonly RoundedDropDown authBox;
                private readonly CheckBox trustChk, logChk;
                private readonly string initialSelectId;
                private readonly bool startNew;
                private readonly string presetGroup;
                private string editId = "";
                private bool loading;

                internal SshHostsDialog(SshTerminalSession owner, bool newHost = false, string presetGroup = "", string selectId = "")
                {
                    this.owner = owner;
                    this.startNew = newHost;
                    this.presetGroup = presetGroup ?? "";
                    this.initialSelectId = selectId ?? "";
                    hd = owner.window.SurfaceDialog("主机管理 · SSH", 920, 640, 500);
                    hd.Padding = new Padding(16, 12, 16, 12);
                    var layout = Stack(24, -100, 40);
                    Place(layout, 0, DialogHero(null, "主机管理", "预设常用主机：点击「连接所选」或双击即可直接连接（已有会话先断开）；密码认证主机的密码经本机加密保存，点击即可直接连接"));

                    var body = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.Background };
                    body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                    body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 336));
                    body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));

                    list = new ListBox { Dock = DockStyle.Fill, BorderStyle = BorderStyle.None, Font = Theme.Normal, ForeColor = Theme.Ink, BackColor = Theme.White, IntegralHeight = false, AccessibleName = "预设主机列表" };
                    var connectSelBtn = (RoundedButton)Btn("连接所选", null, true);
                    var newBtn = Btn("新增主机", null);
                    var delBtn = (RoundedButton)Btn("删除", null); delBtn.Danger = true; delBtn.ForeColor = Theme.Red;
                    var leftStack = Stack(24, -100, 38);
                    Place(leftStack, 0, new Label { Text = "预设主机（点击「连接所选」或双击直接连接）", Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted, TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false, BackColor = Theme.White });
                    Place(leftStack, 1, DialogCard(list, 10));
                    Place(leftStack, 2, EqualBar(connectSelBtn, newBtn, delBtn));
                    var leftCard = DialogCard(leftStack, 12); leftCard.Margin = new Padding(0, 0, 10, 0);
                    body.Controls.Add(leftCard, 0, 0);

                    nameBox = new TextBox { AccessibleName = "主机名称" };
                    groupBox = new TextBox { AccessibleName = "主机分组" };
                    portBox = new TextBox { Text = "22", AccessibleName = "主机端口" };
                    hostBox = new TextBox { AccessibleName = "主机地址" };
                    hostBox.HandleCreated += delegate { SendMessageText(hostBox.Handle, 0x1501, IntPtr.Zero, "例如 192.168.1.20 或 server.example.com"); };
                    userBox = new TextBox { AccessibleName = "主机用户名" };
                    userBox.HandleCreated += delegate { SendMessageText(userBox.Handle, 0x1501, IntPtr.Zero, "可选，例如 root"); };
                    authBox = new RoundedDropDown { Font = Theme.Normal, AccessibleName = "主机认证方式", Height = 34, Margin = new Padding(0) };
                    authBox.SetItems(new object[] { "密码", "私钥文件", "SSH Agent（默认身份）" }, 0);
                    keyBox = new TextBox { AccessibleName = "主机私钥路径" };
                    // v3.0.50：密码认证主机可保存密码（本机加密落盘），编辑时回填，点击主机直接连接不再询问。
                    passwordBox = new TextBox { UseSystemPasswordChar = true, AccessibleName = "主机密码" };
                    passwordBox.HandleCreated += delegate { SendMessageText(passwordBox.Handle, 0x1501, IntPtr.Zero, "密码认证主机密码（留空则连接时询问）"); };
                    noteBox = new TextBox { AccessibleName = "主机备注" };
                    dirBox = new TextBox { AccessibleName = "主机日志目录" };
                    dirBox.HandleCreated += delegate { SendMessageText(dirBox.Handle, 0x1501, IntPtr.Zero, "留空使用默认日志目录"); };
                    trustChk = new CheckBox { Text = "信任新主机指纹", AutoSize = true, Font = Theme.Small, ForeColor = Theme.Ink, BackColor = Theme.White, UseMnemonic = false, AccessibleName = "主机信任新指纹" };
                    logChk = new CheckBox { Text = "自动保存终端日志", AutoSize = true, Font = Theme.Small, ForeColor = Theme.Ink, BackColor = Theme.White, UseMnemonic = false, AccessibleName = "主机自动保存日志", Margin = new Padding(12, 0, 0, 0) };

                    var form = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoScroll = true, BackColor = Theme.White, Padding = new Padding(0, 0, 2, 0), Margin = new Padding(0) };
                    form.Controls.Add(owner.window.SshSideField("名称（显示名）", owner.window.InputShell(nameBox, 34), 34, 5));

                    var rowG = new TableLayoutPanel { ColumnCount = 2, RowCount = 1, Margin = new Padding(0, 0, 0, 5), Padding = new Padding(0), BackColor = Theme.White, Height = 57 };
                    rowG.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                    rowG.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                    rowG.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                    Control gField = owner.window.SshSideField("分组（可选）", owner.window.InputShell(groupBox, 36), 36, 0); gField.Margin = new Padding(0, 0, 6, 0); gField.Dock = DockStyle.Fill;
                    Control pField = owner.window.SshSideField("端口", owner.window.InputShell(portBox, 36), 36, 0); pField.Dock = DockStyle.Fill;
                    rowG.Controls.Add(gField, 0, 0);
                    rowG.Controls.Add(pField, 1, 0);
                    form.Controls.Add(rowG);
                    form.Controls.Add(owner.window.SshSideField("主机（IP / 域名）", owner.window.InputShell(hostBox, 34), 34, 5));
                    form.Controls.Add(owner.window.SshSideField("用户名（可选）", owner.window.InputShell(userBox, 34), 34, 5));
                    form.Controls.Add(owner.window.SshSideField("认证方式", authBox, 34, 5));
                    form.Controls.Add(owner.window.SshSideField("密码（密码认证）", owner.window.InputShell(passwordBox, 34), 34, 5));

                    var keyRow = new TableLayoutPanel { ColumnCount = 2, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.White, Height = 36 };
                    keyRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                    keyRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 68));
                    keyRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                    Control keyShell = owner.window.InputShell(keyBox, 36); keyShell.Margin = new Padding(0, 0, 6, 0); keyShell.Dock = DockStyle.Fill;
                    var keyBrowse = (RoundedButton)Btn("浏览…", null); keyBrowse.Height = 36; keyBrowse.Dock = DockStyle.Fill; keyBrowse.Margin = new Padding(0);
                    keyRow.Controls.Add(keyShell, 0, 0);
                    keyRow.Controls.Add(keyBrowse, 1, 0);
                    form.Controls.Add(owner.window.SshSideField("私钥文件路径（私钥认证）", keyRow, 36, 5));
                    form.Controls.Add(owner.window.SshSideField("备注", owner.window.InputShell(noteBox, 34), 34, 5));
                    form.Controls.Add(owner.window.SshSideField("日志目录（留空使用默认）", owner.window.InputShell(dirBox, 34), 34, 5));
                    var checks = new FlowLayoutPanel { FlowDirection = FlowDirection.LeftToRight, WrapContents = false, AutoSize = true, BackColor = Theme.White, Margin = new Padding(0, 0, 0, 5) };
                    checks.Controls.Add(trustChk);
                    checks.Controls.Add(logChk);
                    form.Controls.Add(checks);
                    form.Layout += delegate { SyncFlowWidth(form); };
                    form.Resize += delegate { SyncFlowWidth(form); };
                    var rightCard = DialogCard(form, 12);
                    body.Controls.Add(rightCard, 1, 0);
                    Place(layout, 1, body);

                    var cancelBtn = (RoundedButton)Btn("关闭", null); cancelBtn.DialogResult = DialogResult.Cancel;
                    var saveConnectBtn = Btn("保存并连接", null);
                    var saveBtn = Btn("保存主机", null, true);
                    Place(layout, 2, DialogActions(cancelBtn, saveConnectBtn, saveBtn));

                    cancelBtn.Click += delegate { hd.Close(); };
                    list.SelectedIndexChanged += delegate
                    {
                        if (loading) return;
                        int i = list.SelectedIndex;
                        if (i >= 0 && i < owner.saved.Count) FillForm(owner.saved[i]);
                    };
                    newBtn.Click += delegate
                    {
                        loading = true;
                        try { list.SelectedIndex = -1; } catch { }
                        loading = false;
                        FillForm(null);
                        nameBox.Focus();
                    };
                    saveBtn.Click += delegate { owner.window.Observe(SaveAsync(false)); };
                    saveConnectBtn.Click += delegate { owner.window.Observe(SaveAsync(true)); };
                    delBtn.Click += async delegate
                    {
                        string cid = editId;
                        if (cid.Length == 0) { if (!hd.IsDisposed) owner.window.ShowNotice(hd, "删除主机", "请先在左侧选择要删除的主机。"); return; }
                        try
                        {
                            var r = await owner.window.backend.Post("api/ssh/connections/delete", J.Make("id", cid));
                            if (owner.closed || hd.IsDisposed) return;
                            owner.saved.Clear(); owner.saved.AddRange(J.List(r, "saved"));
                            owner.RefreshHostList();
                            editId = "";
                            RefreshList("");
                            owner.SetStatus("已删除主机", Theme.Muted);
                        }
                        catch (Exception ex) { if (!hd.IsDisposed) owner.window.ShowNotice(hd, "删除主机失败", ex.Message); }
                    };
                    Action connectSelected = delegate
                    {
                        int i = list.SelectedIndex;
                        if (i < 0 || i >= owner.saved.Count)
                        {
                            if (!hd.IsDisposed) owner.window.ShowNotice(hd, "连接所选", "请先在左侧选择要连接的主机。");
                            return;
                        }
                        Dictionary<string, object> item = owner.saved[i];
                        hd.Close();
                        owner.ConnectItem(item, false);
                    };
                    connectSelBtn.Click += delegate { connectSelected(); };
                    list.DoubleClick += delegate { connectSelected(); };
                    keyBrowse.Click += delegate
                    {
                        using (var pick = new OpenFileDialog { Title = "选择 SSH 私钥文件", Filter = "所有文件 (*.*)|*.*" })
                        {
                            try
                            {
                                string sshDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".ssh");
                                if (Directory.Exists(sshDir)) pick.InitialDirectory = sshDir;
                            }
                            catch { }
                            if (pick.ShowDialog(hd) == DialogResult.OK) { keyBox.Text = pick.FileName; authBox.SelectedIndex = 1; }
                        }
                    };
                    hd.Shown += delegate
                    {
                        if (startNew)
                        {
                            loading = true;
                            try { list.SelectedIndex = -1; } catch { }
                            loading = false;
                            FillForm(null);
                            if (presetGroup.Length > 0) groupBox.Text = presetGroup;
                            nameBox.Focus();
                        }
                        else
                        {
                            RefreshList(initialSelectId.Length > 0 ? initialSelectId : editId);
                            if (owner.saved.Count == 0) hostBox.Focus();
                        }
                    };
                    hd.AcceptButton = saveBtn;
                    hd.CancelButton = cancelBtn;
                    hd.Controls.Add(layout);
                }

                private static string TargetOf(Dictionary<string, object> c)
                {
                    string user = J.Str(c, "user"), host = J.Str(c, "host", J.Str(c, "alias"));
                    int port = J.Int(c, "port", 22);
                    return (user.Length > 0 ? user + "@" : "") + host + (port != 22 ? ":" + port.ToString(CultureInfo.InvariantCulture) : "");
                }

                private void FillForm(Dictionary<string, object> item)
                {
                    Dictionary<string, object> c = item ?? new Dictionary<string, object>();
                    bool empty = c.Count == 0;
                    editId = J.Str(c, "id");
                    loading = true;
                    try
                    {
                        nameBox.Text = J.Str(c, "name");
                        groupBox.Text = J.Str(c, "group");
                        portBox.Text = (empty ? 22 : J.Int(c, "port", 22)).ToString(CultureInfo.InvariantCulture);
                        hostBox.Text = J.Str(c, "host");
                        userBox.Text = J.Str(c, "user");
                        string auth = J.Str(c, "auth", "password");
                        authBox.SelectedIndex = auth == "key" ? 1 : (auth == "agent" ? 2 : 0);
                        keyBox.Text = auth == "key" ? J.Str(c, "key_path") : "";
                        passwordBox.Text = auth == "password" ? J.Str(c, "password") : "";
                        noteBox.Text = J.Str(c, "note");
                        dirBox.Text = J.Str(c, "log_dir");
                        trustChk.Checked = empty ? J.Bool(owner.settings, "trust_new", true) : J.Bool(c, "trust_new", true);
                        logChk.Checked = empty ? J.Bool(owner.settings, "default_save_log", false) : J.Bool(c, "save_log", false);
                    }
                    finally { loading = false; }
                }

                private void RefreshList(string selectId)
                {
                    loading = true;
                    try
                    {
                        list.BeginUpdate();
                        list.Items.Clear();
                        foreach (var c in owner.saved)
                        {
                            string target = TargetOf(c);
                            string grp = J.Str(c, "group");
                            list.Items.Add("★ " + (grp.Length > 0 ? "[" + grp + "] " : "") + J.Str(c, "name", target) + "  (" + target + ")");
                        }
                    }
                    catch { }
                    finally
                    {
                        try { list.EndUpdate(); } catch { }
                        loading = false;
                    }
                    if (owner.saved.Count == 0) { FillForm(null); return; }
                    int idx = 0;
                    if (selectId != null && selectId.Length > 0)
                    {
                        for (int i = 0; i < owner.saved.Count; i++)
                            if (J.Str(owner.saved[i], "id") == selectId) { idx = i; break; }
                    }
                    loading = true;
                    try { list.SelectedIndex = idx; } catch { }
                    loading = false;
                    FillForm(owner.saved[idx]);
                }

                private async Task SaveAsync(bool connectAfter)
                {
                    string host = hostBox.Text.Trim();
                    if (host.Length == 0)
                    {
                        if (!hd.IsDisposed) owner.window.ShowNotice(hd, "保存主机", "请填写主机地址（IP 或域名）。");
                        hostBox.Focus();
                        return;
                    }
                    string port = portBox.Text.Trim();
                    if (port.Length == 0) port = "22";
                    string auth = authBox.SelectedIndex == 1 ? "key" : (authBox.SelectedIndex == 2 ? "agent" : "password");
                    var body = J.Make("id", editId, "name", nameBox.Text.Trim(), "group", groupBox.Text.Trim(), "note", noteBox.Text.Trim(),
                        "host", host, "port", port, "user", userBox.Text.Trim(), "auth", auth,
                        "key_path", auth == "key" ? keyBox.Text.Trim() : "",
                        "password", auth == "password" ? passwordBox.Text : "", "trust_new", trustChk.Checked,
                        "save_log", logChk.Checked, "log_dir", dirBox.Text.Trim());
                    try
                    {
                        var r = await owner.window.backend.Post("api/ssh/connections/save", body);
                        if (owner.closed || hd.IsDisposed) return;
                        owner.saved.Clear(); owner.saved.AddRange(J.List(r, "saved"));
                        owner.RefreshHostList();
                        Dictionary<string, object> entry = J.Map(r, "connection");
                        string eid = J.Str(entry, "id");
                        if (eid.Length > 0) editId = eid;
                        RefreshList(eid);
                        if (connectAfter)
                        {
                            Dictionary<string, object> target = entry.Count > 0 ? entry : null;
                            if (target == null)
                                for (int i = 0; i < owner.saved.Count; i++)
                                    if (J.Str(owner.saved[i], "id") == eid) { target = owner.saved[i]; break; }
                            hd.Close();
                            owner.ConnectItem(target, false);
                            return;
                        }
                        owner.SetStatus(auth == "password" && passwordBox.Text.Length > 0 ? "主机已保存（密码已加密保存）" : "主机已保存", Theme.Green);
                    }
                    catch (Exception ex)
                    {
                        if (!hd.IsDisposed) owner.window.ShowNotice(hd, "保存主机失败", ex.Message);
                    }
                }

                internal void ShowDialog(Form ownerForm)
                {
                    hd.ShowDialog(ownerForm);
                }

                public void Dispose()
                {
                    try { hd.Dispose(); } catch { }
                }
            }

            internal void Shutdown()
            {
                closed = true;
                gen++;
                lock (gate) { inputQueue.Clear(); inputBusy = false; }
                try { resizeTimer.Stop(); inputTimer.Stop(); aiTimer.Stop(); } catch { }
                CloseAllHostSessions();
                foreach (SshHostState h in hostStates.Values)
                {
                    try
                    {
                        if (h.Ai.Feed != null) { h.Ai.Feed.Visible = false; }
                    }
                    catch { }
                }
            }
        }

        private static Label SshSideText(string text)
        {
            return new Label
            {
                Text = text ?? "", AutoSize = false, BackColor = Theme.White, ForeColor = Theme.Muted, Font = Theme.Small,
                TextAlign = ContentAlignment.TopLeft, UseMnemonic = false, AutoEllipsis = false, Margin = new Padding(0), Padding = new Padding(0)
            };
        }

        private static int SshWrappedHeight(Label label, int width)
        {
            if (label == null || String.IsNullOrEmpty(label.Text)) return 0;
            int w = Math.Max(40, width - 2);
            int total = 0;
            string[] parts = label.Text.Replace("\r\n", "\n").Replace('\r', '\n').Split('\n');
            for (int i = 0; i < parts.Length; i++)
            {
                if (parts[i].Length == 0) { total += label.Font.Height; continue; }
                Size size = TextRenderer.MeasureText(parts[i], label.Font, new Size(w, 1200), TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix);
                total += size.Height;
            }
            return Math.Max(label.Font.Height + 4, total + 4);
        }

        // 侧栏字段块：标题按控件首选高度布局（随字体/DPI 自适应），输入体保持自身高度；块在 FlowLayoutPanel 中自动堆叠。
        private Control SshSideField(string label, Control body, int bodyHeight, int gapAfter)
        {
            var block = new Panel { BackColor = Theme.White, Margin = new Padding(0, 0, 0, gapAfter), Padding = new Padding(0) };
            var caption = DialogCaption(label);
            caption.Dock = DockStyle.None;
            body.Dock = DockStyle.None;
            block.Controls.Add(caption);
            block.Controls.Add(body);
            Action layout = delegate
            {
                int w = Math.Max(40, block.ClientSize.Width);
                int capH = Math.Max(16, caption.PreferredHeight);
                caption.SetBounds(0, 0, w, capH);
                int bh = body.Height > 0 ? body.Height : bodyHeight;
                body.SetBounds(0, capH + 2, w, bh);
                int need = capH + 2 + bh;
                if (block.Dock == DockStyle.None && block.Height != need) block.Height = need;
            };
            block.Resize += delegate { layout(); };
            block.Height = Math.Max(16, caption.PreferredHeight) + 2 + bodyHeight;
            layout();
            return block;
        }

        private bool sshSideCollapsed;
        private TableLayoutPanel sshBody;
        private Control sshSideCard;
        private RoundedButton sshSideToggle;

        private void SetSshSideCollapsed(bool collapsed)
        {
            sshSideCollapsed = collapsed;
            try
            {
                if (sshSideCard != null) sshSideCard.Visible = !collapsed;
                if (sshBody != null)
                {
                    sshBody.ColumnStyles[0].SizeType = SizeType.Absolute;
                    sshBody.ColumnStyles[0].Width = collapsed ? 0 : 288;
                    sshBody.PerformLayout();
                }
                if (sshSideToggle != null)
                {
                    // v3.0.35：紧凑侧栏图标按钮（与主界面左右栏收起按钮一致），选中态表示主机栏已收起
                    sshSideToggle.SelectedStyle = collapsed;
                    sshSideToggle.Invalidate();
                    sshSideToggle.AccessibleName = collapsed ? "展开主机栏" : "收起主机栏";
                    try { tips.SetToolTip(sshSideToggle, collapsed ? "展开左侧主机栏" : "收起左侧主机栏"); } catch { }
                }
                if (sshBody != null && sshBody.Parent != null) sshBody.Parent.PerformLayout();
            }
            catch { }
        }

        private void ToggleSshSide()
        {
            SetSshSideCollapsed(!sshSideCollapsed);
        }

        private void EnsureSshPanel()
        {
            if (sshPanelBuilt) return;
            sshPanelBuilt = true;
            // v3.0.33：SSH 终端不再单独弹出窗口，改为主界面「对话排查 / 命令行 / SSH 终端」页签内嵌展示。
            var panel = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Background, Padding = new Padding(16, 8, 16, 8) };
            var layout = Stack(-100);

            var body = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.Background };
            body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 288));
            body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));

            // ---- 左：主机列表（分组可折叠 + 主机卡片；右键菜单添加主机/新建分组/编辑/删除；点击直接连接）
            var hostList = new SshHostList { Dock = DockStyle.Fill };
            // v3.0.36：移除左侧主机列表上方说明文字（主机管理左侧不再显示多余字符）；v3.0.55 移除底部“右键空白处”提示
            var left = Stack(10, -100);
            left.BackColor = Theme.White;
            Place(left, 1, hostList);
            var sideCard = DialogCard(left, 10);
            sideCard.Margin = new Padding(0, 0, 10, 0);
            body.Controls.Add(sideCard, 0, 0);
            sshBody = body; sshSideCard = sideCard;

            // ---- 右：终端工具栏 + 终端画布 + 上下拖动分隔条 + AI 状态 / AI 输入栏 / AI 结果面板
            var right = Stack(36, -100, 7, 20, 42, 150);
            // v3.0.50：工具栏移除「清屏」「重连」「断开」按钮（清屏保留在终端右键菜单；切换主机或在终端输入 exit 即可断开）；
            // 各列按按钮文字实测宽度留足空间（☰ ≥ 40、主机管理 ≥ 88、两字按钮 ≥ 56），不再显示「...」。
            var toolbar = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 7, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.Background };
            toolbar.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 40));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 88));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 56));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 56));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 56));
            toolbar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 56));
            // v3.0.36：工具栏左侧只保留简洁连接状态（未连接），移除「主机管理」左侧的长提示文字
            var status = new Label { Text = "未连接", Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted, TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false };
            // v3.0.35：收起 / 展开左侧主机栏改为与主界面左右栏一致的紧凑「☰」图标按钮，避免挤压状态文字
            var sideToggleBtn = (RoundedButton)Btn("☰", null);
            sideToggleBtn.AccessibleName = "收起主机栏";
            tips.SetToolTip(sideToggleBtn, "收起左侧主机栏");
            var hostsBtn = (RoundedButton)Btn("主机管理", null);
            var settingsBtn = (RoundedButton)Btn("设置", null);
            var exportBtn = (RoundedButton)Btn("导出", null);
            var uploadBtn = (RoundedButton)Btn("上传", null);
            var downloadBtn = (RoundedButton)Btn("下载", null);
            Button[] toolButtons = new Button[] { sideToggleBtn, hostsBtn, settingsBtn, exportBtn, uploadBtn, downloadBtn };
            for (int i = 0; i < toolButtons.Length; i++)
            {
                toolButtons[i].Dock = DockStyle.Fill; toolButtons[i].Height = 30; toolButtons[i].Margin = new Padding(4, 3, 0, 3);
                toolbar.Controls.Add(toolButtons[i], i + 1, 0);
            }
            // 原清屏按钮提示（v3.0.50 工具栏移除清屏按钮，右键菜单仍保留「清屏」）：
            // tips.SetToolTip(clearBtn, "清屏（类似执行 clear 命令：清空屏幕与回滚历史并在顶部保留提示符），不结束会话");
            tips.SetToolTip(uploadBtn, "上传本地文件到 SSH 主机（支持一次选择多个文件，也可把文件直接拖入终端上传）");
            tips.SetToolTip(downloadBtn, "从 SSH 主机下载文件或目录到本地");
            uploadBtn.AccessibleName = "上传文件到主机";
            downloadBtn.AccessibleName = "从主机下载文件";
            toolbar.Controls.Add(status, 0, 0);
            sshSideToggle = sideToggleBtn;
            Place(right, 0, toolbar);

            var view = new SshTerminalView { Dock = DockStyle.Fill };
            var termFrame = new RoundedFrame
            {
                Dock = DockStyle.Fill, BackColor = Color.FromArgb(11, 18, 32), FillColor = Color.FromArgb(11, 18, 32),
                BorderColor = Color.FromArgb(28, 42, 61), Radius = 14f, Padding = new Padding(4), Margin = new Padding(0)
            };
            termFrame.Controls.Add(view);
            Place(right, 1, termFrame);
            // v3.0.57：终端与下方 AI 执行窗口之间的上下拖动分隔条（AI 结果面板显示时显示，默认行高 0）
            var aiSplitter = new SshAiSplitter { Margin = new Padding(0), Visible = false };
            Place(right, 2, aiSplitter);
            try { right.RowStyles[2].SizeType = SizeType.Absolute; right.RowStyles[2].Height = 0; } catch { }

            var aiStatus = new Label { Text = "", Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted, TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false, AccessibleName = "AI 助手状态" };
            Place(right, 3, aiStatus);

            var aiBar = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 4, RowCount = 1, Margin = new Padding(0), Padding = new Padding(0), BackColor = Theme.Background };
            aiBar.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            aiBar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            aiBar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 84));
            aiBar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 92));
            aiBar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 66));
            // v3.0.36：AI 执行输入框不再显示提示占位文字
            var aiBox = new TextBox { AccessibleName = "AI 助手任务输入", Font = Theme.Normal };
            Control aiShell = InputShell(aiBox, 34); aiShell.Margin = new Padding(0, 3, 8, 3); aiBar.Controls.Add(aiShell, 0, 0);
            var aiExportBtn = (RoundedButton)Btn("导出 MD", null); aiExportBtn.Dock = DockStyle.Fill; aiExportBtn.Height = 32; aiExportBtn.Padding = new Padding(0); aiExportBtn.Margin = new Padding(0, 4, 5, 2); aiExportBtn.Enabled = false; aiExportBtn.AccessibleName = "导出 AI 执行结果";
            tips.SetToolTip(aiExportBtn, "导出 AI 执行结果为 Markdown 文档（.md，默认格式）");
            var aiRunBtn = (RoundedButton)Btn("AI执行", null, true); aiRunBtn.Dock = DockStyle.Fill; aiRunBtn.Height = 32; aiRunBtn.Padding = new Padding(0); aiRunBtn.Margin = new Padding(0, 4, 5, 2); aiRunBtn.Enabled = false; aiRunBtn.AccessibleName = "AI执行";
            var aiStopBtn = (RoundedButton)Btn("停止", null); aiStopBtn.Dock = DockStyle.Fill; aiStopBtn.Height = 32; aiStopBtn.Padding = new Padding(0); aiStopBtn.Margin = new Padding(0, 4, 0, 2); aiStopBtn.Enabled = false;
            aiBar.Controls.Add(aiExportBtn, 1, 0);
            aiBar.Controls.Add(aiRunBtn, 2, 0);
            aiBar.Controls.Add(aiStopBtn, 3, 0);
            Place(right, 4, aiBar);

            // v3.0.34：AI 结果面板改用 ChatFeed（支持流式 section 替换、可折叠思考过程与实时步骤卡片）
            var aiLog = new ChatFeed
            {
                Font = Theme.Small, ForeColor = Theme.Ink, BackColor = Theme.White, AccessibleName = "AI 助手执行结果",
                TabStop = false, DetectUrls = false
            };
            var aiLogCard = new RoundedFrame
            {
                Dock = DockStyle.Fill, Padding = new Padding(9, 8, 9, 8), BackColor = Theme.Background,
                FillColor = Theme.White, BorderColor = Theme.Border, Radius = 14f
            };
            aiLog.Dock = DockStyle.Fill;
            aiLogCard.Controls.Add(aiLog);
            aiLogCard.Visible = false;
            try { right.RowStyles[5].SizeType = SizeType.Absolute; right.RowStyles[5].Height = 0; } catch { }
            Place(right, 5, aiLogCard);

            body.Controls.Add(right, 1, 0);
            Place(layout, 0, body);
            // v3.0.55：移除 SSH 终端底部整行提示（点击左侧主机直接连接 / AI执行 / 导出 MD 等说明）

            // v3.0.50：断开/重连/清屏按钮已从工具栏移除；会话构造参数保留 disconnectBtn 兼容（传入空引用）。
            RoundedButton disconnectBtn = null;
            var session = new SshTerminalSession(this, this, view, status, disconnectBtn, hostList);
            session.BindExtras(right, aiLogCard, aiBox, aiLog, aiStatus, aiRunBtn, aiStopBtn, aiExportBtn);
            session.BindAiSplitter(aiSplitter);

            sideToggleBtn.Click += delegate { ToggleSshSide(); };
            exportBtn.Click += delegate { session.ExportOutput(); };
            uploadBtn.Click += delegate { Observe(session.UploadDialogAsync()); };
            downloadBtn.Click += delegate { Observe(session.DownloadDialogAsync()); };
            hostsBtn.Click += delegate { session.OpenHostsDialog(); };
            settingsBtn.Click += delegate { Observe(session.OpenSettingsDialog()); };

            panel.Controls.Add(layout);
            sshPanel = panel; sshSession = session;
            mainBody.Controls.Add(panel);
            panel.Visible = false;
            Observe(session.RefreshInfo());
        }

        // v3.0.33：SSH 终端入口（主界面「命令行」之后的「SSH 终端」页签；v3.0.36 起已移除「大字」按钮）；不再弹出独立窗口。
        private void OpenSshTerminal() { SwitchTabMode("ssh"); }
    }
}
