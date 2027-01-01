using System;
using System.Drawing;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    // v3.0.58 第 13 项：统一轻提示（info / success / error）——无边框浮层定位在所属窗口底部居中，
    // 使用语义色 token、Motion.FadeIn 淡入并自动关闭；系统开启减弱动态效果时立即显示。
    internal static class AppToast
    {
        private static Form current;
        private static Timer timer;

        internal static void Show(Control owner, string message, string kind, int ms)
        {
            Form host = owner == null ? null : owner.FindForm();
            if (host == null || host.IsDisposed) return;
            try
            {
                CloseCurrent();
                Color bg = Theme.Ink, fg = Theme.White, border = Theme.Ink;
                if (kind == "success") { bg = Theme.SuccessBg; fg = Theme.SuccessText; border = Theme.SuccessBorder; }
                else if (kind == "error") { bg = Theme.DangerBg; fg = Theme.DangerText; border = Theme.DangerBorder; }
                else if (kind == "info") { bg = Theme.InfoBg; fg = Theme.InfoText; border = Theme.InfoBorder; }
                var form = new Form
                {
                    FormBorderStyle = FormBorderStyle.None, ShowInTaskbar = false, StartPosition = FormStartPosition.Manual,
                    BackColor = border, Padding = new Padding(1), AutoScaleMode = AutoScaleMode.None, TopMost = true,
                    AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink
                };
                var label = new Label
                {
                    AutoSize = true, Text = message ?? "", Font = Theme.Normal, ForeColor = fg, BackColor = bg,
                    Padding = new Padding(14, 9, 14, 9), UseMnemonic = false,
                    MaximumSize = new Size(Math.Max(240, Math.Min(560, host.Width - 80)), 0)
                };
                form.Controls.Add(label);
                form.Shown += delegate { Motion.FadeIn(form); };
                form.Show(host);
                Rectangle area = host.RectangleToScreen(host.ClientRectangle);
                int x = area.Left + Math.Max(0, (area.Width - form.Width) / 2);
                int y = Math.Max(area.Top, area.Bottom - form.Height - 36);
                form.Location = new Point(x, y);
                current = form;
                int delay = Math.Max(700, ms);
                Timer t = new Timer();
                t.Interval = delay;
                t.Tick += delegate
                {
                    t.Stop();
                    t.Dispose();
                    try { if (!form.IsDisposed) form.Close(); } catch { }
                    if (Object.ReferenceEquals(current, form)) current = null;
                    if (Object.ReferenceEquals(timer, t)) timer = null;
                };
                timer = t;
                t.Start();
            }
            catch { }
        }

        internal static void Success(Control owner, string message)
        {
            Show(owner, message, "success", 2200);
        }

        internal static void Error(Control owner, string message)
        {
            Show(owner, message, "error", 2800);
        }

        private static void CloseCurrent()
        {
            try { if (timer != null) { timer.Stop(); timer.Dispose(); } } catch { }
            timer = null;
            try { if (current != null && !current.IsDisposed) current.Close(); } catch { }
            current = null;
        }
    }
}
