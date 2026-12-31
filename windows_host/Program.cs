using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("Windows AI助手-管理端")]
[assembly: AssemblyProduct("Windows AI助手")]
[assembly: AssemblyVersion("2.0.2.0")]
[assembly: AssemblyFileVersion("2.0.2.0")]

namespace WindowsAIAssistant
{
    internal static class Program
    {
        internal const string Title = "Windows AI助手-管理端";
        internal const string ShowMessageName = "WindowsAIAssistant_ShowWindow";

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        internal static extern uint RegisterWindowMessage(string name);
        [DllImport("user32.dll")]
        private static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam);

        [STAThread]
        private static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            bool allowMulti = Array.IndexOf(args, "--allow-multi") >= 0 || Environment.GetEnvironmentVariable("ITEXE_ALLOW_MULTI") == "1";
            bool created = true;
            using (var mutex = allowMulti ? new Mutex() : new Mutex(false, @"Local\WindowsAIAssistant_Controller_v1", out created))
            {
                if (!allowMulti && !created)
                {
                    PostMessage(new IntPtr(0xffff), RegisterWindowMessage(ShowMessageName), IntPtr.Zero, IntPtr.Zero);
                    return;
                }
                using (var form = new MainWindow()) Application.Run(form);
            }
        }
    }

    internal sealed class MainWindow : Form
    {
        private readonly string appDir = AppDomain.CurrentDomain.BaseDirectory;
        private readonly string dataDir;
        private readonly string readyFile = Path.Combine(Path.GetTempPath(), "itexe-" + Guid.NewGuid().ToString("N") + ".json");
        private readonly string token;
        private readonly JavaScriptSerializer serializer = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
        private readonly Stopwatch startup = Stopwatch.StartNew();
        private readonly WebView2 web = new WebView2();
        private readonly NotifyIcon tray = new NotifyIcon();
        private readonly System.Windows.Forms.Timer memoryTimer = new System.Windows.Forms.Timer { Interval = 10000 };
        private readonly uint showMessage = Program.RegisterWindowMessage(Program.ShowMessageName);
        private Process backend;
        private Uri origin;
        private bool closing;
        private bool ready;
        private bool workRunning;
        private bool memoryLow;
        private bool trayHintShown;
        private long backendReadyMs;
        private long webViewReadyMs;

        internal MainWindow()
        {
            var bytes = new byte[32];
            using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(bytes);
            token = BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
            dataDir = Environment.GetEnvironmentVariable("ITEXE_DATA_DIR");
            if (String.IsNullOrWhiteSpace(dataDir)) dataDir = Path.Combine(appDir, "data");
            Directory.CreateDirectory(dataDir);
            Text = Program.Title;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            BackColor = Color.FromArgb(248, 250, 249);
            AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(840, 580);
            var area = Screen.PrimaryScreen.WorkingArea;
            Size = new Size(Math.Min(1400, area.Width - 60), Math.Min(860, area.Height - 45));
            Opacity = 0;
            web.Dock = DockStyle.Fill;
            web.DefaultBackgroundColor = BackColor;
            Controls.Add(web);
            tray.Icon = Icon;
            tray.Text = Program.Title;
            var menu = new ContextMenuStrip();
            menu.Items.Add("打开主界面", null, delegate { RestoreWindow(); });
            menu.Items.Add("帮助", null, delegate { ShowHelp(); });
            menu.Items.Add("关于", null, delegate { MessageBox.Show(this, "Windows AI助手-管理端 v2.0.2\n开发者：一颗种子\n联系方式：fudanwuxi@126.com", "关于 Windows AI助手-管理端"); });
            menu.Items.Add("退出", null, delegate { RequestExit(); });
            tray.ContextMenuStrip = menu;
            tray.MouseClick += delegate(object sender, MouseEventArgs e) { if (e.Button == MouseButtons.Left) RestoreWindow(); };
            memoryTimer.Tick += delegate
            {
                memoryTimer.Stop();
                if (!IsActiveView() && !workRunning && ready && !closing) SetMemoryLevel(true);
            };
            Resize += delegate { UpdateMemoryPolicy(); };
            VisibleChanged += delegate { UpdateMemoryPolicy(); };
            Shown += OnShown;
            FormClosing += OnClosing;
        }

        private async void OnShown(object sender, EventArgs args)
        {
            try
            {
                // Initialize the browser and the local Python process concurrently.
                var startBackend = StartBackendAsync();
                var startWeb = StartWebViewAsync();
                await Task.WhenAll(startBackend, startWeb);
                if (closing) return;
                origin = new Uri("http://127.0.0.1:" + startBackend.Result + "/");
                var core = web.CoreWebView2;
                core.AddWebResourceRequestedFilter(origin.AbsoluteUri + "*", CoreWebView2WebResourceContext.All);
                core.WebResourceRequested += delegate(object s, CoreWebView2WebResourceRequestedEventArgs e)
                {
                    Uri target;
                    if (Uri.TryCreate(e.Request.Uri, UriKind.Absolute, out target) && SameOrigin(target))
                        e.Request.Headers.SetHeader("X-ITEXE-Token", token);
                };
                core.NavigationStarting += delegate(object s, CoreWebView2NavigationStartingEventArgs e)
                {
                    Uri target;
                    if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out target) || !SameOrigin(target)) e.Cancel = true;
                };
                core.NewWindowRequested += delegate(object s, CoreWebView2NewWindowRequestedEventArgs e)
                {
                    e.Handled = true;
                    Uri target;
                    if (e.IsUserInitiated && Uri.TryCreate(e.Uri, UriKind.Absolute, out target) &&
                        (target.Scheme == "http" || target.Scheme == "https") && !SameOrigin(target))
                    {
                        try { Process.Start(new ProcessStartInfo(target.AbsoluteUri) { UseShellExecute = true }); }
                        catch (Exception ex) { Send(new { type = "native-error", message = "打开链接失败：" + ex.Message }); }
                    }
                };
                core.WebMessageReceived += OnWebMessage;
                core.DownloadStarting += OnDownloadStarting;
                core.ProcessFailed += delegate { if (!closing) Fail("WebView2 渲染进程异常，请重新启动管理端。"); };
                await core.AddScriptToExecuteOnDocumentCreatedAsync("window.itexeDesktop = true;");
                core.Navigate(origin.AbsoluteUri);
                await Task.Delay(30000);
                if (!ready && !closing) Fail("管理端加载超时，请检查本地运行环境。");
            }
            catch (Exception ex) { if (!closing) Fail("启动失败：" + ex.Message); }
        }

        private async Task StartWebViewAsync()
        {
            var environment = await CoreWebView2Environment.CreateAsync(null, Path.Combine(dataDir, "webview2"));
            await web.EnsureCoreWebView2Async(environment);
            var settings = web.CoreWebView2.Settings;
            settings.AreDevToolsEnabled = Environment.GetEnvironmentVariable("ITEXE_DEVTOOLS") == "1";
            settings.AreDefaultContextMenusEnabled = true;
            settings.IsStatusBarEnabled = false;
            webViewReadyMs = startup.ElapsedMilliseconds;
        }

        private async Task<int> StartBackendAsync()
        {
            string exe = Path.Combine(appDir, "backend", "pythonw.exe");
            if (!File.Exists(exe)) throw new FileNotFoundException("未找到 Python 后端程序", exe);
            string script = Path.Combine(appDir, "backend", "server.py");
            var info = new ProcessStartInfo(exe, "-B \"" + script + "\" --desktop --no-browser --ready-file \"" + readyFile + "\" --parent-pid " + Process.GetCurrentProcess().Id);
            info.WorkingDirectory = appDir;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.EnvironmentVariables["ITEXE_DATA_DIR"] = dataDir;
            info.EnvironmentVariables["ITEXE_DESKTOP_TOKEN"] = token;
            backend = Process.Start(info);
            backend.EnableRaisingEvents = true;
            backend.Exited += delegate
            {
                if (ready && !closing && IsHandleCreated)
                {
                    try { BeginInvoke(new Action(() => { if (!closing) Fail("本地 Python 后端已退出，请重新启动管理端。"); })); }
                    catch (InvalidOperationException) { }
                }
            };
            return await Task.Run(() =>
            {
                var timeout = Stopwatch.StartNew();
                while (timeout.ElapsedMilliseconds < 20000)
                {
                    if (backend.HasExited) throw new InvalidOperationException("Python 后端已退出（" + backend.ExitCode + "）");
                    if (File.Exists(readyFile))
                    {
                        var result = serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(readyFile));
                        int port = Convert.ToInt32(result["port"]);
                        if (port < 1 || port > 65535) throw new InvalidOperationException("后端端口无效");
                        File.Delete(readyFile);
                        backendReadyMs = startup.ElapsedMilliseconds;
                        return port;
                    }
                    Thread.Sleep(20);
                }
                throw new TimeoutException("Python 后端启动超时");
            });
        }

        private bool SameOrigin(Uri target)
        {
            return origin != null && target.Scheme == origin.Scheme && target.Host == origin.Host && target.Port == origin.Port;
        }

        private void OnWebMessage(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            Uri target;
            if (!Uri.TryCreate(e.Source, UriKind.Absolute, out target) || !SameOrigin(target)) return;
            try
            {
                var message = serializer.Deserialize<Dictionary<string, object>>(e.WebMessageAsJson);
                string type = GetString(message, "type");
                switch (type)
                {
                    case "ready": CompleteStartup(); break;
                    case "busy": workRunning = message.ContainsKey("busy") && Convert.ToBoolean(message["busy"]); UpdateMemoryPolicy(); break;
                    case "save-agent": SaveAgent(); break;
                    case "save-report": SaveReport(GetString(message, "scope"), GetString(message, "device_id"), GetString(message, "since")); break;
                    case "save-agent-script": SaveBackendFile("api/remote/script", "Windows AI助手-协助脚本.zip", "ZIP 压缩文件 (*.zip)|*.zip", "协助脚本包已保存"); break;
                    case "exit": ExitWindow(); break;
                    case "paste-files": PasteFiles(); break;
                    case "copy": Clipboard.SetText(GetString(message, "text")); break;
                    case "open-image": OpenImage(GetString(message, "path")); break;
                }
            }
            catch (Exception ex) { Send(new { type = "native-error", message = ex.Message }); }
        }

        private static string GetString(Dictionary<string, object> message, string key)
        {
            object value;
            return message.TryGetValue(key, out value) ? Convert.ToString(value) : "";
        }

        private void Send(object message)
        {
            if (!closing && web.CoreWebView2 != null) web.CoreWebView2.PostWebMessageAsJson(serializer.Serialize(message));
        }

        private void CompleteStartup()
        {
            if (ready || closing) return;
            ready = true;
            Opacity = 1;
            tray.Visible = true;
            Activate();
            UpdateMemoryPolicy();
            string metrics = Environment.GetEnvironmentVariable("ITEXE_STARTUP_LOG");
            if (!String.IsNullOrEmpty(metrics))
                File.WriteAllText(metrics, serializer.Serialize(new { backend_ms = backendReadyMs, webview_ms = webViewReadyMs, ready_ms = startup.ElapsedMilliseconds }));
        }

        private void SaveAgent()
        {
            const string name = "Windows AI助手-客户端.exe";
            string source = Path.Combine(appDir, name);
            if (!File.Exists(source)) throw new FileNotFoundException("未找到独立客户端");
            using (var dialog = new SaveFileDialog { FileName = name, Filter = "Windows 应用程序 (*.exe)|*.exe" })
            {
                if (dialog.ShowDialog(this) != DialogResult.OK) return;
                if (!String.Equals(Path.GetFullPath(source), Path.GetFullPath(dialog.FileName), StringComparison.OrdinalIgnoreCase))
                    File.Copy(source, dialog.FileName, true);
                Send(new { type = "notice", message = "客户端已保存，可发送给需要协助的人。" });
            }
        }

        private void SaveReport(string scope, string deviceId, string since)
        {
            if (scope != "current" && scope != "session") scope = "all";
            string endpoint = "api/report?scope=" + scope + "&device_id=" + Uri.EscapeDataString(deviceId ?? "local");
            if (!String.IsNullOrWhiteSpace(since)) endpoint += "&since=" + Uri.EscapeDataString(since);
            string filename;
            if (scope == "session")
            {
                // v3.0.55：当前会话文件名由后端统一生成 AI诊断_主机名_IP地址_年月日时分秒.md
                filename = "AI诊断_本机_IP_" + DateTime.Now.ToString("yyyyMMddHHmmss") + ".md";
                try
                {
                    using (var client = new WebClient())
                    {
                        client.Proxy = null;
                        client.Encoding = System.Text.Encoding.UTF8;
                        client.Headers["X-ITEXE-Token"] = token;
                        string json = client.DownloadString(new Uri(origin, "api/report/filename?scope=session&device_id=" + Uri.EscapeDataString(deviceId ?? "local")));
                        var map = serializer.Deserialize<Dictionary<string, object>>(json);
                        object value;
                        if (map != null && map.TryGetValue("filename", out value) && value != null)
                        {
                            string name = Convert.ToString(value);
                            if (!String.IsNullOrWhiteSpace(name)) filename = name;
                        }
                    }
                }
                catch { }
            }
            else
            {
                string tag = scope == "current" ? "当前设备_" : "全部设备_";
                filename = "排障报告_" + tag + DateTime.Now.ToString("yyyyMMdd_HHmm") + ".md";
            }
            SaveBackendFile(endpoint, filename, "Markdown 文件 (*.md)|*.md", "排障报告已导出");
        }

        private async void SaveBackendFile(string endpoint, string filename, string filter, string success)
        {
            string temporary = null;
            try
            {
                string destination;
                using (var dialog = new SaveFileDialog { FileName = filename, Filter = filter, AddExtension = true })
                {
                    if (dialog.ShowDialog(this) != DialogResult.OK) return;
                    destination = dialog.FileName;
                }
                using (var client = new WebClient())
                {
                    client.Proxy = null;
                    client.Headers["X-ITEXE-Token"] = token;
                    var content = await client.DownloadDataTaskAsync(new Uri(origin, endpoint));
                    if (closing) return;
                    temporary = destination + "." + Guid.NewGuid().ToString("N") + ".tmp";
                    await Task.Run(() =>
                    {
                        File.WriteAllBytes(temporary, content);
                        if (File.Exists(destination)) File.Replace(temporary, destination, null);
                        else File.Move(temporary, destination);
                    });
                }
                Send(new { type = "notice", message = success });
            }
            catch (Exception ex) { Send(new { type = "native-error", message = "保存失败：" + ex.Message }); }
            finally
            {
                if (temporary != null)
                {
                    try { File.Delete(temporary); }
                    catch (IOException) { }
                    catch (UnauthorizedAccessException) { }
                }
            }
        }

        private async void PasteFiles()
        {
            try
            {
                if (!Clipboard.ContainsFileDropList()) return;
                var names = new List<string>();
                foreach (string path in Clipboard.GetFileDropList()) { if (names.Count == 4) break; names.Add(path); }
                foreach (string path in names)
                {
                    var info = new FileInfo(path);
                    if (!info.Exists || info.Length > 20L * 1024 * 1024) continue;
                    string data = await Task.Run(() => Convert.ToBase64String(File.ReadAllBytes(path)));
                    Send(new { type = "file", name = info.Name, data = data });
                }
            }
            catch (Exception ex) { Send(new { type = "native-error", message = ex.Message }); }
        }

        private void OpenImage(string filename)
        {
            string folder = Path.GetFullPath(Path.Combine(dataDir, "screenshots")) + Path.DirectorySeparatorChar;
            string path = Path.GetFullPath(filename);
            string ext = Path.GetExtension(path).ToLowerInvariant();
            if (!path.StartsWith(folder, StringComparison.OrdinalIgnoreCase) || !File.Exists(path) ||
                Array.IndexOf(new[] { ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp" }, ext) < 0) return;
            Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
        }

        private void OnDownloadStarting(object sender, CoreWebView2DownloadStartingEventArgs e)
        {
            var deferral = e.GetDeferral();
            try
            {
                string filename = Path.GetFileName(e.ResultFilePath);
                using (var dialog = new SaveFileDialog { FileName = filename, Filter = "所有文件 (*.*)|*.*" })
                {
                    e.Handled = true;
                    if (dialog.ShowDialog(this) == DialogResult.OK) e.ResultFilePath = dialog.FileName;
                    else e.Cancel = true;
                }
            }
            finally { deferral.Complete(); }
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == showMessage && !closing) RestoreWindow();
            base.WndProc(ref m);
        }

        private void RestoreWindow()
        {
            if (!ready || closing) return;
            Show();
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Activate();
            UpdateMemoryPolicy();
        }

        private bool IsActiveView() { return Visible && WindowState != FormWindowState.Minimized; }

        private void UpdateMemoryPolicy()
        {
            if (!ready || closing) return;
            if (IsActiveView() || workRunning)
            {
                memoryTimer.Stop();
                SetMemoryLevel(false);
            }
            else if (!memoryLow && !memoryTimer.Enabled) memoryTimer.Start();
        }

        private void SetMemoryLevel(bool low)
        {
            if (memoryLow == low || web.CoreWebView2 == null) return;
            try
            {
                web.CoreWebView2.MemoryUsageTargetLevel = low ? CoreWebView2MemoryUsageTargetLevel.Low : CoreWebView2MemoryUsageTargetLevel.Normal;
                memoryLow = low;
            }
            catch (NotImplementedException) { }
            catch (COMException) { }
        }

        private void ShowHelp()
        {
            RestoreWindow();
            MessageBox.Show(this, "在左侧选择本机或连接其他电脑；通过一键体检、AI 对话或命令行排查。\n修复建议从右栏审批，执行前备份，支持还原。\n关闭窗口会收纳到托盘，退出程序请使用托盘菜单。", "使用帮助 - Windows AI助手-管理端");
        }

        private void RequestExit()
        {
            RestoreWindow();
            string message = workRunning ? "当前正在排查，退出可能中断任务。确定退出？" : "确定退出管理端？";
            if (MessageBox.Show(this, message, "退出程序", MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes) ExitWindow();
        }

        private void ExitWindow() { if (!closing) { closing = true; Close(); } }

        private void Fail(string message)
        {
            MessageBox.Show(message, Program.Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            ExitWindow();
        }

        private void OnClosing(object sender, FormClosingEventArgs e)
        {
            if (!closing && e.CloseReason == CloseReason.UserClosing && ready)
            {
                e.Cancel = true;
                Hide();
                if (!trayHintShown)
                {
                    trayHintShown = true;
                    tray.ShowBalloonTip(2500, Program.Title, "程序继续在托盘运行，点击托盘图标恢复。", ToolTipIcon.Info);
                }
                return;
            }
            closing = true;
            memoryTimer.Dispose();
            tray.Visible = false;
            tray.Dispose();
            if (backend != null)
            {
                try
                {
                    if (!backend.HasExited && origin != null)
                    {
                        var request = (HttpWebRequest)WebRequest.Create(new Uri(origin, "api/shutdown"));
                        request.Method = "POST";
                        request.Proxy = null;
                        request.Timeout = 1500;
                        request.Headers["X-ITEXE-Token"] = token;
                        request.ContentType = "application/json";
                        var body = System.Text.Encoding.UTF8.GetBytes("{\"confirm\":\"exit\"}");
                        request.ContentLength = body.Length;
                        using (var stream = request.GetRequestStream()) stream.Write(body, 0, body.Length);
                        using (var response = request.GetResponse()) { }
                        backend.WaitForExit(2000);
                    }
                }
                catch (Exception) { }
                try { if (!backend.HasExited) backend.Kill(); } catch (Exception) { }
                backend.Dispose();
            }
            try { File.Delete(readyFile); } catch (IOException) { }
        }
    }
}
