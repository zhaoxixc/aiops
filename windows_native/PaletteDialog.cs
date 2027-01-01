using System;
using System.Collections.Generic;
using System.Drawing;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // v3.0.58 第 7 项：全局搜索 / 命令面板（Ctrl+K），聚合搜索笔记 / 设备 / 操作记录 / 常用工具。
    internal sealed partial class MainWindow
    {
        private Form paletteDialog;
        private TextBox paletteInput;
        private ListBox paletteListBox;
        private Label paletteHint;
        private System.Windows.Forms.Timer paletteTimer;
        private readonly List<Dictionary<string, object>> paletteItems = new List<Dictionary<string, object>>();
        private int paletteSeq;
        private string paletteQuery = "";

        private void TogglePalette()
        {
            if (paletteDialog != null)
            {
                ClosePalette();
                return;
            }
            OpenPalette();
        }

        private void ClosePalette()
        {
            if (paletteTimer != null) { try { paletteTimer.Stop(); } catch { } }
            var dlg = paletteDialog;
            paletteDialog = null;
            paletteInput = null;
            paletteListBox = null;
            paletteHint = null;
            if (dlg != null)
            {
                try { dlg.Close(); dlg.Dispose(); } catch { }
            }
        }

        private void OpenPalette()
        {
            if (paletteDialog != null)
            {
                try { paletteDialog.Activate(); if (paletteInput != null) paletteInput.Focus(); } catch { }
                return;
            }
            var dlg = SurfaceDialog("全局搜索（Ctrl+K）", 660, 480, 260);
            dlg.KeyPreview = true;
            var layout = Stack(26, 4, 34, 8, -100, 6, 22);
            var head = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Background, Margin = new Padding(0) };
            var title = new Label
            {
                Text = "全局搜索", AutoSize = true, Font = Theme.Bold, ForeColor = Theme.Ink,
                BackColor = Theme.Background, Location = new Point(0, 5)
            };
            var tip = new Label
            {
                Text = "Ctrl+K 打开 / 关闭 · ↑↓ 选择 · Enter 打开 · Esc 关闭", AutoSize = false,
                Dock = DockStyle.Right, Width = 320, TextAlign = ContentAlignment.MiddleRight,
                Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.Background
            };
            head.Controls.Add(tip);
            head.Controls.Add(title);
            var input = new TextBox
            {
                Dock = DockStyle.Fill, Font = new Font(Theme.Normal.FontFamily, 11F), BorderStyle = BorderStyle.FixedSingle,
                BackColor = Theme.White, ForeColor = Theme.Ink, AccessibleName = "全局搜索输入框"
            };
            var list = new ListBox
            {
                Dock = DockStyle.Fill, BorderStyle = BorderStyle.None, Font = Theme.Normal, ForeColor = Theme.Ink,
                BackColor = Theme.White, IntegralHeight = false, ItemHeight = 24, AccessibleName = "全局搜索结果列表"
            };
            var card = DialogCard(list, 10);
            var hint = DialogText("输入关键词，同时搜索笔记 / 设备 / 操作记录 / 常用工具");
            hint.Font = Theme.Small;
            Place(layout, 0, head);
            Place(layout, 2, input);
            Place(layout, 4, card);
            Place(layout, 6, hint);
            dlg.Controls.Add(layout);

            paletteDialog = dlg;
            paletteInput = input;
            paletteListBox = list;
            paletteHint = hint;
            paletteItems.Clear();
            paletteQuery = "";
            paletteSeq++;
            paletteTimer = new System.Windows.Forms.Timer { Interval = 160 };
            paletteTimer.Tick += delegate { paletteTimer.Stop(); PaletteRunSearch(); };

            input.TextChanged += delegate { if (paletteTimer != null) { paletteTimer.Stop(); paletteTimer.Start(); } };
            input.KeyDown += delegate(object s, KeyEventArgs e)
            {
                if (e.KeyCode == Keys.Down) { PaletteMove(1); e.SuppressKeyPress = true; }
                else if (e.KeyCode == Keys.Up) { PaletteMove(-1); e.SuppressKeyPress = true; }
                else if (e.KeyCode == Keys.Enter) { PaletteActivate(); e.SuppressKeyPress = true; }
                else if (e.KeyCode == Keys.Escape) { ClosePalette(); e.SuppressKeyPress = true; }
            };
            list.DoubleClick += delegate { PaletteActivate(); };
            list.KeyDown += delegate(object s, KeyEventArgs e)
            {
                if (e.KeyCode == Keys.Enter) { PaletteActivate(); e.SuppressKeyPress = true; }
                else if (e.KeyCode == Keys.Escape) { ClosePalette(); e.SuppressKeyPress = true; }
            };
            dlg.KeyDown += delegate(object s, KeyEventArgs e)
            {
                if (e.KeyCode == Keys.Escape || (e.Control && e.KeyCode == Keys.K))
                {
                    ClosePalette();
                    e.SuppressKeyPress = true;
                }
            };
            dlg.FormClosed += delegate { if (paletteDialog == dlg) { paletteDialog = null; paletteInput = null; paletteListBox = null; paletteHint = null; } };
            if (Visible && WindowState != FormWindowState.Minimized) dlg.Show(this);
            else dlg.Show();
            RenderPalette(J.Make("groups", new object[0]), "");
            try { input.Focus(); } catch { }
        }

        private void RenderPalette(Dictionary<string, object> result, string query)
        {
            if (paletteListBox == null) return;
            paletteItems.Clear();
            paletteListBox.BeginUpdate();
            paletteListBox.Items.Clear();
            string q = (query ?? "").Trim();
            if (q.Length == 0)
            {
                paletteListBox.EndUpdate();
                if (paletteHint != null) paletteHint.Text = "输入关键词，同时搜索笔记 / 设备 / 操作记录 / 常用工具";
                return;
            }
            int shown = 0;
            foreach (Dictionary<string, object> g in J.List(result, "groups"))
            {
                List<Dictionary<string, object>> items = J.List(g, "items");
                if (items.Count == 0) continue;
                string label = J.Str(g, "label", J.Str(g, "kind"));
                foreach (Dictionary<string, object> it in items)
                {
                    string line = "[" + label + "] " + J.Str(it, "title");
                    string sub = J.Str(it, "subtitle");
                    string detail = J.Str(it, "detail");
                    if (sub.Length > 0) line += "  ·  " + sub;
                    if (detail.Length > 0) line += "  ·  " + detail;
                    paletteItems.Add(it);
                    paletteListBox.Items.Add(line.Length > 150 ? line.Substring(0, 150) + "…" : line);
                    shown++;
                }
            }
            paletteListBox.EndUpdate();
            if (shown == 0)
            {
                paletteListBox.Items.Add("没有找到与「" + q + "」匹配的笔记、设备、操作记录或常用工具。");
                if (paletteHint != null) paletteHint.Text = "";
                return;
            }
            paletteListBox.SelectedIndex = 0;
            if (paletteHint != null) paletteHint.Text = "共显示 " + shown + " 条结果（↑↓ 选择 · Enter 打开）";
        }

        private async void PaletteRunSearch()
        {
            if (paletteInput == null) return;
            string q = (paletteInput.Text ?? "").Trim();
            int seq = ++paletteSeq;
            paletteQuery = q;
            if (q.Length == 0)
            {
                RenderPalette(J.Make("groups", new object[0]), "");
                return;
            }
            try
            {
                Dictionary<string, object> r = await backend.Get("api/search?q=" + Uri.EscapeDataString(q) + "&limit=8");
                if (seq != paletteSeq || paletteDialog == null || paletteInput == null) return;
                RenderPalette(r, q);
            }
            catch (Exception ex)
            {
                if (seq != paletteSeq || paletteDialog == null || paletteListBox == null) return;
                paletteItems.Clear();
                paletteListBox.Items.Clear();
                paletteListBox.Items.Add("搜索失败：" + ex.Message);
                if (paletteHint != null) paletteHint.Text = "";
            }
        }

        private void PaletteMove(int delta)
        {
            int n = paletteItems.Count;
            if (n <= 0 || paletteListBox == null) return;
            int idx = paletteListBox.SelectedIndex;
            if (idx < 0) idx = delta > 0 ? -1 : 0;
            idx = (idx + delta + n) % n;
            paletteListBox.SelectedIndex = idx;
        }

        private void PaletteActivate()
        {
            int idx = paletteListBox == null ? -1 : paletteListBox.SelectedIndex;
            PaletteRunItem(idx);
        }

        private void PaletteRunItem(int idx)
        {
            if (idx < 0 || idx >= paletteItems.Count) return;
            Dictionary<string, object> item = paletteItems[idx];
            if (item == null) return;
            string kind = J.Str(item, "kind");
            string id = J.Str(item, "id");
            string title = J.Str(item, "title");
            ClosePalette();
            try
            {
                if (kind == "note")
                {
                    string path = J.Str(item, "path", id);
                    OpenNotes();
                    if (notesController != null && path.Length > 0) Observe(notesController.OpenNoteAsync(path));
                }
                else if (kind == "device")
                {
                    SelectDevice(id.Length > 0 ? id : "local", true);
                }
                else if (kind == "fix")
                {
                    ShowFixesPanel();
                    showOps = true;
                    if (pendingTab != null) { pendingTab.SelectedStyle = false; pendingTab.Invalidate(); }
                    if (opsTab != null) { opsTab.SelectedStyle = true; opsTab.Invalidate(); }
                    RenderFixes();
                    fixList.SelectId(id);
                }
                else if (kind == "tool")
                {
                    SwitchTabMode("tools");
                    if (toolsController != null) Observe(toolsController.LaunchAsync(id, title));
                }
            }
            catch (Exception ex)
            {
                SetStatus("打开失败：" + ex.Message, true);
            }
        }
    }
}
