using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace WindowsAIAssistant.Native
{
    internal static class J
    {
        internal static JavaScriptSerializer Serializer() { return new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 }; }
        internal static string Dump(object value) { return Serializer().Serialize(value); }
        internal static Dictionary<string, object> Parse(string text) { return Obj(Serializer().DeserializeObject(text)); }
        internal static Dictionary<string, object> Obj(object value) { return value as Dictionary<string, object> ?? new Dictionary<string, object>(); }
        internal static object Get(Dictionary<string, object> obj, string key) { object value; return obj != null && obj.TryGetValue(key, out value) ? value : null; }
        internal static Dictionary<string, object> Map(Dictionary<string, object> obj, string key) { return Obj(Get(obj, key)); }
        internal static string Str(Dictionary<string, object> obj, string key, string fallback = "") { object value = Get(obj, key); return value == null ? fallback : Convert.ToString(value, System.Globalization.CultureInfo.InvariantCulture); }
        internal static int Int(Dictionary<string, object> obj, string key, int fallback = 0) { int n; return Int32.TryParse(Str(obj, key), out n) ? n : fallback; }
        internal static bool Bool(Dictionary<string, object> obj, string key, bool fallback = false) { object value = Get(obj, key); return value is bool ? (bool)value : fallback; }
        internal static List<Dictionary<string, object>> List(Dictionary<string, object> obj, string key)
        {
            var items = Get(obj, key) as System.Collections.IEnumerable; var result = new List<Dictionary<string, object>>();
            if (items != null) foreach (object item in items) { var map = item as Dictionary<string, object>; if (map != null) result.Add(map); }
            return result;
        }
        internal static Dictionary<string, object> Make(params object[] pairs)
        {
            var map = new Dictionary<string, object>(); for (int i = 0; i < pairs.Length; i += 2) map[(string)pairs[i]] = pairs[i + 1]; return map;
        }
    }

    internal sealed class BackendError : InvalidOperationException
    {
        internal readonly Dictionary<string, object> Payload;
        internal BackendError(string message, Dictionary<string, object> payload, Exception inner) : base(message, inner) { Payload = payload; }
    }

    internal sealed class Backend : IDisposable
    {
        private readonly string appDir;
        private readonly string readyFile = Path.Combine(Path.GetTempPath(), "itexe-native-" + Guid.NewGuid().ToString("N") + ".json");
        private readonly string token;
        private Process process;
        private Uri origin;
        private volatile bool disposed;
        internal readonly string DataDir;
        internal Uri Origin { get { return origin; } }
        internal event Action UnexpectedExit;

        internal Backend(string appDir, string dataDir)
        {
            this.appDir = appDir; DataDir = dataDir; Directory.CreateDirectory(dataDir);
            var bytes = new byte[32]; using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(bytes);
            token = BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
            ServicePointManager.DefaultConnectionLimit = Math.Max(ServicePointManager.DefaultConnectionLimit, 16);
        }

        internal Task StartAsync()
        {
            string exe = Path.Combine(appDir, "backend", "pythonw.exe"), script = Path.Combine(appDir, "backend", "server.py");
            if (!File.Exists(exe) || !File.Exists(script)) throw new FileNotFoundException("未找到 Python 后端程序", exe);
            var info = new ProcessStartInfo(exe, "-B \"" + script + "\" --desktop --no-browser --ready-file \"" + readyFile + "\" --parent-pid " + Process.GetCurrentProcess().Id);
            info.WorkingDirectory = appDir; info.UseShellExecute = false; info.CreateNoWindow = true;
            info.EnvironmentVariables["ITEXE_DATA_DIR"] = DataDir; info.EnvironmentVariables["ITEXE_DESKTOP_TOKEN"] = token;
            info.EnvironmentVariables["ITEXE_NATIVE_MODE"] = "1";
            process = Process.Start(info); process.EnableRaisingEvents = true;
            process.Exited += delegate { if (!disposed && UnexpectedExit != null) UnexpectedExit(); };
            return Task.Run(delegate
            {
                var wait = Stopwatch.StartNew();
                while (!disposed && wait.ElapsedMilliseconds < 20000)
                {
                    if (process.HasExited) throw new InvalidOperationException("Python 后端提前退出");
                    if (File.Exists(readyFile))
                    {
                        int port = J.Int(J.Parse(File.ReadAllText(readyFile)), "port");
                        if (port < 1 || port > 65535) throw new InvalidOperationException("后端端口无效");
                        File.Delete(readyFile); origin = new Uri("http://127.0.0.1:" + port + "/"); return;
                    }
                    Thread.Sleep(15);
                }
                throw new TimeoutException("Python 后端启动超时");
            });
        }

        private HttpWebRequest Request(string path, string method, object body, int timeout)
        {
            if (origin == null) throw new InvalidOperationException("本地服务尚未就绪");
            var request = (HttpWebRequest)WebRequest.Create(new Uri(origin, path));
            request.Method = method; request.Proxy = null; request.Timeout = timeout; request.ReadWriteTimeout = timeout;
            request.Headers["X-ITEXE-Token"] = token; request.AllowAutoRedirect = false;
            if (body != null)
            {
                byte[] bytes = Encoding.UTF8.GetBytes(J.Dump(body)); request.ContentType = "application/json; charset=utf-8";
                request.ContentLength = bytes.Length;
                using (Stream stream = request.GetRequestStream()) stream.Write(bytes, 0, bytes.Length);
            }
            return request;
        }

        private static Dictionary<string, object> ErrorPayload(WebException ex)
        {
            try { using (var response = ex.Response) if (response != null) using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8)) return J.Parse(reader.ReadToEnd()); }
            catch { }
            return null;
        }

        private static string ResponseError(WebException ex)
        {
            var payload = ErrorPayload(ex);
            string message = payload == null ? "" : J.Str(payload, "error");
            return message.Length > 0 ? message : ex.Message;
        }

        private Dictionary<string, object> Json(string method, string path, object body, int timeout)
        {
            try
            {
                var request = Request(path, method, body, timeout);
                using (var response = request.GetResponse()) using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8)) return J.Parse(reader.ReadToEnd());
            }
            catch (WebException ex)
            {
                var payload = ErrorPayload(ex);
                string message = payload == null ? "" : J.Str(payload, "error");
                if (message.Length == 0) message = ex.Message;
                throw new BackendError(message, payload, ex);
            }
        }
        internal Task<Dictionary<string, object>> Get(string path) { return Task.Run(() => Json("GET", path, null, 180000)); }
        internal Task<Dictionary<string, object>> Post(string path, object body) { return Task.Run(() => Json("POST", path, body ?? J.Make(), 600000)); }
        internal Task<Dictionary<string, object>> Put(string path, object body) { return Task.Run(() => Json("PUT", path, body, 180000)); }
        internal Task<Dictionary<string, object>> Delete(string path) { return Task.Run(() => Json("DELETE", path, null, 180000)); }

        internal Task StreamChat(object body, Action<Dictionary<string, object>> onEvent)
        {
            return StreamPost("api/chat", body, onEvent, 900000);
        }

        // v3.0.34：通用 SSE POST 流式读取（SSH AI 执行流式事件与对话共用同一套 data: 解析逻辑）。
        internal Task StreamPost(string path, object body, Action<Dictionary<string, object>> onEvent, int timeout = 900000)
        {
            return Task.Run(delegate
            {
                try
                {
                    var request = Request(path, "POST", body ?? J.Make(), timeout);
                    using (var response = request.GetResponse()) using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                    {
                        var data = new StringBuilder(); string line;
                        while (!disposed && (line = reader.ReadLine()) != null)
                        {
                            if (line.StartsWith("data:", StringComparison.Ordinal)) { if (data.Length > 0) data.Append('\n'); data.Append(line.Substring(5).TrimStart()); }
                            else if (line.Length == 0 && data.Length != 0) { onEvent(J.Parse(data.ToString())); data.Clear(); }
                        }
                        if (data.Length != 0 && !disposed) onEvent(J.Parse(data.ToString()));
                    }
                }
                catch (WebException ex)
                {
                    var payload = ErrorPayload(ex);
                    string message = payload == null ? "" : J.Str(payload, "error");
                    throw new InvalidOperationException(message.Length > 0 ? message : ResponseError(ex), ex);
                }
            });
        }

        internal Task Download(string path, string destination)
        {
            return Task.Run(delegate
            {
                string temp = destination + "." + Guid.NewGuid().ToString("N") + ".tmp";
                try
                {
                    using (var response = Request(path, "GET", null, 180000).GetResponse())
                    using (var input = response.GetResponseStream()) using (var output = File.Create(temp)) input.CopyTo(output);
                    if (File.Exists(destination)) File.Replace(temp, destination, null); else File.Move(temp, destination);
                }
                catch (WebException ex) { throw new InvalidOperationException(ResponseError(ex), ex); }
                finally { if (File.Exists(temp)) File.Delete(temp); }
            });
        }

        public void Dispose()
        {
            if (disposed) return; disposed = true;
            if (process != null)
            {
                try { if (!process.HasExited && origin != null) { Json("POST", "api/shutdown", J.Make("confirm", "exit"), 1500); process.WaitForExit(1800); } }
                catch { }
                try { if (!process.HasExited) process.Kill(); } catch { }
                process.Dispose();
            }
            try { if (File.Exists(readyFile)) File.Delete(readyFile); } catch { }
        }
    }
}
