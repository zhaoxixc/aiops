using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace WindowsAIAssistant.Native
{
    internal sealed partial class MainWindow
    {
        private static TextBox NumberBox(string value, string accessibleName)
        {
            return new TextBox { Text = value ?? "", AccessibleName = accessibleName, MaxLength = 12, TextAlign = HorizontalAlignment.Left };
        }

        private static decimal ReadNumberText(string raw, string label, decimal min, decimal max, int decimals, out string error)
        {
            error = null;
            decimal value;
            string text = (raw ?? "").Trim();
            if (!Decimal.TryParse(text, NumberStyles.Number, CultureInfo.InvariantCulture, out value))
            {
                error = label + " 需填写数字";
                return min;
            }
            if (decimals == 0 && value != Decimal.Truncate(value))
            {
                error = label + " 需填写整数";
                return min;
            }
            if (value < min || value > max)
            {
                string lo = decimals == 0 ? ((int)min).ToString(CultureInfo.InvariantCulture) : min.ToString(CultureInfo.InvariantCulture);
                string hi = decimals == 0 ? ((int)max).ToString(CultureInfo.InvariantCulture) : max.ToString(CultureInfo.InvariantCulture);
                error = label + " 需在 " + lo + "–" + hi + " 之间";
                return min;
            }
            return decimals > 0 ? Math.Round(value, decimals, MidpointRounding.AwayFromZero) : value;
        }

        private static decimal ReadNumber(TextBox box, string label, decimal min, decimal max, int decimals, out string error)
        {
            return ReadNumberText(box.Text, label, min, max, decimals, out error);
        }

        private static string NewModelId()
        {
            return "model-" + DateTime.UtcNow.Ticks.ToString(CultureInfo.InvariantCulture) + "-" + Guid.NewGuid().ToString("N").Substring(0, 4);
        }

        private sealed class ModelProfile
        {
            internal string Id = "", Name = "", BaseUrl = "", ApiKey = "", Model = "", UserAgent = "";
            internal string Temperature = "0.2", MaxTokens = "3072", Timeout = "120", ContextWindow = "128000", Effort = "", MaxRounds = "0";

            internal static ModelProfile FromDictionary(Dictionary<string, object> d, string fallbackId = "")
            {
                var p = new ModelProfile();
                p.Id = J.Str(d, "id").Trim();
                if (p.Id.Length == 0) p.Id = fallbackId;
                if (p.Id.Length == 0) p.Id = NewModelId();
                p.Name = J.Str(d, "name");
                p.BaseUrl = J.Str(d, "base_url");
                p.ApiKey = J.Str(d, "api_key");
                p.Model = J.Str(d, "model", "deepseek-v4.1-flash-1214");
                p.UserAgent = J.Str(d, "user_agent");
                p.Temperature = J.Str(d, "temperature", "0.2");
                p.MaxTokens = J.Str(d, "max_tokens", "3072");
                p.Timeout = J.Str(d, "timeout", "120");
                p.ContextWindow = J.Str(d, "context_window", "128000");
                p.Effort = J.Str(d, "reasoning_effort");
                p.MaxRounds = J.Str(d, "max_rounds", "0");
                return p;
            }
            internal static ModelProfile NewDraft() { return new ModelProfile { Id = NewModelId() }; }
            internal ModelProfile Clone() { return (ModelProfile)MemberwiseClone(); }
            internal string Label { get { return ModelProfileLabel(Name, Model, BaseUrl); } }
            internal Dictionary<string, object> ToLlm(out string error)
            {
                decimal tempValue = ReadNumberText(Temperature, "温度", 0m, 2m, 1, out error);
                if (error != null) return null;
                decimal tokensValue = ReadNumberText(MaxTokens, "最大输出 tokens", 256m, 32768m, 0, out error);
                if (error != null) return null;
                decimal contextValue = ReadNumberText(ContextWindow, "最大上下文 tokens", 2048m, 2000000m, 0, out error);
                if (error != null) return null;
                decimal timeoutValue = ReadNumberText(Timeout, "超时（秒）", 10m, 600m, 0, out error);
                if (error != null) return null;
                decimal roundsValue = ReadNumberText(MaxRounds, "最大分析轮数", 0m, 200m, 0, out error);
                if (error != null) return null;
                return J.Make("base_url", (BaseUrl ?? "").Trim(), "api_key", (ApiKey ?? "").Trim(), "model", (Model ?? "").Trim(),
                    "user_agent", (UserAgent ?? "").Trim(), "temperature", (double)tempValue, "max_tokens", (int)tokensValue,
                    "timeout", (int)timeoutValue, "context_window", (int)contextValue,
                    "reasoning_effort", Effort ?? "", "max_rounds", (int)roundsValue);
            }
            internal Dictionary<string, object> ToEntry(out string error)
            {
                var llm = ToLlm(out error);
                if (llm == null) return null;
                var entry = new Dictionary<string, object>();
                entry["id"] = Id;
                entry["name"] = Name ?? "";
                foreach (var pair in llm) entry[pair.Key] = pair.Value;
                return entry;
            }
        }

        private static string SizeText(double bytes)
        {
            if (bytes < 1024) return ((long)bytes).ToString(CultureInfo.InvariantCulture) + " B";
            if (bytes < 1024 * 1024) return (bytes / 1024.0).ToString("0.0", CultureInfo.InvariantCulture) + " KB";
            if (bytes < 1024 * 1024 * 1024) return (bytes / 1024.0 / 1024.0).ToString("0.0", CultureInfo.InvariantCulture) + " MB";
            return (bytes / 1024.0 / 1024.0 / 1024.0).ToString("0.00", CultureInfo.InvariantCulture) + " GB";
        }

        private static double Num(Dictionary<string, object> obj, string key)
        {
            object value = J.Get(obj, key);
            if (value == null) return 0;
            try { return Convert.ToDouble(value, CultureInfo.InvariantCulture); }
            catch { return 0; }
        }

        private static RoundedFrame MaintenanceCard(string title, out Label value)
        {
            var card = new RoundedFrame
            {
                Dock = DockStyle.Fill, BackColor = Theme.Background, FillColor = Theme.White, BorderColor = Theme.Border,
                Radius = 12f, Padding = new Padding(12, 7, 12, 7), Margin = new Padding(0)
            };
            var inner = new TableLayoutPanel
            {
                Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 2, BackColor = Theme.White,
                Margin = new Padding(0), Padding = new Padding(0)
            };
            inner.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            inner.RowStyles.Add(new RowStyle(SizeType.Absolute, 20));
            inner.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            var caption = new Label
            {
                Text = title, Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted,
                TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false, BackColor = Theme.White
            };
            value = new Label
            {
                Text = "读取中…", Dock = DockStyle.Fill, Font = Theme.Bold, ForeColor = Theme.Ink,
                TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false, BackColor = Theme.White
            };
            inner.Controls.Add(caption, 0, 0);
            inner.Controls.Add(value, 0, 1);
            card.Controls.Add(inner);
            return card;
        }

        private async Task MaintenanceCleanup(Form dlg, string[] targets, int[] policy, Label result, Button[] buttons, Action<Dictionary<string, object>> render)
        {
            foreach (var b in buttons) if (b != null) b.Enabled = false;
            result.ForeColor = Theme.Muted; result.Text = "正在统计将清理的内容…";
            try
            {
                var body = J.Make("targets", targets);
                if (targets.Contains("backups")) { body["keep_days"] = policy[0]; body["keep_latest"] = policy[1]; }
                if (targets.Contains("screenshots")) { body["screenshots_days"] = policy[2]; body["screenshots_latest"] = policy[3]; }
                if (targets.Contains("hostinfo")) { body["hostinfo_days"] = policy[4]; body["hostinfo_latest"] = policy[5]; }
                var pvRaw = await backend.Post("/api/maintenance/preview", body);
                if (dlg.IsDisposed) return;
                var acts = J.Map(J.Map(pvRaw, "preview"), "actions");
                var lines = new List<string>();
                if (acts.ContainsKey("backups"))
                {
                    var pb = J.Map(acts, "backups");
                    lines.Add("旧备份：清理 " + J.Int(pb, "removed") + " 个（释放 " + SizeText(Num(pb, "freed")) + "）；保留最近 "
                        + policy[0] + " 天且至少最近 " + policy[1] + " 个，待确认/执行中/还原中方案的执行前快照始终保留");
                }
                if (acts.ContainsKey("tmp"))
                {
                    var pt = J.Map(acts, "tmp");
                    lines.Add("临时文件 data/tmp：清理 " + J.Int(pt, "removed") + " 个（释放 " + SizeText(Num(pt, "freed")) + "）");
                }
                if (acts.ContainsKey("screenshots"))
                {
                    var ps = J.Map(acts, "screenshots");
                    lines.Add("旧截图：清理 " + J.Int(ps, "removed") + " 张（释放 " + SizeText(Num(ps, "freed")) + "）；保留最近 "
                        + policy[2] + " 天且至少最近 " + policy[3] + " 张");
                }
                if (acts.ContainsKey("hostinfo"))
                {
                    var ph = J.Map(acts, "hostinfo");
                    lines.Add("主机信息报告：清理 " + J.Int(ph, "removed") + " 个（释放 " + SizeText(Num(ph, "freed")) + "）；保留最近 "
                        + policy[4] + " 天且至少最近 " + policy[5] + " 个");
                }
                if (acts.ContainsKey("logs"))
                {
                    var pl = J.Map(acts, "logs");
                    int rotated = J.Int(pl, "rotated");
                    lines.Add(rotated > 0
                        ? ("运行日志：轮转 " + rotated + " 个超过 2 MB 的日志（重命名为 .1～.3 历史文件，保留最近 3 个历史文件，不删除日志内容）")
                        : "运行日志：当前没有超过 2 MB 的日志，无需轮转（不会删除日志内容）");
                }
                string msg = "将对以下运行数据执行清理：\n" + String.Join("\n", lines.Select(x => "· " + x).ToArray())
                    + "\n\n清理只影响上述运行数据，不会改动会话历史、导出报告、修改方案和操作记录。\n是否继续？";
                if (ShowNotice(dlg, "清理确认", msg, "确定清理", true, true) != DialogResult.Yes)
                {
                    result.ForeColor = Theme.Muted; result.Text = "已取消清理";
                    return;
                }
                result.ForeColor = Theme.Muted; result.Text = "正在清理…";
                var r = await backend.Post("/api/maintenance/cleanup", body);
                if (dlg.IsDisposed) return;
                var res = J.Map(r, "result");
                var aacts = J.Map(res, "actions");
                var parts = new List<string>();
                if (aacts.ContainsKey("backups")) { var b = J.Map(aacts, "backups"); parts.Add("清理旧备份 " + J.Int(b, "removed") + " 个（释放 " + SizeText(Num(b, "freed")) + "）"); }
                if (aacts.ContainsKey("tmp")) parts.Add("临时文件 " + J.Int(J.Map(aacts, "tmp"), "removed") + " 个");
                if (aacts.ContainsKey("screenshots")) parts.Add("旧截图 " + J.Int(J.Map(aacts, "screenshots"), "removed") + " 张");
                if (aacts.ContainsKey("hostinfo")) parts.Add("主机信息 " + J.Int(J.Map(aacts, "hostinfo"), "removed") + " 个");
                if (aacts.ContainsKey("logs")) parts.Add("日志轮转 " + J.Int(J.Map(aacts, "logs"), "rotated") + " 个");
                result.ForeColor = Theme.Green;
                result.Text = "清理完成：" + (parts.Count > 0 ? String.Join("；", parts.ToArray()) : "无需清理");
                if (J.Get(res, "stats") != null) render(J.Map(res, "stats"));
            }
            catch (Exception ex)
            {
                if (!dlg.IsDisposed) { result.ForeColor = Theme.Red; result.Text = "清理失败：" + ex.Message; }
            }
            finally { if (!dlg.IsDisposed) foreach (var b in buttons) if (b != null) b.Enabled = true; }
        }

        private async void OpenMaintenance(IWin32Window owner = null)
        {
            Dictionary<string, object> stats = null, policy = null;
            try { var raw = await backend.Get("/api/maintenance"); stats = J.Map(raw, "stats"); policy = J.Map(raw, "policy"); }
            catch { stats = null; }
            if (policy == null) policy = J.Make();
            using (var dlg = SurfaceDialog("运行数据维护", 780, 598, 420))
            {
                var layout = Stack(24, 6, 232, 4, 20, 6, 104, 6, 40, 10, 40, 6, 22, 8, 40);
                var hero = DialogHero("维", "运行数据维护", "查看运行数据占用并按类别清理运行缓存；保留策略可保存并用于下次启动自动清理");
                Place(layout, 0, hero);

                var grid = new TableLayoutPanel
                {
                    Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 4, BackColor = Theme.Background,
                    Margin = new Padding(0), Padding = new Padding(0)
                };
                grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                for (int row = 0; row < 4; row++) grid.RowStyles.Add(new RowStyle(SizeType.Percent, 25));
                Label totalInfo, recordsInfo, backupInfo, tmpInfo, shotInfo, hostInfo, logInfo;
                var totalCard = MaintenanceCard("总占用", out totalInfo);
                var recordsCard = MaintenanceCard("主体数据（会话/报告/方案/设备等）", out recordsInfo);
                var backupCard = MaintenanceCard("备份占用", out backupInfo);
                var tmpCard = MaintenanceCard("临时文件 data/tmp", out tmpInfo);
                var shotCard = MaintenanceCard("截图目录", out shotInfo);
                var hostCard = MaintenanceCard("主机信息报告", out hostInfo);
                var logCard = MaintenanceCard("运行日志", out logInfo);
                totalCard.Margin = new Padding(0, 0, 4, 3);
                recordsCard.Margin = new Padding(4, 0, 0, 3);
                backupCard.Margin = new Padding(0, 3, 4, 3);
                tmpCard.Margin = new Padding(4, 3, 0, 3);
                shotCard.Margin = new Padding(0, 3, 4, 3);
                hostCard.Margin = new Padding(4, 3, 0, 3);
                logCard.Margin = new Padding(0, 3, 4, 3);
                grid.Controls.Add(totalCard, 0, 0); grid.Controls.Add(recordsCard, 1, 0);
                grid.Controls.Add(backupCard, 0, 1); grid.Controls.Add(tmpCard, 1, 1);
                grid.Controls.Add(shotCard, 0, 2); grid.Controls.Add(hostCard, 1, 2);
                grid.SetColumnSpan(logCard, 2);
                grid.Controls.Add(logCard, 0, 3);
                Place(layout, 2, grid);

                var recordsDetail = DialogText("");
                recordsDetail.Font = Theme.Small;
                Place(layout, 4, recordsDetail);

                string[] policyKeys = { "backup_keep_days", "backup_keep_latest", "screenshot_keep_days", "screenshot_keep_latest", "hostinfo_keep_days", "hostinfo_keep_latest" };
                int[] policyDefaults = { 90, 50, 30, 300, 180, 200 };
                string[] policyNames = { "旧备份保留天数", "至少保留最近备份数", "截图保留天数", "至少保留最近截图数", "主机信息保留天数", "至少保留最近主机信息数" };
                decimal[] policyMax = { 3650m, 1000m, 3650m, 5000m, 3650m, 5000m };
                var policyBoxes = new TextBox[6];
                for (int i = 0; i < policyBoxes.Length; i++) policyBoxes[i] = NumberBox(J.Int(policy, policyKeys[i], policyDefaults[i]).ToString(), policyNames[i]);

                var optCard = new RoundedFrame
                {
                    Dock = DockStyle.Fill, BackColor = Theme.Background, FillColor = Theme.White, BorderColor = Theme.Border,
                    Radius = 12f, Padding = new Padding(12, 5, 12, 5), Margin = new Padding(0)
                };
                var opt = new TableLayoutPanel
                {
                    Dock = DockStyle.Fill, ColumnCount = 4, RowCount = 3, BackColor = Theme.White,
                    Margin = new Padding(0), Padding = new Padding(0)
                };
                opt.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 112));
                opt.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                opt.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 138));
                opt.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                for (int r = 0; r < 3; r++)
                {
                    opt.RowStyles.Add(new RowStyle(SizeType.Percent, 33.33f));
                    for (int c = 0; c < 2; c++)
                    {
                        int idx = r * 2 + c;
                        var lbl = new Label { Text = policyNames[idx], Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.White, UseMnemonic = false, AutoEllipsis = true };
                        var shell = InputShell(policyBoxes[idx], 28); shell.Margin = new Padding(c == 0 ? 0 : 8, 1, c == 0 ? 12 : 0, 1);
                        opt.Controls.Add(lbl, c * 2, r); opt.Controls.Add(shell, c * 2 + 1, r);
                    }
                }
                optCard.Controls.Add(opt);
                Place(layout, 6, optCard);

                Action<Dictionary<string, object>> setPolicy = delegate(Dictionary<string, object> p)
                {
                    for (int i = 0; i < policyBoxes.Length; i++) policyBoxes[i].Text = J.Int(p, policyKeys[i], policyDefaults[i]).ToString();
                };

                var noteBox = new RoundedFrame
                {
                    // v3.0.58 视觉精细度：说明条改用主题语义 token（此前硬编码浅绿底在黑夜主题下配浅色文字对比度不足）
                    Dock = DockStyle.Fill, BackColor = Theme.Background, FillColor = Theme.SuccessBg,
                    BorderColor = Theme.SuccessBorder, Radius = 12f, Padding = new Padding(12, 5, 12, 5),
                    Margin = new Padding(0)
                };
                var note = new Label
                {
                    Text = "保留策略保存后用于预览、清理与下次启动自动清理；待确认、执行中、还原中方案的执行前快照始终保留。清理仅影响临时文件、旧截图、主机信息报告、旧备份和运行日志（仅轮转，不删除日志内容），不会改动会话、导出报告、修改方案等业务数据。",
                    Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.TextSecondary, TextAlign = ContentAlignment.MiddleLeft,
                    AutoEllipsis = false, UseMnemonic = false, BackColor = Theme.SuccessBg
                };
                noteBox.Controls.Add(note);
                Place(layout, 8, noteBox);

                var result = new Label
                {
                    Text = "", Dock = DockStyle.Fill, Font = Theme.Normal, ForeColor = Theme.Muted,
                    TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false, BackColor = Theme.Background
                };
                Place(layout, 12, result);

                Action<Dictionary<string, object>> render = delegate(Dictionary<string, object> st)
                {
                    st = st ?? new Dictionary<string, object>();
                    var total = J.Map(st, "total"); var rc = J.Map(st, "records"); var b = J.Map(st, "backups");
                    var t = J.Map(st, "tmp"); var sh = J.Map(st, "screenshots"); var hi = J.Map(st, "hostinfo"); var lg = J.Map(st, "logs");
                    var db = J.Map(st, "data_backups");
                    int protectedCount = J.Int(b, "protected");
                    totalInfo.Text = SizeText(Num(total, "bytes")) + " · " + J.Int(total, "files") + " 个文件";
                    recordsInfo.Text = SizeText(Num(rc, "bytes")) + " · " + J.Int(rc, "files") + " 个文件";
                    backupInfo.Text = SizeText(Num(b, "bytes")) + " · " + J.Int(b, "count") + " 个目录 / " + J.Int(b, "files") + " 个文件"
                        + (protectedCount > 0 ? " · 保护 " + protectedCount + " 个" : "")
                        + (db.Count > 0 ? " · 数据备份 " + J.Int(db, "count") + " 份 / " + SizeText(Num(db, "bytes")) : "");
                    tmpInfo.Text = SizeText(Num(t, "bytes")) + " · " + J.Int(t, "files") + " 个文件";
                    shotInfo.Text = SizeText(Num(sh, "bytes")) + " · " + J.Int(sh, "files") + " 个文件";
                    hostInfo.Text = SizeText(Num(hi, "bytes")) + " · " + J.Int(hi, "files") + " 个文件";
                    logInfo.Text = SizeText(Num(lg, "bytes")) + " · " + J.List(lg, "files").Count + " 个文件";
                    var hist = J.Map(rc, "history"); var rep = J.Map(rc, "report"); var fx = J.Map(rc, "fixes");
                    recordsDetail.Text = rc.Count == 0 ? "" : "主体数据明细：会话历史 " + SizeText(Num(hist, "bytes")) + "（" + J.Int(hist, "messages")
                        + " 条消息） · 导出报告 " + SizeText(Num(rep, "bytes")) + "（" + J.Int(rep, "entries") + " 条记录） · 修改方案 "
                        + SizeText(Num(fx, "bytes")) + "（" + J.Int(fx, "count") + " 个）";
                };
                render(stats);

                var openDir = Btn("打开数据目录", null);
                var auditBtn = Btn("远程审计…", (s, e) => OpenAuditLog(dlg));
                var backupsBtn = Btn("数据备份…", (s, e) => OpenDataBackups(dlg));
                var savePolicy = Btn("保存保留策略", null);
                var close = Btn("关闭", (s, e) => dlg.Close());
                var cleanTmp = Btn("清理临时文件", null);
                var cleanShots = Btn("清理旧截图", null);
                var cleanHost = Btn("清理主机信息", null);
                var cleanLogs = Btn("轮转超限日志", null);
                var cleanBackups = Btn("一键清理旧备份", null, true);
                // v3.0.51：分类清理按钮单列一行等宽排布；底部按「左侧辅助入口 / 右侧保存与关闭」分组对齐。
                Place(layout, 10, DialogActionBar(cleanTmp, cleanShots, cleanHost, cleanLogs, cleanBackups));
                Place(layout, 14, DialogFooter(new Button[] { openDir, auditBtn, backupsBtn }, new Button[] { savePolicy, close }));

                Func<int[]> readPolicy = delegate
                {
                    int[] values = new int[policyBoxes.Length];
                    for (int i = 0; i < policyBoxes.Length; i++)
                    {
                        string err;
                        decimal value = ReadNumber(policyBoxes[i], policyNames[i], 0m, policyMax[i], 0, out err);
                        if (err != null) { result.ForeColor = Theme.Red; result.Text = err; return null; }
                        values[i] = (int)value;
                    }
                    return values;
                };

                openDir.Click += async delegate
                {
                    openDir.Enabled = false;
                    result.ForeColor = Theme.Muted; result.Text = "正在打开数据目录…";
                    try
                    {
                        var r = await backend.Post("/api/maintenance/open-data-dir", new Dictionary<string, object>());
                        if (dlg.IsDisposed) return;
                        result.ForeColor = Theme.Green;
                        result.Text = "已打开数据目录：" + J.Str(r, "path", backend.DataDir);
                    }
                    catch (Exception ex)
                    {
                        if (dlg.IsDisposed) return;
                        result.ForeColor = Theme.Red; result.Text = "打开数据目录失败：" + ex.Message;
                    }
                    if (!dlg.IsDisposed) openDir.Enabled = true;
                };
                savePolicy.Click += async delegate
                {
                    int[] pol = readPolicy();
                    if (pol == null) return;
                    savePolicy.Enabled = false;
                    result.ForeColor = Theme.Muted; result.Text = "正在保存保留策略…";
                    try
                    {
                        var r = await backend.Post("/api/maintenance/policy", J.Make(
                            "backup_keep_days", pol[0], "backup_keep_latest", pol[1],
                            "screenshot_keep_days", pol[2], "screenshot_keep_latest", pol[3],
                            "hostinfo_keep_days", pol[4], "hostinfo_keep_latest", pol[5]));
                        if (dlg.IsDisposed) return;
                        var saved = J.Map(r, "policy");
                        if (saved.Count > 0) setPolicy(saved);
                        result.ForeColor = Theme.Green;
                        result.Text = "保留策略已保存：后续预览、清理与下次启动自动清理均按此策略执行。";
                    }
                    catch (Exception ex)
                    {
                        if (dlg.IsDisposed) return;
                        result.ForeColor = Theme.Red; result.Text = "保存保留策略失败：" + ex.Message;
                    }
                    finally { if (!dlg.IsDisposed) savePolicy.Enabled = true; }
                };
                var cleanupButtons = new Button[] { cleanTmp, cleanShots, cleanHost, cleanLogs, cleanBackups };
                cleanTmp.Click += async delegate
                {
                    int[] pol = readPolicy(); if (pol == null) return;
                    await MaintenanceCleanup(dlg, new[] { "tmp" }, pol, result, cleanupButtons, render);
                };
                cleanShots.Click += async delegate
                {
                    int[] pol = readPolicy(); if (pol == null) return;
                    await MaintenanceCleanup(dlg, new[] { "screenshots" }, pol, result, cleanupButtons, render);
                };
                cleanHost.Click += async delegate
                {
                    int[] pol = readPolicy(); if (pol == null) return;
                    await MaintenanceCleanup(dlg, new[] { "hostinfo" }, pol, result, cleanupButtons, render);
                };
                cleanLogs.Click += async delegate
                {
                    int[] pol = readPolicy(); if (pol == null) return;
                    await MaintenanceCleanup(dlg, new[] { "logs" }, pol, result, cleanupButtons, render);
                };
                cleanBackups.Click += async delegate
                {
                    int[] pol = readPolicy(); if (pol == null) return;
                    await MaintenanceCleanup(dlg, new[] { "backups" }, pol, result, cleanupButtons, render);
                };

                dlg.CancelButton = close;
                dlg.Controls.Add(layout);
                dlg.ShowDialog(owner ?? this);
            }
        }

        private static string BackupLabelChip(string label, out int kind)
        {
            string raw = (label ?? "").Trim().ToLowerInvariant();
            if (raw == "manual") { kind = 1; return "手动"; }
            if (raw == "auto") { kind = 2; return "自动"; }
            if (raw == "import") { kind = 3; return "导入"; }
            if (raw == "pre-restore") { kind = 4; return "还原前"; }
            if (raw.Length == 0) { kind = 0; return ""; }
            kind = 4;
            return raw.Length > 12 ? raw.Substring(0, 12) : raw;
        }

        private static string BackupAutoText(Dictionary<string, object> auto)
        {
            if (auto == null || auto.Count == 0) return "";
            double hoursRaw = Num(auto, "interval_hours");
            if (hoursRaw <= 0) return "自动备份：已关闭（间隔为 0）";
            if (!J.Bool(auto, "enabled", true)) return "自动备份：已关闭";
            string hoursText = Math.Abs(hoursRaw - Math.Round(hoursRaw)) < 0.001
                ? ((int)Math.Round(hoursRaw)).ToString(CultureInfo.InvariantCulture)
                : hoursRaw.ToString("0.#", CultureInfo.InvariantCulture);
            int remain = J.Int(auto, "hours_remaining", 0);
            string when = remain <= 0 ? "即将执行" : "下次约 " + remain + " 小时后";
            return "自动备份：已开启 · 每 " + hoursText + " 小时（" + when + "）";
        }

        private static string BackupPreviewMessage(Dictionary<string, object> pv, Dictionary<string, object> item)
        {
            string name = J.Str(item, "name");
            int added = J.Int(pv, "added_count"), modified = J.Int(pv, "modified_count");
            int untouched = J.Int(pv, "untouched_count"), same = J.Int(pv, "unchanged");
            var lines = new List<string>();
            foreach (var raw in J.List(pv, "modified"))
            {
                if (lines.Count >= 5) break;
                lines.Add("  · 更新 " + J.Str(J.Obj(raw), "path"));
            }
            foreach (var raw in J.List(pv, "added"))
            {
                if (lines.Count >= 8) break;
                lines.Add("  · 新增 " + J.Str(J.Obj(raw), "path"));
            }
            string text = "将使用数据备份「" + name + "」（创建时间 " + J.Str(item, "created_at", "-") + "，" + J.Int(item, "files")
                + " 个文件）还原当前数据目录。\n\n"
                + "差异预览：将更新 " + modified + " 个文件、新增 " + added + " 个文件、保持不变 " + same + " 个；当前另有 "
                + untouched + " 个不在备份中的文件不会被删除。\n";
            if (lines.Count > 0)
            {
                text += String.Join("\n", lines.ToArray());
                if (modified + added > lines.Count) text += "\n  … 等共 " + (modified + added) + " 个文件";
                text += "\n";
            }
            text += "\n还原前会自动创建一份 pre-restore 安全备份；是否确认还原？";
            return text;
        }

        // v3.0.58 第 3 项 / 增强：数据备份与还原弹窗（卡片列表与标签胶囊 / 空状态 / 立即备份 / 导出导入 / 删除 / 差异预览还原 / 自动备份设置）
        private async void OpenDataBackups(IWin32Window owner = null)
        {
            Dictionary<string, object> listed = null, maint = null;
            try { listed = await backend.Get("api/data/backups"); } catch { listed = null; }
            try { maint = await backend.Get("api/maintenance"); } catch { maint = null; }
            var backups = new List<Dictionary<string, object>>();
            foreach (var b in J.List(listed, "backups")) backups.Add(J.Obj(b));
            var policy = J.Map(maint, "policy");
            using (var dlg = SurfaceDialog("数据备份与还原", 760, 580, 420))
            {
                // 行高：描述 24 / 搜索筛选 34 / 列表拉伸 -100 / 说明与自动状态 56 / 自动备份行 34 / 结果 22 / 辅助操作 40 / 主操作 40（加载时还会按内容自适应）
                var layout = Stack(24, 6, 34, 6, -100, 6, 56, 8, 34, 6, 22, 6, 40, 6, 40);
                var hero = DialogHero("备", "数据备份与还原", "对 data 目录做 ZIP 备份（清单 + 逐文件 SHA256）；还原前自动创建安全备份，还原后重建数据库索引并校验审计链");
                Place(layout, 0, hero);
                var searchBox = new TextBox
                {
                    Dock = DockStyle.Fill, BorderStyle = BorderStyle.None, Font = Theme.Normal,
                    BackColor = Theme.White, ForeColor = Theme.Ink, AccessibleName = "搜索数据备份", Margin = new Padding(0)
                };
                Control searchShell = InputShell(searchBox, 32);
                searchShell.Dock = DockStyle.Fill;
                searchShell.Margin = new Padding(0, 0, 8, 0);
                var filterKind = new ComboBox
                {
                    Dock = DockStyle.Fill, DropDownStyle = ComboBoxStyle.DropDownList, Font = Theme.Normal,
                    AccessibleName = "数据备份筛选"
                };
                filterKind.Items.AddRange(new object[] { "全部备份", "手动备份", "自动备份", "导入备份", "还原前备份", "校验失败" });
                filterKind.SelectedIndex = 0;
                var filterRow = new TableLayoutPanel
                {
                    Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.Background,
                    Margin = new Padding(0), Padding = new Padding(0)
                };
                filterRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                filterRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                filterRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 150));
                filterRow.Controls.Add(searchShell, 0, 0);
                filterRow.Controls.Add(filterKind, 1, 0);
                Place(layout, 2, filterRow);
                var backupPanel = new DataBackupPanel();
                backupPanel.List.AccessibleName = "数据备份列表";
                Place(layout, 4, DialogCard(backupPanel, 10));
                var info = new Label
                {
                    Text = "", Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted,
                    TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = false, UseMnemonic = false, BackColor = Theme.Background
                };
                Place(layout, 6, info);

                var autoToggle = new ToggleCheckBox { Text = "启用自动备份", AccessibleName = "启用自动备份", Dock = DockStyle.Fill, Margin = new Padding(0) };
                autoToggle.Checked = J.Int(policy, "data_backup_enabled", 1) == 1;
                var intervalBox = NumberBox(J.Int(policy, "data_backup_interval_hours", 24).ToString(CultureInfo.InvariantCulture), "自动备份间隔（小时）");
                var saveAuto = Btn("保存自动备份设置", null);
                var autoRow = new TableLayoutPanel
                {
                    Dock = DockStyle.Fill, ColumnCount = 4, RowCount = 1, BackColor = Theme.Background,
                    Margin = new Padding(0), Padding = new Padding(0)
                };
                autoRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                autoRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                autoRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 112));
                autoRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 110));
                autoRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 148));
                autoRow.Controls.Add(autoToggle, 0, 0);
                autoRow.Controls.Add(new Label
                {
                    Text = "间隔（小时）", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleRight, Font = Theme.Small,
                    ForeColor = Theme.Muted, BackColor = Theme.Background, UseMnemonic = false, Margin = new Padding(0, 0, 8, 0)
                }, 1, 0);
                Control intervalShell = InputShell(intervalBox, 30);
                intervalShell.Margin = new Padding(0, 2, 8, 2);
                autoRow.Controls.Add(intervalShell, 2, 0);
                saveAuto.Dock = DockStyle.Fill; saveAuto.Margin = new Padding(0, 1, 0, 1);
                autoRow.Controls.Add(saveAuto, 3, 0);
                Place(layout, 8, autoRow);

                var result = DialogText("");
                Place(layout, 10, result);

                var importBtn = Btn("导入备份…", null);
                var exportBtn = Btn("导出所选…", null);
                var deleteBtn = Btn("删除所选", null);
                Place(layout, 12, DialogActionGroup(false, importBtn, exportBtn, deleteBtn));

                var refreshBtn = Btn("刷新", null);
                var backupBtn = Btn("立即备份", null, true);
                var restoreBtn = Btn("还原所选", null);
                var close = Btn("关闭", (s, e) => dlg.Close());
                Place(layout, 14, DialogActions(refreshBtn, backupBtn, restoreBtn, close));

                bool busy = false;
                var visible = new List<Dictionary<string, object>>();
                Action updateButtons = delegate
                {
                    int idx = backupPanel.List.SelectedIndex;
                    bool has = idx >= 0 && idx < visible.Count;
                    bool valid = has && J.Bool(visible[idx], "valid", true);
                    restoreBtn.Enabled = !busy && has && valid;
                    exportBtn.Enabled = !busy && has;
                    deleteBtn.Enabled = !busy && has;
                    refreshBtn.Enabled = !busy;
                    backupBtn.Enabled = !busy;
                    importBtn.Enabled = !busy;
                };
                Action<string> selectByName = delegate(string name)
                {
                    if (String.IsNullOrEmpty(name)) return;
                    for (int i = 0; i < backupPanel.List.Items.Count; i++)
                    {
                        DataBackupListItem it = backupPanel.List.Items[i] as DataBackupListItem;
                        if (it != null && it.Name == name) { backupPanel.List.SelectedIndex = i; break; }
                    }
                };
                Action renderList = delegate
                {
                    string keyword = (searchBox.Text ?? "").Trim().ToLowerInvariant();
                    int filter = filterKind.SelectedIndex;
                    var entries = new List<DataBackupListItem>();
                    visible.Clear();
                    foreach (var b in backups)
                    {
                        string name = J.Str(b, "name");
                        string label = J.Str(b, "label").ToLowerInvariant();
                        bool validItem = J.Bool(b, "valid", true);
                        if (filter == 1 && label != "manual") continue;
                        else if (filter == 2 && label != "auto") continue;
                        else if (filter == 3 && label != "import") continue;
                        else if (filter == 4 && label != "pre-restore") continue;
                        else if (filter == 5 && validItem) continue;
                        if (keyword.Length > 0)
                        {
                            string hay = (name + " " + label + " " + J.Str(b, "created_at") + " " + J.Str(b, "modified_at")).ToLowerInvariant();
                            if (hay.IndexOf(keyword, StringComparison.Ordinal) < 0) continue;
                        }
                        visible.Add(b);
                        var it = new DataBackupListItem();
                        it.Name = name;
                        it.Valid = validItem;
                        string created = J.Str(b, "created_at");
                        if (created.Length == 0) created = J.Str(b, "modified_at");
                        it.Meta = (created.Length > 0 ? "创建 " + created + "  ·  " : "") + J.Int(b, "files")
                            + " 个文件  ·  " + SizeText(Num(b, "bytes"));
                        int kind;
                        it.Chip = BackupLabelChip(J.Str(b, "label"), out kind);
                        it.Kind = kind;
                        entries.Add(it);
                    }
                    backupPanel.EmptyTitle = backups.Count == 0 ? "暂无数据备份" : "没有匹配的数据备份";
                    backupPanel.EmptyHint = backups.Count == 0 ? "点击「立即备份」创建第一份数据备份，或点击「导入备份…」导入外部 ZIP" : "请调整搜索关键词或筛选条件";
                    backupPanel.SetEntries(entries);
                    string keep = J.Int(listed, "keep", 20).ToString(CultureInfo.InvariantCulture);
                    string autoText = BackupAutoText(J.Map(listed, "auto"));
                    info.Text = "共 " + backups.Count + " 份数据备份"
                        + (visible.Count != backups.Count ? "（当前显示 " + visible.Count + " 份）" : "")
                        + "（保留最近 " + keep + " 份，目录：data/data_backups）"
                        + (autoText.Length > 0 ? " · " + autoText : "") + "\n"
                        + "备份含配置、操作记录、历史、笔记、设备历史、审计锚点与数据库索引；还原只覆盖备份内文件，当前多余文件不变。";
                    updateButtons();
                };
                backupPanel.List.SelectedIndexChanged += delegate { updateButtons(); };
                searchBox.TextChanged += delegate { renderList(); };
                filterKind.SelectedIndexChanged += delegate { renderList(); };
                renderList();

                Func<Task> reload = async delegate
                {
                    var r = await backend.Get("api/data/backups");
                    listed = r;
                    backups.Clear();
                    foreach (var b in J.List(r, "backups")) backups.Add(J.Obj(b));
                    renderList();
                };
                refreshBtn.Click += async delegate
                {
                    busy = true; updateButtons();
                    try { await reload(); result.ForeColor = Theme.Muted; result.Text = "已刷新数据备份列表"; }
                    catch (Exception ex) { result.ForeColor = Theme.Red; result.Text = "读取数据备份列表失败：" + ex.Message; }
                    finally { if (!dlg.IsDisposed) { busy = false; updateButtons(); } }
                };
                backupBtn.Click += async delegate
                {
                    busy = true; updateButtons();
                    result.ForeColor = Theme.Muted; result.Text = "正在创建数据备份…";
                    try
                    {
                        var r = await backend.Post("api/data/backup", J.Make("label", "manual"));
                        if (dlg.IsDisposed) return;
                        var infoB = J.Map(r, "backup");
                        await reload();
                        if (dlg.IsDisposed) return;
                        selectByName(J.Str(infoB, "name"));
                        result.ForeColor = Theme.Green;
                        result.Text = "已创建数据备份：" + J.Str(infoB, "name") + "（" + J.Int(infoB, "files") + " 个文件，"
                            + SizeText(Num(infoB, "bytes")) + "）";
                        AppToast.Success(dlg, "数据备份已创建");
                    }
                    catch (Exception ex)
                    {
                        if (!dlg.IsDisposed) { result.ForeColor = Theme.Red; result.Text = "创建数据备份失败：" + ex.Message; AppToast.Error(dlg, "创建数据备份失败"); }
                    }
                    finally { if (!dlg.IsDisposed) { busy = false; updateButtons(); } }
                };
                restoreBtn.Click += async delegate
                {
                    int idx = backupPanel.List.SelectedIndex;
                    if (idx < 0 || idx >= visible.Count) { result.ForeColor = Theme.Red; result.Text = "请先在列表中选择要还原的数据备份"; return; }
                    var item = visible[idx]; string name = J.Str(item, "name");
                    if (!J.Bool(item, "valid", true)) { result.ForeColor = Theme.Red; result.Text = "所选备份清单校验失败，无法还原"; return; }
                    busy = true; updateButtons();
                    result.ForeColor = Theme.Muted; result.Text = "正在分析还原差异…";
                    Dictionary<string, object> pv = null;
                    try
                    {
                        var pr = await backend.Post("api/data/restore/preview", J.Make("name", name));
                        if (dlg.IsDisposed) return;
                        pv = J.Map(pr, "preview");
                    }
                    catch (Exception ex)
                    {
                        if (!dlg.IsDisposed) { busy = false; updateButtons(); result.ForeColor = Theme.Red; result.Text = "读取还原差异失败：" + ex.Message; }
                        return;
                    }
                    if (dlg.IsDisposed) return;
                    busy = false; updateButtons();
                    string msg = BackupPreviewMessage(pv, item);
                    if (ShowNotice(dlg, "还原数据备份", msg, "确认还原", true, true) != DialogResult.Yes)
                    {
                        result.ForeColor = Theme.Muted; result.Text = "已取消还原";
                        return;
                    }
                    busy = true; updateButtons();
                    result.ForeColor = Theme.Muted; result.Text = "正在校验并还原数据备份…";
                    try
                    {
                        var r = await backend.Post("api/data/restore", J.Make("name", name, "confirm", true, "safety_backup", true));
                        if (dlg.IsDisposed) return;
                        var res = J.Map(r, "result"); var integ = J.Map(res, "audit_integrity");
                        await reload();
                        if (dlg.IsDisposed) return;
                        result.ForeColor = Theme.Green;
                        result.Text = "还原完成：" + J.Int(res, "restored") + " 个文件；安全备份 " + J.Str(res, "safety_backup", "无")
                            + "；审计链校验 " + (J.Bool(integ, "ok") ? "通过" : "需检查") + "（" + J.Int(integ, "checked") + " 条）";
                        AppToast.Success(dlg, "数据备份已还原");
                        Observe(RefreshFixes(false)); Observe(RefreshDevices(false));
                    }
                    catch (Exception ex)
                    {
                        if (!dlg.IsDisposed) { result.ForeColor = Theme.Red; result.Text = "还原数据备份失败：" + ex.Message; AppToast.Error(dlg, "还原数据备份失败"); }
                    }
                    finally { if (!dlg.IsDisposed) { busy = false; updateButtons(); } }
                };
                importBtn.Click += async delegate
                {
                    string source = null;
                    using (var ofd = new OpenFileDialog())
                    {
                        ofd.Title = "导入数据备份";
                        ofd.Filter = "数据备份 ZIP (*.zip)|*.zip|所有文件 (*.*)|*.*";
                        ofd.CheckFileExists = true;
                        ofd.Multiselect = false;
                        if (ofd.ShowDialog(dlg) != DialogResult.OK) return;
                        source = ofd.FileName;
                    }
                    busy = true; updateButtons();
                    result.ForeColor = Theme.Muted; result.Text = "正在校验并导入数据备份…";
                    try
                    {
                        var r = await backend.Post("api/data/backup/import", J.Make("source", source, "label", "import"));
                        if (dlg.IsDisposed) return;
                        var infoB = J.Map(r, "backup");
                        await reload();
                        if (dlg.IsDisposed) return;
                        selectByName(J.Str(infoB, "name"));
                        result.ForeColor = Theme.Green;
                        result.Text = "已导入数据备份：" + J.Str(infoB, "name") + "（" + J.Int(infoB, "files") + " 个文件，"
                            + SizeText(Num(infoB, "bytes")) + "）";
                        AppToast.Success(dlg, "数据备份已导入");
                    }
                    catch (Exception ex)
                    {
                        if (!dlg.IsDisposed) { result.ForeColor = Theme.Red; result.Text = "导入数据备份失败：" + ex.Message; AppToast.Error(dlg, "导入数据备份失败"); }
                    }
                    finally { if (!dlg.IsDisposed) { busy = false; updateButtons(); } }
                };
                exportBtn.Click += async delegate
                {
                    int idx = backupPanel.List.SelectedIndex;
                    if (idx < 0 || idx >= visible.Count) { result.ForeColor = Theme.Red; result.Text = "请先在列表中选择要导出的数据备份"; return; }
                    string name = J.Str(visible[idx], "name");
                    string target = null;
                    using (var sfd = new SaveFileDialog())
                    {
                        sfd.Title = "导出数据备份";
                        sfd.Filter = "数据备份 ZIP (*.zip)|*.zip|所有文件 (*.*)|*.*";
                        sfd.FileName = name;
                        sfd.DefaultExt = "zip";
                        sfd.AddExtension = true;
                        sfd.OverwritePrompt = true;
                        if (sfd.ShowDialog(dlg) != DialogResult.OK) return;
                        target = sfd.FileName;
                    }
                    busy = true; updateButtons();
                    result.ForeColor = Theme.Muted; result.Text = "正在导出数据备份…";
                    try
                    {
                        var r = await backend.Post("api/data/backups/export", J.Make("name", name, "target", target));
                        if (dlg.IsDisposed) return;
                        var ex = J.Map(r, "export");
                        result.ForeColor = Theme.Green;
                        result.Text = "已导出数据备份到：" + J.Str(ex, "target", target) + "（" + SizeText(Num(ex, "bytes")) + "）";
                        AppToast.Success(dlg, "数据备份已导出");
                    }
                    catch (Exception ex)
                    {
                        if (!dlg.IsDisposed) { result.ForeColor = Theme.Red; result.Text = "导出数据备份失败：" + ex.Message; AppToast.Error(dlg, "导出数据备份失败"); }
                    }
                    finally { if (!dlg.IsDisposed) { busy = false; updateButtons(); } }
                };
                deleteBtn.Click += async delegate
                {
                    int idx = backupPanel.List.SelectedIndex;
                    if (idx < 0 || idx >= visible.Count) { result.ForeColor = Theme.Red; result.Text = "请先在列表中选择要删除的数据备份"; return; }
                    string name = J.Str(visible[idx], "name");
                    string msg = "将永久删除数据备份「" + name + "」（" + J.Int(visible[idx], "files") + " 个文件，"
                        + SizeText(Num(visible[idx], "bytes")) + "）。\n\n删除后无法恢复；如需保留请先使用「导出所选…」保存到其他位置。\n是否确认删除？";
                    if (ShowNotice(dlg, "删除数据备份", msg, "删除备份", true, true) != DialogResult.Yes)
                    {
                        result.ForeColor = Theme.Muted; result.Text = "已取消删除";
                        return;
                    }
                    busy = true; updateButtons();
                    result.ForeColor = Theme.Muted; result.Text = "正在删除数据备份…";
                    try
                    {
                        await backend.Post("api/data/backups/delete", J.Make("name", name));
                        if (dlg.IsDisposed) return;
                        await reload();
                        if (dlg.IsDisposed) return;
                        result.ForeColor = Theme.Green;
                        result.Text = "已删除数据备份：" + name;
                        AppToast.Success(dlg, "数据备份已删除");
                    }
                    catch (Exception ex)
                    {
                        if (!dlg.IsDisposed) { result.ForeColor = Theme.Red; result.Text = "删除数据备份失败：" + ex.Message; AppToast.Error(dlg, "删除数据备份失败"); }
                    }
                    finally { if (!dlg.IsDisposed) { busy = false; updateButtons(); } }
                };
                saveAuto.Click += async delegate
                {
                    string error;
                    decimal hours = ReadNumber(intervalBox, "自动备份间隔（小时）", 0m, 720m, 0, out error);
                    if (error != null) { result.ForeColor = Theme.Red; result.Text = error; return; }
                    busy = true; updateButtons(); saveAuto.Enabled = false;
                    try
                    {
                        var r = await backend.Post("api/maintenance/policy",
                            J.Make("data_backup_enabled", autoToggle.Checked ? 1 : 0, "data_backup_interval_hours", (int)hours));
                        if (dlg.IsDisposed) return;
                        var saved = J.Map(r, "policy");
                        autoToggle.Checked = J.Int(saved, "data_backup_enabled", autoToggle.Checked ? 1 : 0) == 1;
                        intervalBox.Text = J.Int(saved, "data_backup_interval_hours", (int)hours).ToString(CultureInfo.InvariantCulture);
                        await reload();
                        if (dlg.IsDisposed) return;
                        result.ForeColor = Theme.Green;
                        result.Text = "自动备份设置已保存：" + (autoToggle.Checked ? "每 " + intervalBox.Text + " 小时自动备份一次" : "已关闭自动备份");
                        AppToast.Success(dlg, "自动备份设置已保存");
                    }
                    catch (Exception ex)
                    {
                        if (!dlg.IsDisposed) { result.ForeColor = Theme.Red; result.Text = "保存自动备份设置失败：" + ex.Message; AppToast.Error(dlg, "保存自动备份设置失败"); }
                    }
                    finally { if (!dlg.IsDisposed) { busy = false; saveAuto.Enabled = true; updateButtons(); } }
                };
                dlg.CancelButton = close;
                dlg.Controls.Add(layout);
                dlg.ShowDialog(owner ?? this);
            }
        }

        private static string AuditEventLabel(string ev)
        {
            switch (ev)
            {
                case "remote_call": return "远程调用";
                case "pair_request": return "配对请求";
                case "pair_result": return "配对结果";
                case "pair_allow": return "配对允许";
                case "pair_deny": return "配对拒绝";
                case "pair_required": return "未配对访问";
                case "auth_fail": return "认证失败";
                case "auth_lock": return "认证锁定";
                case "connected": return "客户端连接";
                case "trust_revoke": return "移除信任";
                case "trust_restore": return "恢复信任";
                case "trust_revoke_all": return "全部移除信任";
                default: return ev;
            }
        }

        private static string AuditEventKey(int index)
        {
            switch (index)
            {
                case 1: return "remote_call";
                case 2: return "pair_request";
                case 3: return "pair_result";
                case 4: return "pair_allow";
                case 5: return "pair_deny";
                case 6: return "pair_required";
                case 7: return "auth_fail";
                case 8: return "auth_lock";
                case 9: return "connected";
                case 10: return "trust_revoke";
                case 11: return "trust_restore";
                case 12: return "trust_revoke_all";
                default: return "";
            }
        }

        private static string FormatAuditEntry(Dictionary<string, object> item)
        {
            var parts = new List<string>();
            string did = J.Str(item, "device_id"), dname = J.Str(item, "device_name");
            if (dname.Length > 0 || did.Length > 0)
                parts.Add("设备：" + ((dname.Length > 0 && did.Length > 0 && dname != did) ? dname + "（" + did + "）" : (dname.Length > 0 ? dname : did)));
            string host = J.Str(item, "host"), port = J.Str(item, "port");
            if (host.Length > 0) parts.Add("地址：" + host + (port.Length > 0 && port != "0" ? ":" + port : ""));
            foreach (var pair in new[] { new[] { "method", "方法" }, new[] { "kind", "类型" }, new[] { "result", "结果" }, new[] { "error", "错误" }, new[] { "summary", "摘要" }, new[] { "duration_ms", "耗时(ms)" } })
            {
                string v = J.Str(item, pair[0]);
                if (v.Length > 0) parts.Add(pair[1] + "：" + v);
            }
            if (J.Get(item, "ok") != null) parts.Add("结果：" + (J.Bool(item, "ok") ? "成功" : "失败"));
            string body = parts.Count > 0 ? "  " + String.Join(" · ", parts.ToArray()) : "";
            return J.Str(item, "time", "-") + "  [" + AuditEventLabel(J.Str(item, "event")) + "]" + body;
        }

        private static string AuditRangeSince(int index)
        {
            if (index <= 0) return "";
            double days = index == 1 ? 1 : (index == 2 ? 7 : 30);
            return DateTime.Now.AddDays(-days).ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture);
        }

        private static string AuditQuery(string deviceId, string eventKey, string since)
        {
            var qs = new List<string>();
            if (deviceId.Length > 0) qs.Add("device_id=" + Uri.EscapeDataString(deviceId));
            if (eventKey.Length > 0) qs.Add("event=" + Uri.EscapeDataString(eventKey));
            if (since.Length > 0) qs.Add("since=" + Uri.EscapeDataString(since));
            return String.Join("&", qs.ToArray());
        }

        private readonly List<string> auditLines = new List<string>();
        private int auditTotal;
        private bool auditHasMore;

        private async Task RefreshAuditLog(TextBox box, Label count, Button more, ComboBox eventCombo, ComboBox rangeCombo, ComboBox deviceCombo, List<string> deviceIds, bool append)
        {
            try
            {
                string ev = AuditEventKey(eventCombo.SelectedIndex);
                int di = deviceCombo.SelectedIndex;
                string dev = (di >= 0 && di < deviceIds.Count) ? deviceIds[di] : "";
                string since = AuditRangeSince(rangeCombo.SelectedIndex);
                int offset = append ? auditLines.Count : 0;
                string extra = AuditQuery(dev, ev, since);
                string url = "api/remote/audit?limit=200&offset=" + offset + (extra.Length > 0 ? "&" + extra : "");
                var r = await backend.Get(url);
                var entries = J.List(r, "entries");
                if (!append) auditLines.Clear();
                foreach (var item in entries) auditLines.Add(FormatAuditEntry(item));
                auditTotal = J.Int(r, "total", auditLines.Count);
                auditHasMore = J.Bool(r, "has_more");
                if (box.IsDisposed) return;
                box.Text = auditLines.Count == 0 ? "暂无符合条件的审计记录。" : String.Join("\r\n\r\n", auditLines.ToArray());
                box.Select(0, 0);
                count.ForeColor = Theme.Muted;
                string ctext = "共 " + auditTotal + " 条记录";
                if (auditLines.Count < auditTotal) ctext += "，已加载 " + auditLines.Count + " 条";
                if (auditHasMore) ctext += "（每次加载 200 条）";
                var integ = J.Map(r, "integrity");
                if (integ.Count > 0)
                {
                    ctext += " · 审计链" + (J.Bool(integ, "ok") ? "校验通过" : "发现异常")
                        + "（HMAC " + J.Int(integ, "checked") + " 条"
                        + (J.Int(integ, "unverified") > 0 ? "，待验证 " + J.Int(integ, "unverified") + " 条" : "") + "）";
                }
                count.Text = ctext;
                if (more != null) more.Enabled = auditHasMore;
            }
            catch (Exception ex)
            {
                if (box.IsDisposed) return;
                count.ForeColor = Theme.Red;
                count.Text = "读取审计日志失败：" + ex.Message;
            }
        }

        private void OpenAuditLog(IWin32Window owner = null)
        {
            using (var dlg = SurfaceDialog("远程审计日志", 800, 610, 440))
            {
                var layout = Stack(24, 6, 38, 4, 38, 6, 20, 6, -100, 8, 40);
                var hero = DialogHero("审", "远程审计日志", "记录远程探测、执行与配对事件（含 .1～.3 轮转文件），可按事件、设备与时间筛选、分页加载并导出 CSV");
                Place(layout, 0, hero);

                var eventCombo = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "事件类型筛选" };
                eventCombo.Items.AddRange(new object[] { "全部事件", "远程调用（remote_call）", "配对请求（pair_request）", "配对结果（pair_result）",
                    "配对允许（pair_allow）", "配对拒绝（pair_deny）", "未配对访问（pair_required）", "认证失败（auth_fail）", "认证锁定（auth_lock）",
                    "客户端连接（connected）", "移除信任（trust_revoke）", "恢复信任（trust_restore）", "全部移除信任（trust_revoke_all）" });
                eventCombo.SelectedIndex = 0;
                var deviceCombo = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "设备筛选" };
                var deviceIds = new List<string> { "" };
                deviceCombo.Items.Add("全部设备");
                foreach (var d in devices)
                {
                    string did = J.Str(d, "id");
                    if (did.Length == 0) continue;
                    deviceIds.Add(did);
                    string label = J.Str(d, "name", J.Str(d, "host", did));
                    deviceCombo.Items.Add(label + "（" + did + "）");
                }
                deviceCombo.SelectedIndex = 0;
                var refreshBtn = Btn("刷新", null);
                var filter = new TableLayoutPanel
                {
                    Dock = DockStyle.Fill, ColumnCount = 5, RowCount = 1, BackColor = Theme.Background,
                    Margin = new Padding(0), Padding = new Padding(0)
                };
                filter.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                filter.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 64));
                filter.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 216));
                filter.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 44));
                filter.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                filter.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 84));
                filter.Controls.Add(new Label { Text = "事件类型", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.Background, UseMnemonic = false }, 0, 0);
                eventCombo.Dock = DockStyle.Fill; eventCombo.Margin = new Padding(0, 4, 12, 4); filter.Controls.Add(eventCombo, 1, 0);
                filter.Controls.Add(new Label { Text = "设备", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.Background, UseMnemonic = false }, 2, 0);
                deviceCombo.Dock = DockStyle.Fill; deviceCombo.Margin = new Padding(0, 4, 12, 4); filter.Controls.Add(deviceCombo, 3, 0);
                refreshBtn.Dock = DockStyle.Fill; refreshBtn.Margin = new Padding(0, 2, 0, 2); filter.Controls.Add(refreshBtn, 4, 0);
                Place(layout, 2, filter);

                var rangeCombo = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "时间范围筛选" };
                rangeCombo.Items.AddRange(new object[] { "全部时间", "最近 24 小时", "最近 7 天", "最近 30 天" });
                rangeCombo.SelectedIndex = 0;
                var autoCheck = new CheckBox { Text = "自动刷新", AutoSize = true, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.Background, AccessibleName = "自动刷新审计日志", UseMnemonic = false };
                var exportBtn = Btn("导出 CSV", null);
                var moreBtn = Btn("加载更多", null);
                moreBtn.Enabled = false;
                var filter2 = new TableLayoutPanel
                {
                    Dock = DockStyle.Fill, ColumnCount = 5, RowCount = 1, BackColor = Theme.Background,
                    Margin = new Padding(0), Padding = new Padding(0)
                };
                filter2.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                filter2.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 44));
                filter2.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 138));
                filter2.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                filter2.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 104));
                filter2.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 104));
                filter2.Controls.Add(new Label { Text = "时间", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.Background, UseMnemonic = false }, 0, 0);
                rangeCombo.Dock = DockStyle.Fill; rangeCombo.Margin = new Padding(0, 4, 12, 4); filter2.Controls.Add(rangeCombo, 1, 0);
                autoCheck.Margin = new Padding(4, 9, 12, 0);
                var allowV2 = new CheckBox
                {
                    Text = "允许回退 v2（无加密）", AutoSize = true, Font = Theme.Small, ForeColor = Theme.Muted,
                    BackColor = Theme.Background, AccessibleName = "允许回退 v2", UseMnemonic = false, Margin = new Padding(0, 9, 0, 0)
                };
                var allowV2Tip = new ToolTip();
                allowV2Tip.SetToolTip(allowV2, "关闭后禁止回退到无传输加密的 v2 旧协议，最低仅接受 v3/v4 加密传输");
                var filterToggles = new FlowLayoutPanel
                {
                    Dock = DockStyle.Fill, FlowDirection = FlowDirection.LeftToRight, WrapContents = false,
                    BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0), AutoScroll = false
                };
                filterToggles.Controls.Add(autoCheck);
                filterToggles.Controls.Add(allowV2);
                filter2.Controls.Add(filterToggles, 2, 0);
                exportBtn.Dock = DockStyle.Fill; exportBtn.Margin = new Padding(5, 2, 0, 2); filter2.Controls.Add(exportBtn, 3, 0);
                moreBtn.Dock = DockStyle.Fill; moreBtn.Margin = new Padding(5, 2, 0, 2); filter2.Controls.Add(moreBtn, 4, 0);
                Place(layout, 4, filter2);

                var count = DialogText("");
                count.Font = Theme.Small;
                Place(layout, 6, count);

                var logBox = new TextBox
                {
                    Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical, BorderStyle = BorderStyle.None,
                    Font = Theme.Small, ForeColor = Theme.Ink, BackColor = Theme.White, AccessibleName = "审计日志列表",
                    TabStop = false, HideSelection = true
                };
                var listCard = DialogCard(logBox, 12);
                Place(layout, 8, listCard);

                var clear = Btn("清空日志", null);
                ((RoundedButton)clear).Danger = true; clear.ForeColor = Theme.Red;
                var anchorBtn = Btn("导出锚点", null);
                var close = Btn("关闭", (s, e) => dlg.Close());
                Place(layout, 10, DialogActions(anchorBtn, clear, close));

                Action<bool> refresh = delegate(bool append) { Observe(RefreshAuditLog(logBox, count, moreBtn, eventCombo, rangeCombo, deviceCombo, deviceIds, append)); };
                bool loadingSecurity = false;
                allowV2.CheckedChanged += async delegate
                {
                    if (loadingSecurity) return;
                    allowV2.Enabled = false;
                    try
                    {
                        var r = await backend.Post("api/remote/security", J.Make("allow_legacy_v2", allowV2.Checked));
                        if (dlg.IsDisposed) return;
                        count.ForeColor = Theme.Green;
                        count.Text = "远程传输设置已保存：" + (J.Bool(r, "allow_legacy_v2")
                            ? "允许回退 v2（签名 + 防重放，无传输加密）" : "已禁用回退 v2（最低仅接受 v3/v4 加密传输）");
                    }
                    catch (Exception ex)
                    {
                        if (dlg.IsDisposed) return;
                        count.ForeColor = Theme.Red; count.Text = "保存远程传输设置失败：" + ex.Message;
                    }
                    finally { if (!dlg.IsDisposed) allowV2.Enabled = true; }
                };
                anchorBtn.Click += async delegate
                {
                    anchorBtn.Enabled = false;
                    try
                    {
                        var r = await backend.Post("api/remote/audit/anchor", J.Make("label", "manual"));
                        if (dlg.IsDisposed) return;
                        var anchor = J.Map(r, "anchor");
                        string headText = J.Str(anchor, "head");
                        count.ForeColor = Theme.Green;
                        count.Text = "已导出审计锚点：" + J.Str(anchor, "name") + "（链头 "
                            + headText.Substring(0, Math.Min(16, headText.Length)) + "…，共 " + J.Int(anchor, "checked") + " 条记录）";
                    }
                    catch (Exception ex)
                    {
                        if (dlg.IsDisposed) return;
                        count.ForeColor = Theme.Red; count.Text = "导出审计锚点失败：" + ex.Message;
                    }
                    finally { if (!dlg.IsDisposed) anchorBtn.Enabled = true; }
                };
                refreshBtn.Click += delegate { refresh(false); };
                eventCombo.SelectedIndexChanged += delegate { if (dlg.Visible) refresh(false); };
                deviceCombo.SelectedIndexChanged += delegate { if (dlg.Visible) refresh(false); };
                rangeCombo.SelectedIndexChanged += delegate { if (dlg.Visible) refresh(false); };
                moreBtn.Click += delegate { if (auditHasMore) refresh(true); };
                var autoTimer = new System.Windows.Forms.Timer { Interval = 5000 };
                autoTimer.Tick += delegate { if (dlg.Visible && !dlg.IsDisposed) refresh(false); };
                autoCheck.CheckedChanged += delegate { autoTimer.Stop(); if (autoCheck.Checked) autoTimer.Start(); };
                dlg.FormClosed += delegate { autoTimer.Stop(); autoTimer.Dispose(); };
                exportBtn.Click += async delegate
                {
                    string ev = AuditEventKey(eventCombo.SelectedIndex);
                    int di = deviceCombo.SelectedIndex;
                    string dev = (di >= 0 && di < deviceIds.Count) ? deviceIds[di] : "";
                    string since = AuditRangeSince(rangeCombo.SelectedIndex);
                    using (var dialog = new SaveFileDialog
                    {
                        FileName = "远程审计日志_" + DateTime.Now.ToString("yyyyMMdd_HHmm") + ".csv",
                        Filter = "CSV 文件 (*.csv)|*.csv|所有文件 (*.*)|*.*", AddExtension = true, DefaultExt = "csv", OverwritePrompt = true
                    })
                    {
                        if (dialog.ShowDialog(dlg) != DialogResult.OK) return;
                        try
                        {
                            string extra = AuditQuery(dev, ev, since);
                            await backend.Download("api/remote/audit?format=csv" + (extra.Length > 0 ? "&" + extra : ""), dialog.FileName);
                            if (dlg.IsDisposed) return;
                            count.ForeColor = Theme.Green;
                            count.Text = "已导出当前筛选的审计日志 CSV：" + dialog.FileName;
                        }
                        catch (Exception ex)
                        {
                            if (dlg.IsDisposed) return;
                            count.ForeColor = Theme.Red; count.Text = "导出审计日志失败：" + ex.Message;
                        }
                    }
                };
                clear.Click += async delegate
                {
                    if (ShowNotice(dlg, "清空远程审计日志", "确定清空全部远程审计记录吗？\n（含自动轮转出的 .1～.3 历史文件；当前筛选共 " + auditTotal + " 条、已加载 " + auditLines.Count
                        + " 条，清空后无法恢复，不影响修改方案、操作记录和已导出的报告）", "确定清空", true, true) != DialogResult.Yes) return;
                    clear.Enabled = false;
                    try
                    {
                        var r = await backend.Delete("api/remote/audit");
                        if (dlg.IsDisposed) return;
                        auditLines.Clear(); auditTotal = 0; auditHasMore = false;
                        logBox.Text = "暂无符合条件的审计记录。";
                        moreBtn.Enabled = false;
                        count.ForeColor = Theme.Green;
                        count.Text = "已清空 " + J.Int(r, "removed") + " 条审计记录（含轮转文件）";
                    }
                    catch (Exception ex)
                    {
                        if (dlg.IsDisposed) return;
                        count.ForeColor = Theme.Red; count.Text = "清空失败：" + ex.Message;
                    }
                    finally { if (!dlg.IsDisposed) clear.Enabled = true; }
                };

                dlg.CancelButton = close;
                dlg.Shown += async delegate
                {
                    refresh(false);
                    try
                    {
                        var sec = await backend.Get("api/remote/security");
                        if (dlg.IsDisposed) return;
                        loadingSecurity = true;
                        allowV2.Checked = J.Bool(sec, "allow_legacy_v2", true);
                        loadingSecurity = false;
                        allowV2Tip.SetToolTip(allowV2, "当前 AES-GCM 实现：" + J.Str(sec, "aes_gcm_backend", "-")
                            + "；关闭后禁止回退到无传输加密的 v2 旧协议");
                    }
                    catch { loadingSecurity = false; }
                };
                dlg.Controls.Add(layout);
                dlg.ShowDialog(owner ?? this);
            }
        }

        private void OpenSettings()
        {
            var llm = J.Map(config, "llm");
            var profiles = new List<ModelProfile>();
            var seenIds = new HashSet<string>();
            foreach (var item in J.List(config, "models"))
            {
                var profile = ModelProfile.FromDictionary(item, "default");
                while (seenIds.Contains(profile.Id)) profile.Id = NewModelId();
                seenIds.Add(profile.Id);
                profiles.Add(profile);
            }
            if (profiles.Count == 0) profiles.Add(ModelProfile.FromDictionary(llm, "default"));
            string editingId = J.Str(config, "active_model_id");
            if (!profiles.Any(p => p.Id == editingId)) editingId = profiles[0].Id;
            bool updatingProfile = false;

            using (var dlg = SurfaceDialog("模型设置", 900, 572))
            {
                var layout = Stack(24, -100, 26, 46);
                var hero = DialogHero("设", "模型设置", "配置多个 OpenAI 兼容模型与生成参数，保存后可在主界面顶部随时切换 · 配置仅保存在本机 data/config.json");
                Place(layout, 0, hero);

                var baseUrl = new TextBox { AccessibleName = "接口地址 (Base URL)" };
                var key = new TextBox { UseSystemPasswordChar = true, AccessibleName = "API Key" };
                var model = new TextBox { AccessibleName = "模型名称" };
                var ua = new TextBox { AccessibleName = "User-Agent" };
                var temperature = NumberBox("", "温度");
                var tokens = NumberBox("", "最大输出 tokens");
                var timeout = NumberBox("", "超时（秒）");
                var context = NumberBox("", "最大上下文 tokens");
                var rounds = NumberBox("", "最大分析轮数（0 不限）");
                var effort = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "推理强度" };
                foreach (string opt in new[] { "", "none", "minimal", "low", "medium", "high", "xhigh", "max" })
                    effort.Items.Add(new Choice(opt, opt == "" ? "默认（模型自动）" : opt));
                effort.SelectedIndex = 0;
                var profileBox = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "已添加模型" };
                Button addProfile = Btn("新增", null), removeProfile = Btn("删除", null);

                var profileBar = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 3, RowCount = 2, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0) };
                profileBar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                profileBar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 58));
                profileBar.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 58));
                profileBar.RowStyles.Add(new RowStyle(SizeType.Absolute, 22));
                profileBar.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
                var profileCaption = DialogCaption("已添加模型（保存后可在主界面顶部随时切换）");
                profileBar.Controls.Add(profileCaption, 0, 0);
                profileBar.SetColumnSpan(profileCaption, 3);
                var profileShell = InputShell(profileBox);
                profileShell.Margin = new Padding(0, 2, 6, 0);
                profileBar.Controls.Add(profileShell, 0, 1);
                addProfile.Dock = DockStyle.Fill; addProfile.Margin = new Padding(0, 2, 4, 0);
                removeProfile.Dock = DockStyle.Fill; removeProfile.Margin = new Padding(0, 2, 0, 0);
                profileBar.Controls.Add(addProfile, 1, 1);
                profileBar.Controls.Add(removeProfile, 2, 1);

                var left = Stack(26, 64, 64, 64, 64, 64, 8, -100);
                Place(left, 0, CardTitle("接口与模型"));
                Place(left, 1, profileBar);
                Place(left, 2, FieldBlock("接口地址 (Base URL)", InputShell(baseUrl)));
                Place(left, 3, FieldBlock("API Key", InputShell(key)));
                Place(left, 4, FieldBlock("模型名称", InputShell(model)));
                Place(left, 5, FieldBlock("User-Agent", InputShell(ua)));
                var leftNote = DialogText("每个模型配置可分别设置接口地址、API Key、模型名称与生成参数；API Key 只保存在本机 data/config.json，不会发送到其他位置。");
                leftNote.BackColor = Theme.White; leftNote.AutoEllipsis = false; leftNote.TextAlign = ContentAlignment.TopLeft;
                Place(left, 7, leftNote);

                var grid = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 3, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0) };
                grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                for (int r = 0; r < 3; r++) grid.RowStyles.Add(new RowStyle(SizeType.Absolute, 64));
                var f1 = FieldBlock("温度", InputShell(temperature)); f1.Margin = new Padding(0, 0, 8, 4); grid.Controls.Add(f1, 0, 0);
                var f2 = FieldBlock("最大输出 tokens", InputShell(tokens)); f2.Margin = new Padding(8, 0, 0, 4); grid.Controls.Add(f2, 1, 0);
                var f3 = FieldBlock("最大上下文 tokens", InputShell(context)); f3.Margin = new Padding(0, 0, 8, 4); grid.Controls.Add(f3, 0, 1);
                var f4 = FieldBlock("推理强度", InputShell(effort)); f4.Margin = new Padding(8, 0, 0, 4); grid.Controls.Add(f4, 1, 1);
                var f5 = FieldBlock("超时（秒）", InputShell(timeout)); f5.Margin = new Padding(0, 0, 8, 4); grid.Controls.Add(f5, 0, 2);
                var f6 = FieldBlock("最大分析轮数（0 不限）", InputShell(rounds)); f6.Margin = new Padding(8, 0, 0, 4); grid.Controls.Add(f6, 1, 2);
                var right = Stack(26, 192, 8, -100);
                Place(right, 0, CardTitle("生成参数"));
                Place(right, 1, grid);
                var rightNote = DialogText("温度控制回答的随机性：值越低（如 0.1–0.3）回答越稳定、聚焦，适合排障与分析；值越高越发散多样，适合创意写作。推理强度控制思考深度（默认由模型自动决定），最大分析轮数 0 表示不限制。每个已添加模型都会保存各自参数，修改后请点击「保存配置」。");
                rightNote.BackColor = Theme.White; rightNote.AutoEllipsis = false; rightNote.TextAlign = ContentAlignment.TopLeft;
                Place(right, 3, rightNote);

                var columns = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.Background, Margin = new Padding(0) };
                columns.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                columns.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
                columns.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                var leftCard = DialogCard(left);
                leftCard.Margin = new Padding(0, 0, 6, 0);
                var rightCard = DialogCard(right);
                rightCard.Margin = new Padding(6, 0, 0, 0);
                columns.Controls.Add(leftCard, 0, 0);
                columns.Controls.Add(rightCard, 1, 0);
                Place(layout, 1, columns);

                var result = LabelText("配置仅保存在本机 data/config.json", false);
                Place(layout, 2, result);

                Func<ModelProfile> findEditing = delegate { return profiles.First(p => p.Id == editingId); };
                Action captureForm = delegate
                {
                    if (updatingProfile) return;
                    var p = findEditing();
                    p.BaseUrl = baseUrl.Text; p.ApiKey = key.Text; p.Model = model.Text; p.UserAgent = ua.Text;
                    p.Temperature = temperature.Text; p.MaxTokens = tokens.Text; p.Timeout = timeout.Text;
                    p.ContextWindow = context.Text; p.MaxRounds = rounds.Text;
                    var chosenEffort = effort.SelectedItem as Choice; p.Effort = chosenEffort == null ? "" : chosenEffort.Id;
                };
                Action loadForm = delegate
                {
                    var p = findEditing();
                    updatingProfile = true;
                    try
                    {
                        baseUrl.Text = p.BaseUrl; key.Text = p.ApiKey; model.Text = p.Model; ua.Text = p.UserAgent;
                        temperature.Text = p.Temperature; tokens.Text = p.MaxTokens; timeout.Text = p.Timeout;
                        context.Text = p.ContextWindow; rounds.Text = p.MaxRounds;
                        int effortIndex = 0;
                        for (int i = 0; i < effort.Items.Count; i++)
                            if (((Choice)effort.Items[i]).Id == (p.Effort ?? "")) effortIndex = i;
                        effort.SelectedIndex = effortIndex;
                    }
                    finally { updatingProfile = false; }
                };
                Action<string> refreshProfiles = delegate(string selectId)
                {
                    updatingProfile = true;
                    try
                    {
                        profileBox.BeginUpdate();
                        profileBox.Items.Clear();
                        int selected = 0;
                        for (int i = 0; i < profiles.Count; i++)
                        {
                            profileBox.Items.Add(new Choice(profiles[i].Id, profiles[i].Label));
                            if (profiles[i].Id == selectId) selected = i;
                        }
                        profileBox.SelectedIndex = profiles.Count > 0 ? selected : -1;
                        profileBox.EndUpdate();
                    }
                    finally { updatingProfile = false; }
                };

                profileBox.SelectedIndexChanged += delegate
                {
                    if (updatingProfile) return;
                    var chosen = profileBox.SelectedItem as Choice;
                    if (chosen == null) return;
                    captureForm();
                    editingId = chosen.Id;
                    refreshProfiles(editingId);
                    loadForm();
                    result.ForeColor = Theme.Muted;
                    result.Text = "已切换到模型配置「" + findEditing().Label + "」，点击「保存配置」后生效";
                };
                addProfile.Click += delegate
                {
                    captureForm();
                    var next = ModelProfile.NewDraft();
                    profiles.Add(next);
                    editingId = next.Id;
                    refreshProfiles(editingId);
                    loadForm();
                    result.ForeColor = Theme.Muted;
                    result.Text = "已新增空白模型配置，请填写接口地址、API Key、模型名称与 User-Agent（生成参数已重置为默认值）；保存后可在主界面顶部切换";
                    baseUrl.Focus(); baseUrl.SelectAll();
                };
                removeProfile.Click += delegate
                {
                    if (profiles.Count <= 1) { result.ForeColor = Theme.Red; result.Text = "至少保留一个模型配置"; return; }
                    captureForm();
                    int index = profiles.FindIndex(p => p.Id == editingId);
                    string removedLabel = profiles[index].Label;
                    profiles.RemoveAt(index);
                    editingId = profiles[Math.Min(index, profiles.Count - 1)].Id;
                    refreshProfiles(editingId);
                    loadForm();
                    result.ForeColor = Theme.Muted;
                    result.Text = "已移除模型配置「" + removedLabel + "」，点击「保存配置」后生效";
                };

                Func<Dictionary<string, object>> currentLlm = delegate
                {
                    captureForm();
                    string error;
                    var value = findEditing().ToLlm(out error);
                    if (error != null) throw new ArgumentException("模型「" + findEditing().Label + "」：" + error);
                    return value;
                };
                Button test = Btn("测试连接", null), save = Btn("保存配置", null, true), cancel = Btn("取消", (s, e) => dlg.Close());
                Button maintenance = Btn("数据维护…", (s, e) => OpenMaintenance(dlg));
                test.Click += async delegate
                {
                    test.Enabled = save.Enabled = false;
                    result.ForeColor = Theme.Muted;
                    result.Text = "正在测试当前模型连接…";
                    try
                    {
                        var r = await TestModel(J.Make("llm", currentLlm(), "model_id", editingId));
                        result.ForeColor = J.Bool(r, "ok") ? Theme.Green : Theme.Red;
                        result.Text = J.Bool(r, "ok") ? "连接成功：" + J.Str(r, "reply") : J.Str(r, "error", "连接失败");
                    }
                    catch (Exception ex) { result.ForeColor = Theme.Red; result.Text = ex.Message; }
                    finally { if (!dlg.IsDisposed) test.Enabled = save.Enabled = true; }
                };
                save.Click += async delegate
                {
                    test.Enabled = save.Enabled = false;
                    try
                    {
                        captureForm();
                        var entries = new List<Dictionary<string, object>>();
                        ModelProfile invalid = null;
                        string invalidError = null;
                        foreach (var profile in profiles)
                        {
                            string error;
                            var entry = profile.ToEntry(out error);
                            if (error != null) { invalid = profile; invalidError = error; break; }
                            entries.Add(entry);
                        }
                        if (invalid != null)
                        {
                            editingId = invalid.Id;
                            refreshProfiles(editingId);
                            loadForm();
                            throw new ArgumentException("模型「" + invalid.Label + "」：" + invalidError);
                        }
                        string activeError;
                        var activeLlm = findEditing().ToLlm(out activeError);
                        if (activeError != null) throw new ArgumentException(activeError);
                        await SaveModel(J.Make("models", entries, "active_model_id", editingId, "llm", activeLlm));
                        dlg.Close();
                    }
                    catch (Exception ex)
                    {
                        result.ForeColor = Theme.Red;
                        result.Text = ex.Message;
                        if (!dlg.IsDisposed) test.Enabled = save.Enabled = true;
                    }
                };
                refreshProfiles(editingId);
                loadForm();
                Place(layout, 3, DialogActions(maintenance, test, save, cancel));
                dlg.AcceptButton = save;
                dlg.CancelButton = cancel;
                dlg.Controls.Add(layout);
                dlg.Shown += delegate { baseUrl.Focus(); baseUrl.SelectAll(); };
                dlg.ShowDialog(this);
            }
        }

        private void OpenConnect()
        {
            using (var dlg = SurfaceDialog("连接其他电脑（远程协助）", 640, 430))
            {
                var layout = Stack(24, 82, 8, 220, 22, 44);
                var hero = DialogHero("连", "连接其他电脑", "远程协助：把独立客户端发给对方运行，再填入连接地址与配对码");
                Place(layout, 0, hero);

                var guide = new RoundedFrame
                {
                    Dock = DockStyle.Fill, BackColor = Theme.Background, FillColor = Color.FromArgb(241, 248, 243),
                    BorderColor = Color.FromArgb(214, 232, 221), Radius = 12f, Padding = new Padding(14, 10, 14, 8)
                };
                var guideText = Stack(22, -100);
                guideText.BackColor = Color.FromArgb(241, 248, 243);
                var guideTitle = new Label
                {
                    Text = "两步完成连接", Dock = DockStyle.Fill, Font = Theme.Bold, ForeColor = Theme.Green,
                    BackColor = Color.FromArgb(241, 248, 243), TextAlign = ContentAlignment.MiddleLeft, UseMnemonic = false
                };
                var guideDetail = new Label
                {
                    Text = "1. 点击「获取客户端」把独立客户端发给对方运行；\r\n2. 复制对方窗口里的整段连接信息，点击「粘贴整段信息」自动识别。",
                    Dock = DockStyle.Fill, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Color.FromArgb(241, 248, 243),
                    UseMnemonic = false
                };
                Place(guideText, 0, guideTitle);
                Place(guideText, 1, guideDetail);
                guide.Controls.Add(guideText);
                Place(layout, 1, guide);

                var addr = new TextBox { AccessibleName = "连接地址（IP:端口）" };
                var code = new TextBox { AccessibleName = "配对码" };
                var name = new TextBox { AccessibleName = "备注名称（可选）" };
                var fields = Stack(64, 64, 64);
                Place(fields, 0, FieldBlock("连接地址（IP:端口）", InputShell(addr)));
                Place(fields, 1, FieldBlock("配对码", InputShell(code)));
                Place(fields, 2, FieldBlock("备注名称（可选）", InputShell(name)));
                var card = DialogCard(fields);
                Place(layout, 3, card);

                var error = LabelText("", false);
                Place(layout, 4, error);
                Action paste = delegate
                {
                    string text = Clipboard.ContainsText() ? Clipboard.GetText() : "";
                    var ip = Regex.Match(text, @"(\d{1,3}(?:\.\d{1,3}){3})\s*[:：]\s*(\d{2,5})");
                    var ipOnly = Regex.Match(text, @"\d{1,3}(?:\.\d{1,3}){3}");
                    var mc = Regex.Match(text, @"配\s*对\s*码\s*[:：]?\s*([0-9A-Za-z][0-9A-Za-z-]{5,23})");
                    var mc2 = Regex.Match(text, @"\b([0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4})\b");
                    if (ip.Success) addr.Text = ip.Groups[1].Value + ":" + ip.Groups[2].Value;
                    else if (ipOnly.Success) addr.Text = ipOnly.Value;
                    if (mc.Success) code.Text = mc.Groups[1].Value.ToUpperInvariant();
                    else if (mc2.Success) code.Text = mc2.Value.ToUpperInvariant();
                    error.Text = "";
                };
                KeyEventHandler keydown = delegate(object s, KeyEventArgs e)
                {
                    if (e.Control && e.KeyCode == Keys.V && Clipboard.ContainsText() && Clipboard.GetText().Contains("配对码"))
                    { e.SuppressKeyPress = true; paste(); }
                };
                addr.KeyDown += keydown;
                code.KeyDown += keydown;
                var connect = Btn("连接", null, true);
                connect.Click += async delegate
                {
                    connect.Enabled = false;
                    error.ForeColor = Theme.Muted;
                    error.Text = "正在连接…";
                    try { await ConnectDevice(addr.Text, code.Text, name.Text); dlg.Close(); }
                    catch (Exception ex)
                    {
                        error.ForeColor = Theme.Red;
                        error.Text = ex.Message;
                        if (!dlg.IsDisposed) connect.Enabled = true;
                    }
                };
                var cancel = Btn("取消", (s, e) => dlg.Close());
                Place(layout, 5, DialogActions(Btn("获取客户端", (s, e) => SaveClient(dlg)), Btn("粘贴整段信息", (s, e) => paste()), connect, cancel));
                dlg.AcceptButton = connect;
                dlg.CancelButton = cancel;
                dlg.Controls.Add(layout);
                dlg.Shown += delegate { addr.Focus(); };
                dlg.ShowDialog(this);
            }
        }

        private string Prompt(IWin32Window owner, string title, string question, string initial = "", string detail = "输入分组名称，便于在设备列表中识别与筛选")
        {
            // v3.0.47：无说明文字时不再保留空的说明行与宽松卡片留白，输入弹窗按内容紧凑排布（笔记新建 / 重命名共用）。
            bool hasDetail = !String.IsNullOrWhiteSpace(detail);
            using (var dialog = SurfaceDialog(title, hasDetail ? 420 : 400, hasDetail ? 174 : 152, 140))
            {
                var layout = hasDetail ? Stack(22, 82, 40) : Stack(82, 40);
                int row = 0;
                if (hasDetail) Place(layout, row++, DialogHero("组", title, detail));
                var input = new TextBox { Text = initial, AccessibleName = question };
                Control field = FieldBlock(question, InputShell(input, 40));
                field.Margin = new Padding(0);
                var card = DialogCard(field, 12);
                card.Margin = new Padding(0);
                Place(layout, row++, card);
                var ok = DialogResultButton("确定", DialogResult.OK, true);
                var cancel = DialogResultButton("取消", DialogResult.Cancel);
                ok.Enabled = !String.IsNullOrWhiteSpace(input.Text);
                input.TextChanged += (s, e) => ok.Enabled = !String.IsNullOrWhiteSpace(input.Text);
                Place(layout, row++, DialogActions(cancel, ok));
                dialog.AcceptButton = ok;
                dialog.CancelButton = cancel;
                dialog.Shown += delegate { input.Focus(); input.SelectAll(); };
                dialog.Controls.Add(layout);
                return dialog.ShowDialog(owner) == DialogResult.OK ? input.Text.Trim() : null;
            }
        }

        private void OpenGroups()
        {
            using (var dialog = SurfaceDialog("管理设备分组", 620, 452))
            {
                var layout = Stack(24, -100, 22, 44);
                var hero = DialogHero("组", "设备分组", "创建、重命名或删除分组，把远程设备整理得更清晰");
                Place(layout, 0, hero);
                var list = new CardList { Compact = true, AccessibleName = "分组列表", EmptyText = "暂无分组，点击「新建分组」开始整理设备" };
                var count = DialogText("", true);
                count.BackColor = Theme.White;
                var listLayout = Stack(28, -100);
                Place(listLayout, 0, count);
                Place(listLayout, 1, list);
                var card = DialogCard(listLayout);
                card.Margin = new Padding(0, 0, 0, 4);
                Place(layout, 1, card);
                var note = DialogText("删除分组后，其中的设备将自动移至未分组。");
                Place(layout, 2, note);
                var create = Btn("新建分组", null, true);
                var rename = Btn("重命名", null);
                var remove = Btn("删除", null);
                remove.ForeColor = Theme.Red;
                var close = DialogResultButton("关闭", DialogResult.Cancel);
                bool busy = false;
                Action updateButtons = () =>
                {
                    create.Enabled = close.Enabled = !busy;
                    rename.Enabled = remove.Enabled = !busy && list.Selected != null;
                };
                Action<string> refresh = selected =>
                {
                    var cards = groups.Select(g =>
                    {
                        string id = J.Str(g, "id");
                        int assigned = devices.Count(d => J.Str(d, "group_id") == id);
                        return new Card(id, J.Str(g, "name"), "已分配 " + assigned + " 台远程设备");
                    }).ToList();
                    if (!cards.Any(c => c.Id == selected)) selected = cards.Count > 0 ? cards[0].Id : "";
                    list.SetCards(cards, selected);
                    if (selected.Length > 0) list.SelectId(selected);
                    count.Text = "全部分组  ·  " + cards.Count + " 个";
                    updateButtons();
                };
                Func<Func<Task>, Task> run = async operation =>
                {
                    busy = true;
                    updateButtons();
                    try { await operation(); }
                    catch (Exception ex) { ShowNotice(dialog, "分组操作失败", ex.Message); }
                    finally { busy = false; updateButtons(); }
                };
                list.CardSelected += c => updateButtons();
                create.Click += async delegate
                {
                    string name = Prompt(dialog, "新建分组", "分组名称");
                    if (String.IsNullOrWhiteSpace(name)) return;
                    await run(async () => refresh(await CreateGroup(name)));
                };
                rename.Click += async delegate
                {
                    var group = list.Selected;
                    if (group == null) return;
                    string name = Prompt(dialog, "重命名分组", "分组名称", group.Title);
                    if (String.IsNullOrWhiteSpace(name)) return;
                    await run(async () => { await RenameGroup(group.Id, name); refresh(group.Id); });
                };
                remove.Click += async delegate
                {
                    var group = list.Selected;
                    if (group == null || ShowNotice(dialog, "删除分组", "确定删除分组「" + group.Title + "」？其中的设备将自动移至未分组。", "确定删除", true, true) != DialogResult.Yes) return;
                    await run(async () => { await DeleteGroup(group.Id); refresh(""); });
                };
                dialog.FormClosing += (s, e) => { if (busy) e.Cancel = true; };
                Place(layout, 3, DialogActions(rename, remove, close, create));
                dialog.CancelButton = close;
                dialog.Controls.Add(layout);
                refresh("");
                dialog.ShowDialog(this);
            }
        }

        private void OpenAssignGroup()
        {
            var d = SelectedDevice;
            if (d == null) return;
            using (var dlg = SurfaceDialog("设备分组", 500, 256))
            {
                var layout = Stack(22, 160, 44);
                var hero = DialogHero("组", "设备分组", "把选中的远程设备归入一个分组（可随时调整）");
                Place(layout, 0, hero);

                var body = Stack(20, 42, 10, 20, 40);
                body.BackColor = Theme.White;
                Place(body, 0, DialogCaption("设备"));
                var chip = new RoundedFrame
                {
                    Dock = DockStyle.Fill, BackColor = Theme.White, FillColor = Color.FromArgb(240, 247, 242),
                    BorderColor = Color.FromArgb(213, 231, 220), Radius = 10f, Padding = new Padding(12, 0, 12, 0), Margin = new Padding(0)
                };
                var devLabel = new Label
                {
                    Text = J.Str(d, "name"), Dock = DockStyle.Fill, Font = Theme.Bold, ForeColor = Theme.Ink,
                    TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true, UseMnemonic = false,
                    BackColor = Color.FromArgb(240, 247, 242)
                };
                chip.Controls.Add(devLabel);
                Place(body, 1, chip);
                Place(body, 3, DialogCaption("所属分组"));
                var box = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "所属分组" };
                box.Items.Add(new Choice("", "未分组"));
                foreach (var g in groups) box.Items.Add(new Choice(J.Str(g, "id"), J.Str(g, "name")));
                int selected = 0;
                for (int i = 0; i < box.Items.Count; i++)
                    if (((Choice)box.Items[i]).Id == J.Str(d, "group_id")) selected = i;
                box.SelectedIndex = selected;
                Place(body, 4, InputShell(box));
                var card = DialogCard(body);
                card.Margin = new Padding(0, 0, 0, 6);
                Place(layout, 1, card);

                var ok = Btn("保存", null, true);
                ok.Click += async delegate
                {
                    ok.Enabled = false;
                    try { await AssignGroup(J.Str(d, "id"), ((Choice)box.SelectedItem).Id); dlg.Close(); }
                    catch (Exception ex)
                    {
                        ok.Enabled = true;
                        ShowNotice(dlg, "分组操作失败", ex.Message);
                    }
                };
                var cancel = Btn("取消", (s, e) => dlg.Close());
                Place(layout, 2, DialogActions(cancel, ok));
                dlg.AcceptButton = ok;
                dlg.CancelButton = cancel;
                dlg.Controls.Add(layout);
                dlg.Shown += delegate { box.Focus(); };
                dlg.ShowDialog(this);
            }
        }

        private void OpenDownloads()
        {
            // 高度按内容精确计算：上内边距 14 + 行高合计 284 + 下内边距 16 = 314
            using (var dlg = SurfaceDialog("获取客户端", 660, 314))
            {
                var layout = Stack(20, 92, 12, 92, 24, 44);
                var hero = DialogHero("下", "获取客户端", "把独立客户端或备用脚本发给需要协助的电脑，对方无需安装 Python");
                Place(layout, 0, hero);

                var clientButton = Btn("保存客户端 EXE", null, true);
                clientButton.Click += delegate { dlg.Close(); SaveClient(); };
                var card1 = OptionCard(null, "独立客户端 EXE（推荐）", "对方双击运行后显示连接地址与配对码，适合大多数场景", clientButton);
                Place(layout, 1, card1);

                var scriptButton = Btn("协助脚本 ZIP", null);
                scriptButton.Click += delegate { dlg.Close(); Observe(SaveScript()); };
                var card2 = OptionCard(null, "PowerShell 协助脚本 ZIP", "备用方案 · 解压后双击「启动协助.cmd」运行", scriptButton);
                Place(layout, 3, card2);

                var note = DialogText("客户端 EXE 可直接通过企业微信、微信或共享文件夹发送；连接时需输入对方窗口的配对码。");
                note.Font = Theme.Small;
                Place(layout, 4, note);
                var close = Btn("关闭", (s, e) => dlg.Close());
                Place(layout, 5, DialogActions(close));
                dlg.CancelButton = close;
                dlg.Controls.Add(layout);
                dlg.ShowDialog(this);
            }
        }

        private static string ReportRangeSince(ComboBox rangeCombo)
        {
            int idx = rangeCombo == null ? 0 : rangeCombo.SelectedIndex;
            if (idx <= 0) return "";
            int days = idx == 1 ? 7 : (idx == 2 ? 30 : 90);
            return DateTime.Now.AddDays(-days).ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture);
        }

        private async Task<bool> ClearReportScoped(IWin32Window owner, string scope, string since)
        {
            var dev = ActiveDevice;
            string devId = scope == "current" ? TargetId : "";
            string devLabel = scope == "current" ? (dev == null ? "本机" : J.Str(dev, "name", J.Str(dev, "host", "远程设备"))) : "";
            int count = 0;
            try
            {
                var sum = await backend.Get("api/report/summary?since=" + EscKey(since ?? ""));
                if (scope == "current")
                {
                    foreach (var d in J.List(sum, "devices"))
                    {
                        if (J.Str(d, "id") == devId) { count = J.Int(d, "entries"); break; }
                    }
                }
                else count = J.Int(sum, "entries_total");
            }
            catch { count = 0; }
            if (count <= 0) { SetStatus("所选范围暂无可清理的报告记录"); return false; }
            var scopeBits = new List<string>();
            if (scope == "current") scopeBits.Add("设备「" + devLabel + "」");
            if (!String.IsNullOrWhiteSpace(since)) scopeBits.Add((since.Length >= 10 ? since.Substring(0, 10) : since) + " 起");
            string scopeDesc = scopeBits.Count > 0 ? String.Join("、", scopeBits.ToArray()) : "全部累计";
            if (ShowNotice(owner ?? (IWin32Window)this, "清理报告记录", "确定清空" + scopeDesc + "的 " + count + " 条导出报告记录吗？\n当前对话、修改方案和操作记录都会保留；已导出到文件的报告不受影响。", "确定清空", true, true) != DialogResult.Yes) return false;
            try
            {
                var body = J.Make("since", since ?? "");
                if (scope == "current") { body["device_id"] = devId; body["device"] = devLabel; }
                var r = await backend.Post("api/report/clear", body);
                SetStatus("已清空 " + J.Int(r, "removed") + " 条导出报告记录");
                return true;
            }
            catch (Exception ex) { SetStatus("清理报告记录失败：" + ex.Message, true); return false; }
        }

        private async Task ClearReportRecords()
        {
            await ClearReportScoped(this, "all", "");
        }

        private async Task RefreshReportSummary(TextBox box, ComboBox rangeCombo)
        {
            if (box == null || box.IsDisposed) return;
            box.Text = "正在统计累计记录…";
            try
            {
                string since = ReportRangeSince(rangeCombo);
                // v3.0.54：按当前主机的独立会话标识统计「当前会话」，不混入其他主机记录
                string deviceQuery = "&device_id=" + EscKey(TargetId);
                string who = ActiveDevice == null ? "「本机」" : ("「" + J.Str(ActiveDevice, "name") + "」");
                var r = await backend.Get("api/report/summary?since=" + EscKey(since) + deviceQuery);
                var sessionSum = await backend.Get("api/report/summary?scope=session&since=" + EscKey(since) + deviceQuery);
                if (box.IsDisposed) return;
                var devs = J.List(r, "devices");
                var lines = new List<string>();
                lines.Add("当前主机会话" + who + "（本次诊断）：" + J.Int(sessionSum, "entries_total") + " 条排查/体检记录、" + J.Int(sessionSum, "fixes_total") + " 个修改方案");
                lines.Add("所选范围：" + J.Int(r, "entries_total") + " 条排查/体检记录、" + J.Int(r, "fixes_total") + " 个修改方案、" + devs.Count + " 台设备");
                int shown = 0;
                foreach (var d in devs)
                {
                    if (shown >= 8) break;
                    var bits = new List<string>();
                    int u = J.Int(d, "user"), a = J.Int(d, "assistant"), c = J.Int(d, "check"), f = J.Int(d, "fix");
                    if (u > 0 || a > 0) bits.Add("问答 " + u + "/" + a);
                    if (c > 0) bits.Add("体检 " + c);
                    if (f > 0) bits.Add("方案 " + f);
                    lines.Add("· " + J.Str(d, "label", "未命名") + (J.Bool(d, "remote") ? "（远程）" : "（本机）") + "："
                        + (bits.Count > 0 ? String.Join("、", bits.ToArray()) : "暂无明细") + " · 最近 " + J.Str(d, "last", "-"));
                    shown++;
                }
                if (devs.Count > 8) lines.Add("… 另有 " + (devs.Count - 8) + " 台设备");
                box.Text = String.Join("\r\n", lines.ToArray());
            }
            catch (Exception ex) { if (!box.IsDisposed) box.Text = "读取报告统计失败：" + ex.Message; }
        }

        private void OpenReport()
        {
            // 高度按内容精确计算：上内边距 14 + 行高合计 550 + 下内边距 16 = 580
            using (var dlg = SurfaceDialog("导出报告", 700, 580))
            {
                reportFormatChoice = "md";
                string current = ActiveDevice == null ? "本机" : J.Str(ActiveDevice, "name");
                string currentShort = current.Length > 14 ? current.Substring(0, 13) + "…" : current;
                var layout = Stack(20, 38, 38, 84, 6, 86, 6, 86, 6, 86, 6, 40, 6, 42);
                // 说明文字控制在单行宽度内，避免在 700px 弹窗中被截断（诊断摘要与三种格式说明见下方控件与注释）
                var hero = DialogHero("导", "导出报告", "选择导出格式、时间范围与范围，生成含「诊断摘要」首页的排障报告（Markdown / HTML / PDF）");
                Place(layout, 0, hero);

                // v3.0.58 增补：导出格式选择（Markdown / HTML / PDF 均含诊断摘要首页）
                var formatCombo = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "报告导出格式", Font = Theme.Normal };
                formatCombo.Items.AddRange(new object[] { "Markdown 文档（.md，纯文本）", "HTML 网页（.html，含诊断摘要首页）", "PDF 文档（.pdf，含诊断摘要首页）" });
                formatCombo.SelectedIndex = 0;
                var formatRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 3, RowCount = 1, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0) };
                formatRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                formatRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 70));
                formatRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 244));
                formatRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                formatRow.Controls.Add(new Label { Text = "导出格式", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.Background, UseMnemonic = false }, 0, 0);
                formatCombo.Dock = DockStyle.Fill; formatCombo.Margin = new Padding(0);
                var formatShell = InputShell(formatCombo, 34); formatShell.Margin = new Padding(0, 2, 12, 2); formatRow.Controls.Add(formatShell, 1, 0);
                formatRow.Controls.Add(new Label { Text = "三种格式均以「诊断摘要」作为首页，便于直接提交与归档", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.Background, AutoEllipsis = true, UseMnemonic = false }, 2, 0);
                formatCombo.SelectedIndexChanged += delegate { reportFormatChoice = ReportFormatFromIndex(formatCombo.SelectedIndex); };
                Place(layout, 2, formatRow);

                var rangeCombo = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "报告时间范围", Font = Theme.Normal };
                rangeCombo.Items.AddRange(new object[] { "全部时间", "最近 7 天", "最近 30 天", "最近 90 天" });
                rangeCombo.SelectedIndex = 0;
                var rangeRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 3, RowCount = 1, BackColor = Theme.Background, Margin = new Padding(0), Padding = new Padding(0) };
                rangeRow.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
                rangeRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 70));
                rangeRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 168));
                rangeRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
                rangeRow.Controls.Add(new Label { Text = "时间范围", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.Background, UseMnemonic = false }, 0, 0);
                rangeCombo.Dock = DockStyle.Fill; rangeCombo.Margin = new Padding(0);
                var rangeShell = InputShell(rangeCombo, 34); rangeShell.Margin = new Padding(0, 2, 12, 2); rangeRow.Controls.Add(rangeShell, 1, 0);
                rangeRow.Controls.Add(new Label { Text = "统计/清理均按所选时间范围生效；已导出到文件的报告不受清理影响", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft, Font = Theme.Small, ForeColor = Theme.Muted, BackColor = Theme.Background, AutoEllipsis = true, UseMnemonic = false }, 2, 0);
                Place(layout, 1, rangeRow);

                var summary = new TextBox
                {
                    Multiline = true, ReadOnly = true, BorderStyle = BorderStyle.None, Dock = DockStyle.Fill, BackColor = Theme.White,
                    ForeColor = Theme.Muted, Font = Theme.Small, ScrollBars = ScrollBars.Vertical, AccessibleName = "报告统计摘要", TabStop = false
                };
                Place(layout, 3, DialogCard(summary, 10));

                var sessionButton = Btn("导出当前会话", null, true);
                sessionButton.Click += delegate { string since = ReportRangeSince(rangeCombo); dlg.Close(); Observe(SaveReport("session", since)); };
                var cardSession = OptionCard(null, "当前会话排障报告", "仅包含本次诊断（自上次「新会话」以来）的排查记录与修改方案，不混入历史会话与其他设备记录", sessionButton);
                Place(layout, 5, cardSession);

                var currentButton = Btn("导出当前设备", null);
                currentButton.Click += delegate { string since = ReportRangeSince(rangeCombo); dlg.Close(); Observe(SaveReport("current", since)); };
                var card1 = OptionCard(null, "当前设备排障报告", "仅包含当前设备「" + currentShort + "」在所选时间范围内的记录，不混入其他设备", currentButton);
                Place(layout, 7, card1);

                var allButton = Btn("导出全部设备", null);
                allButton.Click += delegate { string since = ReportRangeSince(rangeCombo); dlg.Close(); Observe(SaveReport("all", since)); };
                var card2 = OptionCard(null, "全部设备报告", "包含本机与所有远程设备在所选时间范围内的累计记录，按设备分组并附报告概览", allButton);
                Place(layout, 9, card2);

                var note = DialogText("报告会按所选格式保存为 .md / .html / .pdf 文件（首页含诊断摘要，PDF 由本机 Edge / Chrome 生成），保存后自动打开所在位置；「当前会话」只包含本次诊断（自上次「新会话」以来）的记录；累计报告记录可在此按当前设备或全部范围清理。");
                note.Font = Theme.Small;
                Place(layout, 11, note);

                var clearCurrent = Btn("清理当前设备记录", null);
                ((RoundedButton)clearCurrent).Danger = true; clearCurrent.ForeColor = Theme.Red;
                var clearRecords = Btn("清理累计报告记录", null);
                ((RoundedButton)clearRecords).Danger = true; clearRecords.ForeColor = Theme.Red;
                var cancel = Btn("取消", (s, e) => dlg.Close());
                Place(layout, 13, DialogActions(clearCurrent, clearRecords, cancel));

                Action refreshSummary = delegate { Observe(RefreshReportSummary(summary, rangeCombo)); };
                rangeCombo.SelectedIndexChanged += delegate { refreshSummary(); };
                clearCurrent.Click += async delegate
                {
                    string since = ReportRangeSince(rangeCombo);
                    clearCurrent.Enabled = clearRecords.Enabled = false;
                    try
                    {
                        if (await ClearReportScoped(dlg, "current", since)) { if (!dlg.IsDisposed) dlg.Close(); }
                    }
                    finally { if (!dlg.IsDisposed) { clearCurrent.Enabled = clearRecords.Enabled = true; refreshSummary(); } }
                };
                clearRecords.Click += async delegate
                {
                    string since = ReportRangeSince(rangeCombo);
                    clearCurrent.Enabled = clearRecords.Enabled = false;
                    try
                    {
                        if (await ClearReportScoped(dlg, "all", since)) { if (!dlg.IsDisposed) dlg.Close(); }
                    }
                    finally { if (!dlg.IsDisposed) { clearCurrent.Enabled = clearRecords.Enabled = true; refreshSummary(); } }
                };
                cancel.Click += delegate { dlg.Close(); };
                dlg.CancelButton = cancel;
                dlg.Shown += delegate { refreshSummary(); };
                dlg.Controls.Add(layout);
                dlg.ShowDialog(this);
            }
        }
    }
}
